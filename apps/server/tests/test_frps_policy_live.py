# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""frps admits a proxy only as the policy file the server writes allows it (frp/policy.py and
the plugin frps-policy, apps/agent/internal/frpspolicy): a real frpc of the frp version the
stack pins registers against the frps image as compose runs it, with the policy and the
frpc.toml of the server's generators.

A host's own stcp and https proxy, as the generator writes them, come up. Refused are a proxy
without a key or with a wrong one, the tunnel of another host under the own user, the user of
another host with the own key, a domain the tunnel does not have, a tcp proxy with a remotePort,
a group the tunnel does not have, other allowed users and another secret key; a login naming the
run id of a connected host does not replace its control; without the policy file no proxy comes
up. Each refusal is the plugin's, for its reason. frps' dashboard shows an
admitted proxy without the host's key. A tunnel taken out of the policy takes no new user
connection, while its proxy stays registered.

frpc runs in the network namespace of the frps container, which has no other network, and
reaches frps on 127.0.0.1. The tests skip when Docker, a pinned base image of frps or the frpc
image is not at hand."""

import contextlib
import hashlib
import json
import re
import socket
import ssl
import struct
import subprocess
import time
import uuid
from datetime import UTC, datetime, timedelta
from ipaddress import IPv4Address
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.x509.oid import NameOID

from app.modules.frp import docker_manager, policy
from app.modules.frp._helpers import frpc_sync_inputs
from app.modules.frp.config_generator import (
    _AGENT_IDENTITY_DIR,
    generate_frpc_toml,
    generate_frps_toml,
    generate_visitor_toml,
)
from app.modules.frp.models import FrpServerConfig, FrpTunnel
from app.modules.frp.proxy_key import PROXY_KEY_META, proxy_key
from app.modules.servers.models import Server

from .frps_box import (
    STARTED_SUCCESSFULLY,
    TOKEN,
    WAIT,
    Container,
    _bases,
    _built_frps_image,
    _container,
    _key,
    _key_pem,
)

# The frpc of the frp version the frps image builds on (test_frpc_is_the_version_of_frps). On
# one line: the CI job of the server pulls it from here.
FRPC_IMAGE = "snowdreamtech/frpc:0.72.0-alpine@sha256:ade64d3a367d68634131515dd7de88e125a9ae78f4f6af7641589a46f7f913b9"
SERVER_A = "3c9d0f1e-2a4b-4c5d-8e6f-7a8b9c0d1e2f"
SERVER_B = "9e8d7c6b-5a49-4382-9170-6f5e4d3c2b1a"
CONFIG = {
    "id": "cfg-1",
    "name": "Default",
    "server_addr": "127.0.0.1",
    "bind_port": 7000,
    "auth_token": TOKEN,
    "vhost_https_port": 8443,
    "dashboard_port": 7500,
    "dashboard_user": "dashboard-user",
    "dashboard_password": "dashboard-password-placeholder",
}
# The reason the plugin gives for a proxy it admits: none.
ADMITTED = ""


def test_frpc_is_the_version_of_frps():
    version = re.compile(r"^snowdreamtech/(frp[sc]):(\d+\.\d+\.\d+)-alpine@sha256:[0-9a-f]{64}$")
    frps = version.match(_bases()[-1])
    frpc = version.match(FRPC_IMAGE)
    assert frps and frpc
    assert (frps[1], frpc[1], frpc[2]) == ("frps", "frpc", frps[2])


def _cert(key, name: str, issuer_key, issuer: str, *, ca: bool, ip: str | None = None) -> bytes:
    now = datetime.now(UTC)
    builder = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)]))
        .issuer_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, issuer)]))
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=30))
        .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
    )
    if ip is not None:
        # frpc checks the certificate of frps against serverAddr.
        builder = builder.add_extension(
            x509.SubjectAlternativeName([x509.IPAddress(IPv4Address(ip))]), critical=False
        )
    return builder.sign(issuer_key, hashes.SHA256()).public_bytes(serialization.Encoding.PEM)


@pytest.fixture(scope="module")
def pki() -> dict[str, bytes]:
    """One CA for frps and the agents, as the CA issuer has it."""
    ca_key, frps_key, agent_key = _key(), _key(), _key()
    ca = _cert(ca_key, "test ca", ca_key, "test ca", ca=True)
    return {
        "ca.crt": ca,
        "frps.crt": _cert(frps_key, "frps", ca_key, "test ca", ca=False, ip="127.0.0.1"),
        "frps.key": _key_pem(frps_key),
        "agent.crt": _cert(agent_key, "agent", ca_key, "test ca", ca=False),
        "agent.key": _key_pem(agent_key),
    }


@pytest.fixture(scope="module")
def frps_image():
    yield from _built_frps_image()


@pytest.fixture(scope="module")
def docker(frps_image) -> str:
    docker, _ = frps_image
    if subprocess.run([docker, "image", "inspect", FRPC_IMAGE], capture_output=True).returncode:
        pytest.skip(f"{FRPC_IMAGE} not present locally")
    return docker


@pytest.fixture(scope="module")
def frps(tmp_path_factory, frps_image, docker, pki):
    """frps from the image, on the generator's frps.toml, until the end of the module."""
    toml = generate_frps_toml(FrpServerConfig(**CONFIG))
    root = tmp_path_factory.mktemp("frps")
    with _container(frps_image, root, pki, toml) as box:
        box.wait_until(
            lambda: STARTED_SUCCESSFULLY in box.logs() and box.read().state == "running",
            "frps up",
        )
        yield box


