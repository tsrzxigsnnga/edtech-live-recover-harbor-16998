"""Redis access through the redis-py client.

When REDIS_HOST is present every operation runs over a real TCP
connection created with redis.Redis and the client is closed in a
finally block. When REDIS_HOST is absent a small in-process store
keeps offline unit runs deterministic; that fallback never masks a
configured deployment, because a configured host always takes the
real client path and connection failures propagate.
"""

import os
import time

try:
    import redis
except ImportError:  # pragma: no cover - driver ships in the image
    redis = None


def redis_config_from_env(env=None):
    env = os.environ if env is None else env
    host = env.get("REDIS_HOST")
    if not host:
        return None
    return {"host": host, "port": int(env.get("REDIS_PORT", "6379")),
            "db": int(env.get("REDIS_DB", "0"))}


class _MemoryStore:
    """Expiry aware stand-in used only with no REDIS_HOST configured."""

    def __init__(self):
        self.values = {}
        self.sets = {}
        self.commands = 0

    def _live(self, key):
        entry = self.values.get(key)
        if entry is None:
            return None
        value, expires_at = entry
        if expires_at is not None and expires_at <= time.time():
            del self.values[key]
            return None
        return value


_FROM_ENV = object()


class CacheGateway:
    """String and set operations with explicit client lifecycle.

    No argument reads REDIS_HOST from the environment. An explicit
    config=None means unconfigured, even when REDIS_HOST is present,
    so offline probes stay offline inside a live deployment.
    """

    def __init__(self, config=_FROM_ENV):
        self.config = (redis_config_from_env()
                       if config is _FROM_ENV else config)
        self.memory = _MemoryStore() if self.config is None else None

    @property
    def configured(self):
        return self.config is not None

    def _client(self):
        if redis is None:
            raise RuntimeError("redis driver is not installed")
        return redis.Redis(host=self.config["host"],
                           port=self.config["port"], db=self.config["db"],
                           decode_responses=True,
                           socket_connect_timeout=3, socket_timeout=3)

    def _run(self, operation):
        client = self._client()
        try:
            return operation(client)
        finally:
            client.close()

    def ping(self):
        if not self.configured:
            return False
        return bool(self._run(lambda client: client.ping()))

    def setex(self, key, ttl_s, value):
        if not self.configured:
            self.memory.commands += 1
            self.memory.values[key] = (str(value), time.time() + ttl_s)
            return True
        return bool(self._run(
            lambda client: client.setex(key, int(ttl_s), value)))

    def get(self, key):
        if not self.configured:
            self.memory.commands += 1
            return self.memory._live(key)
        return self._run(lambda client: client.get(key))

    def delete(self, key):
        if not self.configured:
            self.memory.commands += 1
            existed = self.memory._live(key) is not None
            self.memory.values.pop(key, None)
            self.memory.sets.pop(key, None)
            return 1 if existed else 0
        return int(self._run(lambda client: client.delete(key)))

    def sadd(self, key, member):
        if not self.configured:
            self.memory.commands += 1
            bucket = self.memory.sets.setdefault(key, set())
            before = len(bucket)
            bucket.add(str(member))
            return len(bucket) - before
        return int(self._run(lambda client: client.sadd(key, member)))

    def smembers(self, key):
        if not self.configured:
            self.memory.commands += 1
            return sorted(self.memory.sets.get(key, set()))
        return sorted(self._run(lambda client: client.smembers(key)))

    def ttl(self, key):
        if not self.configured:
            self.memory.commands += 1
            entry = self.memory.values.get(key)
            if entry is None or self.memory._live(key) is None:
                return -2
            if entry[1] is None:
                return -1
            return max(0, int(entry[1] - time.time()))
        return int(self._run(lambda client: client.ttl(key)))

    def info_stats(self):
        if not self.configured:
            return {"total_commands_processed": self.memory.commands}
        info = self._run(lambda client: client.info("stats"))
        return {"total_commands_processed":
                int(info.get("total_commands_processed", 0))}
