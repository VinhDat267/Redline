MAX_PAGE_LIMIT = 200
DEFAULT_FEED_LIMIT = 50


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
