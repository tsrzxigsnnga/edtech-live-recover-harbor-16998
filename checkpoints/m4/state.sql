-- After poll and stitch recovery: frozen ballots, capped credits.
SELECT state, count(*) FROM quiz_polls GROUP BY state;
SELECT count(*) FROM attendance_gap_credits WHERE credit_s <= 90;
SELECT count(*) FROM attendance_ledger;
