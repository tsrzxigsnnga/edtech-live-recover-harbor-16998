"""Runtime settings for the live classroom backend.

Settings are plain values with explicit bounds. They are read once at
process start, validated as a group, and then passed to the modules
that need a numeric limit, so a bad deployment value fails fast at
boot instead of surfacing as a strange join or ingest result later."""

import os
from dataclasses import dataclass, fields, replace


@dataclass(frozen=True)
class ServiceSettings:
    """Numeric bounds shared by routing, ingestion, polls, and replay."""

    max_duration_s: int = 3600
    credit_cap_s: int = 90
    join_deadline_ms: int = 500
    ingest_deadline_ms: int = 1000
    poll_deadline_ms: int = 250
    stitch_deadline_ms: int = 250
    memory_cap_mb: int = 1536
    cpu_cap: float = 2.0
    heartbeat_batch_limit: int = 20000
    poll_option_limit: int = 12
    chapter_limit: int = 512
    audit_tail_limit: int = 200

    def validate(self):
        """Return a list of bound violations, empty when usable."""
        problems = []
        if not 60 <= self.max_duration_s <= 86400:
            problems.append("max_duration_s out of range")
        if not 1 <= self.credit_cap_s <= 3600:
            problems.append("credit_cap_s out of range")
        for name in ("join_deadline_ms", "ingest_deadline_ms",
                     "poll_deadline_ms", "stitch_deadline_ms"):
            if not 10 <= getattr(self, name) <= 60000:
                problems.append(name + " out of range")
        if self.memory_cap_mb < 128:
            problems.append("memory_cap_mb below floor")
        if not 0.25 <= self.cpu_cap <= 64:
            problems.append("cpu_cap out of range")
        if self.heartbeat_batch_limit < 100:
            problems.append("heartbeat_batch_limit below floor")
        if not 2 <= self.poll_option_limit <= 64:
            problems.append("poll_option_limit out of range")
        if self.chapter_limit < 8:
            problems.append("chapter_limit below floor")
        if self.audit_tail_limit < 1:
            problems.append("audit_tail_limit below floor")
        return problems

    def require_valid(self):
        problems = self.validate()
        if problems:
            raise ValueError("invalid service settings: " + "; ".join(problems))
        return self

    def with_overrides(self, **overrides):
        known = {item.name for item in fields(self)}
        unknown = sorted(set(overrides) - known)
        if unknown:
            raise ValueError("unknown settings: " + ", ".join(unknown))
        return replace(self, **overrides).require_valid()

    def as_dict(self):
        return {item.name: getattr(self, item.name) for item in fields(self)}

    def deadline_ms(self, operation):
        table = {
            "join": self.join_deadline_ms,
            "ingest": self.ingest_deadline_ms,
            "poll": self.poll_deadline_ms,
            "stitch": self.stitch_deadline_ms,
        }
        if operation not in table:
            raise ValueError("unknown operation: " + str(operation))
        return table[operation]


_ENV_KEYS = {
    "CLASSROOM_MAX_DURATION_S": ("max_duration_s", int),
    "CLASSROOM_CREDIT_CAP_S": ("credit_cap_s", int),
    "CLASSROOM_JOIN_DEADLINE_MS": ("join_deadline_ms", int),
    "CLASSROOM_INGEST_DEADLINE_MS": ("ingest_deadline_ms", int),
    "CLASSROOM_MEMORY_CAP_MB": ("memory_cap_mb", int),
    "CLASSROOM_CPU_CAP": ("cpu_cap", float),
    "CLASSROOM_BATCH_LIMIT": ("heartbeat_batch_limit", int),
}


def settings_from_env(env=None):
    """Build settings from a mapping, defaulting to the process env."""
    source = os.environ if env is None else env
    overrides = {}
    for env_key, (field_name, caster) in _ENV_KEYS.items():
        raw = source.get(env_key)
        if raw is None or raw == "":
            continue
        try:
            overrides[field_name] = caster(raw)
        except (TypeError, ValueError):
            raise ValueError("bad numeric value for " + env_key)
    return ServiceSettings().with_overrides(**overrides)


DEFAULT_SETTINGS = ServiceSettings().require_valid()
