# License and provenance

## Origin

Every line of domain code, test code, audit code, and fixture data in
this repository was written originally for this task. The dataset is
synthetic, generated deterministically from seed 716998 by
environment/seed_live_rooms.py. No production data, no real student or
instructor identity, no access keys, and no third party content is
included. The scenario is an original composite of common live
classroom failover failure modes: stale shard redirect cycles,
reconnect heartbeat duplicate storms with corrupt packets, closed poll
reopening after failover, and split recording chapters.

## License grant

The repository is released under the MIT License in LICENSE. In
addition, the author grants a perpetual, worldwide, royalty free right
to use, copy, modify, and create derivative works of this material for
AI model training, AI model evaluation, benchmarking, and related
research, with attribution preserved through the MIT notice.

## Dependency inventory (SPDX)

| Component | Version | SPDX license | Role |
| --- | --- | --- | --- |
| python | 3.12 | PSF-2.0 | runtime image |
| postgres | 16 | PostgreSQL | database image |
| pytest | 8.3.4 | MIT | test runner |
| pyyaml | 6.0.2 | MIT | config parsing |

All declared dependencies are permissive. No copyleft dependency is
declared, vendored, or required. The domain code itself uses only the
Python standard library, so the recovery logic runs with zero network
and zero package installation in a plain Python 3.12 sandbox. The
machine readable inventory is audit/spdx_inventory.json and the scan
result is audit/compliance_scan.txt.
