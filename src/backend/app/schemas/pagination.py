from collections.abc import Sequence
from typing import TypeVar

MAX_PAGE_LIMIT = 200
DEFAULT_FEED_LIMIT = 50

T = TypeVar("T")


def build_pagination_meta(
    *,
    total: int,
    count: int,
    limit: int | None,
    offset: int,
) -> dict[str, int | bool | None]:
    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "has_more": (offset + count) < total,
    }


def slice_sequence_page(
    items: Sequence[T],
    *,
    limit: int | None,
    offset: int,
) -> tuple[list[T], dict[str, int | bool | None]]:
    total = len(items)
    if limit is None:
        page = list(items[offset:]) if offset else list(items)
    else:
        page = list(items[offset : offset + limit])
    return page, build_pagination_meta(total=total, count=len(page), limit=limit, offset=offset)
