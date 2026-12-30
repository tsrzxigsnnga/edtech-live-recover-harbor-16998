"""Idempotency key registry for retried client operations.

Reconnecting clients retry joins, batches, and ballots. A registry
entry binds a caller supplied key to the fingerprint of the first
request seen under it and the result that request produced. A retry
with the same fingerprint replays the stored result; the same key
with a different fingerprint is a conflict the caller must surface."""

import threading
from collections import OrderedDict


class IdempotencyRegistry:
    def __init__(self, capacity=8192):
        if capacity < 1:
            raise ValueError("capacity must be positive")
        self._capacity = capacity
        self._entries = OrderedDict()
        self._entry_lock = threading.Lock()
        self._replays = 0
        self._conflicts = 0

    def check(self, key, fingerprint):
        """Return (state, stored_result) for a key and fingerprint."""
        with self._entry_lock:
            entry = self._entries.get(key)
            if entry is None:
                return ("new", None)
            stored_fingerprint, result = entry
            self._entries.move_to_end(key)
            if stored_fingerprint == fingerprint:
                self._replays += 1
                return ("replay", result)
            self._conflicts += 1
            return ("conflict", result)

    def remember(self, key, fingerprint, result):
        with self._entry_lock:
            self._entries[key] = (fingerprint, result)
            self._entries.move_to_end(key)
            while len(self._entries) > self._capacity:
                self._entries.popitem(last=False)
            return result

    def execute(self, key, fingerprint, producer):
        state, stored = self.check(key, fingerprint)
        if state == "replay":
            return stored, True
        if state == "conflict":
            raise ValueError("idempotency key reused with new payload")
        result = producer()
        self.remember(key, fingerprint, result)
        return result, False

    def forget(self, key):
        with self._entry_lock:
            return self._entries.pop(key, None) is not None

    def prune(self, keep):
        if keep < 0:
            raise ValueError("keep count must not be negative")
        with self._entry_lock:
            while len(self._entries) > keep:
                self._entries.popitem(last=False)
            return len(self._entries)

    def snapshot(self):
        with self._entry_lock:
            return {"entries": len(self._entries),
                    "capacity": self._capacity,
                    "replays": self._replays,
                    "conflicts": self._conflicts}

    def __contains__(self, key):
        with self._entry_lock:
            return key in self._entries

    def __len__(self):
        with self._entry_lock:
            return len(self._entries)
