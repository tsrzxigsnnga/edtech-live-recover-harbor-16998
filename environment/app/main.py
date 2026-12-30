"""Process entry point for the classroom recovery backend.

Running the module serves the TCP HTTP API. The probe flag exercises
every package module once and prints the measured result as JSON,
which the audit harness uses for runtime call graph coverage.
"""

import json
import sys

from app import attendance_store, audit_log, cache_gateway, clock
from app import concurrency, config, db_gateway, dlq_store, errors
from app import health, heartbeat_ingestor, http_api, idempotency
from app import ledger_book, live_sync, metrics, poll_registry
from app import quiz_poll_broker, recording_stitcher, reporting
from app import retry_policy, room_router, serialization, service
from app import session_directory, shard_registry, timeline, validation

ENTRY_MODULES = (
    attendance_store, audit_log, cache_gateway, clock, concurrency,
    config, db_gateway, dlq_store, errors, health,
    heartbeat_ingestor, http_api, idempotency, ledger_book, live_sync,
    metrics, poll_registry, quiz_poll_broker, recording_stitcher,
    reporting, retry_policy, room_router, serialization, service,
    session_directory, shard_registry, timeline, validation,
)


def probe():
    result = service.runtime_probe()
    result["entry_modules"] = sorted(
        module.__name__.split(".")[-1] for module in ENTRY_MODULES)
    return result


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--probe" in argv:
        print(json.dumps(probe(), sort_keys=True))
        return 0
    if "--recover" in argv:
        from seed_live_rooms import generate_dataset
        summary, details = service.recover_with_details(
            generate_dataset())
        db = db_gateway.PostgresGateway()
        cache = cache_gateway.CacheGateway()
        synced = live_sync.persist_recovery(
            db, cache, generate_dataset(), details, summary)
        print(json.dumps({"summary": summary, "sync": synced},
                         sort_keys=True))
        return 0 if summary["recovered"] else 1
    return service.serve_api()


if __name__ == "__main__":
    raise SystemExit(main())