def _tunnel(tunnel_id: str, server_id: str, tunnel_type: str, **over) -> FrpTunnel:
    fields = {
        "id": tunnel_id,
        "server_id": server_id,
        "frp_config_id": CONFIG["id"],
        "name": tunnel_id,
        "tunnel_type": tunnel_type,
        "protocol": "ssh" if tunnel_type == "stcp" else "web",
        "local_port": 22 if tunnel_type == "stcp" else 443,
        "secret_key": "stcp-secret-placeholder" if tunnel_type == "stcp" else None,
        "enabled": True,
    }
    fields.update(over)
    return FrpTunnel(**fields)


@pytest.fixture()
def frpc_toml(db_session, frps, monkeypatch) -> str:
    """Host A's frpc.toml as the sync hands it out; the policy for A and B is in place."""
    db_session.add(FrpServerConfig(**CONFIG))
    db_session.add_all([Server(id=SERVER_A, name="server-a"), Server(id=SERVER_B, name="server-b")])
    db_session.flush()
    db_session.add_all(
        [
            _tunnel("t-ssh", SERVER_A, "stcp"),
            _tunnel("t-web", SERVER_A, "https", custom_domains="web.example"),
            _tunnel("t-db", SERVER_B, "stcp"),
        ]
    )
    db_session.commit()
    monkeypatch.setattr(docker_manager, "FRP_CONFIG_DIR", frps.frp)
    policy.sync_policy(db_session)
    assert (frps.frp / docker_manager.POLICY_FILE).is_file()
    config, tunnels, allow_users = frpc_sync_inputs(db_session, SERVER_A)
    return generate_frpc_toml(config, tunnels, SERVER_A, allow_users, key_generation=0)


class Frpc:
    def __init__(self, docker: str, name: str):
        self.docker, self.name = docker, name

    def logs(self) -> str:
        return subprocess.run(
            [self.docker, "logs", self.name],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        ).stdout


@contextlib.contextmanager
def _frpc(docker: str, frps: Container, root: Path, pki: dict[str, bytes], toml: str):
    """frpc on toml with the agent's identity where the generator points it, in the network
    namespace of frps."""
    name = f"frpc-policy-test-{uuid.uuid4().hex[:12]}"
    conf, identity = root / "conf", root / "identity"
    for directory in (conf, identity):
        directory.mkdir()
    (conf / "frpc.toml").write_text(toml, encoding="utf-8")
    for file in ("ca.crt", "agent.crt", "agent.key"):
        (identity / file).write_bytes(pki[file])
    run = [docker, "run", "-d", "--name", name, "--network", f"container:{frps.name}"]
    run += ["--cap-drop", "ALL", "--security-opt", "no-new-privileges"]
    run += ["-v", f"{conf}:/etc/frp:ro", "-v", f"{identity}:{_AGENT_IDENTITY_DIR}:ro"]
    run += ["--entrypoint", "frpc", FRPC_IMAGE, "-c", "/etc/frp/frpc.toml"]
    try:
        subprocess.run(run, check=True, capture_output=True)
        yield Frpc(docker, name)
    finally:
        subprocess.run([docker, "rm", "-f", name], capture_output=True)


