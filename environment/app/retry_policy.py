"""Deterministic retry schedules for client reconnect traffic.

When a shard or the ingest endpoint answers with a retryable status,
clients back off on a schedule derived from a fixed seed so a whole
classroom reconnecting at once spreads its retries instead of
arriving in one synchronized wave. The schedule is a pure function
of the policy values, which keeps replay tooling reproducible."""

import random

from .errors import is_retryable_status


class RetryPolicy:
    def __init__(self, max_attempts=5, base_ms=50, cap_ms=2000,
                 jitter_seed=716998, multiplier=2.0):
        if max_attempts < 1:
            raise ValueError("max_attempts must be positive")
        if base_ms < 0 or cap_ms < base_ms:
            raise ValueError("retry delay bounds are inconsistent")
        if multiplier < 1.0:
            raise ValueError("retry multiplier must not shrink delays")
        self.max_attempts = max_attempts
        self.base_ms = base_ms
        self.cap_ms = cap_ms
        self.jitter_seed = jitter_seed
        self.multiplier = multiplier

    def delay_for(self, attempt):
        """Delay before the given zero based retry attempt, in ms."""
        if attempt < 0:
            raise ValueError("attempt index must not be negative")
        rng = random.Random(self.jitter_seed + attempt * 7919)
        grown = self.base_ms * (self.multiplier ** attempt)
        capped = min(grown, self.cap_ms)
        jitter = rng.uniform(0.0, capped * 0.25)
        return int(round(min(capped + jitter, self.cap_ms)))

    def delays_ms(self):
        return [self.delay_for(attempt)
                for attempt in range(self.max_attempts)]

    def total_budget_ms(self):
        return sum(self.delays_ms())

    def should_retry(self, status, attempt):
        return attempt < self.max_attempts and is_retryable_status(status)

    def schedule(self):
        rows = []
        elapsed = 0
        for attempt, delay in enumerate(self.delays_ms()):
            elapsed += delay
            rows.append({"attempt": attempt, "delay_ms": delay,
                         "elapsed_ms": elapsed})
        return rows

    def as_dict(self):
        return {"max_attempts": self.max_attempts,
                "base_ms": self.base_ms, "cap_ms": self.cap_ms,
                "jitter_seed": self.jitter_seed,
                "multiplier": self.multiplier,
                "total_budget_ms": self.total_budget_ms()}


def policy_for_operation(operation):
    table = {
        "join": RetryPolicy(max_attempts=4, base_ms=40, cap_ms=800),
        "ingest": RetryPolicy(max_attempts=5, base_ms=80, cap_ms=2000),
        "poll": RetryPolicy(max_attempts=3, base_ms=30, cap_ms=400),
        "stitch": RetryPolicy(max_attempts=2, base_ms=100, cap_ms=500),
    }
    if operation not in table:
        raise ValueError("unknown operation: " + str(operation))
    return table[operation]
