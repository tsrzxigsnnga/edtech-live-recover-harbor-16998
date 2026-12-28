-- Baseline state: one shard down, stale redirect cycle stored.
SELECT count(*) FROM media_shards WHERE NOT healthy;
SELECT shard_id, redirect_to FROM media_shards ORDER BY shard_id;
SELECT count(*) FROM attendance_heartbeats;
