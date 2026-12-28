"""Recording chapter stitcher (post failover baseline)."""

import hashlib
import json


def ledger_hash(ledger):
    raw = json.dumps(ledger, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()


def stitch(lecture_id, chapters, ledger):
    """Concatenate chapters as stored and patch attendance in place."""
    timeline = []
    credits = []
    ordered = list(chapters)
    for idx, ch in enumerate(ordered):
        timeline.append({"kind": "chapter", "start_s": ch["start_s"], "end_s": ch["end_s"]})
        if idx + 1 < len(ordered):
            gap = ordered[idx + 1]["start_s"] - ch["end_s"]
            if gap > 0:
                credits.append({"lecture_id": lecture_id, "credit_s": gap})
                ledger.append({"lecture_id": lecture_id, "kind": "gap_patch",
                               "credit_s": gap})
    return {"lecture_id": lecture_id, "timeline": timeline, "gaps": [],
            "credits": credits, "ledger_hash": ledger_hash(ledger)}
