"""Recording chapter catalog and timeline reporting.

Lectures arrive as chapter spans on a media timeline. This module
catalogs chapters per lecture and reports span coverage, ordering,
and the distance between consecutive chapters as stored, which the
replay and attendance reporting paths use to describe a recording
before and after stitching."""


def chapter_duration(chapter):
    return chapter["end_s"] - chapter["start_s"]


def ordered_chapters(chapters):
    return sorted(chapters, key=lambda ch: (ch["start_s"], ch["end_s"]))


def span_report(chapters):
    if not chapters:
        return {"chapters": 0, "media_s": 0, "first_start_s": None,
                "last_end_s": None, "span_s": 0}
    ordered = ordered_chapters(chapters)
    first = ordered[0]["start_s"]
    last = max(ch["end_s"] for ch in ordered)
    return {"chapters": len(ordered),
            "media_s": sum(chapter_duration(ch) for ch in ordered),
            "first_start_s": first, "last_end_s": last,
            "span_s": last - first}


def gap_report(chapters):
    """Distances between consecutive chapters in time order."""
    ordered = ordered_chapters(chapters)
    gaps = []
    for prev, nxt in zip(ordered, ordered[1:]):
        distance = nxt["start_s"] - prev["end_s"]
        if distance > 0:
            gaps.append({"gap_start_s": prev["end_s"],
                         "gap_end_s": nxt["start_s"],
                         "gap_s": distance})
    return gaps


def overlap_report(chapters):
    ordered = ordered_chapters(chapters)
    overlaps = []
    for prev, nxt in zip(ordered, ordered[1:]):
        if nxt["start_s"] < prev["end_s"]:
            overlaps.append({"overlap_start_s": nxt["start_s"],
                             "overlap_end_s": min(prev["end_s"],
                                                  nxt["end_s"])})
    return overlaps


def is_contiguous(timeline):
    return all(prev["end_s"] == nxt["start_s"]
               for prev, nxt in zip(timeline, timeline[1:]))


class ChapterCatalog:
    def __init__(self):
        self._lectures = {}

    def register(self, lecture_id, chapters):
        self._lectures[lecture_id] = [dict(ch) for ch in chapters]
        return len(chapters)

    def chapters_for(self, lecture_id):
        return [dict(ch) for ch in self._lectures.get(lecture_id, [])]

    def lecture_ids(self):
        return sorted(self._lectures)

    def report(self, lecture_id):
        chapters = self.chapters_for(lecture_id)
        report = span_report(chapters)
        report["lecture_id"] = lecture_id
        report["gaps"] = gap_report(chapters)
        report["overlaps"] = overlap_report(chapters)
        return report

    def snapshot(self):
        lectures = {name: list(rows)
                    for name, rows in self._lectures.items()}
        return {"lectures": len(lectures),
                "chapters": sum(len(rows) for rows in lectures.values()),
                "media_s": sum(span_report(rows)["media_s"]
                               for rows in lectures.values())}
