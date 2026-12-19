"""限流 Redis 后端的测试（用 FakeRedis，不连真 Redis）。"""

from backend import ratelimit


class FakePipe:
    def __init__(self, r):
        self.r = r
        self.ops = []

    def zremrangebyscore(self, key, lo, hi):
        self.ops.append(("zremrangebyscore", key, lo, hi))

    def zadd(self, key, mapping):
        self.ops.append(("zadd", key, mapping))

    def zcard(self, key):
        self.ops.append(("zcard", key))

    def expire(self, key, ttl):
        self.ops.append(("expire", key, ttl))

    def execute(self):
        out = []
        for op in self.ops:
            name = op[0]
            if name == "zremrangebyscore":
                _, key, lo, hi = op
                s = self.r.data.setdefault(key, {})
                for m in [m for m, sc in s.items() if sc <= hi]:
                    s.pop(m)
                out.append(len(s) and 0)
            elif name == "zadd":
                _, key, mapping = op
                self.r.data.setdefault(key, {}).update(mapping)
                out.append(len(mapping))
            elif name == "zcard":
                out.append(len(self.r.data.get(op[1], {})))
            elif name == "expire":
                out.append(True)
        self.ops = []
        return out


class FakeRedis:
    def __init__(self):
        self.data = {}

    def pipeline(self):
        return FakePipe(self)

    def zremrangebyscore(self, key, lo, hi):
        s = self.data.setdefault(key, {})
        for m in [m for m, sc in s.items() if sc <= hi]:
            s.pop(m)

    def zrange(self, key, start, end, withscores=False):
        s = sorted(self.data.get(key, {}).items(), key=lambda kv: kv[1])
        if not s:
            return []
        return [s[0]] if withscores else [s[0][0]]


def test_redis_allows_and_blocks(monkeypatch):
    monkeypatch.setenv("MKAI_RATE_LIMIT", "2")
    monkeypatch.setenv("MKAI_RATE_WINDOW", "60")
    r = FakeRedis()
    assert ratelimit.check_redis("ip1", now=1000, client=r)[0] is True
    assert ratelimit.check_redis("ip1", now=1001, client=r)[0] is True
    allowed, retry = ratelimit.check_redis("ip1", now=1002, client=r)
    assert allowed is False and retry >= 1


def test_redis_is_shared_across_keys_isolated(monkeypatch):
    monkeypatch.setenv("MKAI_RATE_LIMIT", "1")
    monkeypatch.setenv("MKAI_RATE_WINDOW", "60")
    r = FakeRedis()
    assert ratelimit.check_redis("a", now=1000, client=r)[0] is True
    assert ratelimit.check_redis("b", now=1000, client=r)[0] is True
    assert ratelimit.check_redis("a", now=1000, client=r)[0] is False


def test_redis_window_expires(monkeypatch):
    monkeypatch.setenv("MKAI_RATE_LIMIT", "1")
    monkeypatch.setenv("MKAI_RATE_WINDOW", "10")
    r = FakeRedis()
    assert ratelimit.check_redis("ip", now=1000, client=r)[0] is True
    assert ratelimit.check_redis("ip", now=1005, client=r)[0] is False
    assert ratelimit.check_redis("ip", now=1011, client=r)[0] is True


def test_redis_down_falls_back_to_memory(monkeypatch):
    monkeypatch.setenv("MKAI_RATE_LIMIT", "1")
    monkeypatch.setenv("MKAI_RATE_WINDOW", "60")
    monkeypatch.setenv("MKAI_REDIS_URL", "redis://127.0.0.1:1/0")  # 连不上
    ratelimit.reset()
    # 应回退内存，不抛异常
    assert ratelimit.check("fallback-ip", now=1000)[0] is True
    assert ratelimit.check("fallback-ip", now=1000)[0] is False
    monkeypatch.delenv("MKAI_REDIS_URL", raising=False)
