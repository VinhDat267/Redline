"""
In-memory pub/sub event broker for real-time project updates via SSE.

Each project has its own channel. When a mutation occurs (document created,
member added, etc.), the relevant service calls `publish()`. All connected
SSE clients for that project receive the event instantly.
"""

from __future__ import annotations

import asyncio
import json
import threading
import time
import weakref
from collections import defaultdict
from collections.abc import AsyncGenerator
from dataclasses import dataclass, field
from typing import Any

# ── Event types ──────────────────────────────────────────────────────────────

EVENT_DOCUMENT_CREATED = "document_created"
EVENT_DOCUMENT_UPDATED = "document_updated"
EVENT_DOCUMENT_DELETED = "document_deleted"
EVENT_CONTRACT_CREATED = "contract_created"
EVENT_CONTRACT_UPDATED = "contract_updated"
EVENT_CONTRACT_DELETED = "contract_deleted"
EVENT_VERSION_CREATED = "version_created"
EVENT_MEMBER_ADDED = "member_added"
EVENT_MEMBER_REMOVED = "member_removed"
EVENT_INVITATION_CREATED = "invitation_created"
EVENT_INVITATION_ACCEPTED = "invitation_accepted"
EVENT_INVITATION_DECLINED = "invitation_declined"
EVENT_COMPARE_STARTED = "compare_started"
EVENT_COMPARE_COMPLETED = "compare_completed"
EVENT_REVIEW_COMPLETED = "review_completed"
EVENT_ACTIVITY = "activity"
EVENT_PROJECT_UPDATED = "project_updated"
EVENT_PROJECT_DELETED = "project_deleted"
EVENT_REQUIREMENT_CREATED = "requirement_created"
EVENT_REQUIREMENT_UPDATED = "requirement_updated"
EVENT_REQUIREMENT_DELETED = "requirement_deleted"
EVENT_TEST_CASE_CREATED = "test_case_created"
EVENT_TEST_CASE_UPDATED = "test_case_updated"
EVENT_TEST_CASE_DELETED = "test_case_deleted"
EVENT_CHANGE_ITEM_REVIEWED = "change_item_reviewed"
EVENT_CHANGE_ITEM_COMMENTED = "change_item_commented"
EVENT_AI_TASK_JOB_UPDATED = "ai_task_job_updated"


@dataclass
class ProjectEvent:
    event_type: str
    project_id: int
    data: dict[str, Any] = field(default_factory=dict)
    actor_user_id: int | None = None
    actor_display_name: str | None = None
    timestamp: float = field(default_factory=time.time)

    def to_sse(self) -> str:
        """Format as SSE message."""
        payload = {
            "type": self.event_type,
            "project_id": self.project_id,
            "data": self.data,
            "actor_user_id": self.actor_user_id,
            "actor_display_name": self.actor_display_name,
            "timestamp": self.timestamp,
        }
        return f"event: project_update\ndata: {json.dumps(payload)}\n\n"


MAX_SUBSCRIPTIONS_PER_USER = 10
_CLOSE_SENTINEL = object()


@dataclass(eq=False)
class _Subscription:
    loop: asyncio.AbstractEventLoop
    queue: asyncio.Queue[Any]
    user_id: int
    project_id: int
    closed: bool = False


def _put_nowait_safe(queue: asyncio.Queue[Any], item: Any) -> None:
    try:
        queue.put_nowait(item)
    except asyncio.QueueFull:
        pass


def _close_queue_on_loop(queue: asyncio.Queue[Any]) -> None:
    while True:
        try:
            queue.put_nowait(_CLOSE_SENTINEL)
            return
        except asyncio.QueueFull:
            try:
                queue.get_nowait()
            except asyncio.QueueEmpty:
                return


