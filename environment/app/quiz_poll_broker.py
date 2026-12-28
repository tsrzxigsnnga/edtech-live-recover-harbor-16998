"""Live quiz poll broker (post failover baseline)."""


class PollBroker:
    """Polls can be reopened after failover and votes overwrite freely."""

    def __init__(self):
        self.polls = {}

    def create_poll(self, poll_id, options):
        self.polls[poll_id] = {"options": list(options), "state": "OPEN", "votes": []}
        return {"status": 201, "poll_id": poll_id, "state": "OPEN"}

    def vote(self, poll_id, student_id, choice):
        poll = self.polls.get(poll_id)
        if poll is None:
            return {"status": 404, "poll_id": poll_id}
        poll["votes"].append((student_id, choice))
        return {"status": 200, "poll_id": poll_id, "choice": choice}

    def close_poll(self, poll_id):
        poll = self.polls[poll_id]
        poll["state"] = "CLOSED"
        return {"status": 200, "poll_id": poll_id, "state": "CLOSED"}

    def reopen_poll(self, poll_id):
        poll = self.polls[poll_id]
        poll["state"] = "OPEN"
        return {"status": 200, "poll_id": poll_id, "state": "OPEN"}

    def tally(self, poll_id):
        poll = self.polls[poll_id]
        counts = {opt: 0 for opt in poll["options"]}
        for _student, choice in poll["votes"]:
            if choice in counts:
                counts[choice] += 1
        return {"state": poll["state"], "counts": counts,
                "voters": len(poll["votes"])}
