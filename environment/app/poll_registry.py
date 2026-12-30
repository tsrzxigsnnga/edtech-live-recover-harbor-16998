"""Quiz poll catalog and turnout reporting.

The catalog mirrors poll metadata for operator views: which polls
exist, what options each offers, when each was registered in catalog
order, and how turnout compares with the enrolled client count. The
broker owns ballot acceptance; the catalog only records what the
broker reports to it."""


class PollCatalog:
    def __init__(self):
        self._polls = {}
        self._order = []

    def register(self, poll_id, options):
        if poll_id in self._polls:
            return False
        self._polls[poll_id] = {"options": list(options),
                                "ballots_seen": 0}
        self._order.append(poll_id)
        return True

    def note_ballot(self, poll_id):
        entry = self._polls.get(poll_id)
        if entry is None:
            return False
        entry["ballots_seen"] += 1
        return True

    def options_for(self, poll_id):
        entry = self._polls.get(poll_id)
        return list(entry["options"]) if entry else None

    def poll_ids(self):
        return list(self._order)

    def turnout(self, poll_id, voters, enrolled=None):
        entry_options = self.options_for(poll_id)
        report = {"poll_id": poll_id, "known": entry_options is not None,
                  "options": entry_options or [], "voters": voters}
        if enrolled:
            report["enrolled"] = enrolled
            report["turnout_ratio"] = round(voters / enrolled, 4)
        return report

    def option_spread(self, counts):
        total = sum(counts.values())
        if total == 0:
            return {name: 0.0 for name in sorted(counts)}
        return {name: round(counts[name] / total, 4)
                for name in sorted(counts)}

    def leading_option(self, counts):
        if not counts or sum(counts.values()) == 0:
            return None
        return max(sorted(counts), key=lambda name: counts[name])

    def snapshot(self):
        return {"polls": len(self._polls),
                "poll_ids": list(self._order),
                "ballots_seen": sum(entry["ballots_seen"]
                                    for entry in self._polls.values())}
