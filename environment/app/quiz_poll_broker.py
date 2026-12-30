"""Live quiz poll broker.

Instructors open a poll with a fixed option set, students cast one
ballot each during the lecture, and the broker tallies ballots per
option. Poll metadata is mirrored into the catalog for turnout
reporting, and every transition is counted in the metrics registry."""

from .metrics import MetricsRegistry
from .poll_registry import PollCatalog


class PollBroker:
    """Hold quiz polls, ballots, and tallies for a lecture."""

    def __init__(self):
        self.polls = {}
        self.catalog = PollCatalog()
        self.metrics = MetricsRegistry()

    def snapshot(self):
        return {"polls": sorted(self.polls),
                "catalog": self.catalog.snapshot(),
                "metrics": self.metrics.snapshot()["counters"]}

    def turnout_report(self, poll_id, enrolled=None):
        tally = self.tally(poll_id)
        return self.catalog.turnout(poll_id, tally["voters"], enrolled)

    def create_poll(self, poll_id, options):
        self.polls[poll_id] = {"options": list(options), "state": "OPEN",
                               "votes": []}
        self.catalog.register(poll_id, options)
        self.metrics.increment("poll.created")
        return {"status": 201, "poll_id": poll_id, "state": "OPEN"}

    def vote(self, poll_id, student_id, choice):
        poll = self.polls.get(poll_id)
        if poll is None:
            self.metrics.increment("poll.vote.unknown_poll")
            return {"status": 404, "poll_id": poll_id}
        poll["votes"].append((student_id, choice))
        self.catalog.note_ballot(poll_id)
        self.metrics.increment("poll.vote.accepted")
        return {"status": 200, "poll_id": poll_id, "choice": choice}

    def close_poll(self, poll_id):
        poll = self.polls[poll_id]
        poll["state"] = "CLOSED"
        self.metrics.increment("poll.closed")
        return {"status": 200, "poll_id": poll_id, "state": "CLOSED"}

    def reopen_poll(self, poll_id):
        poll = self.polls[poll_id]
        poll["state"] = "OPEN"
        self.metrics.increment("poll.reopened")
        return {"status": 200, "poll_id": poll_id, "state": "OPEN"}

    def tally(self, poll_id):
        poll = self.polls[poll_id]
        counts = {opt: 0 for opt in poll["options"]}
        for _student, choice in poll["votes"]:
            if choice in counts:
                counts[choice] += 1
        return {"state": poll["state"], "counts": counts,
                "voters": len(poll["votes"])}
