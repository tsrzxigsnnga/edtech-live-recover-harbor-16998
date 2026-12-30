"""Append only audit trail with a hash chain over entries.

Recovery actions are recorded in order: room placements, ingest batch
outcomes, poll transitions, and stitch results. Each entry carries
the digest of the previous entry, so a later reader can verify the
trail was not edited in the middle. Detail payloads are small
dictionaries of counts and identifiers, never raw student payloads."""

import threading
from dataclasses import dataclass

from .serialization import canonical_json, sha256_hex


@dataclass(frozen=True)
class AuditEntry:
    seq: int
    kind: str
    detail: dict
    prev_hash: str
    entry_hash: str

    def as_dict(self):
        return {"seq": self.seq, "kind": self.kind,
                "detail": dict(self.detail), "prev_hash": self.prev_hash,
                "entry_hash": self.entry_hash}


class AuditLog:
    def __init__(self, genesis="classroom-audit-genesis"):
        self._entries = []
        self._trail_lock = threading.Lock()
        self._genesis = sha256_hex(genesis)

    def append(self, kind, detail=None):
        payload = dict(detail or {})
        with self._trail_lock:
            prev = self._entries[-1].entry_hash if self._entries \
                else self._genesis
            seq = len(self._entries) + 1
            material = {"seq": seq, "kind": kind, "detail": payload,
                        "prev_hash": prev}
            entry = AuditEntry(seq=seq, kind=kind, detail=payload,
                               prev_hash=prev,
                               entry_hash=sha256_hex(material))
            self._entries.append(entry)
            return entry

    def entries(self):
        with self._trail_lock:
            return list(self._entries)

    def tail(self, count):
        if count < 0:
            raise ValueError("tail count must not be negative")
        with self._trail_lock:
            if count == 0:
                return []
            return list(self._entries[-count:])

    def kinds(self):
        counts = {}
        for entry in self.entries():
            counts[entry.kind] = counts.get(entry.kind, 0) + 1
        return {name: counts[name] for name in sorted(counts)}

    def verify_chain(self):
        prev = self._genesis
        for position, entry in enumerate(self.entries(), start=1):
            if entry.seq != position or entry.prev_hash != prev:
                return False
            material = {"seq": entry.seq, "kind": entry.kind,
                        "detail": entry.detail, "prev_hash": entry.prev_hash}
            if sha256_hex(material) != entry.entry_hash:
                return False
            prev = entry.entry_hash
        return True

    def head_hash(self):
        with self._trail_lock:
            if not self._entries:
                return self._genesis
            return self._entries[-1].entry_hash

    def export_jsonl(self):
        return "".join(canonical_json(entry.as_dict()) + "\n"
                       for entry in self.entries())

    def __len__(self):
        with self._trail_lock:
            return len(self._entries)
