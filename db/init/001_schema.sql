-- Live classroom recovery schema for PostgreSQL 16.4.
-- This file is the single database init script. The compose db
-- service mounts db/init into the Postgres entrypoint directory, and
-- the api service writes through pg8000 against these tables.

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
    state   TEXT NOT NULL CHECK (state IN ('OPEN', 'CLOSED')),
    options JSONB NOT NULL DEFAULT '[]'::jsonb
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
    gap_end_s   INTEGER NOT NULL CHECK (gap_end_s > gap_start_s),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (lecture_id, gap_start_s, gap_end_s)
);

CREATE TABLE live_rooms (
    room_id     TEXT PRIMARY KEY,
    home_shard  TEXT NOT NULL REFERENCES media_shards(shard_id),
    placed_shard TEXT REFERENCES media_shards(shard_id),
    join_status INTEGER NOT NULL DEFAULT 0,
    joined_at   TIMESTAMPTZ
);

CREATE TABLE lecture_sessions (
    session_id TEXT PRIMARY KEY,
    lecture_id TEXT NOT NULL,
    started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    ended_at   TIMESTAMPTZ
);

CREATE TABLE recordings (
    lecture_id TEXT PRIMARY KEY,
    chapter_count INTEGER NOT NULL DEFAULT 0 CHECK (chapter_count >= 0),
    media_s    INTEGER NOT NULL DEFAULT 0 CHECK (media_s >= 0),
    stitched_at TIMESTAMPTZ
);

CREATE TABLE recording_chapters (
    lecture_id TEXT NOT NULL REFERENCES recordings(lecture_id),
    chapter_idx INTEGER NOT NULL CHECK (chapter_idx >= 0),
    start_s    INTEGER NOT NULL CHECK (start_s >= 0),
    end_s      INTEGER NOT NULL CHECK (end_s >= start_s),
    PRIMARY KEY (lecture_id, chapter_idx)
);

CREATE TABLE shard_health_events (
    id         BIGSERIAL PRIMARY KEY,
    shard_id   TEXT NOT NULL REFERENCES media_shards(shard_id),
    healthy    BOOLEAN NOT NULL,
    load_rooms INTEGER NOT NULL DEFAULT 0,
    observed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE recovery_audit_events (
    id         BIGSERIAL PRIMARY KEY,
    kind       TEXT NOT NULL,
    detail     JSONB NOT NULL DEFAULT '{}'::jsonb,
    prev_hash  TEXT NOT NULL,
    entry_hash TEXT NOT NULL UNIQUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX attendance_heartbeats_session_idx
    ON attendance_heartbeats (session_id, interval_idx);
CREATE INDEX heartbeat_dlq_reason_idx ON heartbeat_dlq (reason);
CREATE INDEX quiz_ballots_choice_idx ON quiz_ballots (poll_id, choice);
CREATE INDEX gap_credits_lecture_idx
    ON attendance_gap_credits (lecture_id, gap_start_s);
CREATE INDEX live_rooms_placed_idx ON live_rooms (placed_shard);
CREATE INDEX audit_events_kind_idx ON recovery_audit_events (kind);

CREATE VIEW shard_load_report AS
SELECT shard_id, healthy, load_rooms, redirect_to
FROM media_shards
ORDER BY load_rooms, shard_id;

CREATE VIEW poll_tally_report AS
SELECT poll_id, choice, count(*) AS ballots
FROM quiz_ballots
GROUP BY poll_id, choice;

CREATE VIEW lecture_credit_report AS
SELECT lecture_id, count(*) AS credits, sum(credit_s) AS credit_seconds
FROM attendance_gap_credits
GROUP BY lecture_id;

CREATE TABLE recovery_runs (
    run_id     TEXT PRIMARY KEY,
    recovered  BOOLEAN NOT NULL,
    summary    JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX attendance_heartbeats_student_idx
    ON attendance_heartbeats (student_id, session_id);
CREATE INDEX recording_chapters_span_idx
    ON recording_chapters (lecture_id, start_s, end_s);
CREATE INDEX shard_health_events_time_idx
    ON shard_health_events (shard_id, observed_at DESC);
CREATE INDEX ledger_student_idx
    ON attendance_ledger (student_id, lecture_id);

COMMENT ON TABLE attendance_gap_credits IS
    'Append only repair credits, capped per gap';
COMMENT ON TABLE heartbeat_dlq IS
    'Quarantined heartbeat payloads with reason codes';

INSERT INTO media_shards (shard_id, healthy, load_rooms, redirect_to)
VALUES ('shard-1', TRUE, 11, NULL),
       ('shard-4', TRUE, 9, NULL)
ON CONFLICT (shard_id) DO NOTHING;
INSERT INTO media_shards (shard_id, healthy, load_rooms, redirect_to)
VALUES ('shard-2', FALSE, 0, NULL),
       ('shard-3', TRUE, 17, NULL)
ON CONFLICT (shard_id) DO NOTHING;
UPDATE media_shards SET redirect_to = 'shard-3' WHERE shard_id = 'shard-2';
UPDATE media_shards SET redirect_to = 'shard-2' WHERE shard_id = 'shard-3';
