"""Field shape reports for heartbeat, poll, chapter, and join rows.

Each function returns a list of stable issue codes describing how a
row compares with the schema contract in db/init/001_schema.sql.
Reporting is separate from storage: callers decide whether an issue
means quarantine, rejection, or a telemetry counter, and the codes
are stable strings that dashboards and DLQ rows can group by."""

from .config import DEFAULT_SETTINGS

HEARTBEAT_FIELDS = ("session_id", "student_id", "interval_idx",
                    "duration_s")


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def heartbeat_shape(row, settings=DEFAULT_SETTINGS):
    """Issue codes for one attendance heartbeat row."""
    if not isinstance(row, dict):
        return ["malformed_event"]
    issues = []
    for field in HEARTBEAT_FIELDS:
        if row.get(field) is None:
            issues.append("missing_" + field)
    if issues:
        return issues
    for field in ("session_id", "student_id"):
        if not isinstance(row[field], str) or not row[field]:
            issues.append("empty_" + field)
    interval = row["interval_idx"]
    if isinstance(interval, bool) or not isinstance(interval, int) \
            or interval < 0:
        issues.append("invalid_interval_idx")
    duration = row["duration_s"]
    if not _is_number(duration):
        issues.append("duration_not_numeric")
    elif duration < 0:
        issues.append("negative_duration")
    elif duration > settings.max_duration_s:
        issues.append("duration_too_large")
    return issues


def poll_options_shape(options, settings=DEFAULT_SETTINGS):
    """Issue codes for a proposed quiz poll option set."""
    if not isinstance(options, (list, tuple)):
        return ["options_not_a_list"]
    issues = []
    if len(options) < 2:
        issues.append("too_few_options")
    if len(options) > settings.poll_option_limit:
        issues.append("too_many_options")
    if any(not isinstance(option, str) or not option for option in options):
        issues.append("empty_option")
    if len(set(options)) != len(options):
        issues.append("duplicate_option")
    return issues


def chapter_shape(chapter):
    """Issue codes for one recording chapter row."""
    if not isinstance(chapter, dict):
        return ["chapter_not_a_mapping"]
    issues = []
    start = chapter.get("start_s")
    end = chapter.get("end_s")
    if not _is_number(start) or not _is_number(end):
        issues.append("chapter_bounds_not_numeric")
        return issues
    if start < 0:
        issues.append("chapter_start_negative")
    if end < start:
        issues.append("chapter_end_before_start")
    return issues


def room_join_shape(room_id, home_shard):
    issues = []
    if not isinstance(room_id, str) or not room_id:
        issues.append("empty_room_id")
    if not isinstance(home_shard, str) or not home_shard:
        issues.append("empty_home_shard")
    return issues


def summarize_issues(issue_lists):
    counts = {}
    clean = 0
    for issues in issue_lists:
        if not issues:
            clean += 1
        for code in issues:
            counts[code] = counts.get(code, 0) + 1
    return {"clean_rows": clean,
            "issue_counts": {code: counts[code] for code in sorted(counts)}}


def heartbeat_batch_report(rows, settings=DEFAULT_SETTINGS):
    reports = [heartbeat_shape(row, settings) for row in rows]
    summary = summarize_issues(reports)
    summary["rows"] = len(reports)
    return summary
