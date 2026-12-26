# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Admin router agent-key regeneration (6.57): POST regenerates — the old key is deleted and a fresh
raw key is returned exactly once, while the DB only ever holds the hash. A slip could leave two live
keys or fail to return/rotate the raw key. Untested until now."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.core.auth import require_internal
from app.core.database import get_db
from app.models import MonitorAgentKey


@pytest.fixture()
def client(monkeypatch, db_engine):
    from app.main import app

    factory = sessionmaker(bind=db_engine, autoflush=False)

    def override_get_db():
        db = factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[require_internal] = lambda: None
    yield TestClient(app), factory
    app.dependency_overrides.clear()


def test_agent_key_regeneration_returns_a_new_raw_key_once(client):
    c, factory = client
    r1 = c.post("/agent-keys/srv-1")
    assert r1.status_code == 200, r1.text
    key1 = r1.json()["apiKey"]
    assert key1

    # Regenerate: the old key is replaced and a NEW raw key is returned.
    r2 = c.post("/agent-keys/srv-1")
    assert r2.status_code == 200, r2.text
    key2 = r2.json()["apiKey"]
    assert key2 and key2 != key1, "regeneration must return a fresh raw key"

    with factory() as db:
        rows = db.query(MonitorAgentKey).filter(MonitorAgentKey.server_id == "srv-1").all()
        assert len(rows) == 1, "old key must be replaced, not accumulated"
        assert rows[0].hashed_key != key2, "DB stores only the hash, never the raw key"


def test_two_key_requests_at_once_end_with_one_working_key(client, db_engine, monkeypatch):
    """Both find no key, both insert: the unique server_id refuses one. That call takes
    the other's key away and answers with its own, not a 500 (R-2137)."""
    import threading
    from concurrent.futures import ThreadPoolExecutor

    from app.routers import admin as admin_router

    if db_engine.dialect.name != "postgresql":
        pytest.skip("two parallel transactions need Postgres")
    c, factory = client
    c = TestClient(c.app, raise_server_exceptions=False)
    barrier = threading.Barrier(2)
    real = admin_router.secrets

    class _Meet:
        # Between the delete and the insert: each waits for the other once. With the lock the
        # second request comes only after the first, so the two seconds running out is the
        # normal case; the checks below are what counts.
        @staticmethod
        def token_urlsafe(n):
            try:
                barrier.wait(timeout=2)
            except threading.BrokenBarrierError:
                pass
            return real.token_urlsafe(n)

    monkeypatch.setattr(admin_router, "secrets", _Meet)

    with ThreadPoolExecutor(2) as pool:
        answers = [f.result() for f in [pool.submit(c.post, "/agent-keys/srv-1") for _ in "ab"]]

    assert [r.status_code for r in answers] == [200, 200], [r.text for r in answers]
    with factory() as db:
        keys = db.query(MonitorAgentKey).filter_by(server_id="srv-1").all()
    assert len(keys) == 1
    hashes = [MonitorAgentKey.hash_key(r.json()["apiKey"]) for r in answers]
    assert hashes.count(keys[0].hashed_key) == 1