# The plugin's decision on a proxy, as it logs it (frpspolicy/handler.go).
_DECISION = re.compile(
    r'msg="proxy (?:admitted|refused)" user=(?P<user>\S+) proxy=(?P<proxy>\S+)'
    r'(?: reason=(?:"(?P<quoted>[^"]*)"|(?P<word>\S+)))?'
)
# frpc's word on the answer of frps, per proxy (client/control.go).
_STARTED = "] [{}] start proxy success"
_START_ERROR = "] [{}] start error: "


def _register(docker, frps, root, pki, toml: str) -> dict[str, str]:
    """Runs frpc on toml until frps answered on each of its proxies; returns the plugin's
    reason by proxy name, ADMITTED for a proxy it let through, and checks that frpc got the
    same answer."""
    names = re.findall(r'^name = "([^"]+)"$', toml, re.MULTILINE)
    user = re.search(r'^user = "([^"]+)"$', toml, re.MULTILINE)[1]
    seen = len(frps.logs())
    decisions: dict[str, str] = {}
    with _frpc(docker, frps, root, pki, toml) as frpc:

        def answered() -> bool:
            for match in _DECISION.finditer(frps.logs()[seen:]):
                if match["user"] == user and match["proxy"].startswith(f"{user}."):
                    reason = match["quoted"] or match["word"] or ADMITTED
                    decisions[match["proxy"].removeprefix(f"{user}.")] = reason
            log = frpc.logs()
            return set(decisions) == set(names) and all(
                _STARTED.format(name) in log or _START_ERROR.format(name) in log for name in names
            )

        deadline = time.monotonic() + WAIT * 3
        while not answered():
            assert time.monotonic() < deadline, (
                f"no answer to each of {names}:\n{frps.logs()[seen:]}\n{frpc.logs()}"
            )
            time.sleep(0.2)
        log = frpc.logs()
    for name, reason in decisions.items():
        started = _STARTED.format(name) in log
        refused = _START_ERROR.format(name) in log
        assert (started, refused) == (reason == ADMITTED, reason != ADMITTED), (name, log)
    return decisions


# The plugin's decision on a login, as it logs it (frpspolicy/handler.go).
_LOGIN = re.compile(
    r'msg="login (?:admitted|refused)" user=(?P<user>\S+)'
    r'(?: reason=(?:"(?P<quoted>[^"]*)"|(?P<word>\S+)))?'
)
# frpc's word on its login (client/service.go); with loginFailExit, as by default, a refused
# frpc ends.
_LOGGED_IN = "login to server success"
_REPLACED = "replaced by client"
_LOGIN_FAILED = "login to the server failed: "


def _login(docker, frps, root, pki, toml: str) -> str:
    """Runs frpc on toml until frps answered its login; returns the plugin's reason, ADMITTED
    for a login it let through, and checks that frpc got the same answer and that the plugin
    heard of no proxy of a refused login."""
    user = re.search(r'^user = "([^"]+)"$', toml, re.MULTILINE)[1]
    seen = len(frps.logs())
    with _frpc(docker, frps, root, pki, toml) as frpc:

        def answer() -> re.Match | None:
            log = frpc.logs()
            if _LOGGED_IN not in log and _LOGIN_FAILED not in log:
                return None
            return next((m for m in _LOGIN.finditer(frps.logs()[seen:]) if m["user"] == user), None)

        deadline = time.monotonic() + WAIT * 3
        while (match := answer()) is None:
            assert time.monotonic() < deadline, (
                f"no answer to the login of {user}:\n{frps.logs()[seen:]}\n{frpc.logs()}"
            )
            time.sleep(0.2)
        log = frpc.logs()
    reason = match["quoted"] or match["word"] or ADMITTED
    assert (_LOGGED_IN in log, _LOGIN_FAILED in log) == (reason == ADMITTED, reason != ADMITTED)
    if reason != ADMITTED:
        assert not [m for m in _DECISION.finditer(frps.logs()[seen:]) if m["user"] == user]
    return reason


