"""Live session and room directory for lecture operations.

The directory tracks which rooms exist for a lecture, which shard
each room was placed on, and which students are enrolled in each
session. Routing and attendance reporting read from it to answer
operator questions without rescanning join logs or heartbeat rows."""


class SessionDirectory:
    def __init__(self):
        self._rooms = {}
        self._sessions = {}

    def register_room(self, room_id, home_shard):
        if room_id in self._rooms:
            return False
        self._rooms[room_id] = {"home_shard": home_shard,
                                "placed_shard": None,
                                "join_status": None}
        return True

    def note_placement(self, room_id, shard, status):
        entry = self._rooms.setdefault(
            room_id, {"home_shard": None, "placed_shard": None,
                      "join_status": None})
        entry["placed_shard"] = shard
        entry["join_status"] = status
        return dict(entry)

    def room_entry(self, room_id):
        entry = self._rooms.get(room_id)
        return dict(entry) if entry else None

    def rooms_on_shard(self, shard):
        return sorted(room_id for room_id, entry
                      in self._rooms.items()
                      if entry["placed_shard"] == shard)

    def placement_by_shard(self):
        counts = {}
        entries = list(self._rooms.values())
        for entry in entries:
            shard = entry["placed_shard"]
            if shard is not None and entry["join_status"] == 200:
                counts[shard] = counts.get(shard, 0) + 1
        return {name: counts[name] for name in sorted(counts)}

    def enroll(self, session_id, student_id):
        roster = self._sessions.setdefault(session_id, set())
        before = len(roster)
        roster.add(student_id)
        return len(roster) > before

    def roster(self, session_id):
        return sorted(self._sessions.get(session_id, set()))

    def session_sizes(self):
        return {name: len(roster) for name, roster
                in sorted(self._sessions.items())}

    def directory_snapshot(self):
        room_count = len(self._rooms)
        placed = sum(1 for entry in self._rooms.values()
                     if entry["join_status"] == 200)
        return {"rooms": room_count, "placed_rooms": placed,
                "sessions": len(self.session_sizes()),
                "enrolled_students": sum(self.session_sizes().values()),
                "placement_by_shard": self.placement_by_shard()}
