"""Attendance ledger bookkeeping and gap credit rows.

Ledger rows record attended seconds per lecture and student and are
treated as audit material: reports hash them, total them, and read
them, while repair credits live in their own append only list beside
the ledger. Keeping the two collections in one book object makes the
separation explicit at every call site."""

import copy

from .config import DEFAULT_SETTINGS
from .serialization import sha256_hex


def credit_row(lecture_id, gap_start_s, gap_end_s,
               settings=DEFAULT_SETTINGS):
    gap_s = gap_end_s - gap_start_s
    return {"lecture_id": lecture_id,
            "credit_s": min(gap_s, settings.credit_cap_s),
            "gap_start_s": gap_start_s, "gap_end_s": gap_end_s}


class LedgerBook:
    def __init__(self, rows=None):
        self._rows = [dict(row) for row in (rows or [])]
        self._credits = []

    def rows(self):
        return copy.deepcopy(self._rows)

    def row_count(self):
        return len(self._rows)

    def digest(self):
        return sha256_hex(self.rows())

    def totals_by_lecture(self):
        totals = {}
        for row in self.rows():
            lecture = row.get("lecture_id")
            totals[lecture] = totals.get(lecture, 0) + \
                row.get("attended_s", 0)
        return {name: totals[name] for name in sorted(totals, key=repr)}

    def totals_by_student(self):
        totals = {}
        for row in self.rows():
            student = row.get("student_id")
            totals[student] = totals.get(student, 0) + \
                row.get("attended_s", 0)
        return {name: totals[name] for name in sorted(totals, key=repr)}

    def append_credit(self, row):
        self._credits.append(dict(row))
        return len(self._credits)

    def append_credits(self, rows):
        for row in rows:
            self.append_credit(row)
        return self.credit_count()

    def credits(self):
        return [dict(row) for row in self._credits]

    def credit_count(self):
        return len(self._credits)

    def credit_seconds(self):
        return sum(row.get("credit_s", 0) for row in self.credits())

    def credits_for_lecture(self, lecture_id):
        return [row for row in self.credits()
                if row.get("lecture_id") == lecture_id]

    def snapshot(self):
        return {"ledger_rows": self.row_count(),
                "ledger_digest": self.digest(),
                "credits": self.credit_count(),
                "credit_seconds": self.credit_seconds()}