class _SubscriptionStream(AsyncGenerator[ProjectEvent | None, None]):
    """Async generator wrapper that registers eagerly when an event loop is running
    and cleans up reliably even if closed before first iteration.
    """

    def __init__(
        self,
        broker: ProjectEventBroker,
        project_id: int,
        *,
        user_id: int,
        exclude_user_id: int | None,
        heartbeat_seconds: float,
        loop: asyncio.AbstractEventLoop | None,
    ) -> None:
        self._broker = broker
        self._project_id = project_id
        self._user_id = user_id
        self._exclude_user_id = exclude_user_id
        self._heartbeat_seconds = heartbeat_seconds
        self._closed = False
        self._sub: _Subscription | None = (
            broker._register_subscription(project_id=project_id, user_id=user_id, loop=loop)
            if loop is not None
            else None
        )
        self._finalizer = (
            weakref.finalize(self, broker._unregister_subscription, self._sub)
            if self._sub is not None
            else None
        )
        self._gen: AsyncGenerator[ProjectEvent | None, None] | None = None

    def _ensure_gen(self) -> AsyncGenerator[ProjectEvent | None, None]:
        if self._gen is None:
            self._gen = self._iterate()
        return self._gen

    async def _iterate(self) -> AsyncGenerator[ProjectEvent | None, None]:
        if self._closed:
            return
        if self._sub is None:
            self._sub = self._broker._register_subscription(
                project_id=self._project_id,
                user_id=self._user_id,
                loop=asyncio.get_running_loop(),
            )
            self._finalizer = weakref.finalize(self, self._broker._unregister_subscription, self._sub)
        sub = self._sub
        try:
            while not self._closed:
                try:
                    item = await asyncio.wait_for(sub.queue.get(), timeout=self._heartbeat_seconds)
                except asyncio.TimeoutError:
                    if self._closed or sub.closed:
                        break
                    yield None
                    continue

                if item is _CLOSE_SENTINEL or self._closed:
                    break

                event = item
                if self._exclude_user_id is not None and event.actor_user_id == self._exclude_user_id:
                    continue
                yield event
        finally:
            self._cleanup()

    def _cleanup(self) -> None:
        self._closed = True
        if self._finalizer is not None:
            self._finalizer.detach()
            self._finalizer = None
        if self._sub is not None:
            self._broker._unregister_subscription(self._sub)

    def __aiter__(self) -> AsyncGenerator[ProjectEvent | None, None]:
        return self

    async def __anext__(self) -> ProjectEvent | None:
        if self._closed:
            raise StopAsyncIteration
        return await self._ensure_gen().__anext__()

    async def asend(self, value: None) -> ProjectEvent | None:
        if self._closed:
            raise StopAsyncIteration
        return await self._ensure_gen().asend(value)

    async def athrow(self, typ: Any, val: Any = None, tb: Any = None) -> ProjectEvent | None:
        if self._gen is None:
            self._cleanup()
            if isinstance(typ, BaseException):
                raise typ
            if val is None:
                raise typ()
            if isinstance(val, BaseException):
                raise val.with_traceback(tb)
            raise typ(val).with_traceback(tb)
        if val is None and tb is None:
            return await self._gen.athrow(typ)
        return await self._gen.athrow(typ, val, tb)

    async def aclose(self) -> None:
        self._cleanup()
        if self._gen is not None:
            await self._gen.aclose()