def _edit(toml: str, old: str, new: str, count: int = 1) -> str:
    assert toml.count(old) == count, old
    return toml.replace(old, new)


def test_the_own_stcp_and_https_proxy_of_a_host_come_up(docker, frps, tmp_path, pki, frpc_toml):
    decisions = _register(docker, frps, tmp_path, pki, frpc_toml)
    assert decisions == {"t-ssh": ADMITTED, "t-web": ADMITTED}


KEY_LINE = f'metadatas.{PROXY_KEY_META} = "{{}}"\n'
STCP = 'type = "stcp"'
SECRET = 'secretKey = "stcp-secret-placeholder"\n'
ALLOW = 'allowUsers = ["ops-admin"]\n'
DOMAINS = 'customDomains = ["web.example"]\n'


def _no_key(toml):
    return _edit(toml, KEY_LINE.format(proxy_key(SERVER_A, 0)), "", count=3)


def _wrong_key(toml):
    return _edit(toml, proxy_key(SERVER_A, 0), proxy_key(str(uuid.uuid4()), 0), count=3)


def _tunnel_of_another_host(toml):
    return _edit(toml, 'name = "t-ssh"', 'name = "t-db"')


def _user_of_another_host(toml):
    toml = _edit(toml, f'user = "{SERVER_A}"', f'user = "{SERVER_B}"')
    return _tunnel_of_another_host(toml)


def _domain_not_assigned(toml):
    return _edit(toml, DOMAINS, 'customDomains = ["other.example"]\n')


def _tcp_with_remote_port(toml):
    toml = _edit(_edit(_edit(toml, SECRET, ""), ALLOW, ""), STCP, 'type = "tcp"')
    return _edit(toml, "localPort = 22\n", "localPort = 22\nremotePort = 2222\n")


def _group(toml):
    return _edit(toml, DOMAINS, DOMAINS + 'loadBalancer.group = "web"\n')


def _other_allowed_users(toml):
    return _edit(toml, ALLOW, 'allowUsers = ["ops-admin", "someone-else"]\n')


def _all_users(toml):
    return _edit(toml, ALLOW, 'allowUsers = ["*"]\n')


def _other_secret_key(toml):
    return _edit(toml, SECRET, 'secretKey = "another-secret-placeholder"\n')


def test_a_host_with_its_key_logs_in(docker, frps, tmp_path, pki, frpc_toml):
    assert _login(docker, frps, tmp_path, pki, frpc_toml) == ADMITTED


def _visitor(toml):
    # The desktop's STCP visitor logs in as an AdminHelper user, no host of the policy, and
    # carries no key; here with the host's common part and no proxy.
    toml = toml[: toml.index("[[proxies]]")]
    toml = _edit(toml, f'user = "{SERVER_A}"', 'user = "ops-admin"')
    return _edit(toml, KEY_LINE.format(proxy_key(SERVER_A, 0)), "")


def test_a_user_that_is_no_host_logs_in_without_a_key(docker, frps, tmp_path, pki, frpc_toml):
    # Pins today's behaviour; it changes with R-1953.
    assert _login(docker, frps, tmp_path, pki, _visitor(frpc_toml)) == ADMITTED


LOGIN_REFUSED = {
    "no key": (_no_key, "no key"),
    "wrong key": (_wrong_key, "wrong key"),
    "user of another host": (_user_of_another_host, "wrong key"),
}


@pytest.mark.parametrize("case", list(LOGIN_REFUSED))
def test_a_host_login_without_its_key_is_refused(docker, frps, tmp_path, pki, frpc_toml, case):
    edit, expected = LOGIN_REFUSED[case]
    assert _login(docker, frps, tmp_path, pki, edit(frpc_toml)) == expected


