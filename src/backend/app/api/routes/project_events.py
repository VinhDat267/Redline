"""SSE endpoint for real-time project event streaming."""

import asyncio
import base64
import json
import time
from dataclasses import dataclass

from fastapi import APIRouter, HTTPException, Query, Request, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from sqlalchemy import select

from app.core.database import SessionLocal
from app.core.security import AUTH_SESSION_COOKIE_NAME, verify_access_token
from app.models import Project, ProjectMember, User
from app.services.project_access import ensure_project_access_or_404
from app.services.project_events import get_event_broker

router = APIRouter(tags=["project-events"])

SSE_HEARTBEAT_SECONDS = 25.0


@dataclass(frozen=True)
class _SSEAuthContext:
    user_id: int
    token_version: int
    claims_exp: int


def _read_verified_token_exp(token: str) -> int:
    encoded_payload, _ = token.split(".", 1)
    padding = "=" * (-len(encoded_payload) % 4)
    payload = json.loads(base64.urlsafe_b64decode(f"{encoded_payload}{padding}"))
    return int(payload["exp"])


def _authorize_sse_connection(
    session_factory,
    project_id: int,
    cookie_token: str | None,
) -> _SSEAuthContext:
    if not cookie_token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")

    try:
        claims = verify_access_token(cookie_token)
        claims_exp = getattr(claims, "exp", None)
        if claims_exp is None:
            claims_exp = _read_verified_token_exp(cookie_token)
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token") from exc

    with session_factory() as db:
        user = db.get(User, claims.user_id)
        if user is None or not user.is_active:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")
        if user.token_version != claims.token_version:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token expired")

        ensure_project_access_or_404(db, project_id, user.id)
        return _SSEAuthContext(
            user_id=user.id,
            token_version=claims.token_version,
            claims_exp=claims_exp,
        )


def _verify_sse_session_still_valid(
    session_factory,
    project_id: int,
    user_id: int,
    token_version: int,
) -> bool:
    with session_factory() as db:
        user = db.get(User, user_id)
        if user is None or not user.is_active or user.token_version != token_version:
            return False

        project = db.get(Project, project_id)
        if project is None:
            return False

        membership_id = db.scalar(
            select(ProjectMember.id).where(
                ProjectMember.project_id == project_id,
                ProjectMember.user_id == user_id,
            )
        )
        return membership_id is not None


@router.get("/projects/{project_id}/events")
async def stream_project_events(
    project_id: int,
    request: Request,
    echo: bool = Query(False, description="If true, include events from yourself"),
):
    """
    SSE stream of real-time project events.

    The client connects via EventSource with credentials and receives events as they happen.
    Only authenticated project members can subscribe via httpOnly session cookie.
    """
    cookie_token = request.cookies.get(AUTH_SESSION_COOKIE_NAME)
    session_factory = getattr(request.app.state, "session_factory", None) or SessionLocal
    auth_ctx = await run_in_threadpool(
        _authorize_sse_connection,
        session_factory,
        project_id,
        cookie_token,
    )

    broker = get_event_broker()
    exclude_user_id = None if echo else auth_ctx.user_id

    async def combined_generator():
        """Merge event stream with keepalive heartbeats."""
        subscriber = broker.subscribe(
            project_id,
            user_id=auth_ctx.user_id,
            exclude_user_id=exclude_user_id,
            heartbeat_seconds=SSE_HEARTBEAT_SECONDS,
        )

        # Send connected event
        yield "event: connected\ndata: {\"status\": \"connected\", \"project_id\": %d}\n\n" % project_id

        try:
            async for event in subscriber:
                if await request.is_disconnected():
                    break

                if event is None:
                    if time.time() >= auth_ctx.claims_exp:
                        break
                    still_valid = await run_in_threadpool(
                        _verify_sse_session_still_valid,
                        session_factory,
                        project_id,
                        auth_ctx.user_id,
                        auth_ctx.token_version,
                    )
                    if not still_valid:
                        break
                    yield ": keepalive\n\n"
                else:
                    yield event.to_sse()
        except asyncio.CancelledError:
            pass
        finally:
            await subscriber.aclose()

    return StreamingResponse(
        combined_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
