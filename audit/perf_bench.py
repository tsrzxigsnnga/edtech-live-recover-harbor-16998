"""Measured latency and throughput bench for the recovered modules.

Runs the reference patched tree in a temp copy, 20 repetitions each,
and writes perf_report.json with median, p95, and max. Numbers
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
from audit_common import apply_patch, fresh_copy, offline_env
from audit_common import parse_out_dir

BENCH = """
import copy, json, statistics, sys, threading, time
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, 'environment')
from app.room_router import RoomRouter
from app.heartbeat_ingestor import HeartbeatIngestor
from app.quiz_poll_broker import PollBroker
from app.service import recover_lecture_session
from seed_live_rooms import generate_dataset
data = generate_dataset()
batch = data['heartbeats'] + data['duplicates'] + data['corrupt']
ingest_ms, route_ms, e2e_ms, replay_ms = [], [], [], []
for _ in range(20):
    ingestor = HeartbeatIngestor()
    t = time.perf_counter(); ingestor.ingest(batch)
    ingest_ms.append((time.perf_counter() - t) * 1000)
    t = time.perf_counter(); replay = ingestor.ingest(batch)
    replay_ms.append((time.perf_counter() - t) * 1000)
    assert replay['accepted'] == 0 and replay['dlq'] == []
    router = RoomRouter(copy.deepcopy(data['shards']))
    t = time.perf_counter()
    for room in data['rooms']:
        router.join(room['room_id'], room['home_shard'])
    route_ms.append((time.perf_counter() - t) * 1000)
    t = time.perf_counter(); out = recover_lecture_session(data)
    e2e_ms.append((time.perf_counter() - t) * 1000)
assert out['recovered'] is True
concurrent_route_ms, concurrent_vote_ms = [], []
for _ in range(10):
    router = RoomRouter(copy.deepcopy(data['shards']))
    barrier = threading.Barrier(60)
    def join(room):
        barrier.wait(timeout=10)
        return router.join(room['room_id'], room['home_shard'])
    t = time.perf_counter()
    with ThreadPoolExecutor(max_workers=60) as pool:
        results = list(pool.map(join, data['rooms']))
    concurrent_route_ms.append((time.perf_counter() - t) * 1000)
    assert all(r['status'] == 200 for r in results)
    broker = PollBroker()
    broker.create_poll('poll-bench', ['A', 'B', 'C'])
    barrier = threading.Barrier(64)
    def vote(i):
        barrier.wait(timeout=10)
        return broker.vote('poll-bench', 'voter-%02d' % i, 'ABC'[i % 3])
    t = time.perf_counter()
    with ThreadPoolExecutor(max_workers=64) as pool:
        votes = list(pool.map(vote, range(64)))
    concurrent_vote_ms.append((time.perf_counter() - t) * 1000)
    assert all(v['status'] == 200 for v in votes)
    assert broker.tally('poll-bench')['voters'] == 64
def stats(values):
    ordered = sorted(values)
    return {'median_ms': round(statistics.median(values), 3),
            'p95_ms': round(ordered[int(0.95 * len(ordered)) - 1], 3),
            'max_ms': round(max(values), 3), 'runs': len(values)}
print(json.dumps({'ingest_4268_rows': stats(ingest_ms),
                  'replay_4268_rows_idempotent': stats(replay_ms),
                  'route_60_rooms': stats(route_ms),
                  'concurrent_route_60_rooms': stats(concurrent_route_ms),
                  'concurrent_vote_64_clients': stats(concurrent_vote_ms),
                  'end_to_end_recovery': stats(e2e_ms),
                  'ingest_rows_per_s_median': round(4268 / (statistics.median(ingest_ms) / 1000))}))
"""


def main(argv=None):
    out_dir = parse_out_dir(sys.argv[1:] if argv is None else argv)
    tmp, work = fresh_copy()
    try:
        proc = apply_patch(work, "solution/reference.patch")
        assert proc.returncode == 0, proc.stderr
        proc = subprocess.run([sys.executable, "-c", BENCH], cwd=work,
                              capture_output=True, text=True, env=offline_env())
        assert proc.returncode == 0, proc.stderr
        report = json.loads(proc.stdout.strip())
        report["ceilings"] = {"ingest_4268_rows_ms": 1000, "route_60_rooms_ms": 500,
                              "concurrent_route_60_rooms_ms": 500,
                              "concurrent_vote_64_clients_ms": 500}
        report["within_ceilings"] = (
            report["ingest_4268_rows"]["p95_ms"] < 1000
            and report["route_60_rooms"]["p95_ms"] < 500
            and report["concurrent_route_60_rooms"]["p95_ms"] < 500
            and report["concurrent_vote_64_clients"]["p95_ms"] < 500)
        (out_dir / "perf_report.json").write_text(
            json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(report))
        return 0 if report["within_ceilings"] else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