REFUSED = {
    "tunnel of another host": (
        _tunnel_of_another_host,
        {"t-db": "no tunnel of this user", "t-web": ADMITTED},
    ),
    "domain not assigned": (
        _domain_not_assigned,
        {"t-ssh": ADMITTED, "t-web": "other custom domains"},
    ),
    "tcp with remotePort": (_tcp_with_remote_port, {"t-ssh": "other type", "t-web": ADMITTED}),
    "group": (_group, {"t-ssh": ADMITTED, "t-web": "other group"}),
    "other allowed users": (
        _other_allowed_users,
        {"t-ssh": "other allowed users", "t-web": ADMITTED},
    ),
    "all users": (_all_users, {"t-ssh": "other allowed users", "t-web": ADMITTED}),
    "other secret key": (_other_secret_key, {"t-ssh": "other secret key", "t-web": ADMITTED}),
}


@pytest.mark.parametrize("case", list(REFUSED))
def test_a_proxy_the_policy_does_not_hold_is_refused(docker, frps, tmp_path, pki, frpc_toml, case):
    edit, expected = REFUSED[case]
    assert _register(docker, frps, tmp_path, pki, edit(frpc_toml)) == expected


def test_without_the_policy_file_no_host_logs_in(docker, frps, tmp_path, pki, frpc_toml):
    (frps.frp / docker_manager.POLICY_FILE).unlink()
    assert _login(docker, frps, tmp_path, pki, frpc_toml) == "no policy"


def test_the_dashboard_shows_an_admitted_proxy_without_the_host_key(
    docker, frps, tmp_path, pki, frpc_toml
):
    # The plugin hands frps the proxy back without the key (R-1306); frps keeps what it gets.
    with _frpc(docker, frps, tmp_path, pki, frpc_toml) as frpc:
        deadline = time.monotonic() + WAIT * 3
        while not all(_STARTED.format(name) in frpc.logs() for name in ("t-ssh", "t-web")):
            assert time.monotonic() < deadline, frpc.logs()
            time.sleep(0.2)
        credentials = f"{CONFIG['dashboard_user']}:{CONFIG['dashboard_password']}"
        answers = {}
        for proxy_type in ("stcp", "https"):
            url = f"http://127.0.0.1:{CONFIG['dashboard_port']}/api/proxy/{proxy_type}"
            result = frps.exec("curl", "-q", "--silent", "--fail", "-u", credentials, url)
            assert result.returncode == 0, result.stderr
            answers[proxy_type] = result.stdout
    assert f"{SERVER_A}.t-ssh" in answers["stcp"] and f"{SERVER_A}.t-web" in answers["https"]
    for answer in answers.values():
        assert proxy_key(SERVER_A, 0) not in answer and PROXY_KEY_META not in answer
    # The fields status_router reads (_collect_proxies) are the ones frps names: a renamed field
    # would leave the status route at its defaults, which the mocked dashboard of test_frp_status.py
    # cannot show.
    for proxy_type, name in (("stcp", f"{SERVER_A}.t-ssh"), ("https", f"{SERVER_A}.t-web")):
        (proxy,) = (p for p in json.loads(answers[proxy_type])["proxies"] if p["name"] == name)
        assert set(_DASHBOARD_FIELDS) <= set(proxy), (proxy_type, sorted(proxy))


# What apps/server/app/modules/frp/status_router.py reads from a proxy of the dashboard list.
_DASHBOARD_FIELDS = (
    "name",
    "status",
    "curConns",
    "todayTrafficIn",
    "todayTrafficOut",
    "lastStartTime",
    "lastCloseTime",
)


# frpc's word on a user connection frps handed it: nothing listens at the local port of the
# tunnel (client/proxy/proxy.go).
_LOCAL_DIALED = "] [t-web] connect to local service [127.0.0.1:443] error: "
# The plugin's refusal of a user connection, as it logs it (frpspolicy/handler.go).
_USER_CONN_REFUSED = (
    f'msg="user connection refused" user={SERVER_A} proxy={SERVER_A}.t-web '
    'reason="no tunnel of this user"'
)


def _connect_web(frps: Container):
    """One user connection to t-web through frps' vhost https port; it fails either way."""
    url = f"https://web.example:{CONFIG['vhost_https_port']}/"
    resolve = f"web.example:{CONFIG['vhost_https_port']}:127.0.0.1"
    frps.exec("curl", "-q", "--silent", "--insecure", "--max-time", "5", "--resolve", resolve, url)


