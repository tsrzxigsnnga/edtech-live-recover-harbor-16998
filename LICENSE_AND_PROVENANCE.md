# License and provenance

## Origin

Every line of domain code, test code, audit code, and fixture data in
this repository was written originally for this task. The dataset is
synthetic, generated deterministically from seed 716998 by
environment/seed_live_rooms.py. No production data, no real student or
instructor identity, no access keys, and no third party content is
included. The scenario is an original composite of common live
classroom failover failure modes: shard redirect cycles, reconnect
heartbeat duplicate storms with corrupt packets, closed poll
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
| pg8000 | 1.31.2 | BSD-3-Clause | direct database driver |
| redis | 5.2.1 | MIT | direct cache driver |
| python-dateutil | 4.0.0 | BSD-3-Clause | pg8000 transitive |
| scramp | 1.5.0 | MIT-0 | pg8000 transitive |
| asn1crypto | 1.5.1 | MIT | scramp transitive |
| tzdata | 2026.6 | Apache-2.0 | python-dateutil transitive |
| pytest | 8.3.4 | MIT | test runner |
| iniconfig | 2.3.1 | MIT | pytest transitive |
| packaging | 26.4 | Apache-2.0 OR BSD-2-Clause | pytest transitive |
| pluggy | 1.7.0 | MIT | pytest transitive |
| pyyaml | 6.0.2 | MIT | config parsing |
| python | 3.12 | PSF-2.0 | runtime image |
| postgres | 16.4 | PostgreSQL | database image |
| redis-server | 7.2 | BSD-3-Clause | cache image |

All declared dependencies are permissive. The direct runtime drivers
are pg8000 1.31.2 (BSD-3-Clause) for PostgreSQL and redis 5.2.1
(MIT) for Redis, locked with their transitive dependencies in
requirements.lock and installed by the Dockerfile. No GPL, AGPL, or
LGPL dependency is declared, vendored, or required. The machine
readable inventory is spdx_inventory.json at the repository root.
