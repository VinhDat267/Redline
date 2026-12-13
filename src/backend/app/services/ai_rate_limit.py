"""Per-user rate limiting for AI feature endpoints.

Reuses the same database-backed bucket mechanism as auth_rate_limit so that
limits survive restarts and work correctly across multiple workers.
"""

from __future__ import annotations

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import settings
from app.services.rate_limit_store import hit_rate_limit_buckets

AI_RATE_LIMIT_MESSAGE = "AI rate limit exceeded. Please wait before trying again."


def enforce_ai_chat_rate_limit(session: Session, user_id: int) -> None:
    """Contract Q&A — per-user limit on chat messages (both sync and streaming)."""
    retry_after = hit_rate_limit_buckets(
        session,
        keys=(f"ai:chat:user:{user_id}",),
        max_attempts=settings.ai_chat_rate_limit_max_attempts,
        window_seconds=settings.ai_rate_limit_window_seconds,
    )
    _raise_if_limited(retry_after)


def enforce_ai_summary_rate_limit(session: Session, user_id: int) -> None:
    """AI Summary generation — per-user limit."""
    retry_after = hit_rate_limit_buckets(
        session,
        keys=(f"ai:summary:user:{user_id}",),
        max_attempts=settings.ai_summary_rate_limit_max_attempts,
        window_seconds=settings.ai_rate_limit_window_seconds,
    )
    _raise_if_limited(retry_after)


def enforce_ai_review_draft_rate_limit(session: Session, user_id: int) -> None:
    """Single AI review draft regeneration — per-user limit."""
    retry_after = hit_rate_limit_buckets(
        session,
        keys=(f"ai:review-draft:user:{user_id}",),
        max_attempts=settings.ai_review_draft_rate_limit_max_attempts,
        window_seconds=settings.ai_rate_limit_window_seconds,
    )
    _raise_if_limited(retry_after)


def enforce_ai_batch_rate_limit(session: Session, user_id: int) -> None:
    """AI batch generation (generate all drafts) — per-user limit."""
    retry_after = hit_rate_limit_buckets(
        session,
        keys=(f"ai:batch:user:{user_id}",),
        max_attempts=settings.ai_batch_rate_limit_max_attempts,
        window_seconds=settings.ai_rate_limit_window_seconds,
    )
    _raise_if_limited(retry_after)


def enforce_ai_chat_attempt_rate_limit(session: Session, user_id: int) -> None:
    """Chat attempt creation (streaming v2) — per-user limit."""
    retry_after = hit_rate_limit_buckets(
        session,
        keys=(f"ai:chat-attempt:user:{user_id}",),
        max_attempts=settings.ai_chat_rate_limit_max_attempts,
        window_seconds=settings.ai_rate_limit_window_seconds,
    )
    _raise_if_limited(retry_after)


def enforce_ai_traceability_suggest_rate_limit(session: Session, user_id: int) -> None:
    """AI traceability link suggestion — per-user limit."""
    retry_after = hit_rate_limit_buckets(
        session,
        keys=(f"ai:traceability-suggest:user:{user_id}",),
        max_attempts=settings.ai_review_draft_rate_limit_max_attempts,  # reuse review limit (10/min)
        window_seconds=settings.ai_rate_limit_window_seconds,
    )
    _raise_if_limited(retry_after)


def enforce_ai_requirement_extraction_rate_limit(session: Session, user_id: int) -> None:
    """AI requirement candidate extraction — per-user limit."""
    retry_after = hit_rate_limit_buckets(
        session,
        keys=(f"ai:requirement-extraction:user:{user_id}",),
        max_attempts=settings.ai_summary_rate_limit_max_attempts,
        window_seconds=settings.ai_rate_limit_window_seconds,
    )
    _raise_if_limited(retry_after)


def enforce_demo_seed_rate_limit(session: Session, user_id: int) -> None:
    """Demo workspace seeding — per-user limit."""
    retry_after = hit_rate_limit_buckets(
        session,
        keys=(f"demo:seed:user:{user_id}",),
        max_attempts=settings.ai_summary_rate_limit_max_attempts,
        window_seconds=settings.ai_rate_limit_window_seconds,
    )
    _raise_if_limited(retry_after)


def _raise_if_limited(retry_after: int | None) -> None:
    if retry_after is None:
        return
    raise HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail=AI_RATE_LIMIT_MESSAGE,
        headers={"Retry-After": str(retry_after)},
    )
