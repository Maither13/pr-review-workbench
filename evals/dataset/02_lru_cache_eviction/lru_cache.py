from __future__ import annotations

from collections import OrderedDict
from typing import Any


class LRUCache:
    """Fixed-capacity Least Recently Used cache."""

    def __init__(self, capacity: int) -> None:
        if capacity <= 0:
            raise ValueError("capacity must be positive")
        self.capacity = capacity
        self._data: OrderedDict[str, Any] = OrderedDict()

    def get(self, key: str, default: Any = None) -> Any:
        if key not in self._data:
            return default
        return self._data[key]

    def put(self, key: str, value: Any) -> None:
        if len(self._data) >= self.capacity:
            self._data.popitem(last=False)
        self._data[key] = value
