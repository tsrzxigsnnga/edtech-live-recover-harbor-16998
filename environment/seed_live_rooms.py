"""Deterministic synthetic failover dataset, seed 716998.

Generates 60 live rooms across 4 media shards (shard-2 down, redirect cycle shard-2 to shard-3 to shard-2), 4000 valid attendance
heartbeats plus 240 reconnect duplicates and 28 corrupt packets, 16
poll clients, and 36 split lecture recordings. No real student data:
every identifier is synthetic and derived from the seed.
"""

import hashlib
import json
import random

SEED = 716998


def shard_map():
    return {
        "shard-1": {"healthy": True, "load": 11, "redirect": None},
        "shard-2": {"healthy": False, "load": 0, "redirect": "shard-3"},
        "shard-3": {"healthy": True, "load": 17, "redirect": "shard-2"},
        "shard-4": {"healthy": True, "load": 9, "redirect": None},
    }


def generate_dataset(seed=SEED):
    rng = random.Random(seed)
    rooms = [{"room_id": "room-%03d" % i,
              "home_shard": "shard-%d" % (1 + i % 4)} for i in range(60)]
    heartbeats = []
    for i in range(4000):
        heartbeats.append({
            "session_id": "sess-%02d" % (i % 40),
            "student_id": "stu-%04d" % (i // 40),
            "interval_idx": i % 40,
            "duration_s": 30,
        })
    # Reconnect duplicate storm: exact repeats of earlier valid rows.
    duplicates = [dict(heartbeats[rng.randrange(4000)]) for _ in range(240)]
    corrupt = []
    for i in range(28):
        corrupt.append({
            "session_id": "sess-%02d" % (i % 40),
            "student_id": "stu-corrupt-%02d" % i,
            "interval_idx": 900 + i,
            "duration_s": -(5 + i),
        })
    poll_clients = ["client-%02d" % i for i in range(16)]
    recordings = []
    for lec in range(36):
        base = lec * 3600
        chapters = [
            {"start_s": base, "end_s": base + 1200},
            {"start_s": base + 1290, "end_s": base + 2400},
            {"start_s": base + 2520, "end_s": base + 3600},
        ]
        recordings.append({"lecture_id": "lec-%02d" % lec, "chapters": chapters})
    ledger = [{"lecture_id": "lec-%02d" % lec, "student_id": "stu-%04d" % lec,
               "attended_s": 3300} for lec in range(36)]
    return {"seed": seed, "shards": shard_map(), "rooms": rooms,
            "heartbeats": heartbeats, "duplicates": duplicates,
            "corrupt": corrupt, "poll_clients": poll_clients,
            "recordings": recordings, "ledger": ledger}


def dataset_hash(dataset):
    raw = json.dumps(dataset, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()


def room_home_counts(dataset):
    counts = {}
    for room in dataset["rooms"]:
        home = room["home_shard"]
        counts[home] = counts.get(home, 0) + 1
    return {name: counts[name] for name in sorted(counts)}


def heartbeat_key_count(rows):
    return len({(row["session_id"], row["student_id"], row["interval_idx"])
                for row in rows})


def recording_gap_profile(dataset):
    gaps = []
    for recording in dataset["recordings"]:
        chapters = recording["chapters"]
        for prev, nxt in zip(chapters, chapters[1:]):
            gaps.append(nxt["start_s"] - prev["end_s"])
    return {"recordings": len(dataset["recordings"]),
            "chapter_gaps": len(gaps),
            "gap_seconds_total": sum(gaps),
            "gap_seconds_min": min(gaps) if gaps else 0,
            "gap_seconds_max": max(gaps) if gaps else 0}


def ledger_profile(dataset):
    rows = dataset["ledger"]
    return {"ledger_rows": len(rows),
            "attended_seconds_total": sum(r["attended_s"] for r in rows),
            "lectures": len({r["lecture_id"] for r in rows})}


def dataset_profile(dataset):
    batch = dataset["heartbeats"] + dataset["duplicates"] \
        + dataset["corrupt"]
    return {"seed": dataset["seed"],
            "rooms": len(dataset["rooms"]),
            "room_homes": room_home_counts(dataset),
            "shards": len(dataset["shards"]),
            "heartbeat_rows": len(batch),
            "heartbeat_unique_keys": heartbeat_key_count(
                dataset["heartbeats"]),
            "poll_clients": len(dataset["poll_clients"]),
            "recording_gaps": recording_gap_profile(dataset),
            "ledger": ledger_profile(dataset),
            "dataset_sha256": dataset_hash(dataset)}


def main():
    dataset = generate_dataset()
    rows = dataset["heartbeats"] + dataset["duplicates"] + dataset["corrupt"]
    with open("fixtures/failover_dump.jsonl", "w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, sort_keys=True) + "\n")
    summary = {"seed": SEED, "rooms": len(dataset["rooms"]),
               "heartbeat_rows": len(rows), "valid": len(dataset["heartbeats"]),
               "duplicates": len(dataset["duplicates"]),
               "corrupt": len(dataset["corrupt"]),
               "recordings": len(dataset["recordings"]),
               "dataset_sha256": dataset_hash(dataset)}
    print(json.dumps(summary, sort_keys=True))


if __name__ == "__main__":
    main()