def _https_proxies(frps: Container) -> dict[str, str]:
    credentials = f"{CONFIG['dashboard_user']}:{CONFIG['dashboard_password']}"
    url = f"http://127.0.0.1:{CONFIG['dashboard_port']}/api/proxy/https"
    result = frps.exec("curl", "-q", "--silent", "--fail", "-u", credentials, url)
    assert result.returncode == 0, result.stderr
    return {p["name"]: p["status"] for p in json.loads(result.stdout)["proxies"]}


def test_a_tunnel_taken_out_of_the_policy_takes_no_new_connection(
    docker, frps, tmp_path, pki, frpc_toml, db_session
):
    # frps asks the plugin about every new user connection (NewUserConn): a tunnel the policy no
    # longer holds takes none, though its proxy stays registered until its frpc reconnects.
    with _frpc(docker, frps, tmp_path, pki, frpc_toml) as frpc:
        deadline = time.monotonic() + WAIT * 3
        while not all(_STARTED.format(name) in frpc.logs() for name in ("t-ssh", "t-web")):
            assert time.monotonic() < deadline, frpc.logs()
            time.sleep(0.2)

        _connect_web(frps)
        deadline = time.monotonic() + WAIT * 3
        while _LOCAL_DIALED not in frpc.logs():
            assert time.monotonic() < deadline, f"{frps.logs()}\n{frpc.logs()}"
            time.sleep(0.2)
        dialed = frpc.logs().count(_LOCAL_DIALED)

        db_session.delete(db_session.get(FrpTunnel, "t-web"))
        db_session.commit()
        policy.sync_policy(db_session)
        seen = len(frps.logs())
        _connect_web(frps)
        deadline = time.monotonic() + WAIT * 3
        while _USER_CONN_REFUSED not in frps.logs()[seen:]:
            assert time.monotonic() < deadline, f"{frps.logs()[seen:]}\n{frpc.logs()}"
            time.sleep(0.2)
        assert frpc.logs().count(_LOCAL_DIALED) == dialed, frpc.logs()
        assert _https_proxies(frps) == {f"{SERVER_A}.t-web": "online"}


# A port of its own for the visitor in the network namespace of frps.
_VISITOR_PORT = 6000


def _visitor_of_the_generator() -> str:
    """The desktop's visitor config for t-ssh, with the identity directory the desktop fills in
    pointing at the files _frpc mounts."""
    tunnel = _tunnel("t-ssh", SERVER_A, "stcp", visitor_port=_VISITOR_PORT)
    toml = generate_visitor_toml(FrpServerConfig(**CONFIG), [tunnel], "ops-admin")
    for name, mounted in (
        ("cert.pem", "agent.crt"),
        ("key.pem", "agent.key"),
        ("ca.crt", "ca.crt"),
    ):
        toml = _edit(toml, "{{IDENTITY_DIR}}/" + name, f"{_AGENT_IDENTITY_DIR}/{mounted}")
    return toml


_SSH_DIALED = "] [t-ssh] connect to local service [127.0.0.1:22] error: "


def test_a_visitor_connection_to_a_tunnel_the_policy_holds_reaches_the_host(
    docker, frps, tmp_path, pki, frpc_toml
):
    # An STCP user connection reaches frps through the visitor, not a vhost: the plugin admits it
    # for the host's tunnel, and the host's frpc dials its local service.
    host_root, visitor_root = tmp_path / "host", tmp_path / "visitor"
    host_root.mkdir()
    visitor_root.mkdir()
    visitor_toml = _visitor_of_the_generator()
    seen = len(frps.logs())
    with _frpc(docker, frps, host_root, pki, frpc_toml) as host:
        deadline = time.monotonic() + WAIT * 3
        while _STARTED.format("t-ssh") not in host.logs():
            assert time.monotonic() < deadline, host.logs()
            time.sleep(0.2)
        with _frpc(docker, frps, visitor_root, pki, visitor_toml) as visitor:
            deadline = time.monotonic() + WAIT * 3
            while _SSH_DIALED not in host.logs():
                assert time.monotonic() < deadline, f"{frps.logs()}\n{visitor.logs()}"
                frps.exec(
                    "curl",
                    "-q",
                    "--silent",
                    "--max-time",
                    "2",
                    f"telnet://127.0.0.1:{_VISITOR_PORT}",
                )
                time.sleep(0.2)
    assert "user connection refused" not in frps.logs()[seen:], frps.logs()[seen:]


