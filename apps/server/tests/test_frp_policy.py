# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""The policy file of frps' plugin (frp/policy.py): the server writes the same file the Go
plugin's fixture holds, leaves out what the plugin could not read, writes it after each
change of tunnels, the FRP config or servers, at startup and every SYNC_INTERVAL seconds,
and a failure to write never fails the request that changed the DB."""

import asyncio
import contextlib
import errno
import json
import logging
import os
import random
import stat
import threading
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import delete
from sqlalchemy import text as sql_text
from sqlalchemy.orm import sessionmaker

import app.main as m
from app.core import config as app_config
from app.core import database, events
from app.modules.frp import docker_manager, policy
from app.modules.frp.models import FrpServerConfig, FrpTunnel
from app.modules.frp.proxy_key import proxy_key, proxy_key_hash
from app.modules.monitoring_proxy import router as monitoring_proxy
from app.modules.notifications import stream_hub
from app.modules.servers import router as servers_router
from app.modules.servers.models import Server
from tests.test_frp_tunnels import _waits_for_the_frp_lock

# The IDs and SECRET_KEY placeholder of the plugin's fixture (frpspolicy/policy_test.go).
SERVER_A = "0f1e2d3c-4b5a-4968-8776-655443322110"
SERVER_B = "7a0e4d2c-1b3f-4a5e-8c6d-9e0f1a2b3c4d"
FIXTURE = (
    Path(__file__).resolve().parents[2]
    / "agent"
    / "internal"
    / "frpspolicy"
    / "testdata"
    / "policy.json"
)


@pytest.fixture(autouse=True)
def _policy_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(app_config, "SECRET_KEY", "secret-key-placeholder")
    monkeypatch.setattr(docker_manager, "FRP_CONFIG_DIR", tmp_path)
    return tmp_path / docker_manager.POLICY_FILE


def _login(client) -> dict:
    r = client.post("/api/auth/login", json={"username": "admin", "password": "adminpass"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _tunnel(tunnel_id: str, server_id: str, tunnel_type: str = "stcp", **over) -> FrpTunnel:
    fields = {
        "id": tunnel_id,
        "server_id": server_id,
        "frp_config_id": "cfg-1",
        "name": tunnel_id,
        "tunnel_type": tunnel_type,
        "protocol": "ssh" if tunnel_type == "stcp" else "web",
        "local_port": 22 if tunnel_type == "stcp" else 443,
        "secret_key": "tunnel-secret-placeholder" if tunnel_type == "stcp" else None,
        "enabled": True,
    }
    fields.update(over)
    return FrpTunnel(**fields)


def _seed(db) -> None:
    db.add(
        FrpServerConfig(
            id="cfg-1",
            name="Default",
            server_addr="frps.example.net",
            bind_port=7000,
            auth_token="frps-token-placeholder",
        )
    )
    db.add(Server(id=SERVER_A, name="server-a"))
    db.add(Server(id=SERVER_B, name="server-b"))
    db.flush()
    db.add_all(
        [
            _tunnel(
                "t-lb",
                SERVER_A,
                "https",
                custom_domains="lb.example",
                extra_config=json.dumps(
                    {
                        "subdomain": "lb",
                        "loadBalancer.group": "web",
                        "loadBalancer.groupKey": "group-key-placeholder",
                    }
                ),
            ),
            _tunnel("t-ssh", SERVER_A),
            _tunnel("t-web", SERVER_A, "https", custom_domains="web.example,www.web.example"),
            _tunnel("t-db", SERVER_B),
        ]
    )
    db.commit()


def _policy(path: Path) -> dict:
    return json.loads(path.read_text())


def test_policy_matches_the_plugin_fixture(db_session):
    # The plugin's tests parse and decide on this file: the server must write exactly it.
    _seed(db_session)
    assert policy.policy_text(db_session) == FIXTURE.read_text()


def test_policy_leaves_out_what_the_plugin_cannot_read(db_session, caplog):
    _seed(db_session)
    db_session.add(Server(id="srv-skipped", name="skipped"))
    db_session.flush()
    db_session.add_all(
        [
            _tunnel("t-no-secret", SERVER_A, secret_key=None),
            _tunnel("t-disabled", SERVER_A, enabled=False),
            _tunnel("t-port", SERVER_A, local_port=0),
            _tunnel("t-plugin", SERVER_A, extra_config=json.dumps({"plugin.type": "http_proxy"})),
            # The API takes an int for any extra_config key; frpc reads subdomain as a string.
            _tunnel(
                "t-int-subdomain", SERVER_A, "https", extra_config=json.dumps({"subdomain": 5})
            ),
            _tunnel("t-only", "srv-skipped", secret_key=None),
        ]
    )
    db_session.commit()

    with caplog.at_level(logging.WARNING, logger="app.modules.frp"):
        servers = policy.build_policy(db_session)["servers"]

    assert sorted(servers) == [SERVER_A, SERVER_B]
    assert sorted(servers[SERVER_A]["proxies"]) == ["t-lb", "t-ssh", "t-web"]
    assert "'t-int-subdomain'" in caplog.text


def test_server_id_with_a_dot_is_left_out(db_session, caplog):
    _seed(db_session)
    db_session.add(Server(id="srv.dot", name="dotted"))
    db_session.flush()
    db_session.add(_tunnel("t-dot", "srv.dot"))
    db_session.commit()

    with caplog.at_level(logging.WARNING, logger="app.modules.frp"):
        servers = policy.build_policy(db_session)["servers"]

    assert sorted(servers) == [SERVER_A, SERVER_B]
    assert "'srv.dot'" in caplog.text


def test_a_domain_of_several_servers_without_one_group_is_left_out(db_session, caplog):
    # frps hands a custom domain without a group to whichever proxy registers first.
    _seed(db_session)
    db_session.add_all(
        [
            _tunnel("t-clash", SERVER_B, "https", custom_domains=" WWW.web.example"),
            _tunnel(
                "t-lb-b",
                SERVER_B,
                "https",
                custom_domains="lb.example",
                extra_config=json.dumps({"loadBalancer.group": "web"}),
            ),
        ]
    )
    db_session.commit()

    with caplog.at_level(logging.WARNING, logger="app.modules.frp"):
        servers = policy.build_policy(db_session)["servers"]
        policy.build_policy(db_session)

    assert sorted(servers[SERVER_A]["proxies"]) == ["t-lb", "t-ssh"]
    assert sorted(servers[SERVER_B]["proxies"]) == ["t-db", "t-lb-b"]
    assert caplog.text.count("'www.web.example'") == 1
    assert "lb.example" not in caplog.text
    assert policy.domain_conflicts(db_session) == {
        "www.web.example": {(SERVER_A, "t-web"), (SERVER_B, "t-clash")}
    }


def test_a_domain_with_one_group_on_only_some_servers_is_left_out(db_session):
    _seed(db_session)
    db_session.add(_tunnel("t-lb-b", SERVER_B, "https", custom_domains="lb.example"))
    db_session.commit()

    servers = policy.build_policy(db_session)["servers"]

    assert "t-lb" not in servers[SERVER_A]["proxies"]
    assert sorted(servers[SERVER_B]["proxies"]) == ["t-db"]


def test_the_policy_holds_the_hash_of_each_servers_key_generation(db_session):
    # Raising one server's generation (R-1316) replaces its hash alone; its proxies stay.
    _seed(db_session)
    before = policy.build_policy(db_session)["servers"]
    assert before[SERVER_A]["keyHash"] == proxy_key_hash(SERVER_A, 0)
    db_session.get(Server, SERVER_A).frp_key_generation = 3
    db_session.commit()

    after = policy.build_policy(db_session)["servers"]

    assert after[SERVER_A]["keyHash"] == proxy_key_hash(SERVER_A, 3)
    assert after[SERVER_A]["proxies"] == before[SERVER_A]["proxies"]
    assert after[SERVER_B] == before[SERVER_B]


def test_a_server_left_without_proxies_leaves_the_policy(db_session):
    _seed(db_session)
    db_session.add(Server(id="srv-c", name="server-c"))
    db_session.flush()
    db_session.add(_tunnel("t-c", "srv-c", "https", custom_domains="web.example"))
    db_session.commit()

    assert sorted(policy.build_policy(db_session)["servers"]) == [SERVER_A, SERVER_B]


def test_a_subdomain_counts_as_the_name_frps_builds_from_it(db_session, caplog):
    # frps routes subdomain + "." + subDomainHost to the proxy (BaseProxy.buildDomains); the
    # seed's t-lb carries subdomain "lb" in group "web".
    _seed(db_session)
    db_session.add_all(
        [
            _tunnel("t-sub", SERVER_B, "https", extra_config=json.dumps({"subdomain": "LB"})),
            _tunnel("t-name", SERVER_B, "https", custom_domains="db.apps.example"),
            _tunnel("t-sub-a", SERVER_A, "https", extra_config=json.dumps({"subdomain": "db"})),
        ]
    )
    db_session.commit()
    # Without a subdomain host frps builds no name from a subdomain.
    assert policy.domain_conflicts(db_session) == {}

    db_session.get(FrpServerConfig, "cfg-1").subdomain_host = " Apps.Example "
    db_session.commit()
    with caplog.at_level(logging.WARNING, logger="app.modules.frp"):
        servers = policy.build_policy(db_session)["servers"]

    assert policy.domain_conflicts(db_session) == {
        "lb.apps.example": {(SERVER_A, "t-lb"), (SERVER_B, "t-sub")},
        "db.apps.example": {(SERVER_A, "t-sub-a"), (SERVER_B, "t-name")},
    }
    assert sorted(servers[SERVER_A]["proxies"]) == ["t-ssh", "t-web"]
    assert sorted(servers[SERVER_B]["proxies"]) == ["t-db"]
    assert "'lb.apps.example'" in caplog.text and "'db.apps.example'" in caplog.text


def test_a_wildcard_conflicts_with_every_name_below_it_even_in_one_group(db_session):
    # frps routes a name to "*.example" when no exact proxy for it is up (getByRoute).
    _seed(db_session)
    db_session.add(
        _tunnel(
            "t-wild",
            SERVER_B,
            "https",
            custom_domains="*.example",
            extra_config=json.dumps({"loadBalancer.group": "web"}),
        )
    )
    db_session.commit()

    conflicts = policy.domain_conflicts(db_session)
    servers = policy.build_policy(db_session)["servers"]

    assert set(conflicts) == {"*.example", "lb.example", "web.example", "www.web.example"}
    assert conflicts["*.example"] == {(SERVER_A, "t-lb"), (SERVER_A, "t-web"), (SERVER_B, "t-wild")}
    assert sorted(servers[SERVER_A]["proxies"]) == ["t-ssh"]
    assert sorted(servers[SERVER_B]["proxies"]) == ["t-db"]


def test_a_catch_all_conflicts_with_every_name_of_another_server(db_session):
    _seed(db_session)
    db_session.add(_tunnel("t-all", SERVER_B, "https", custom_domains="*"))
    db_session.commit()

    assert policy.domain_conflicts(db_session)["*"] == {
        (SERVER_A, "t-lb"),
        (SERVER_A, "t-web"),
        (SERVER_B, "t-all"),
    }


def test_a_wildcard_does_not_cover_its_own_base_name(db_session):
    _seed(db_session)
    db_session.add(_tunnel("t-wild", SERVER_B, "https", custom_domains="*.web.example"))
    db_session.commit()

    # web.example stays; www.web.example is below the wildcard.
    assert set(policy.domain_conflicts(db_session)) == {"*.web.example", "www.web.example"}


def test_a_wildcard_conflicts_with_a_name_below_it_in_the_same_group(db_session):
    # A three-label name is one frps does route to "*.web.example" (getByRoute).
    _seed(db_session)
    group = json.dumps({"loadBalancer.group": "shop"})
    db_session.add_all(
        [
            _tunnel(
                "t-www", SERVER_A, "https", custom_domains="www.web.example", extra_config=group
            ),
            _tunnel(
                "t-wild", SERVER_B, "https", custom_domains="*.web.example", extra_config=group
            ),
        ]
    )
    db_session.commit()

    assert policy.domain_conflicts(db_session)["*.web.example"] == {
        (SERVER_A, "t-www"),
        (SERVER_A, "t-web"),
        (SERVER_B, "t-wild"),
    }


def _reference_conflicts(servers: dict, subdomain_host: str) -> dict[str, set[tuple[str, str]]]:
    """_conflicts as it was before R-2129, pair by pair: the indexed one must agree with it."""
    carriers = [
        (name, server_id, proxy_name, proxy["group"])
        for server_id, entry in servers.items()
        for proxy_name, proxy in entry["proxies"].items()
        if proxy["type"] == "https"
        for name in policy._hostnames(proxy, subdomain_host)
    ]
    conflicts: dict[str, set[tuple[str, str]]] = defaultdict(set)
    for i, (name, server_id, proxy_name, group) in enumerate(carriers):
        for other, other_server, other_proxy, other_group in carriers[i + 1 :]:
            if server_id == other_server:
                continue
            if not (policy._covers(name, other) or policy._covers(other, name)):
                continue
            if name == other and group and group == other_group:
                continue
            for conflict in (name, other):
                conflicts[conflict] |= {(server_id, proxy_name), (other_server, other_proxy)}
    return dict(conflicts)


def _https(domains: list[str], subdomain: str = "", group: str = "", kind: str = "https") -> dict:
    return {"type": kind, "customDomains": domains, "subdomain": subdomain, "group": group}


_NAMES = [
    "*",
    "*.",
    "*.example.net",
    "*.a.example.net",
    "*.example.com",
    "example.net",
    "a.example.net",
    "b.a.example.net",
    "A.Example.net ",
    "example.com",
    "x.example.com",
    "net",
    ".example.net",
    "web.example.",
]


def _random_servers(rng: random.Random) -> tuple[dict, str]:
    servers: dict = {}
    for n in range(rng.randrange(1, 9)):
        proxy = _https(
            rng.sample(_NAMES, rng.randrange(0, 3)),
            subdomain=rng.choice(["", "", "a", "x", "*"]),
            group=rng.choice(["", "", "g1", "g2"]),
            kind=rng.choice(["https", "https", "https", "stcp"]),
        )
        entry = servers.setdefault(f"srv-{rng.randrange(4)}", {"proxies": {}})
        entry["proxies"][f"p-{n}"] = proxy
    return servers, rng.choice(["", "example.net", "example.com"])


def test_the_indexed_conflicts_agree_with_the_pairwise_ones():
    # R-2129: the same result as before, on hand-made overlaps and on random sets of names,
    # wildcards, subdomains and groups (fixed seed).
    fixed = [
        ({"s1": {"proxies": {"p": _https(["*"])}}, "s2": {"proxies": {"q": _https(["a.b"])}}}, ""),
        (
            {
                "s1": {"proxies": {"p": _https(["w.example"], group="g")}},
                "s2": {"proxies": {"q": _https(["w.example"], group="g")}},
                "s3": {"proxies": {"r": _https(["*.example"], group="g")}},
            },
            "",
        ),
        (
            {
                "s1": {"proxies": {"p": _https([], subdomain="a")}},
                "s2": {"proxies": {"q": _https(["a.h"])}},
            },
            "h",
        ),
        (
            {
                "s1": {"proxies": {"p": _https(["*.h", "h"])}},
                "s2": {"proxies": {"q": _https(["h"])}},
            },
            "",
        ),
        ({"s1": {"proxies": {"p": _https(["x.h"]), "q": _https(["*.h"])}}}, ""),
    ]
    rng = random.Random(2129)
    cases = fixed + [_random_servers(rng) for _ in range(400)]
    assert sum(bool(_reference_conflicts(*case)) for case in cases) > 100
    for servers, subdomain_host in cases:
        assert policy._conflicts(servers, subdomain_host) == _reference_conflicts(
            servers, subdomain_host
        ), (servers, subdomain_host)


def test_the_conflicts_of_2000_hostnames_take_no_quadratic_time():
    # Against the pairwise reference on the same data, in CPU time: the indexed check takes about a
    # hundredth of it on any machine, where a wall-clock limit failed on a slow runner (R-2526).
    rng = random.Random(2000)
    servers: dict = {}
    for n in range(2000):
        name = f"h{n}.d{rng.randrange(40)}.example.net"
        entry = servers.setdefault(f"srv-{n % 50}", {"proxies": {}})
        entry["proxies"][f"p-{n}"] = _https([name])
    servers["srv-wild"] = {"proxies": {"w": _https(["*.d7.example.net"])}}

    start = time.process_time()
    reference = _reference_conflicts(servers, "")
    pairwise = time.process_time() - start
    elapsed = []
    for _ in range(3):
        start = time.process_time()
        conflicts = policy._conflicts(servers, "")
        elapsed.append(time.process_time() - start)

    assert "*.d7.example.net" in conflicts
    assert conflicts == reference
    assert min(elapsed) < pairwise / 10, (min(elapsed), pairwise)


def test_a_tunnel_route_reads_the_policy_inputs_again_after_its_commit(
    test_client, db_session, admin_user, monkeypatch
):
    # R-2476: the conflict check reads before the commit, sync_policy after it: what the check
    # read may be older than another request's commit.
    _seed(db_session)
    h = _login(test_client)
    reads = []
    servers = policy._servers
    monkeypatch.setattr(policy, "_servers", lambda db: reads.append(1) or servers(db))
    body = {
        "server_id": SERVER_B,
        "frp_config_id": "cfg-1",
        "name": "web-b",
        "tunnel_type": "https",
        "protocol": "web",
        "local_port": 8443,
        "custom_domains": "b.example",
    }

    created = test_client.post("/api/frp/tunnels", json=body, headers=h)
    assert created.status_code == 201, created.text
    assert len(reads) == 2
    updated = test_client.put(
        f"/api/frp/tunnels/{created.json()['id']}", json={"custom_domains": "c.example"}, headers=h
    )
    assert updated.status_code == 200, updated.text
    assert len(reads) == 4
    assert policy.build_policy(db_session) == json.loads(
        (docker_manager.FRP_CONFIG_DIR / docker_manager.POLICY_FILE).read_text()
    )


def test_a_subdomain_on_an_stcp_tunnel_is_no_hostname(db_session):
    # frps builds hostnames for HTTP(S) proxies only (BaseProxy.buildDomains in https.go).
    _seed(db_session)
    db_session.get(FrpServerConfig, "cfg-1").subdomain_host = "example"
    db_session.add(_tunnel("t-stcp", SERVER_B, extra_config=json.dumps({"subdomain": "lb"})))
    db_session.commit()

    assert policy.domain_conflicts(db_session) == {}
    servers = policy.build_policy(db_session)["servers"]
    assert sorted(servers[SERVER_A]["proxies"]) == ["t-lb", "t-ssh", "t-web"]
    assert sorted(servers[SERVER_B]["proxies"]) == ["t-db", "t-stcp"]


def test_without_frp_config_the_policy_admits_nothing(db_session):
    assert policy.build_policy(db_session) == {"servers": {}, "version": 2}


def test_policy_file_is_0644_without_any_key(db_session, _policy_dir):
    _seed(db_session)
    policy.sync_policy(db_session)

    text = _policy_dir.read_text()
    assert text == FIXTURE.read_text()
    assert stat.S_IMODE(os.lstat(_policy_dir).st_mode) == 0o644
    assert proxy_key(SERVER_A, 0) not in text and proxy_key(SERVER_B, 0) not in text
    assert "tunnel-secret-placeholder" not in text and "frps-token-placeholder" not in text


def test_same_policy_is_not_written_again(_policy_dir):
    text = json.dumps({"servers": {}, "version": 1}) + "\n"
    assert docker_manager.write_frps_policy(text) is True
    inode = os.lstat(_policy_dir).st_ino

    assert docker_manager.write_frps_policy(text) is False
    assert os.lstat(_policy_dir).st_ino == inode

    # A changed mode, a changed content and a symlink are each put right.
    os.chmod(_policy_dir, 0o600)
    assert docker_manager.write_frps_policy(text) is True
    assert stat.S_IMODE(os.lstat(_policy_dir).st_mode) == 0o644
    _policy_dir.write_text(text.replace("1", "2"))
    assert docker_manager.write_frps_policy(text) is True
    assert _policy_dir.read_text() == text
    target = _policy_dir.with_name("elsewhere.json")
    target.write_text(text)
    os.chmod(target, 0o644)
    _policy_dir.unlink()
    _policy_dir.symlink_to(target)
    assert docker_manager.write_frps_policy(text) is True
    assert stat.S_ISREG(os.lstat(_policy_dir).st_mode)


def test_tunnel_routes_write_the_policy(test_client, db_session, admin_user, _policy_dir):
    _seed(db_session)
    h = _login(test_client)
    body = {
        "server_id": SERVER_B,
        "frp_config_id": "cfg-1",
        "name": "web-b",
        "tunnel_type": "https",
        "protocol": "web",
        "local_port": 8443,
        "custom_domains": "b.example",
    }

    created = test_client.post("/api/frp/tunnels", json=body, headers=h)
    assert created.status_code == 201, created.text
    tunnel_id = created.json()["id"]
    proxies = _policy(_policy_dir)["servers"][SERVER_B]["proxies"]
    assert proxies[tunnel_id]["customDomains"] == ["b.example"]

    updated = test_client.put(
        f"/api/frp/tunnels/{tunnel_id}", json={"custom_domains": "c.example"}, headers=h
    )
    assert updated.status_code == 200, updated.text
    proxies = _policy(_policy_dir)["servers"][SERVER_B]["proxies"]
    assert proxies[tunnel_id]["customDomains"] == ["c.example"]

    deleted = test_client.delete(f"/api/frp/tunnels/{tunnel_id}", headers=h)
    assert deleted.status_code == 204, deleted.text
    assert sorted(_policy(_policy_dir)["servers"][SERVER_B]["proxies"]) == ["t-db"]


def test_config_routes_write_the_policy(test_client, db_session, admin_user, _policy_dir):
    _seed(db_session)
    h = _login(test_client)

    r = test_client.put("/api/frp/server-config/cfg-1", json={"name": "Renamed"}, headers=h)
    assert r.status_code == 200, r.text
    # The admin of the login has access to every server, so it stands in allowUsers.
    expected = FIXTURE.read_text().replace('"ops-admin"', '"admin"')
    assert _policy_dir.read_text() == expected

    # Without the route, so the file still holds the tunnels: only the delete's own write
    # empties it.
    db_session.query(FrpTunnel).delete()
    db_session.commit()
    r = test_client.delete("/api/frp/server-config/cfg-1", headers=h)
    assert r.status_code == 204, r.text
    assert _policy(_policy_dir) == {"servers": {}, "version": 2}


def _allow_users(path: Path, server_id: str, tunnel_id: str) -> list[str]:
    return _policy(path)["servers"][server_id]["proxies"][tunnel_id]["allowUsers"]


def test_user_routes_write_the_policy(test_client, db_session, admin_user, _policy_dir):
    # allowUsers holds the admins and the users assigned to the server (get_allow_users).
    _seed(db_session)
    h = _login(test_client)
    body = {"username": "viewer", "password": "viewerpass1", "server_ids": [SERVER_B]}

    created = test_client.post("/api/users", json=body, headers=h)
    assert created.status_code == 201, created.text
    user_id = created.json()["id"]
    assert _allow_users(_policy_dir, SERVER_A, "t-ssh") == ["admin"]
    assert _allow_users(_policy_dir, SERVER_B, "t-db") == ["admin", "viewer"]

    moved = test_client.put(f"/api/users/{user_id}", json={"server_ids": [SERVER_A]}, headers=h)
    assert moved.status_code == 200, moved.text
    assert _allow_users(_policy_dir, SERVER_A, "t-ssh") == ["admin", "viewer"]
    assert _allow_users(_policy_dir, SERVER_B, "t-db") == ["admin"]

    promoted = test_client.put(
        f"/api/users/{user_id}", json={"is_admin": True, "server_ids": []}, headers=h
    )
    assert promoted.status_code == 200, promoted.text
    assert _allow_users(_policy_dir, SERVER_B, "t-db") == ["admin", "viewer"]

    deleted = test_client.delete(f"/api/users/{user_id}", headers=h)
    assert deleted.status_code == 204, deleted.text
    assert _allow_users(_policy_dir, SERVER_A, "t-ssh") == ["admin"]
    assert _allow_users(_policy_dir, SERVER_B, "t-db") == ["admin"]
    # An https proxy has no allowed users and no secret key.
    web = _policy(_policy_dir)["servers"][SERVER_A]["proxies"]["t-web"]
    assert (web["allowUsers"], web["skHash"]) == ([], "")


def test_the_last_of_two_syncs_writes_the_newest_state(pg_engine, monkeypatch, _policy_dir):
    # R-2476: a sync that read before another request's commit must not write after that
    # request's sync. Rows written here are removed at the end.
    new_session = sessionmaker(bind=pg_engine)
    read, go = threading.Event(), threading.Event()
    write = policy.write_frps_policy

    def _held_once(text):
        if not read.is_set():
            read.set()
            assert go.wait(60)
        return write(text)

    monkeypatch.setattr(policy, "write_frps_policy", _held_once)

    def _sync():
        with new_session() as db:
            return policy.sync_policy(db)

    ex = ThreadPoolExecutor(max_workers=2)
    try:
        with new_session() as setup:
            _seed(setup)
        first = ex.submit(_sync)
        assert read.wait(30)
        with new_session() as change:
            change.delete(change.get(FrpTunnel, "t-ssh"))
            change.commit()
        second = ex.submit(_sync)
        waited = _waits_for_the_frp_lock(pg_engine, timeout=30)
        go.set()
        assert first.result(60) and second.result(60)
        assert sorted(_policy(_policy_dir)["servers"][SERVER_A]["proxies"]) == ["t-lb", "t-web"]
        assert waited, "the second sync must wait for the first"
    finally:
        go.set()
        ex.shutdown(wait=True)
        with pg_engine.begin() as conn:
            conn.execute(delete(FrpTunnel).where(FrpTunnel.frp_config_id == "cfg-1"))
            conn.execute(delete(FrpServerConfig).where(FrpServerConfig.id == "cfg-1"))
            conn.execute(delete(Server).where(Server.id.in_([SERVER_A, SERVER_B])))


def test_a_sync_reads_past_what_its_session_holds(pg_engine, monkeypatch, _policy_dir):
    # A route refreshes its row before it syncs; a commit since then counts, and the session
    # holds no transaction (and with it no lock) afterwards.
    new_session = sessionmaker(bind=pg_engine)
    try:
        with new_session() as setup:
            _seed(setup)
        with new_session() as db:
            held = db.get(FrpTunnel, "t-ssh")  # the session itself holds rows only weakly
            assert held.enabled
            with new_session() as change:
                change.get(FrpTunnel, "t-ssh").enabled = False
                change.commit()
            assert policy.sync_policy(db)
            assert not db.in_transaction()
        assert sorted(_policy(_policy_dir)["servers"][SERVER_A]["proxies"]) == ["t-lb", "t-web"]
    finally:
        with pg_engine.begin() as conn:
            conn.execute(delete(FrpTunnel).where(FrpTunnel.frp_config_id == "cfg-1"))
            conn.execute(delete(FrpServerConfig).where(FrpServerConfig.id == "cfg-1"))
            conn.execute(delete(Server).where(Server.id.in_([SERVER_A, SERVER_B])))


def test_a_sync_that_loses_its_connection_fails_without_raising(
    pg_engine, monkeypatch, _policy_dir, caplog
):
    # The caller has committed: an error here must not turn its answer into a 500.
    def _lose_connection(_text):
        pid = db.connection().connection.dbapi_connection.info.backend_pid
        with pg_engine.connect() as other:
            other.execute(sql_text("SELECT pg_terminate_backend(:pid)"), {"pid": pid})

    monkeypatch.setattr(policy, "write_frps_policy", _lose_connection)
    with sessionmaker(bind=pg_engine)() as db:
        assert policy.sync_policy(db) is False
    assert "frps policy not written (OperationalError)" in caplog.text


def test_server_delete_writes_the_policy(
    test_client, db_session, admin_user, _policy_dir, monkeypatch
):
    _seed(db_session)
    policy.sync_policy(db_session)
    monkeypatch.setattr(
        servers_router, "monitoring_request", lambda *a, **k: SimpleNamespace(status_code=204)
    )

    r = test_client.delete(f"/api/servers/{SERVER_B}", headers=_login(test_client))

    assert r.status_code == 204, r.text
    assert sorted(_policy(_policy_dir)["servers"]) == [SERVER_A]


def test_failed_write_keeps_the_request_and_logs_the_type_alone(
    test_client, db_session, admin_user, monkeypatch, caplog
):
    _seed(db_session)
    h = _login(test_client)

    def _refuse(_text):
        raise PermissionError("postgresql://user:db-password-placeholder@db/adminhelper")

    monkeypatch.setattr(policy, "write_frps_policy", _refuse)
    with caplog.at_level(logging.ERROR, logger="app.modules.frp.policy"):
        r = test_client.delete("/api/frp/tunnels/t-ssh", headers=h)

    assert r.status_code == 204, r.text
    assert db_session.get(FrpTunnel, "t-ssh") is None
    assert "frps policy not written (PermissionError)" in caplog.text
    assert "db-password-placeholder" not in caplog.text


def _own_sessions(db_session):
    # Sessions on the test's connection: they see its rows and leave its transaction alone.
    return sessionmaker(bind=db_session.connection(), autoflush=False)


@pytest.fixture()
def _round_engine(monkeypatch, pg_engine):
    # The round lock of keep_policy_current is taken on the app engine, which tests may not use
    # (conftest._no_app_engine); this engine reaches the same test database.
    monkeypatch.setattr(database, "engine", pg_engine)
    return pg_engine


async def _until(condition, rounds: int = 3000) -> bool:
    for _ in range(rounds):
        if condition():
            return True
        await asyncio.sleep(0.01)
    return False


def test_periodic_sync_puts_back_a_removed_or_changed_file(
    db_session, monkeypatch, caplog, _policy_dir, _round_engine
):
    _seed(db_session)
    sessions = _own_sessions(db_session)
    calls = []

    def _session():
        calls.append(None)
        if len(calls) == 1:
            raise RuntimeError("postgresql://user:db-password-placeholder@db/adminhelper")
        return sessions()

    monkeypatch.setattr(policy, "SYNC_INTERVAL", 0)
    monkeypatch.setattr(database, "SessionLocal", _session)
    expected = FIXTURE.read_text()

    async def _run():
        task = asyncio.create_task(policy.keep_policy_current())
        try:
            # The first round fails; the loop goes on and writes the file.
            assert await _until(lambda: _policy_dir.exists())
            _policy_dir.write_text("{}\n")
            assert await _until(lambda: _policy_dir.read_text() == expected)
            _policy_dir.unlink()
            assert await _until(lambda: _policy_dir.exists())
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    with caplog.at_level(logging.ERROR, logger="app.modules.frp.policy"):
        asyncio.run(_run())

    assert _policy_dir.read_text() == expected
    assert "frps policy sync failed (RuntimeError)" in caplog.text
    assert "db-password-placeholder" not in caplog.text


def test_startup_writes_the_policy(db_session, monkeypatch, _policy_dir):
    _seed(db_session)
    monkeypatch.setattr(m, "SessionLocal", _own_sessions(db_session))
    monkeypatch.setattr(m, "_ensure_admin", lambda _db: None)
    for step in ("check_frps_server_configs", "ensure_frps_config"):
        monkeypatch.setattr(m.frp_startup_checks, step, lambda _db: None)

    m._run_startup_tasks()

    assert _policy_dir.read_text() == FIXTURE.read_text()


def test_lifespan_starts_and_cancels_the_periodic_sync(test_client, monkeypatch):
    seen = []

    async def _keep():
        seen.append("started")
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            seen.append("cancelled")
            raise

    async def _noop(*_a, **_k):
        return None

    monkeypatch.setattr(m, "_run_startup_tasks", lambda: None)
    monkeypatch.setattr(m.frp_policy, "keep_policy_current", _keep)
    monkeypatch.setattr(events, "fire_event", lambda *a, **k: None)
    monkeypatch.setattr(stream_hub, "start", _noop)
    monkeypatch.setattr(stream_hub, "stop", _noop)
    monkeypatch.setattr(monitoring_proxy, "_client", httpx.AsyncClient(timeout=30))

    with test_client:
        pass

    assert seen == ["started", "cancelled"]


def test_a_failed_frps_toml_write_is_caught_up_next_round(
    db_session, monkeypatch, caplog, _policy_dir, _round_engine
):
    # R-2127: a write that failed (after a commit, or in a round) comes back in a later round.
    _seed(db_session)
    monkeypatch.setattr(database, "SessionLocal", _own_sessions(db_session))
    monkeypatch.setattr(policy, "SYNC_INTERVAL", 0)
    frps_toml = _policy_dir.parent / "frps.toml"
    real = docker_manager.write_frps_config
    calls = []

    def _write(config, **kwargs):
        calls.append(None)
        if len(calls) == 1:
            raise OSError(errno.ENOSPC, "No space left on device")
        return real(config, **kwargs)

    monkeypatch.setattr(docker_manager, "write_frps_config", _write)

    async def _run():
        task = asyncio.create_task(policy.keep_policy_current())
        try:
            assert await _until(frps_toml.exists)
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    with caplog.at_level(logging.ERROR, logger="app.modules.frp.policy"):
        asyncio.run(_run())

    assert len(calls) == 2
    assert "frps.toml not synced (OSError)" in caplog.text


def test_a_worker_without_the_round_lock_builds_nothing(
    db_session, monkeypatch, _round_engine, _policy_dir
):
    # R-2129: one worker does the rounds; the lock is taken here on a connection of its own,
    # as by another worker. Released, this worker takes the rounds over.
    _seed(db_session)
    sessions = _own_sessions(db_session)
    opened = []

    def _session():
        opened.append(None)
        return sessions()

    monkeypatch.setattr(database, "SessionLocal", _session)
    monkeypatch.setattr(policy, "SYNC_INTERVAL", 0)
    other = _round_engine.connect()
    try:
        assert other.execute(sql_text(policy._ROUND_LOCK_SQL)).scalar() is True
        other.commit()

        async def _run():
            task = asyncio.create_task(policy.keep_policy_current())
            try:
                # A fixed span on purpose: it watches for something that must not happen.
                await asyncio.sleep(0.5)
                assert opened == []
                assert not _policy_dir.exists()
                # Invalidated, the connection's session ends and with it the lock; closed
                # alone, it would go back to the pool still holding it.
                other.invalidate()
                other.close()
                assert await _until(_policy_dir.exists)
            finally:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task

        asyncio.run(_run())
    finally:
        if not other.closed:
            other.invalidate()
            other.close()
