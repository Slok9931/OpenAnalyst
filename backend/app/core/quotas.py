"""How much one user may do in a period, so that nobody can use up a shared server.

Counters are in memory, like the request limits, because the API runs as one process.
"""

import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException, status

HOUR = 3600
DAY = 24 * HOUR


class QuotaExceeded(HTTPException):
    code = "quota_exceeded"

    def __init__(self, what: str, wait_seconds: float) -> None:
        minutes = max(1, round(wait_seconds / 60))
        wait = f"{minutes} minute{'s' * (minutes != 1)}" if minutes < 90 else "a few hours"
        super().__init__(
            status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"You have reached the limit for {what}. Try again in {wait}.",
            headers={"Retry-After": str(int(wait_seconds) + 1)},
        )


class Quota:
    def __init__(self, what: str, window_seconds: int) -> None:
        self.what = what
        self.window = window_seconds
        self._spent: dict[str, deque[tuple[float, float]]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, user: object, limit: float) -> None:
        """Raise when the user has nothing left. A limit of 0 turns the quota off."""
        with self._lock:
            self._check(str(user), limit)

    def _check(self, user: str, limit: float) -> None:
        now = time.monotonic()
        entries = self._spent.get(user)
        while entries and entries[0][0] <= now - self.window:
            entries.popleft()
        if not entries:
            self._spent.pop(user, None)  # Forget people who are not here.
            return
        if limit and sum(amount for _, amount in entries) >= limit:
            raise QuotaExceeded(self.what, entries[0][0] + self.window - now)

    def add(self, user: object, amount: float) -> None:
        with self._lock:
            self._spent[str(user)].append((time.monotonic(), amount))

    def spend(self, user: object, limit: float) -> None:
        """Check and count one use, as one step."""
        with self._lock:
            self._check(str(user), limit)
            self._spent[str(user)].append((time.monotonic(), 1))

    def clear(self) -> None:
        with self._lock:
            self._spent.clear()


uploads = Quota("uploads", HOUR)
queries = Quota("questions and queries", HOUR)
demos = Quota("demo accounts", HOUR)  # For each address, not each user.
sandbox_seconds = Quota("Python analysis", DAY)
