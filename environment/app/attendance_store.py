"""Attendance row storage and per session rollups.

Stored heartbeat rows are kept in arrival order with indexes by
session and by student so attendance reports do not rescan the whole
batch. The store is a reporting companion to the ingestor: the
ingestor decides what lands here, and rollups read from the indexes."""


class AttendanceStore:
    def __init__(self):
        self._rows = []
        self._by_session = {}
        self._by_student = {}

    def add_row(self, row):
        stored = dict(row)
        self._rows.append(stored)
        self._by_session.setdefault(
            stored.get("session_id"), []).append(stored)
        self._by_student.setdefault(
            stored.get("student_id"), []).append(stored)
        return len(self._rows)

    def add_rows(self, rows):
        for row in rows:
            self.add_row(row)
        return self.total_rows()

    def total_rows(self):
        return len(self._rows)

    def rows(self):
        return [dict(row) for row in self._rows]

    def rows_for_session(self, session_id):
        return [dict(row)
                for row in self._by_session.get(session_id, [])]

    def rows_for_student(self, student_id):
        return [dict(row)
                for row in self._by_student.get(student_id, [])]

    def session_counts(self):
        return {name: len(rows) for name, rows
                in sorted(self._by_session.items(),
                          key=lambda item: repr(item[0]))}

    def duration_total(self, session_id=None):
        rows = self.rows() if session_id is None \
            else self.rows_for_session(session_id)
        total = 0
        for row in rows:
            value = row.get("duration_s")
            if isinstance(value, (int, float)) \
                    and not isinstance(value, bool):
                total += value
        return total

    def student_totals(self):
        totals = {}
        for row in self.rows():
            value = row.get("duration_s")
            if isinstance(value, (int, float)) \
                    and not isinstance(value, bool):
                student = row.get("student_id")
                totals[student] = totals.get(student, 0) + value
        return {name: totals[name] for name in sorted(totals, key=repr)}

    def interval_coverage(self, session_id):
        intervals = sorted({row.get("interval_idx")
                            for row in self.rows_for_session(session_id)
                            if isinstance(row.get("interval_idx"), int)})
        return {"session_id": session_id, "intervals": intervals,
                "covered": len(intervals)}

    def snapshot(self):
        return {"rows": self.total_rows(),
                "sessions": len(self.session_counts()),
                "students": len(self.student_totals()),
                "duration_total_s": self.duration_total()}
