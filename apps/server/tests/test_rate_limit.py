# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""InMemoryBackend thread-safety (4.66): sync endpoints (login/bootstrap/hook-trigger) run in
the FastAPI threadpool, so the backend is hit from many threads at once. The Redis backend's
log lines name only scheme, host and port of REDIS_URL and only the type of an error."""

import logging
import os
import sys
import threading
import types
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest

import app.core.rate_limit as rl
from app.core import config
from app.core.rate_limit import InMemoryBackend

# Credentials in the netloc and as a query parameter (redis-py passes unknown query names on
# as connection arguments).
_SECRET_REDIS_URL = "redis://hookuser:s3cr3t-pw@redis.example:6380/0?password=q5ecret"
_URL_SECRETS = ("hookuser", "s3cr3t-pw", "q5ecret")


@pytest.fixture()
def fake_redis(monkeypatch):
    """A stand-in redis module: ping fails while state["ping_ok"] is false (ConnectionError
    "Redis down"); state["urls"] records what from_url got."""
    rl.reset_backend_for_tests()
    monkeypatch.setattr(config, "REDIS_URL", _SECRET_REDIS_URL, raising=False)
    state = {"ping_ok": False, "urls": []}

    class _FakeClient:
        def ping(self):
            if not state["ping_ok"]:
                raise ConnectionError("Redis down")

    def from_url(url, **kwargs):
        state["urls"].append(url)
        return _FakeClient()

    fake_module = types.ModuleType("redis")
    fake_module.Redis = types.SimpleNamespace(from_url=from_url)
    monkeypatch.setitem(sys.modules, "redis", fake_module)
    try:
        yield state
    finally:
        rl.reset_backend_for_tests()


def test_increment_thread_safe_no_lost_counts_or_cleanup_race():
    # 4.66: force _cleanup on every call (interval 0) to expose the dict-changed-size-during-
    # iteration race, and hammer a shared key from many threads to expose the lost
    # read-modify-write. Lock-guarded, this must not raise and must not lose a single increment.
    backend = InMemoryBackend()
    backend._cleanup_interval = 0.0
    threads_n, per_thread = 8, 400

    def worker(tid):
        for i in range(per_thread):
            backend.increment("shared", 60)
            # Unique keys per thread so the dict grows large -> _cleanup's list-comprehension
            # iterates a big dict while other threads insert (the dict-changed-size race).
            backend.increment(f"t{tid}-k{i}", 60)

    threads = [threading.Thread(target=worker, args=(t,)) for t in range(threads_n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert backend.get_count("shared") == threads_n * per_thread


def test_redis_fallback_retries_after_cooldown(monkeypatch):
    # 4.133: a failed initial Redis connect falls back to In-Memory but retries after the cooldown,
    # rather than pinning the In-Memory backend forever (which counts per-worker under N workers).
    import sys
    import types

    import app.core.rate_limit as rl
    from app.core import config
    from app.core.rate_limit import InMemoryBackend, RedisBackend

    rl.reset_backend_for_tests()
    monkeypatch.setattr(config, "REDIS_URL", "redis://localhost:6379/0", raising=False)

    state = {"ping_ok": False}

    class _FakeClient:
        def ping(self):
            if not state["ping_ok"]:
                raise ConnectionError("Redis down")

    fake_redis = types.ModuleType("redis")
    fake_redis.Redis = types.SimpleNamespace(from_url=lambda *a, **k: _FakeClient())
    monkeypatch.setitem(sys.modules, "redis", fake_redis)

    fake_time = {"now": 1000.0}
    monkeypatch.setattr(rl.time, "monotonic", lambda: fake_time["now"])

    # 1) Redis down -> In-Memory fallback.
    b1 = rl.get_backend()
    assert isinstance(b1, InMemoryBackend)

    # 2) Redis back, but still within the cooldown -> stays on the same In-Memory backend.
    state["ping_ok"] = True
    fake_time["now"] = 1030.0
    assert rl.get_backend() is b1

    # 3) After the cooldown -> Redis adopted.
    fake_time["now"] = 1070.0
    assert isinstance(rl.get_backend(), RedisBackend)

    rl.reset_backend_for_tests()


def test_login_check_rate_limit_increments_atomically():
    # 4.141: _check_rate_limit must INCREMENT (atomic) up front, not just read the count and let the
    # increment happen only after a failed verify — else N parallel logins all see count=0, all pass
    # and all run bcrypt, bypassing the limit. After _MAX_ATTEMPTS calls the next raises 429.
    import pytest
    from fastapi import HTTPException

    import app.modules.users.auth_router as ar
    from app.core.rate_limit import reset_backend_for_tests

    reset_backend_for_tests()
    try:
        ip = "203.0.113.7"
        for _ in range(ar._MAX_ATTEMPTS):
            ar._check_rate_limit(ip)  # each call increments; all within the limit
        with pytest.raises(HTTPException) as exc:
            ar._check_rate_limit(ip)  # one over -> 429
        assert exc.value.status_code == 429
    finally:
        reset_backend_for_tests()


def test_unreachable_redis_logs_only_its_target_and_the_error_type(fake_redis, caplog):
    with caplog.at_level(logging.INFO, logger=rl.logger.name):
        backend = rl.get_backend()

    assert isinstance(backend, InMemoryBackend)
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    message = warnings[0].getMessage()
    assert message.startswith("Redis unreachable (redis://redis.example:6380)")
    assert "ConnectionError" in message
    for leaked in (*_URL_SECRETS, "Redis down"):
        assert leaked not in caplog.text
    assert not any(r.exc_info for r in caplog.records)
    # The connection itself still gets the whole URL.
    assert fake_redis["urls"] == [_SECRET_REDIS_URL]


def test_a_missing_redis_client_library_is_reported_in_english_and_not_retried(
    fake_redis, monkeypatch, caplog
):
    monkeypatch.setitem(sys.modules, "redis", None)  # `import redis` raises ImportError
    with caplog.at_level(logging.INFO, logger=rl.logger.name):
        backend = rl.get_backend()

    assert isinstance(backend, InMemoryBackend)
    assert [r.getMessage() for r in caplog.records] == [
        "redis-py is not installed — falling back to the in-memory rate limit",
        "Rate limit uses in-memory counters",
    ]


def test_reachable_redis_logs_only_its_target(fake_redis, caplog):
    fake_redis["ping_ok"] = True
    with caplog.at_level(logging.INFO, logger=rl.logger.name):
        backend = rl.get_backend()

    assert isinstance(backend, rl.RedisBackend)
    infos = [r for r in caplog.records if r.levelno == logging.INFO]
    assert len(infos) == 1
    assert infos[0].getMessage() == "Rate limit uses Redis (redis://redis.example:6380)"
    for leaked in _URL_SECRETS:
        assert leaked not in caplog.text
    assert fake_redis["urls"] == [_SECRET_REDIS_URL]


@pytest.mark.parametrize(
    ("url", "target"),
    [
        (_SECRET_REDIS_URL, "redis://redis.example:6380"),
        ("rediss://redis.example", "rediss://redis.example"),
        ("unix:///run/redis.sock?password=q5ecret", "unix:///run/redis.sock"),
        ("unix://hookuser:s3cr3t-pw@/run/redis.sock", "unix:///run/redis.sock"),
        # A port that is no number: .port raises ValueError.
        ("redis://u:p@redis.example:notaport/0", "?"),
        # A malformed IPv6 literal: urlsplit itself raises ValueError.
        ("redis://u:p@[::1/0", "?"),
        # No host.
        ("redis://u:p@/0", "?"),
        ("redis://:s3cr3t-pw@[2001:db8::1]:6379/0", "redis://[2001:db8::1]:6379"),
        ("rediss://[2001:db8::1]", "rediss://[2001:db8::1]"),
    ],
)
def test_redis_target_keeps_only_scheme_host_and_port(url, target):
    assert rl._redis_target(url) == target


class _FailingRedis:
    def _fail(self, *args, **kwargs):
        raise ConnectionError("Error 111 connecting to redis.example:6379 password=s3cr3t-pw")

    get = delete = execute = _fail

    def pipeline(self):
        return types.SimpleNamespace(
            incr=lambda *a, **k: None, expire=lambda *a, **k: None, execute=self._fail
        )


def test_a_failing_redis_logs_only_the_error_type(caplog):
    backend = rl.RedisBackend(_FailingRedis())
    with caplog.at_level(logging.WARNING, logger="adminhelper.rate_limit"):
        assert backend.get_count("k") == 0
        assert backend.increment("k", 60) == 1
        backend.reset("k")
    warnings = [
        r
        for r in caplog.records
        if r.name == "adminhelper.rate_limit" and r.levelno == logging.WARNING
    ]
    assert len(warnings) == 3
    assert all("ConnectionError" in r.getMessage() for r in warnings)
    assert all(r.exc_info is None for r in caplog.records)
    assert "s3cr3t-pw" not in caplog.text
    assert "Error 111" not in caplog.text


def _redis_backend():
    import redis

    url = os.environ.get("AH_TEST_REDIS_URL", "redis://localhost:6380/0")
    client = redis.Redis.from_url(url, socket_connect_timeout=1)
    try:
        client.ping()
    except redis.RedisError:
        pytest.skip(f"Redis not reachable at {url}")
    return rl.RedisBackend(client)


@pytest.fixture(params=["memory", "redis"])
def backend(request):
    return InMemoryBackend() if request.param == "memory" else _redis_backend()


@pytest.fixture()
def keys(backend):
    keys = [f"test:refund:{uuid.uuid4()}:{part}" for part in ("ip", "own")]
    yield keys
    for key in keys:
        backend.reset(key)


def _count(backend, key, times, window=60):
    for _ in range(times):
        backend.increment(key, window)


@pytest.mark.parametrize(("total", "own", "left"), [(5, 2, 3), (5, 5, 0), (2, 5, 0), (3, 0, 3)])
def test_refund_takes_one_count_off_the_other(backend, keys, total, own, left):
    ip, spent = keys
    _count(backend, ip, total)
    _count(backend, spent, own)
    backend.refund(ip, spent)
    assert (backend.get_count(ip), backend.get_count(spent)) == (left, 0)
    # Once only: the spent count is gone.
    backend.refund(ip, spent)
    assert backend.get_count(ip) == left


def test_a_refund_without_a_counter_gives_no_credit(backend, keys):
    ip, spent = keys
    _count(backend, spent, 3)
    backend.refund(ip, spent)
    assert backend.increment(ip, 60) == 1


def test_a_refund_keeps_the_window_of_the_counter_in_memory(monkeypatch):
    now = {"t": 1000.0}
    monkeypatch.setattr(rl, "time", types.SimpleNamespace(monotonic=lambda: now["t"]))
    backend = InMemoryBackend()
    _count(backend, "ip", 3)
    now["t"] += 30
    _count(backend, "own", 1)
    backend.refund("ip", "own")
    now["t"] += 29
    assert backend.get_count("ip") == 2
    now["t"] += 1
    assert backend.get_count("ip") == 0


@pytest.mark.parametrize("backend", ["redis"], indirect=True)
def test_a_refund_keeps_the_window_of_the_counter_in_redis(backend, keys):
    ip, spent = keys
    _count(backend, ip, 3, window=1000)
    _count(backend, spent, 1)
    before = backend._client.expiretime(ip)
    backend.refund(ip, spent)
    assert backend.get_count(ip) == 2
    # The absolute time of expiry, so no waiting; -1 would be a key without one.
    assert backend._client.expiretime(ip) == before > 0


def test_refunds_at_once_take_the_count_off_once(backend, keys):
    ip, spent = keys
    _count(backend, ip, 20)
    _count(backend, spent, 2)
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda _: backend.refund(ip, spent), range(8)))
    assert backend.get_count(ip) == 18


def test_a_refund_without_redis_works_on_the_local_counters():
    class _DownClient:
        def __getattr__(self, name):
            raise ConnectionError("Redis down")

    backend = rl.RedisBackend(_DownClient())
    _count(backend, "ip", 3)
    _count(backend, "own", 1)
    backend.refund("ip", "own")
    assert backend.get_count("ip") == 2
