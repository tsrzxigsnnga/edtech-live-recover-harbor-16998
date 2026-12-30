"""Clock abstractions for deadlines and timestamp rendering.

Production code reads the system clock. Tests and replay tooling use
the manual clock so a deadline calculation can be exercised at exact
boundaries without sleeping. All durations inside the backend are
tracked in milliseconds; wall timestamps are rendered in UTC."""

import time
from datetime import datetime, timezone


def format_iso(epoch_s):
    moment = datetime.fromtimestamp(epoch_s, tz=timezone.utc)
    return moment.isoformat().replace("+00:00", "Z")


def parse_iso(text):
    cleaned = text.strip()
    if cleaned.endswith("Z"):
        cleaned = cleaned[:-1] + "+00:00"
    moment = datetime.fromisoformat(cleaned)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.timestamp()


class SystemClock:
    """Wall and monotonic readings from the operating system."""

    def now_s(self):
        return time.time()

    def monotonic_s(self):
        return time.monotonic()

    def iso_now(self):
        return format_iso(self.now_s())

    def deadline(self, budget_ms):
        return Deadline(self, budget_ms)


class ManualClock:
    """Deterministic clock advanced explicitly by the caller."""

    def __init__(self, start_s=0.0):
        self._wall = float(start_s)
        self._mono = float(start_s)

    def now_s(self):
        return self._wall

    def monotonic_s(self):
        return self._mono

    def iso_now(self):
        return format_iso(self._wall)

    def advance_ms(self, delta_ms):
        if delta_ms < 0:
            raise ValueError("manual clock only moves forward")
        step = delta_ms / 1000.0
        self._wall += step
        self._mono += step
        return self._mono

    def set_wall_s(self, epoch_s):
        self._wall = float(epoch_s)
        return self._wall

    def deadline(self, budget_ms):
        return Deadline(self, budget_ms)


class Deadline:
    """A millisecond budget measured on a monotonic reading."""

    def __init__(self, clock, budget_ms):
        if budget_ms < 0:
            raise ValueError("deadline budget must not be negative")
        self._clock = clock
        self.budget_ms = budget_ms
        self._started = clock.monotonic_s()

    def elapsed_ms(self):
        return (self._clock.monotonic_s() - self._started) * 1000.0

    def remaining_ms(self):
        return max(0.0, self.budget_ms - self.elapsed_ms())

    def expired(self):
        return self.elapsed_ms() >= self.budget_ms

    def snapshot(self):
        return {"budget_ms": self.budget_ms,
                "elapsed_ms": round(self.elapsed_ms(), 3),
                "remaining_ms": round(self.remaining_ms(), 3),
                "expired": self.expired()}
