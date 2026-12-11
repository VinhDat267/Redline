from __future__ import annotations

import json
import logging
import time
from collections.abc import Iterator
from dataclasses import dataclass

from fastapi import HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from app.models import ChatAttempt, Document
from app.models.mixins import utcnow
from app.services import contract_chat, contract_chat_attempts
from app.services import contracts as contract_service


logger = logging.getLogger(__name__)
CANCEL_CHECK_INTERVAL_SECONDS = 0.5


@dataclass(frozen=True, slots=True)
class _AttemptStreamRef:
    id: int
    session_id: int


def encode_event(event: str, payload: dict[str, object]) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, separators=(',', ':'), ensure_ascii=True, default=str)}\n\n"


class SequenceCounter:
    def __init__(self) -> None:
        self.value = 0

    def next_payload(
        self,
        attempt: ChatAttempt | _AttemptStreamRef,
        payload: dict[str, object] | None = None,
    ) -> dict[str, object]:
        self.value += 1
        return {
            "attempt_id": attempt.id,
            "session_id": attempt.session_id,
            "sequence": self.value,
            **(payload or {}),
        }


def _is_cancelled_fields(status_value: str | None, cancel_requested_at: object) -> bool:
    return cancel_requested_at is not None or status_value in {"cancelling", "cancelled"}


def _is_cancelled(attempt: ChatAttempt) -> bool:
    return _is_cancelled_fields(attempt.status, attempt.cancel_requested_at)


def _is_attempt_cancelled_in_session(session: Session, attempt_id: int) -> bool:
    row = session.execute(
        select(ChatAttempt.status, ChatAttempt.cancel_requested_at).where(ChatAttempt.id == attempt_id)
    ).first()
    if row is None:
        return False
    return _is_cancelled_fields(row.status, row.cancel_requested_at)


def _mark_attempt_cancelled_by_id(session_factory: sessionmaker, attempt_id: int) -> None:
    with session_factory() as db:
        attempt = db.get(ChatAttempt, attempt_id)
        if attempt is not None and attempt.status != "cancelled":
            contract_chat_attempts.mark_attempt_cancelled(db, attempt)


def _cleanup_incomplete_attempt(session_factory: sessionmaker, attempt_id: int) -> None:
    try:
        with session_factory() as cleanup_db:
            now_naive = contract_chat_attempts._as_utc_naive(utcnow())
            cleanup_db.execute(
                update(ChatAttempt)
                .where(
                    ChatAttempt.id == attempt_id,
                    ChatAttempt.status.in_(contract_chat_attempts.ACTIVE_ATTEMPT_STATUSES),
                )
                .values(
                    status="cancelled",
                    updated_at=now_naive,
                )
                .execution_options(synchronize_session=False)
            )
            cleanup_db.commit()
    except Exception:
        logger.exception("Failed to clean up incomplete contract chat attempt %s.", attempt_id)