# frpc's word on its login with the run ID frps gave it (client/service.go).
_RUN_ID = re.compile(r"login to server success, get run id \[([^\]]+)\]")


def _run_id_prefix(user: str) -> str:
    # The plugin's prefix of the run IDs of a user (frpspolicy.runIDPrefix).
    return hashlib.sha256(f"frps-run-id:{user}".encode()).hexdigest()[:16] + "-"


def _yamux(kind: int, flags: int, stream: int, length: int, payload: bytes = b"") -> bytes:
    # A yamux frame (fatedier/yamux v0.3.0 spec.md): version 0, type, flags, stream ID, length,
    # big endian.
    return struct.pack(">BBHII", 0, kind, flags, stream, length) + payload


def _read(conn: ssl.SSLSocket, size: int) -> bytes:
    data = b""
    while len(data) < size:
        chunk = conn.recv(size - len(data))
        assert chunk, f"frps closed the connection after {data!r}"
        data += chunk
    return data


def _raw_login(docker, frps: Container, root: Path, pki: dict[str, bytes], user: str, run_id: str):
    """One login as frpc sends it, but naming run_id, which frpc takes only from its own last
    login: TLS with the agent's identity, yamux, the Login message (wire protocol v1: type byte,
    int64 length, JSON) on the first stream. Returns frps' LoginResp."""
    for file in ("ca.crt", "agent.crt", "agent.key"):
        (root / file).write_bytes(pki[file])
    context = ssl.create_default_context(cafile=str(root / "ca.crt"))
    context.load_cert_chain(root / "agent.crt", root / "agent.key")
    # The test CA writes no Authority Key Identifier, which Go's verifier does not ask for and
    # Python's strict mode (on since 3.13) does.
    context.verify_flags &= ~ssl.VERIFY_X509_STRICT
    # frps listens in its own network namespace only; nc in a container there relays the bytes.
    name = f"frps-login-test-{uuid.uuid4().hex[:12]}"
    ours, theirs = socket.socketpair()
    run = [docker, "run", "-i", "--rm", "--name", name, "--network", f"container:{frps.name}"]
    run += ["--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--entrypoint", "nc"]
    run += [FRPC_IMAGE, "127.0.0.1", str(CONFIG["bind_port"])]
    relay = subprocess.Popen(run, stdin=theirs, stdout=theirs, stderr=subprocess.DEVNULL)
    theirs.close()
    try:
        ours.settimeout(WAIT)
        with context.wrap_socket(ours, server_hostname="127.0.0.1") as conn:
            timestamp = int(time.time())
            key = hashlib.md5(f"{TOKEN}{timestamp}".encode()).hexdigest()
            login = {"version": "0.72.0", "os": "linux", "arch": "amd64", "user": user}
            login |= {"privilege_key": key, "timestamp": timestamp, "run_id": run_id}
            body = json.dumps(login).encode()
            message = b"o" + struct.pack(">q", len(body)) + body
            conn.sendall(_yamux(0, 0x1, 1, len(message), message))
            answer = b""
            while len(answer) < 9 or len(answer) < 9 + struct.unpack(">q", answer[1:9])[0]:
                _, kind, flags, stream, length = struct.unpack(">BBHII", _read(conn, 12))
                payload = _read(conn, length) if kind == 0 else b""
                if kind == 2 and flags & 0x1:
                    conn.sendall(_yamux(2, 0x2, 0, length))
                if kind == 0 and stream == 1:
                    answer += payload
            conn.sendall(_yamux(3, 0, 0, 0))
    finally:
        subprocess.run([docker, "rm", "-f", name], capture_output=True)
        relay.wait(timeout=WAIT)
    assert answer[:1] == b"1", answer
    return json.loads(answer[9:])


