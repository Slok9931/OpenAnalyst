"""Slow down password guessing.

Counters are in memory, like the request limits, because the API runs as one process.
"""

import threading
import time
from collections import OrderedDict

WINDOW_SECONDS = 15 * 60
# From one address, and for one account from everywhere. The second is higher, so that a stranger
# cannot easily lock someone out.
MAX_FROM_ADDRESS = 10
MAX_FOR_ACCOUNT = 100
MAX_REMEMBERED = 10_000


class LoginGuard:
    def __init__(self) -> None:
        self._failures: OrderedDict[tuple[str, str], list[float]] = OrderedDict()
        self._lock = threading.Lock()

    def _recent(self, key: tuple[str, str]) -> list[float]:
        since = time.monotonic() - WINDOW_SECONDS
        return [moment for moment in self._failures.get(key, []) if moment > since]

    def seconds_to_wait(self, email: str, address: str) -> int:
        """0 when this address may try this account now."""
        waits = [0.0]
        with self._lock:
            for key, most in (
                ((email, address), MAX_FROM_ADDRESS),
                ((email, ""), MAX_FOR_ACCOUNT),
            ):
                recent = self._recent(key)
                if len(recent) >= most:
                    waits.append(recent[-most] + WINDOW_SECONDS - time.monotonic())
        return int(max(waits)) + 1 if max(waits) > 0 else 0

    def failed(self, email: str, address: str) -> None:
        with self._lock:
            for key in ((email, address), (email, "")):
                self._failures[key] = [*self._recent(key), time.monotonic()]
                self._failures.move_to_end(key)
            while len(self._failures) > MAX_REMEMBERED:
                self._failures.popitem(last=False)

    def succeeded(self, email: str, address: str) -> None:
        with self._lock:
            self._failures.pop((email, address), None)

    def clear(self) -> None:
        with self._lock:
            self._failures.clear()


login_guard = LoginGuard()