def stream_attempt(
    session_factory: sessionmaker,
    *,
    contract_id: int,
    chat_session_id: int,
    attempt_id: int,
) -> Iterator[str]:
    counter = SequenceCounter()
    attempt_ref = _AttemptStreamRef(id=attempt_id, session_id=chat_session_id)
    completed_terminal = False
    last_cancel_check_at: float | None = None
    cached_cancelled = False

    def _check_cancelled_in_open_db(db: Session) -> bool:
        nonlocal last_cancel_check_at, cached_cancelled
        last_cancel_check_at = time.monotonic()
        cached_cancelled = _is_attempt_cancelled_in_session(db, attempt_id)
        return cached_cancelled

    def _check_cancelled_now() -> bool:
        if cached_cancelled:
            return True
        with session_factory() as poll_db:
            return _check_cancelled_in_open_db(poll_db)

    def should_cancel() -> bool:
        if cached_cancelled:
            return True
        now = time.monotonic()
        if (
            last_cancel_check_at is not None
            and (now - last_cancel_check_at) < CANCEL_CHECK_INTERVAL_SECONDS
        ):
            return False
        return _check_cancelled_now()

    def _transition_status_or_cancel(target_status: str) -> bool:
        """Check fresh DB cancel state and transition status; return True if cancelled."""
        with session_factory() as db:
            attempt = contract_chat_attempts.get_attempt_or_404(db, attempt_id)
            if _check_cancelled_in_open_db(db):
                contract_chat_attempts.mark_attempt_cancelled(db, attempt)
                return True
            contract_chat_attempts.mark_attempt_status(db, attempt, target_status)
            return False

    try:
        with session_factory() as db:
            attempt = contract_chat_attempts.get_attempt_or_404(db, attempt_id)
            if attempt.session_id != chat_session_id:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chat attempt not found")
            chat_session = contract_chat.get_chat_session_or_404(db, chat_session_id)
            if chat_session.contract_id != contract_id:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chat session not found")
            user_message_id = attempt.user_message_id
            provider_used = attempt.provider_used
            query_text = attempt.user_message.content
            initial_status = attempt.status
            initial_cancelled = _is_cancelled(attempt)
            last_cancel_check_at = time.monotonic()
            cached_cancelled = initial_cancelled

        yield encode_event(
            "metadata",
            counter.next_payload(
                attempt_ref,
                {
                    "user_message_id": user_message_id,
                    "provider_used": provider_used,
                },
            ),
        )

        if initial_cancelled:
            if initial_status != "cancelled":
                _mark_attempt_cancelled_by_id(session_factory, attempt_id)
            completed_terminal = True
            yield encode_event("cancelled", counter.next_payload(attempt_ref, {"status": "cancelled"}))
            return

        if initial_status == "starting" and _transition_status_or_cancel("grounding"):
            completed_terminal = True
            yield encode_event("cancelled", counter.next_payload(attempt_ref, {"status": "cancelled"}))
            return

        yield encode_event("status", counter.next_payload(attempt_ref, {"status": "grounding"}))

        if contract_chat.generate_chat_answer is contract_chat._DEFAULT_GENERATE_CHAT_ANSWER:
            cancelled_during_grounding = False
            with session_factory() as db:
                contract = db.get(Document, contract_id)
                if contract is None:
                    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Contract not found")
                chat_session = contract_chat.get_chat_session_or_404(db, chat_session_id)
                prepared = contract_chat.prepare_chat_answer(
                    db,
                    contract=contract,
                    chat_session=chat_session,
                    query=query_text,
                    should_cancel=should_cancel,
                )
                db.commit()
                if _check_cancelled_in_open_db(db):
                    attempt = contract_chat_attempts.get_attempt_or_404(db, attempt_id)
                    contract_chat_attempts.mark_attempt_cancelled(db, attempt)
                    cancelled_during_grounding = True
            if cancelled_during_grounding:
                completed_terminal = True
                yield encode_event("cancelled", counter.next_payload(attempt_ref, {"status": "cancelled"}))
                return

            answer = contract_chat.synthesize_prepared_chat_answer(
                prepared,
                should_cancel=should_cancel,
            )
        else:
            with session_factory() as db:
                contract = db.get(Document, contract_id)
                if contract is None:
                    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Contract not found")
                chat_session = contract_chat.get_chat_session_or_404(db, chat_session_id)
                answer = contract_chat.generate_chat_answer(
                    db,
                    contract=contract,
                    chat_session=chat_session,
                    query=query_text,
                    should_cancel=should_cancel,
                )
                db.commit()

        if _transition_status_or_cancel("answering"):
            completed_terminal = True
            yield encode_event("cancelled", counter.next_payload(attempt_ref, {"status": "cancelled"}))
            return

        yield encode_event("status", counter.next_payload(attempt_ref, {"status": "answering"}))

        for chunk in contract_chat.iter_sse_chunks(answer.content):
            if should_cancel():
                _mark_attempt_cancelled_by_id(session_factory, attempt_id)
                completed_terminal = True
                yield encode_event("cancelled", counter.next_payload(attempt_ref, {"status": "cancelled"}))
                return
            yield encode_event("delta", counter.next_payload(attempt_ref, {"content": chunk}))

        if _transition_status_or_cancel("sources_pending"):
            completed_terminal = True
            yield encode_event("cancelled", counter.next_payload(attempt_ref, {"status": "cancelled"}))
            return

        yield encode_event("sources_pending", counter.next_payload(attempt_ref, {"status": "sources_pending"}))
        yield encode_event("citations", counter.next_payload(attempt_ref, {"citations": answer.citations}))

        cancelled_before_persist = False
        serialized_assistant_message: dict[str, object] | None = None
        with session_factory() as db:
            attempt = contract_chat_attempts.get_attempt_or_404(db, attempt_id)
            if _check_cancelled_in_open_db(db):
                contract_chat_attempts.mark_attempt_cancelled(db, attempt)
                cancelled_before_persist = True
            else:
                chat_session = contract_chat.get_chat_session_or_404(db, chat_session_id)
                assistant_message = contract_chat.persist_assistant_message(
                    db,
                    chat_session=chat_session,
                    answer=answer,
                )
                contract_chat_attempts.mark_attempt_done(db, attempt, provider_used=answer.provider_used)
                serialized_assistant_message = contract_service.serialize_chat_message(assistant_message)
        if cancelled_before_persist:
            completed_terminal = True
            yield encode_event("cancelled", counter.next_payload(attempt_ref, {"status": "cancelled"}))
            return

        completed_terminal = True
        yield encode_event(
            "done",
            counter.next_payload(
                attempt_ref,
                {
                    "status": "done",
                    "assistant_message": serialized_assistant_message,
                },
            ),
        )
    except contract_chat.ChatGenerationCancelled:
        _mark_attempt_cancelled_by_id(session_factory, attempt_id)
        completed_terminal = True
        yield encode_event("cancelled", counter.next_payload(attempt_ref, {"status": "cancelled"}))
        return
    except GeneratorExit:
        raise
    except Exception:
        logger.exception("Contract chat attempt stream failed.")
        cancelled_on_error = False
        try:
            with session_factory() as err_db:
                attempt = err_db.get(ChatAttempt, attempt_id)
                if attempt is not None and _is_attempt_cancelled_in_session(err_db, attempt_id):
                    if attempt.status != "cancelled":
                        contract_chat_attempts.mark_attempt_cancelled(err_db, attempt)
                    cancelled_on_error = True
                elif attempt is not None:
                    contract_chat_attempts.mark_attempt_error(
                        err_db,
                        attempt,
                        error_code="generation_failed",
                        error_detail="Contract chat generation failed.",
                    )
        except Exception:
            logger.exception("Failed to record contract chat attempt stream failure for attempt %s.", attempt_id)
            raise
        if cancelled_on_error:
            completed_terminal = True
            yield encode_event("cancelled", counter.next_payload(attempt_ref, {"status": "cancelled"}))
            return
        completed_terminal = True
        yield encode_event(
            "error",
            counter.next_payload(
                attempt_ref,
                {
                    "status": "error",
                    "error_code": "generation_failed",
                    "error_detail": "Contract chat generation failed.",
                },
            ),
        )
    finally:
        if not completed_terminal:
            _cleanup_incomplete_attempt(session_factory, attempt_id)