def test_a_login_naming_the_run_id_of_a_connected_host_does_not_replace_it(
    docker, frps, tmp_path, pki, frpc_toml
):
    # frps keys a control by its run ID, and a login naming the run ID of a running control
    # replaces that control. The plugin hands every admitted login a run ID under the prefix of
    # its user (BoundRunID), and frps takes it, so a login can name only a control of its own.
    host_root, probe_root = tmp_path / "host", tmp_path / "probe"
    host_root.mkdir()
    probe_root.mkdir()
    with _frpc(docker, frps, host_root, pki, frpc_toml) as host:
        deadline = time.monotonic() + WAIT * 3
        while (match := _RUN_ID.search(host.logs())) is None or _STARTED.format(
            "t-web"
        ) not in host.logs():
            assert time.monotonic() < deadline, host.logs()
            time.sleep(0.2)
        run_id = match[1]
        assert run_id.startswith(_run_id_prefix(SERVER_A)), run_id
        seen, frps_seen = len(host.logs()), len(frps.logs())

        answer = _raw_login(docker, frps, probe_root, pki, "ops-admin", run_id)
        assert not answer.get("error"), answer
        assert answer["run_id"].startswith(_run_id_prefix("ops-admin")), answer

        # frps logs "replaced by client" when a login takes over a run id, so a replaced
        # control is visible there; the host's own frpc logging in again follows within a second or two.
        assert _REPLACED not in frps.logs()[frps_seen:], frps.logs()[frps_seen:]
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            assert _LOGGED_IN not in host.logs()[seen:], host.logs()[seen:]
            time.sleep(0.2)
        assert _https_proxies(frps) == {f"{SERVER_A}.t-web": "online"}


def _verify(docker: str, root: Path, toml: str) -> subprocess.CompletedProcess:
    """`frpc verify` on toml, with the frpc the stack pins."""
    # A directory of its own, as in _frpc: tmp_path itself is closed to root without capabilities.
    conf = root / "conf"
    conf.mkdir(exist_ok=True)
    (conf / "frpc.toml").write_text(toml, encoding="utf-8")
    run = [docker, "run", "--rm", "--network", "none", "--cap-drop", "ALL"]
    run += ["-v", f"{conf}:/etc/frp:ro", "--entrypoint", "frpc", FRPC_IMAGE]
    run += ["verify", "-c", "/etc/frp/frpc.toml"]
    return subprocess.run(run, capture_output=True, text=True, timeout=120)


TUNNEL_FORMS = {
    "stcp": ("stcp", {}),
    "https with custom domains": ("https", {"custom_domains": "web.example,www.web.example"}),
    "extra_config": (
        "stcp",
        {
            "extra_config": json.dumps(
                {"transport.useEncryption": True, "transport.useCompression": True}
            )
        },
    ),
}


@pytest.mark.parametrize("case", list(TUNNEL_FORMS))
def test_frpc_takes_every_tunnel_form_of_the_generator(docker, tmp_path, case):
    tunnel_type, fields = TUNNEL_FORMS[case]
    tunnel = _tunnel("t-form", SERVER_A, tunnel_type, **fields)
    toml = generate_frpc_toml(
        FrpServerConfig(**CONFIG), [tunnel], SERVER_A, ["ops-admin"], key_generation=0
    )
    assert 'name = "t-form"' in toml
    for key in json.loads(fields.get("extra_config", "{}")):
        assert f"{key} = true" in toml

    result = _verify(docker, tmp_path, toml)
    assert result.returncode == 0, result.stdout + result.stderr
    # The check can fail: the same config with a port that is no number is refused.
    broken = _edit(toml, f"localPort = {tunnel.local_port}", 'localPort = "no port"')
    refused = _verify(docker, tmp_path, broken)
    assert refused.returncode != 0
    assert "localPort" in refused.stdout + refused.stderr


def test_frpc_takes_the_visitor_config_of_the_generator(docker, tmp_path):
    toml = _visitor_of_the_generator()
    result = _verify(docker, tmp_path, toml)
    assert result.returncode == 0, result.stdout + result.stderr
    # The check can fail here too: a bind port that is no number is refused.
    broken = _edit(toml, f"bindPort = {_VISITOR_PORT}", 'bindPort = "no port"')
    refused = _verify(docker, tmp_path, broken)
    assert refused.returncode != 0
    assert "bindPort" in refused.stdout + refused.stderr
