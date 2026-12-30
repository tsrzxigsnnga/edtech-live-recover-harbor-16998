"""Canonical JSON encoding, hashing, and row shaping helpers.

Several subsystems compare records by content: ledger rows for audit
hashes, heartbeat payloads for quarantine identity, and dataset rows
for reproducibility checks. They all share one canonical encoding so
the same logical row always hashes to the same digest regardless of
dictionary insertion order at the call site."""

import hashlib
import json


def canonical_json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True, default=repr)


def sha256_hex(value):
    if isinstance(value, bytes):
        raw = value
    elif isinstance(value, str):
        raw = value.encode("utf-8")
    else:
        raw = canonical_json(value).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def fingerprint(*parts):
    return sha256_hex(list(parts))


def encode_json_line(value):
    return canonical_json(value) + "\n"


def decode_json_line(line):
    text = line.strip()
    if not text:
        raise ValueError("empty json line")
    return json.loads(text)


def stable_sort_rows(rows, keys):
    def sort_key(row):
        return tuple(repr(row.get(key)) for key in keys)
    return sorted(rows, key=sort_key)


def project_row(row, fields):
    return {name: row.get(name) for name in fields}


def redact_mapping(mapping, secret_keys):
    hidden = set(secret_keys)
    out = {}
    for key, value in mapping.items():
        out[key] = "***" if key in hidden else value
    return out


def rows_digest(rows, keys=None):
    material = rows
    if keys:
        material = [project_row(row, keys) for row in rows]
    return sha256_hex(material)


def chunked(items, size):
    if size < 1:
        raise ValueError("chunk size must be positive")
    batch = []
    for item in items:
        batch.append(item)
        if len(batch) == size:
            yield batch
            batch = []
    if batch:
        yield batch


def compact_counts(counts):
    return {key: counts[key] for key in sorted(counts) if counts[key]}
