"""Remember what was computed from a data file. Stored files never change: cleaning writes a new one."""

import threading
from collections import OrderedDict
from collections.abc import Callable
from pathlib import Path
from typing import Generic, TypeVar

T = TypeVar("T")
MAX_FILES = 128


class FileCache(Generic[T]):
    def __init__(self) -> None:
        self._found: OrderedDict[tuple[str, int, int], T] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, path: Path, compute: Callable[[], T]) -> T:
        info = path.stat()
        key = (str(path), info.st_mtime_ns, info.st_size)
        with self._lock:
            if key in self._found:
                self._found.move_to_end(key)
                return self._found[key]
        value = compute()  # Outside the lock, so that one slow file does not hold up the others.
        with self._lock:
            self._found[key] = value
            while len(self._found) > MAX_FILES:
                self._found.popitem(last=False)
        return value
