from __future__ import annotations

import time
from typing import Iterable

from sqlalchemy import case, delete, select
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.auth_rate_limit_bucket import AuthRateLimitBucket


_SQLITE_MAX_ATTEMPTS = 3


def build_postgresql_upsert_statement(
    bucket_key: str,
    *,
    window_start: int,
    now_epoch: int,
    expires_at: int,
):
    """Build an atomic PostgreSQL INSERT ... ON CONFLICT DO UPDATE statement for a rate-limit bucket."""
    table = AuthRateLimitBucket.__table__
    is_new_or_expired_window = (
        (table.c.window_start_epoch != window_start)
        | (table.c.expires_at_epoch <= now_epoch)
    )
    return (
        postgresql.insert(AuthRateLimitBucket)
        .values(
            bucket_key=bucket_key,
            window_start_epoch=window_start,
            attempt_count=1,
            updated_at_epoch=now_epoch,
            expires_at_epoch=expires_at,
        )
        .on_conflict_do_update(
            index_elements=[table.c.bucket_key],
            set_={
                "window_start_epoch": window_start,
                "attempt_count": case(
                    (is_new_or_expired_window, 1),
                    else_=table.c.attempt_count + 1,
                ),
                "updated_at_epoch": now_epoch,
                "expires_at_epoch": expires_at,
            },
        )
        .returning(
            AuthRateLimitBucket.attempt_count,
            AuthRateLimitBucket.window_start_epoch,
            AuthRateLimitBucket.expires_at_epoch,
        )
    )


def _purge_expired_buckets(session: Session, *, now_epoch: int) -> None:
    session.execute(
        delete(AuthRateLimitBucket).where(
            AuthRateLimitBucket.expires_at_epoch <= now_epoch
        )
    )


def _hit_postgresql_buckets(
    session: Session,
    key_limits: list[tuple[str, int]],
    *,
    window_start: int,
    now_epoch: int,
    expires_at: int,
) -> int | None:
    _purge_expired_buckets(session, now_epoch=now_epoch)
    retry_after = 0
    for key, limit in key_limits:
        stmt = build_postgresql_upsert_statement(
            key,
            window_start=window_start,
            now_epoch=now_epoch,
            expires_at=expires_at,
        )
        attempt_count, _row_window_start, row_expires_at = session.execute(stmt).one()
        if attempt_count > limit:
            retry_after = max(retry_after, row_expires_at - now_epoch)

    if retry_after > 0:
        session.rollback()
        return max(1, retry_after)

    session.commit()
    return None


def _hit_sqlite_buckets(
    session: Session,
    key_limits: list[tuple[str, int]],
    *,
    window_start: int,
    now_epoch: int,
    expires_at: int,
) -> int | None:
    for attempt in range(_SQLITE_MAX_ATTEMPTS):
        try:
            _purge_expired_buckets(session, now_epoch=now_epoch)
            buckets: list[tuple[str, AuthRateLimitBucket | None]] = []
            retry_after = 0
            for key, limit in key_limits:
                bucket = session.scalar(
                    select(AuthRateLimitBucket)
                    .where(AuthRateLimitBucket.bucket_key == key)
                    .with_for_update()
                )
                if bucket is not None and (
                    bucket.window_start_epoch != window_start
                    or bucket.expires_at_epoch <= now_epoch
                ):
                    bucket.window_start_epoch = window_start
                    bucket.attempt_count = 0
                    bucket.updated_at_epoch = now_epoch
                    bucket.expires_at_epoch = expires_at

                if bucket is not None and bucket.attempt_count >= limit:
                    retry_after = max(retry_after, bucket.expires_at_epoch - now_epoch)

                buckets.append((key, bucket))

            if retry_after > 0:
                session.rollback()
                return max(1, retry_after)

            for key, bucket in buckets:
                if bucket is None:
                    session.add(
                        AuthRateLimitBucket(
                            bucket_key=key,
                            window_start_epoch=window_start,
                            attempt_count=1,
                            updated_at_epoch=now_epoch,
                            expires_at_epoch=expires_at,
                        )
                    )
                else:
                    bucket.attempt_count += 1
                    bucket.updated_at_epoch = now_epoch
                    bucket.expires_at_epoch = expires_at

            session.commit()
            return None
        except IntegrityError:
            session.rollback()
            if attempt >= _SQLITE_MAX_ATTEMPTS - 1:
                raise
    return None


def hit_rate_limit_bucket_limits(
    session: Session,
    key_limits: Iterable[tuple[str, int]],
    *,
    window_seconds: int,
) -> int | None:
    """Atomically record hits across (bucket_key, max_attempts) pairs; return Retry-After if any exceeds its limit."""
    window = max(1, int(window_seconds))
    now_epoch = int(time.time())
    window_start = now_epoch - (now_epoch % window)
    expires_at = window_start + window
    deduped: dict[str, int] = {}
    for key, raw_limit in key_limits:
        limit = max(1, int(raw_limit))
        if key not in deduped or limit < deduped[key]:
            deduped[key] = limit
    normalized_pairs = list(deduped.items())
    if not normalized_pairs:
        return None

    bind = session.get_bind()
    dialect_name = bind.dialect.name if bind is not None else ""
    if dialect_name == "postgresql":
        return _hit_postgresql_buckets(
            session,
            normalized_pairs,
            window_start=window_start,
            now_epoch=now_epoch,
            expires_at=expires_at,
        )

    return _hit_sqlite_buckets(
        session,
        normalized_pairs,
        window_start=window_start,
        now_epoch=now_epoch,
        expires_at=expires_at,
    )


def hit_rate_limit_buckets(
    session: Session,
    keys: Iterable[str],
    *,
    max_attempts: int,
    window_seconds: int,
) -> int | None:
    """Record a rate-limit hit across all bucket keys; return Retry-After seconds if limited."""
    limit = max(1, int(max_attempts))
    return hit_rate_limit_bucket_limits(
        session,
        ((key, limit) for key in keys),
        window_seconds=window_seconds,
    )
