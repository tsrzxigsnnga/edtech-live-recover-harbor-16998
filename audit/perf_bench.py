"""Measured latency and throughput bench for the recovered modules.

Runs the reference patched tree in a temp copy, 20 repetitions each,
and writes audit/perf_report.json with median, p95, and max. Numbers
are measured on the current machine, never estimated.
"""

import copy
import json
import pathlib
import shutil
import statistics
import subprocess
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from audit_common import ROOT, apply_patch, fresh_copy

BENCH = """
import copy, json, statistics, sys, time
sys.path.insert(0, 'environment')
from app.room_router import RoomRouter
from app.heartbeat_ingestor import HeartbeatIngestor
from app.service import recover_lecture_session
from seed_live_rooms import generate_dataset
data = generate_dataset()
batch = data['heartbeats'] + data['duplicates'] + data['corrupt']
ingest_ms, route_ms, e2e_ms = [], [], []
for _ in range(20):
    t = time.perf_counter(); HeartbeatIngestor().ingest(batch)
    ingest_ms.append((time.perf_counter() - t) * 1000)
    router = RoomRouter(copy.deepcopy(data['shards']))
    t = time.perf_counter()
    for room in data['rooms']:
        router.join(room['room_id'], room['home_shard'])
    route_ms.append((time.perf_counter() - t) * 1000)
    t = time.perf_counter(); out = recover_lecture_session(data)
    e2e_ms.append((time.perf_counter() - t) * 1000)
assert out['recovered'] is True
def stats(values):
    ordered = sorted(values)
    return {'median_ms': round(statistics.median(values), 3),
            'p95_ms': round(ordered[int(0.95 * len(ordered)) - 1], 3),
            'max_ms': round(max(values), 3), 'runs': len(values)}
print(json.dumps({'ingest_4268_rows': stats(ingest_ms),
                  'route_60_rooms': stats(route_ms),
                  'end_to_end_recovery': stats(e2e_ms),
                  'ingest_rows_per_s_median': round(4268 / (statistics.median(ingest_ms) / 1000))}))
"""


def main():
    tmp, work = fresh_copy()
    try:
        proc = apply_patch(work, "solution/reference.patch")
        assert proc.returncode == 0, proc.stderr
        proc = subprocess.run([sys.executable, "-c", BENCH], cwd=work,
                              capture_output=True, text=True)
        assert proc.returncode == 0, proc.stderr
        report = json.loads(proc.stdout.strip())
        report["ceilings"] = {"ingest_4268_rows_ms": 1000, "route_60_rooms_ms": 500}
        report["within_ceilings"] = (
            report["ingest_4268_rows"]["p95_ms"] < 1000
            and report["route_60_rooms"]["p95_ms"] < 500)
        (ROOT / "audit" / "perf_report.json").write_text(
            json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(report))
        return 0 if report["within_ceilings"] else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
