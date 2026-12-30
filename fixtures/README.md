# Fixtures

failover_dump.jsonl holds the 4268 synthetic heartbeat rows from the
seeded reconnect storm: 4000 valid rows, 240 exact duplicates, and
28 corrupt packets with negative durations. The rows are generated
deterministically by environment/seed_live_rooms.py with seed 716998
and contain no real student data.
