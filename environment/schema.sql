-- Live classroom recovery schema, PostgreSQL 16.
-- The Python lab mirrors these tables in memory so the task runs with
-- zero network; the constraints below are the production contract.

CREATE TABLE media_shards (
    shard_id   TEXT PRIMARY KEY,
    healthy    BOOLEAN NOT NULL,
    load_rooms INTEGER NOT NULL DEFAULT 0,
    redirect_to TEXT REFERENCES media_shards(shard_id)
);

CREATE TABLE attendance_heartbeats (
    session_id   TEXT NOT NULL,
    student_id   TEXT NOT NULL,
    interval_idx INTEGER NOT NULL CHECK (interval_idx >= 0),
    duration_s   INTEGER NOT NULL CHECK (duration_s >= 0 AND duration_s <= 3600),
    PRIMARY KEY (session_id, student_id, interval_idx)
);

CREATE TABLE heartbeat_dlq (
    id          BIGSERIAL PRIMARY KEY,
    payload     JSONB NOT NULL,
    reason      TEXT NOT NULL,
    -- One quarantine row per corrupt payload and reason, so a
    -- replayed batch never quarantines the same packet twice.
    dedup_key   TEXT NOT NULL UNIQUE,
    quarantined_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE quiz_polls (
    poll_id TEXT PRIMARY KEY,
    state   TEXT NOT NULL CHECK (state IN ('OPEN', 'CLOSED'))
);

CREATE TABLE quiz_ballots (
    poll_id    TEXT NOT NULL REFERENCES quiz_polls(poll_id),
    student_id TEXT NOT NULL,
    choice     TEXT NOT NULL,
    PRIMARY KEY (poll_id, student_id)
);

CREATE TABLE attendance_ledger (
    lecture_id TEXT NOT NULL,
    student_id TEXT NOT NULL,
    attended_s INTEGER NOT NULL,
    PRIMARY KEY (lecture_id, student_id)
);

-- Append only repair table. Gap credits never update attendance_ledger,
-- so ledger hashes taken before recovery stay valid after recovery.
CREATE TABLE attendance_gap_credits (
    id          BIGSERIAL PRIMARY KEY,
    lecture_id  TEXT NOT NULL,
    credit_s    INTEGER NOT NULL CHECK (credit_s > 0 AND credit_s <= 90),
    gap_start_s INTEGER NOT NULL,
    gap_end_s   INTEGER NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
