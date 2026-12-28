-- After ingestion recovery: corrupt rows quarantined, lag zero.
SELECT reason, count(*) FROM heartbeat_dlq GROUP BY reason;
SELECT count(*) FROM attendance_heartbeats;
