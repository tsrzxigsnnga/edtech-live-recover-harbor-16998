-- After routing recovery: every room on a healthy shard.
SELECT shard_id, load_rooms FROM media_shards ORDER BY load_rooms, shard_id;
SELECT max(load_rooms) FROM media_shards WHERE healthy;
