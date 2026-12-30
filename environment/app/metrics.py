"""In process counters, gauges, and latency histograms.

The classroom backend runs inside one container during recovery, so
metrics live in memory and are rendered as plain dictionaries for the
service summary and audit logs. Names are dotted strings such as
router.joins or ingest.rows; label sets are folded into the name by
the caller to keep the registry small and deterministic."""

import threading


class Counter:
    def __init__(self):
        self._value = 0
        self._count_lock = threading.Lock()

    def increment(self, amount=1):
        if amount < 0:
            raise ValueError("counter amount must not be negative")
        with self._count_lock:
            self._value += amount
            return self._value

    def value(self):
        with self._count_lock:
            return self._value

    def reset(self):
        with self._count_lock:
            self._value = 0


class Gauge:
    def __init__(self, initial=0.0):
        self._value = float(initial)
        self._gauge_lock = threading.Lock()

    def set(self, value):
        with self._gauge_lock:
            self._value = float(value)
            return self._value

    def adjust(self, delta):
        with self._gauge_lock:
            self._value += float(delta)
            return self._value

    def value(self):
        with self._gauge_lock:
            return self._value


class Histogram:
    """Bounded sample store with percentile snapshots."""

    def __init__(self, capacity=4096):
        self._samples = []
        self._capacity = capacity
        self._sample_lock = threading.Lock()
        self._dropped = 0

    def observe(self, value):
        with self._sample_lock:
            if len(self._samples) >= self._capacity:
                self._dropped += 1
                return False
            self._samples.append(float(value))
            return True

    def snapshot(self):
        with self._sample_lock:
            samples = sorted(self._samples)
            dropped = self._dropped
        if not samples:
            return {"count": 0, "sum": 0.0, "min": None, "max": None,
                    "mean": None, "p95": None, "dropped": dropped}
        total = sum(samples)
        rank = max(1, int(round(0.95 * len(samples))))
        return {"count": len(samples), "sum": round(total, 3),
                "min": samples[0], "max": samples[-1],
                "mean": round(total / len(samples), 3),
                "p95": samples[min(rank, len(samples)) - 1],
                "dropped": dropped}


class MetricsRegistry:
    """Named collection of counters, gauges, and histograms."""

    def __init__(self):
        self._counters = {}
        self._gauges = {}
        self._histograms = {}
        self._registry_lock = threading.Lock()

    def counter(self, name):
        with self._registry_lock:
            if name not in self._counters:
                self._counters[name] = Counter()
            return self._counters[name]

    def gauge(self, name):
        with self._registry_lock:
            if name not in self._gauges:
                self._gauges[name] = Gauge()
            return self._gauges[name]

    def histogram(self, name):
        with self._registry_lock:
            if name not in self._histograms:
                self._histograms[name] = Histogram()
            return self._histograms[name]

    def increment(self, name, amount=1):
        return self.counter(name).increment(amount)

    def observe_ms(self, name, elapsed_ms):
        return self.histogram(name).observe(elapsed_ms)

    def snapshot(self):
        with self._registry_lock:
            counters = dict(self._counters)
            gauges = dict(self._gauges)
            histograms = dict(self._histograms)
        return {
            "counters": {name: counters[name].value()
                         for name in sorted(counters)},
            "gauges": {name: gauges[name].value()
                       for name in sorted(gauges)},
            "histograms": {name: histograms[name].snapshot()
                           for name in sorted(histograms)},
        }

    def counter_total(self, prefix):
        snap = self.snapshot()["counters"]
        return sum(value for name, value in snap.items()
                   if name.startswith(prefix))
