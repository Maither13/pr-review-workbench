from __future__ import annotations

from typing import Any


def paginate(items: list[Any], page: int, page_size: int) -> dict[str, Any]:
    """Return 1-based page slice and metadata: items, page, page_size, total, total_pages, has_next, has_prev."""
    if page < 1 or page_size < 1:
        raise ValueError("page and page_size must be >= 1")
    total = len(items)
    total_pages = total // page_size + 1
    start = page * page_size
    end = start + page_size
    return {
        "items": items[start:end],
        "page": page,
        "page_size": page_size,
        "total": total,
        "total_pages": total_pages,
        "has_next": page <= total_pages,
        "has_prev": page > 1,
    }
