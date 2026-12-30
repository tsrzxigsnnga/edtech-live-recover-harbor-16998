"""Recording chapter stitching and attendance repair credits.

A lecture recording arrives as chapter spans. The stitcher builds a
replay timeline from the chapters as stored, derives a repair credit
for each distance between consecutive chapters, and records credit
rows alongside the attendance ledger for the lecture."""

import hashlib
import json

from .ledger_book import LedgerBook
from .timeline import ChapterCatalog, gap_report, span_report


def ledger_hash(ledger):
    raw = json.dumps(ledger, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()


def describe_recording(lecture_id, chapters, ledger):
    catalog = ChapterCatalog()
    catalog.register(lecture_id, chapters)
    book = LedgerBook(ledger)
    return {"lecture_id": lecture_id,
            "span": span_report(chapters),
            "gaps": gap_report(chapters),
            "ledger_rows": book.row_count(),
            "ledger_digest": book.digest()}


def stitch(lecture_id, chapters, ledger):
    """Build the replay timeline and credit rows for one lecture."""
    timeline = []
    credits = []
    ordered = list(chapters)
    for idx, ch in enumerate(ordered):
        timeline.append({"kind": "chapter", "start_s": ch["start_s"],
                         "end_s": ch["end_s"]})
        if idx + 1 < len(ordered):
            gap = ordered[idx + 1]["start_s"] - ch["end_s"]
            if gap > 0:
                credits.append({"lecture_id": lecture_id, "credit_s": gap})
                ledger.append({"lecture_id": lecture_id, "kind": "gap_patch",
                               "credit_s": gap})
    return {"lecture_id": lecture_id, "timeline": timeline, "gaps": [],
            "credits": credits, "ledger_hash": ledger_hash(ledger)}