class ProjectEventBroker:
    """
    Thread-safe in-memory pub/sub for project events.

    Usage:
        broker = get_event_broker()

        # Publishing (from service layer, sync context)
        broker.publish(ProjectEvent(event_type="document_created", project_id=1, data={...}))

        # Subscribing (from SSE endpoint, async context)
        async for event in broker.subscribe(project_id=1, user_id=42):
            if event is None:
                yield ": keepalive\\n\\n"
            else:
                yield event.to_sse()
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        # project_id -> set of _Subscription
        self._subscribers: dict[int, set[_Subscription]] = defaultdict(set)
        # user_id -> insertion-ordered dict of _Subscription
        self._user_subscribers: dict[int, dict[_Subscription, None]] = defaultdict(dict)

    def _remove_subscription_locked(self, sub: _Subscription) -> None:
        project_subs = self._subscribers.get(sub.project_id)
        if project_subs is not None:
            project_subs.discard(sub)
            if not project_subs:
                del self._subscribers[sub.project_id]

        user_subs = self._user_subscribers.get(sub.user_id)
        if user_subs is not None:
            user_subs.pop(sub, None)
            if not user_subs:
                del self._user_subscribers[sub.user_id]

    def _close_subscription(self, sub: _Subscription) -> None:
        try:
            running_loop = asyncio.get_running_loop()
        except RuntimeError:
            running_loop = None

        if running_loop is sub.loop:
            _close_queue_on_loop(sub.queue)
        else:
            try:
                sub.loop.call_soon_threadsafe(_close_queue_on_loop, sub.queue)
            except RuntimeError:
                # Target event loop is closed or shutting down.
                pass

    def _register_subscription(
        self,
        *,
        project_id: int,
        user_id: int,
        loop: asyncio.AbstractEventLoop,
    ) -> _Subscription:
        queue: asyncio.Queue[Any] = asyncio.Queue(maxsize=64)
        sub = _Subscription(
            loop=loop,
            queue=queue,
            user_id=user_id,
            project_id=project_id,
        )
        evicted: list[_Subscription] = []
        with self._lock:
            user_subs = self._user_subscribers[user_id]
            while len(user_subs) >= MAX_SUBSCRIPTIONS_PER_USER:
                oldest = next(iter(user_subs))
                self._remove_subscription_locked(oldest)
                oldest.closed = True
                evicted.append(oldest)
            self._subscribers[project_id].add(sub)
            user_subs[sub] = None

        for old_sub in evicted:
            self._close_subscription(old_sub)
        return sub

    def _unregister_subscription(self, sub: _Subscription) -> None:
        with self._lock:
            self._remove_subscription_locked(sub)
            sub.closed = True

    def publish(self, event: ProjectEvent) -> None:
        """Push event to all subscribers of the given project (thread-safe).

        Sync route handlers run in a thread-pool executor, while asyncio.Queue
        must only be touched on the subscriber's owning event loop thread.
        """
        with self._lock:
            subs = list(self._subscribers.get(event.project_id, ()))
        if not subs:
            return

        try:
            running_loop = asyncio.get_running_loop()
        except RuntimeError:
            running_loop = None

        for sub in subs:
            if sub.closed:
                continue
            if running_loop is sub.loop:
                _put_nowait_safe(sub.queue, event)
            else:
                try:
                    sub.loop.call_soon_threadsafe(_put_nowait_safe, sub.queue, event)
                except RuntimeError:
                    # Target event loop is closed or shutting down.
                    pass

    def disconnect_user(self, user_id: int, *, project_id: int | None = None) -> None:
        """Terminate active subscriptions for a user (optionally scoped to one project)."""
        with self._lock:
            user_subs = self._user_subscribers.get(user_id)
            if not user_subs:
                return
            targets = [
                sub
                for sub in user_subs
                if project_id is None or sub.project_id == project_id
            ]
            for sub in targets:
                self._remove_subscription_locked(sub)
                sub.closed = True

        for sub in targets:
            self._close_subscription(sub)

    def disconnect_project(self, project_id: int) -> None:
        """Terminate all active subscriptions for a deleted project."""
        with self._lock:
            targets = list(self._subscribers.get(project_id, ()))
            for sub in targets:
                self._remove_subscription_locked(sub)
                sub.closed = True

        for sub in targets:
            self._close_subscription(sub)

    def subscribe(
        self,
        project_id: int,
        *,
        user_id: int,
        exclude_user_id: int | None = None,
        heartbeat_seconds: float = 25.0,
    ) -> AsyncGenerator[ProjectEvent | None, None]:
        """Return an async generator yielding ProjectEvents or None on keepalive ticks."""
        try:
            loop: asyncio.AbstractEventLoop | None = asyncio.get_running_loop()
        except RuntimeError:
            loop = None

        return _SubscriptionStream(
            self,
            project_id,
            user_id=user_id,
            exclude_user_id=exclude_user_id,
            heartbeat_seconds=heartbeat_seconds,
            loop=loop,
        )

    @property
    def subscriber_count(self) -> dict[int, int]:
        """Return count of subscribers per project (for monitoring)."""
        with self._lock:
            return {pid: len(subs) for pid, subs in self._subscribers.items() if subs}


# ── Singleton ────────────────────────────────────────────────────────────────

_broker: ProjectEventBroker | None = None


def get_event_broker() -> ProjectEventBroker:
    global _broker
    if _broker is None:
        _broker = ProjectEventBroker()
    return _broker
