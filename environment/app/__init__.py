"""Live classroom backend package.

Subsystems: shard routing for room joins, attendance heartbeat
ingestion, quiz poll brokering, recording chapter stitching, and the
end to end recovery service that runs all four together. Supporting
modules cover settings, metrics, audit trails, health reporting,
validation shape reports, and storage rollups for each subsystem."""

__version__ = "3.0.0"

MODULES = (
    "config", "errors", "clock", "serialization", "metrics",
    "audit_log", "concurrency", "idempotency", "retry_policy",
    "validation", "shard_registry", "attendance_store", "dlq_store",
    "poll_registry", "timeline", "ledger_book", "health", "reporting",
    "session_directory", "db_gateway", "cache_gateway", "http_api",
    "live_sync",
    "room_router", "heartbeat_ingestor", "quiz_poll_broker",
    "recording_stitcher", "service", "main",
)


def package_info():
    return {"name": "app", "version": __version__,
            "modules": list(MODULES), "module_count": len(MODULES)}
