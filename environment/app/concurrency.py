"""Lock striping helpers for concurrent classroom traffic.

Joins, heartbeat batches, and ballots arrive concurrently during a
reconnect storm. Some state is global and takes one lock; other state
is naturally partitioned by room, session, or poll identifier and can
use a striped lock set so unrelated keys do not serialize against
each other. Stripes are assigned by a stable hash of the key text."""

import hashlib
import threading
from contextlib import contextmanager


def stripe_index(key, stripes):
    if stripes < 1:
        raise ValueError("stripe count must be positive")
    digest = hashlib.sha256(repr(key).encode("utf-8")).hexdigest()
    return int(digest[:8], 16) % stripes


class StripedLocks:
    def __init__(self, stripes=16):
        if stripes < 1:
            raise ValueError("stripe count must be positive")
        self._locks = [threading.RLock() for _ in range(stripes)]

    @property
    def stripe_count(self):
        return len(self._locks)

    def lock_for(self, key):
        return self._locks[stripe_index(key, len(self._locks))]

    @contextmanager
    def locked(self, key):
        lock = self.lock_for(key)
        lock.acquire()
        try:
            yield lock
        finally:
            lock.release()

    def distribution(self, keys):
        counts = [0] * len(self._locks)
        for key in keys:
            counts[stripe_index(key, len(self._locks))] += 1
        return counts


class LockRegistry:
    """Named locks created on first use, one per component."""

    def __init__(self):
        self._locks = {}
        self._registry_guard = threading.Lock()

    def get(self, name):
        with self._registry_guard:
            if name not in self._locks:
                self._locks[name] = threading.RLock()
            return self._locks[name]

    @contextmanager
    def locked(self, name):
        lock = self.get(name)
        lock.acquire()
        try:
            yield lock
        finally:
            lock.release()

    def names(self):
        with self._registry_guard:
            return sorted(self._locks)


class AtomicCounter:
    """Small lock guarded integer for shared tallies."""

    def __init__(self, initial=0):
        self._value = int(initial)
        self._value_lock = threading.Lock()

    def add(self, delta=1):
        with self._value_lock:
            self._value += int(delta)
            return self._value

    def value(self):
        with self._value_lock:
            return self._value

    def compare_and_set(self, expected, replacement):
        with self._value_lock:
            if self._value != expected:
                return False
            self._value = int(replacement)
            return True
