"""Human and machine readable reports over recovery outcomes.

The service summary is a flat dictionary of counts. These helpers
turn the same outcomes into placement, ingest, poll, and recording
reports plus a short text rendering for operator logs, without
changing any value the summary itself carries."""


def placement_report(joins):
    placement = {}
    statuses = {}
    for join in joins:
        statuses[join["status"]] = statuses.get(join["status"], 0) + 1
        if join.get("shard") is not None:
            placement[join["shard"]] = placement.get(join["shard"], 0) + 1
    return {"joins": len(joins),
            "statuses": {str(code): statuses[code]
                         for code in sorted(statuses)},
            "placement": {name: placement[name]
                          for name in sorted(placement)},
            "peak_placement": max(placement.values()) if placement else 0,
            "recovered_joins": sum(1 for join in joins
                                   if join.get("recovered"))}


def ingest_report(result):
    return {"accepted": result.get("accepted", 0),
            "duplicates": result.get("duplicates", 0),
            "quarantined": len(result.get("dlq", [])),
            "lag": result.get("lag", 0),
            "stored_total": result.get("stored_total", 0)}


def poll_report(tally, enrolled=None):
    counts = tally.get("counts", {})
    report = {"state": tally.get("state"), "voters": tally.get("voters", 0),
              "counts": {name: counts[name] for name in sorted(counts)},
              "ballots_counted": sum(counts.values())}
    if enrolled:
        report["turnout_ratio"] = round(report["voters"] / enrolled, 4)
    return report


def recording_report(timelines):
    credits = [credit for out in timelines for credit in out["credits"]]
    gaps = [gap for out in timelines for gap in out["gaps"]]
    contiguous = True
    for out in timelines:
        for prev, nxt in zip(out["timeline"], out["timeline"][1:]):
            if prev["end_s"] != nxt["start_s"]:
                contiguous = False
    return {"recordings": len(timelines), "gaps": len(gaps),
            "credits": len(credits),
            "credit_seconds": sum(c["credit_s"] for c in credits),
            "contiguous": contiguous}


def recovery_report(summary):
    return {
        "recovered": summary["recovered"],
        "routing": {"joined": summary["rooms_joined"],
                    "server_errors": summary["rooms_500"],
                    "peak_placement": summary["peak_shard_placement"]},
        "ingestion": {"accepted": summary["heartbeats_accepted"],
                      "duplicates": summary["heartbeats_duplicates"],
                      "quarantined": summary["heartbeats_dlq"],
                      "lag": summary["ingest_lag"]},
        "poll": {"voters": summary["poll_voters"],
                 "state": summary["poll_state"]},
        "recording": {"stitched": summary["recordings_stitched"],
                      "contiguous": summary["timelines_contiguous"],
                      "credits": summary["gap_credits"],
                      "credit_seconds": summary["gap_credit_seconds"],
                      "ledger_hash_unchanged":
                          summary["ledger_hash_unchanged"]},
    }


def format_summary(summary):
    lines = [
        "recovered: %s" % summary["recovered"],
        "rooms joined: %d (server errors %d, peak placement %d)" % (
            summary["rooms_joined"], summary["rooms_500"],
            summary["peak_shard_placement"]),
        "heartbeats accepted: %d (duplicates %d, quarantined %d, lag %d)"
        % (summary["heartbeats_accepted"],
           summary["heartbeats_duplicates"], summary["heartbeats_dlq"],
           summary["ingest_lag"]),
        "poll voters: %d state %s" % (summary["poll_voters"],
                                      summary["poll_state"]),
        "recordings stitched: %d credits %d credit seconds %d" % (
            summary["recordings_stitched"], summary["gap_credits"],
            summary["gap_credit_seconds"]),
        "ledger hash unchanged: %s" % summary["ledger_hash_unchanged"],
    ]
    return "\n".join(lines)
