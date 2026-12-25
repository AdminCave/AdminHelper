# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""The gateway container keeps only the capabilities its nginx master needs: CHOWN to hand its
temp directories to the image's user nginx, SETUID and SETGID to start its workers as that
user, DAC_OVERRIDE to read gateway.key, which the ca-issuer writes 0600 under its own UID.
Compose drops every other one, sets no-new-privileges and opens the ports of the container's
own network namespace to unprivileged processes (443, 8444 and 8445 without NET_BIND_SERVICE).

Some tests run the gateway image built from apps/gateway with the arguments compose gives
the service, in a Docker network of their own (nginx resolves its upstreams through the
embedded DNS), the TLS material in a volume as the ca-issuer leaves it and a package repo with
one file: nginx serves it on the repo plane, its master holds exactly the capabilities on the
list, its workers run as a user other than root, and it stops within the grace period with exit
code 0. Without any one capability of the list, one of these fails. They skip when Docker or the
pinned base image is not at hand.

Of the repo's root the repo plane serves the subtrees apt, rpm and freebsd (the FreeBSD pkg
repo) and nothing else, dot segments in the path included.

The certless planes :8444 and :8445 cap concurrent requests per client address and per plane and
close idle connections after short timeouts; the mTLS plane :443 keeps nginx's defaults. Read
from nginx.conf, and in the container on the repo plane: one address gets 429 beyond its cap
while its other downloads go on, and a connection that sends no request after the handshake is
closed.

The gateway's healthcheck asks a listener of its own on 127.0.0.1 that answers only /healthz
without TLS: from nginx.conf and docker-compose.yml, and in the container, where the compose
command succeeds, a wrong port fails and the listener is out of reach from the network.

When the ca-issuer renews the TLS material in the volume, the gateway serves the new
certificate without a restart; a key that does not match its certificate yet (a pair caught half
written) keeps the old one in service until the pair is whole (R-2238).

On the access plane :443 the gateway answers the service-to-service routes under /api/internal
itself with 404 (R-1604), in every spelling nginx normalizes to them; other paths go to the server.
"""

import contextlib
import re
import shutil
import socket
import ssl
import subprocess
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import yaml
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

_REPO_ROOT = Path(__file__).resolve().parents[3]
_COMPOSE = _REPO_ROOT / "docker-compose.yml"
_GATEWAY_DIR = _REPO_ROOT / "apps" / "gateway"
_CA_ISSUER_DOCKERFILE = _REPO_ROOT / "apps" / "ca-issuer" / "Dockerfile"

CAPABILITIES = ["CHOWN", "DAC_OVERRIDE", "SETGID", "SETUID"]
# Bit numbers of these capabilities (linux/capability.h).
_CAPABILITY_BITS = {"CHOWN": 0, "DAC_OVERRIDE": 1, "SETGID": 6, "SETUID": 7}
WAIT = 30.0
PROBE = "/apt/probe"
# Far more than the socket buffers between nginx and a client hold, so a download at 1 KiB/s
# stays in progress for the whole test.
LARGE = "/apt/large"
LARGE_SIZE = 32 * 1024 * 1024
# The FreeBSD pkg repo as build-pkg.sh lays it out, and files of the repo root outside the served
# subtrees: on disk, so only the location rules keep them back.
FREEBSD = ["/freebsd/FreeBSD:15:amd64/meta.conf", "/freebsd/FreeBSD:15:amd64/All/agent.pkg"]
# The signed Windows release set the agent's self-update fetches (build-windows-update.sh).
WINDOWS = ["/windows/SHA256SUMS", "/windows/SHA256SUMS.minisig", "/windows/adminhelper-agent.exe"]
OUTSIDE = ["/outside/meta.conf", "/freebsd.old/meta.conf", "/windows.old/SHA256SUMS"]

CERTLESS_ZONES = [
    ["$binary_remote_addr", "zone=certless_addr:10m"],
    ["$server_port", "zone=certless_plane:1m"],
]
# Per plane: limit_conn per address, then per plane.
CERTLESS_LIMITS = {
    "8444": [["certless_addr", "16"], ["certless_plane", "128"]],
    "8445": [["certless_addr", "64"], ["certless_plane", "256"]],
}
CERTLESS_TIMEOUTS = {
    "client_header_timeout": ["10s"],
    "client_body_timeout": ["10s"],
    "keepalive_timeout": ["15s"],
}
IDLE_LIMIT = 15.0


def _compose_gateway() -> dict:
    """The gateway service of docker-compose.yml."""
    return yaml.safe_load(_COMPOSE.read_text(encoding="utf-8"))["services"]["gateway"]


def test_compose_gives_the_gateway_only_the_capabilities_nginx_needs():
    gateway = _compose_gateway()
    assert gateway.get("cap_drop") == ["ALL"]
    assert sorted(gateway.get("cap_add", [])) == CAPABILITIES
    assert "no-new-privileges:true" in gateway.get("security_opt", [])
    assert gateway.get("sysctls", {}).get("net.ipv4.ip_unprivileged_port_start") == 0


@dataclass
class Directive:
    name: str
    args: list[str]
    block: list["Directive"] | None


def _parse(tokens: list[str], start: int = 0) -> tuple[list[Directive], int]:
    """Directives from tokens[start:] up to the closing brace of their block (or the end)."""
    directives: list[Directive] = []
    words: list[str] = []
    index = start
    while index < len(tokens):
        token = tokens[index]
        index += 1
        if token == ";":
            directives.append(Directive(words[0], words[1:], None))
            words = []
        elif token == "{":
            block, index = _parse(tokens, index)
            directives.append(Directive(words[0], words[1:], block))
            words = []
        elif token == "}":
            return directives, index
        else:
            words.append(token)
    return directives, index


def _nginx_http() -> list[Directive]:
    """The directives of the http block of apps/gateway/nginx.conf."""
    text = re.sub(r"#[^\n]*", "", (_GATEWAY_DIR / "nginx.conf").read_text(encoding="utf-8"))
    directives, _ = _parse(re.findall(r'"[^"]*"|[{};]|[^\s{};"]+', text))
    (http,) = [directive.block for directive in directives if directive.name == "http"]
    return http


def _args(block: list[Directive], name: str) -> list[list[str]]:
    return [directive.args for directive in block if directive.name == name]


def _names_within(block: list[Directive]) -> set[str]:
    """Names of all directives in block, nested blocks included."""
    names = set()
    for directive in block:
        names.add(directive.name)
        names |= _names_within(directive.block or [])
    return names


def _servers() -> dict[str, list[Directive]]:
    """The server blocks of the http block by the port they listen on."""
    servers = {}
    for directive in _nginx_http():
        if directive.name == "server":
            (listen,) = _args(directive.block, "listen")
            servers[listen[0]] = directive.block
    return servers


def test_the_certless_planes_cap_concurrent_requests_and_close_idle_connections_early():
    http = _nginx_http()
    assert _args(http, "limit_conn_zone") == CERTLESS_ZONES
    assert _args(http, "limit_conn_status") == [["429"]]

    servers = _servers()
    assert sorted(servers) == ["127.0.0.1:8081", "443", "8444", "8445"]
    for port, limits in CERTLESS_LIMITS.items():
        assert _args(servers[port], "limit_conn") == limits, port
        timeouts = {name: _args(servers[port], name) for name in CERTLESS_TIMEOUTS}
        assert timeouts == {name: [value] for name, value in CERTLESS_TIMEOUTS.items()}, port

    # R-2020: the data plane ends idle connections as early, the TLS handshake included,
    # but keeps the default body timeout and has no per-address cap (NAT).
    data_plane = {name: _args(servers["443"], name) for name in CERTLESS_TIMEOUTS}
    assert data_plane == {
        "client_header_timeout": [["10s"]],
        "client_body_timeout": [],
        "keepalive_timeout": [["15s"]],
    }
    assert "limit_conn" not in _names_within(servers["443"])


def test_the_access_log_masks_the_path_of_the_webhook_triggers():
    # R-2146: the hook token may stand in the path; every plane logs the masked request line.
    http = _nginx_http()
    assert _args(http, "access_log") == [["/var/log/nginx/access.log", "masked"]]
    (log_format,) = _args(http, "log_format")
    assert log_format[0] == "masked" and '"$request_masked"' in "".join(log_format[1:])
    assert "$request " not in "".join(log_format[1:])
    # No server block logs in another format; only the health check logs nothing.
    logs = {port: _args(block, "access_log") for port, block in _servers().items()}
    assert logs == {"127.0.0.1:8081": [["off"]], "443": [], "8444": [], "8445": []}


def test_only_the_enrollment_plane_presents_the_new_root_beside_the_cross_certificate():
    # R-1021: after a root switch gateway-enroll-fullchain.pem also carries the new root,
    # so `--ca-fp` finds either root on :8444; GnuTLS clients (apt) refuse it beside X.
    servers = _servers()
    certificates = {
        port: _args(servers[port], "ssl_certificate") for port in ("443", "8444", "8445")
    }
    assert certificates == {
        "443": [["/etc/nginx/certs/gateway-fullchain.pem"]],
        "8444": [["/etc/nginx/certs/gateway-enroll-fullchain.pem"]],
        "8445": [["/etc/nginx/certs/gateway-fullchain.pem"]],
    }


def _locations(block: list[Directive]) -> dict[tuple[str, ...], list[Directive]]:
    return {tuple(d.args): d.block for d in block if d.name == "location"}


def test_the_trust_generation_is_asked_only_on_the_mtls_plane_under_its_own_zone():
    # R-1054: every agent asks /ca/trust in every run, many of them behind one address,
    # so it gets a zone of its own and never draws on the renewals of /ca/renew.
    zones = {args[1]: args for args in _args(_nginx_http(), "limit_req_zone")}
    assert zones["zone=trust:10m"] == ["$binary_remote_addr", "zone=trust:10m", "rate=10r/s"]

    servers = _servers()
    for port in ("8444", "8445", "127.0.0.1:8081"):
        assert ("=", "/ca/trust") not in _locations(servers[port]), port
    trust = _locations(servers["443"])[("=", "/ca/trust")]
    assert _args(trust, "limit_req") == [["zone=trust", "burst=100", "nodelay"]]
    assert _args(trust, "client_max_body_size") == [["1k"]]
    assert _args(trust, "proxy_pass") == [["http://issuer/trust"]]
    # A proxy_set_header or include here would end the inheritance of the identity
    # headers the issuer reads (identity-headers.conf on the server level).
    assert {"proxy_set_header", "include"} & _names_within(trust) == set()
    assert ["/etc/nginx/snippets/identity-headers.conf"] in _args(servers["443"], "include")


def _run_args(gateway: dict) -> list[str]:
    """docker run arguments for the capabilities, security options, sysctls, the process limit
    and the DNS options compose gives the gateway; dns, which compose leaves out, names other
    DNS servers."""
    args = [arg for cap in gateway["cap_drop"] for arg in ("--cap-drop", cap)]
    args += [arg for cap in gateway["cap_add"] for arg in ("--cap-add", cap)]
    args += [arg for option in gateway["security_opt"] for arg in ("--security-opt", option)]
    sysctls = gateway["sysctls"].items()
    args += [arg for key, value in sysctls for arg in ("--sysctl", f"{key}={value}")]
    args += ["--pids-limit", str(gateway["pids_limit"])]
    args += [arg for option in gateway["dns_opt"] for arg in ("--dns-option", option)]
    args += [arg for server in gateway.get("dns", []) for arg in ("--dns", server)]
    return args


def _mask(capabilities: list[str]) -> str:
    """The capabilities as /proc/<pid>/status shows a set of them."""
    return f"{sum(1 << _CAPABILITY_BITS[cap] for cap in capabilities):016x}"


def _issuer_uid() -> int:
    """UID of the ca-issuer's user, as its Dockerfile creates it: the owner of the gateway's TLS
    material."""
    found = re.search(r"\buseradd\b.* -u (\d+) ", _CA_ISSUER_DOCKERFILE.read_text())
    assert found, _CA_ISSUER_DOCKERFILE
    return int(found[1])


def _tls_material(directory: Path) -> None:
    """A throwaway self-signed leaf, its key and the leaf again as the client CA and as the
    fullchain of :8444."""
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "gateway test")])
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=1))
        .sign(key, hashes.SHA256())
    )
    pem = cert.public_bytes(serialization.Encoding.PEM)
    (directory / "gateway-fullchain.pem").write_bytes(pem)
    (directory / "gateway-enroll-fullchain.pem").write_bytes(pem)
    (directory / "client-ca.pem").write_bytes(pem)
    (directory / "gateway.key").write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )


@dataclass
class Setup:
    docker: str
    prefix: str
    tag: str
    network: str
    client: str
    certs: str
    repo: Path


@pytest.fixture(scope="module")
def gateway_setup(tmp_path_factory):
    """Builds the image from apps/gateway, and for the module a network, a client container in
    it, the volume of TLS material and the package repo (the probe and a large file); removes
    them again. Skips when Docker or the pinned base image is not at hand."""
    dockerfile = (_GATEWAY_DIR / "Dockerfile").read_text()
    base = re.search(r"^FROM (\S+)$", dockerfile, re.MULTILINE)
    assert base, dockerfile
    docker = shutil.which("docker")
    if docker is None:
        pytest.skip("docker is not available")
    if subprocess.run([docker, "image", "inspect", base[1]], capture_output=True).returncode:
        pytest.skip(f"no docker daemon or {base[1]} not present locally")

    run_id = uuid.uuid4().hex[:12]
    prefix = f"adminhelper-gateway-test-{run_id}"
    setup = Setup(
        docker=docker,
        prefix=prefix,
        tag=f"adminhelper-test/gateway-container:{run_id}",
        network=f"{prefix}-net",
        client=f"{prefix}-client",
        certs=f"{prefix}-certs",
        repo=tmp_path_factory.mktemp("gateway") / "repo",
    )
    pems = setup.repo.parent / "pems"
    pems.mkdir()
    _tls_material(pems)
    (setup.repo / "apt").mkdir(parents=True)
    (setup.repo / "apt" / "probe").write_text("probe\n")
    large = setup.repo / LARGE.lstrip("/")
    with large.open("wb") as sparse:
        sparse.truncate(LARGE_SIZE)
    for path in (setup.repo, setup.repo / "apt"):
        path.chmod(0o755)
    (setup.repo / "apt" / "probe").chmod(0o644)
    large.chmod(0o644)
    for name in FREEBSD + WINDOWS + OUTSIDE:
        file = setup.repo / name.lstrip("/")
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("served only under /freebsd/ and /windows/\n")
        file.chmod(0o644)
        for parent in file.relative_to(setup.repo).parents[:-1]:
            (setup.repo / parent).chmod(0o755)

    uid = _issuer_uid()
    # As the ca-issuer leaves it: the directory and the files its user's, the key 0600.
    fill = (
        f"cp /pems/* /certs/ && chown -R {uid}:{uid} /certs && chmod 0644 /certs/*.pem"
        " && chmod 0600 /certs/gateway.key"
    )
    try:
        build = subprocess.run(
            [docker, "build", "-q", "-t", setup.tag, str(_GATEWAY_DIR)],
            capture_output=True,
            text=True,
        )
        assert build.returncode == 0, build.stderr
        for command in (
            [docker, "network", "create", setup.network],
            [docker, "volume", "create", setup.certs],
            [docker, "run", "--rm", "-v", f"{setup.certs}:/certs", "-v", f"{pems}:/pems:ro"]
            + ["--entrypoint", "sh", setup.tag, "-c", fill],
            [docker, "run", "-d", "--name", setup.client, "--network", setup.network]
            + ["--entrypoint", "sleep", setup.tag, "3600"],
        ):
            result = subprocess.run(command, capture_output=True, text=True)
            assert result.returncode == 0, result.stderr
        yield setup
    finally:
        subprocess.run([docker, "rm", "-f", setup.client], capture_output=True)
        subprocess.run([docker, "volume", "rm", setup.certs], capture_output=True)
        subprocess.run([docker, "network", "rm", setup.network], capture_output=True)
        subprocess.run([docker, "image", "rm", "-f", setup.tag], capture_output=True)


def test_the_access_plane_answers_the_internal_routes_itself_with_404():
    # R-1604: /api/internal is service-to-service (X-Internal-Key); the monitoring service
    # reaches it at server:8080, so the gateway never forwards it. ^~ keeps any regex
    # location from taking the path back.
    access = _locations(_servers()["443"])
    internal = access[("^~", "/api/internal")]
    assert [(d.name, d.args) for d in internal] == [("return", ["404"])]
    assert _args(access[("/",)], "proxy_pass") == [["http://app"]]


def test_webhook_triggers_come_over_the_enrollment_plane_under_their_own_zone():
    # R-1687: CI systems call a webhook without a client certificate, so its two trigger
    # routes are open on :8444, POST only, limited per address in a zone of their own.
    zones = {args[1]: args for args in _args(_nginx_http(), "limit_req_zone")}
    assert zones["zone=hooks:10m"] == ["$binary_remote_addr", "zone=hooks:10m", "rate=5r/s"]

    servers = _servers()
    triggers = [("=", "/api/hooks/trigger"), ("~", "^/api/hooks/trigger/[^/]+$")]
    enroll = _locations(servers["8444"])
    for key in triggers:
        trigger = enroll[key]
        assert _args(trigger, "limit_except") == [["POST"]], key
        assert _args(trigger, "limit_req") == [["zone=hooks", "burst=20", "nodelay"]], key
        assert _args(trigger, "client_max_body_size") == [["1m"]], key
        assert _args(trigger, "proxy_pass") == [["http://app"]], key
        # Its own proxy_set_header ends the inheritance of the server level's emptied
        # identity headers, so it must empty them again.
        headers = {args[0]: args[1:] for args in _args(trigger, "proxy_set_header")}
        assert headers["X-Client-Verify"] == headers["X-Client-Cert"] == ['""'], key
    for port in ("443", "8445", "127.0.0.1:8081"):
        assert not set(triggers) & set(_locations(servers[port])), port


class Gateway:
    """A container of the gateway image in the module's network."""

    def __init__(self, setup: Setup):
        self.setup = setup
        self.docker = setup.docker
        self.name = f"{setup.prefix}-{uuid.uuid4().hex[:8]}"

    def exec(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [self.docker, "exec", self.name, *args], capture_output=True, text=True
        )

    def logs(self) -> str:
        return subprocess.run(
            [self.docker, "logs", self.name],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        ).stdout

    def running(self) -> bool:
        inspect = [self.docker, "inspect", "--format", "{{.State.Running}}", self.name]
        return subprocess.run(inspect, capture_output=True, text=True).stdout.strip() == "true"

    def address(self) -> str:
        """The container's address in the module's network."""
        template = f'{{{{(index .NetworkSettings.Networks "{self.setup.network}").IPAddress}}}}'
        inspect = [self.docker, "inspect", "--format", template, self.name]
        result = subprocess.run(inspect, capture_output=True, text=True)
        assert result.returncode == 0 and result.stdout.strip(), result.stderr
        return result.stdout.strip()

    def fetch(self, path: str = PROBE, port: int = 8445, method: str = "GET") -> str:
        """HTTP status of path on a plane (the repo plane by default) as the client container
        gets it, the path sent as is (dot segments included); 000 for no answer."""
        url = f"https://{self.name}:{port}{path}"
        curl = ["curl", "-sk", "--path-as-is", "--max-time", "2", "-o", "/dev/null", "-X", method]
        curl += ["-w", "%{http_code}", url]
        result = subprocess.run(
            [self.docker, "exec", self.setup.client, *curl], capture_output=True, text=True
        )
        return result.stdout.strip() or "000"

    def answer(self) -> str:
        """The first 200 for the probe, or the last status while the container ran, up to
        WAIT seconds."""
        deadline = time.monotonic() + WAIT
        while True:
            status = self.fetch()
            if status == "200" or not self.running() or time.monotonic() > deadline:
                return status
            time.sleep(0.3)

    def status(self, pid: int) -> dict[str, str]:
        result = self.exec("cat", f"/proc/{pid}/status")
        assert result.returncode == 0, result.stderr
        fields = dict(line.split(":", 1) for line in result.stdout.splitlines() if ":" in line)
        return {key: " ".join(value.split()) for key, value in fields.items()}

    def workers(self) -> list[int]:
        """UIDs of the nginx master's children."""
        script = r"""for status in /proc/[0-9]*/status; do
    awk '/^(Name|PPid|Uid):/ { printf "%s ", $2 } END { print "" }' "$status" 2>/dev/null
done"""
        result = self.exec("sh", "-c", script)
        assert result.returncode == 0, result.stderr
        uids = []
        for line in result.stdout.splitlines():
            fields = line.split()
            if len(fields) == 3 and fields[:2] == ["nginx", "1"]:
                uids.append(int(fields[2]))
        return uids

    def stop(self) -> str:
        """docker stop within the grace period compose gives the gateway; returns the exit
        code."""
        grace = str(_compose_gateway().get("stop_grace_period", "10s")).removesuffix("s")
        subprocess.run([self.docker, "stop", "-t", grace, self.name], capture_output=True)
        inspect = [self.docker, "inspect", "--format", "{{.State.ExitCode}}", self.name]
        return subprocess.run(inspect, capture_output=True, text=True).stdout.strip()


@contextlib.contextmanager
def _gateway(setup: Setup, gateway: dict, certs: str | None = None, env: tuple[str, ...] = ()):
    """Starts the gateway image with the run arguments of gateway (a compose service), yields
    the container and removes it again. certs names another volume of TLS material than the
    module's, env adds NAME=value settings."""
    box = Gateway(setup)
    run = [setup.docker, "run", "-d", "--name", box.name, "--network", setup.network]
    run += _run_args(gateway)
    run += [arg for setting in env for arg in ("-e", setting)]
    run += ["-e", "MTLS_ENFORCE=false", "-v", f"{certs or setup.certs}:/etc/nginx/certs:ro"]
    run += ["-v", f"{setup.repo}:/usr/share/nginx/repo:ro", setup.tag]
    try:
        result = subprocess.run(run, capture_output=True, text=True)
        assert result.returncode == 0, result.stderr
        yield box
    finally:
        subprocess.run([setup.docker, "rm", "-f", box.name], capture_output=True)


def test_in_the_gateway_image_nginx_serves_and_stops_with_only_these_capabilities(gateway_setup):
    with _gateway(gateway_setup, _compose_gateway()) as box:
        assert box.answer() == "200", box.logs()

        master = box.status(1)
        assert master["Name"] == "nginx"
        assert master["CapEff"] == master["CapBnd"] == _mask(CAPABILITIES)
        assert master["NoNewPrivs"] == "1"
        workers = box.workers()
        assert workers, box.logs()
        assert [uid for uid in workers if uid == 0] == []

        assert box.stop() == "0", box.logs()


@pytest.mark.parametrize("capability", CAPABILITIES)
def test_without_any_one_of_them_the_gateway_does_not_start_serve_or_stop_cleanly(
    gateway_setup, capability
):
    gateway = _compose_gateway()
    gateway["cap_add"] = [cap for cap in gateway["cap_add"] if cap != capability]
    assert len(gateway["cap_add"]) == len(CAPABILITIES) - 1
    with _gateway(gateway_setup, gateway) as box:
        outcome = (box.answer(), box.stop())
        assert outcome != ("200", "0"), box.logs()


def test_the_repo_plane_serves_the_freebsd_repo_and_nothing_else_of_its_root(gateway_setup):
    with _gateway(gateway_setup, _compose_gateway()) as box:
        assert box.answer() == "200", box.logs()
        served = {path: box.fetch(path) for path in FREEBSD}
        traps = OUTSIDE + ["/freebsd/../outside/meta.conf", "/freebsd/%2e%2e/outside/meta.conf"]
        refused = {path: box.fetch(path) for path in traps}
        assert served == dict.fromkeys(FREEBSD, "200"), box.logs()
        assert refused == dict.fromkeys(traps, "404"), box.logs()


def test_the_repo_plane_serves_the_windows_release_set(gateway_setup):
    with _gateway(gateway_setup, _compose_gateway()) as box:
        assert box.answer() == "200", box.logs()
        served = {path: box.fetch(path) for path in WINDOWS}
        traps = [
            "/windows/../outside/meta.conf",
            "/windows/%2e%2e/outside/meta.conf",
            "/windows.old/SHA256SUMS",
        ]
        refused = {path: box.fetch(path) for path in traps}
        assert served == dict.fromkeys(WINDOWS, "200"), box.logs()
        assert refused == dict.fromkeys(traps, "404"), box.logs()


def test_on_the_access_plane_internal_routes_get_404_while_the_rest_goes_to_the_server(
    gateway_setup,
):
    # No server runs in the module's network: a path the gateway forwards gets 502, one it
    # answers itself 404. nginx matches the normalized URI, so the spellings below are one.
    internal = [
        "/api/internal",
        "/api/internal/servers",
        "/api/%69nternal/servers",
        "/api/internal%2Fservers",
        "/api//internal/servers",
        "/api/./internal/servers",
        "/api/x/../internal/servers",
    ]
    with _gateway(gateway_setup, _compose_gateway()) as box:
        assert box.answer() == "200", box.logs()
        refused = {path: box.fetch(path, port=443) for path in internal}
        assert refused == dict.fromkeys(internal, "404"), box.logs()
        assert box.fetch("/api/servers", port=443) == "502", box.logs()


def test_on_the_enrollment_plane_only_the_webhook_triggers_reach_the_server(gateway_setup):
    # No server runs in the module's network: a path the gateway forwards gets 502, one it
    # refuses itself 404, a method it refuses 403.
    with _gateway(gateway_setup, _compose_gateway()) as box:
        assert box.answer() == "200", box.logs()
        forwarded = ["/api/hooks/trigger", "/api/hooks/trigger/some-token"]
        got = {path: box.fetch(path, port=8444, method="POST") for path in forwarded}
        assert got == dict.fromkeys(forwarded, "502"), box.logs()
        assert box.fetch("/api/hooks/trigger/some-token", port=8444) == "403", box.logs()
        refused = [
            "/api/hooks",
            "/api/hooks/trigger/some-token/x",
            "/api/hooks/some-id",
            "/api/servers",
        ]
        got = {path: box.fetch(path, port=8444, method="POST") for path in refused}
        assert got == dict.fromkeys(refused, "404"), box.logs()


def test_on_the_enrollment_plane_only_the_literal_bootstrap_paths_reach_the_server(gateway_setup):
    # R-1831: nginx picks the location by the normalized URI but forwards the request URI as
    # sent, so a spelling that only normalizes to a bootstrap path stays on the gateway.
    forwarded = [
        "/api/servers/0b6f-4a_1/provision/activate",
        "/api/hooks/trigger",
        "/api/hooks/trigger?x=1",
        "/api/hooks/trigger/some_To-ken9",
        "/api/hooks/trigger/some-token?x=1",
    ]
    spellings = [
        "/api/servers/x/..%2F..%2F..%2Fapi/hooks/trigger/some-token",
        "/api/hooks/a/..%2F..%2F..%2Fapi/servers/s1/provision/activate",
        "/api/hooks/./trigger",
        "/api//hooks/trigger",
        "/api/hooks/trigger/some%2Dtoken",
        "/api/servers/s%31/provision/activate",
    ]
    with _gateway(gateway_setup, _compose_gateway()) as box:
        assert box.answer() == "200", box.logs()
        got = {path: box.fetch(path, port=8444, method="POST") for path in forwarded}
        assert got == dict.fromkeys(forwarded, "502"), box.logs()
        got = {path: box.fetch(path, port=8444, method="POST") for path in spellings}
        assert got == dict.fromkeys(spellings, "404"), box.logs()


def test_on_the_repo_plane_one_address_gets_429_beyond_its_cap_while_its_downloads_go_on(
    gateway_setup,
):
    downloads = int(CERTLESS_LIMITS["8445"][0][1]) + 1
    with _gateway(gateway_setup, _compose_gateway()) as box:
        assert box.answer() == "200", box.logs()
        # At 1 KiB/s a download of LARGE is still in progress when curl gives up after 8 s
        # (exit code 28): every one that got 200 ran beside the one that got 429.
        curl = (
            "curl -sk --limit-rate 1k --max-time 8 -o /dev/null"
            f" -w '%{{http_code}} %{{exitcode}}\\n' https://{box.name}:8445{LARGE}"
        )
        script = f"for i in $(seq {downloads}); do {curl} & done; wait"
        result = subprocess.run(
            [box.docker, "exec", gateway_setup.client, "sh", "-c", script],
            capture_output=True,
            text=True,
        )
        outcomes = result.stdout.splitlines()
        assert len(outcomes) == downloads, result
        assert "429 0" in outcomes, outcomes
        assert set(outcomes) == {"200 28", "429 0"}, outcomes

        assert box.fetch() == "200", box.logs()


def test_on_the_repo_plane_a_connection_without_a_request_is_closed_within_15_seconds(
    gateway_setup,
):
    with _gateway(gateway_setup, _compose_gateway()) as box:
        assert box.answer() == "200", box.logs()
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        with (
            socket.create_connection((box.address(), 8445), timeout=WAIT) as raw,
            context.wrap_socket(raw) as tls,
        ):
            opened = time.monotonic()
            # The idle limit itself is the subject (the elapsed bound below); the socket
            # timeout only keeps a missing close from hanging the test.
            tls.settimeout(IDLE_LIMIT + 30)
            try:
                closed = tls.recv(1) == b""
            except TimeoutError:
                closed = False
            except (ssl.SSLEOFError, ConnectionResetError):
                closed = True
            elapsed = time.monotonic() - opened
        assert closed and elapsed <= IDLE_LIMIT, elapsed


def test_on_the_data_plane_a_connection_without_a_handshake_is_closed_within_15_seconds(
    gateway_setup,
):
    # R-2020: client_header_timeout bounds the TLS handshake in the http module.
    with _gateway(gateway_setup, _compose_gateway()) as box:
        assert box.answer() == "200", box.logs()
        with socket.create_connection((box.address(), 443), timeout=WAIT) as raw:
            opened = time.monotonic()
            raw.settimeout(IDLE_LIMIT + 30)
            try:
                closed = raw.recv(1) == b""
            except TimeoutError:
                closed = False
            except ConnectionResetError:
                closed = True
            elapsed = time.monotonic() - opened
        assert closed and elapsed <= IDLE_LIMIT, elapsed


def test_the_access_log_shows_no_hook_token_from_the_path(gateway_setup):
    token = "Tok3n-" + uuid.uuid4().hex
    spellings = [
        f"/api/hooks/trigger/{token}",
        f"/api//hooks/trigger/{token}",
        f"/API/hooks/trigger/{token}?x=1",
        f"/api/hooks/trigger//{token}/x",
        f"/api/hooks/%74rigger/{token}",
        f"/api/hooks/./trigger/{token}",
        f"/api/hooks%2Ftrigger/{token}",
        f"/api/hooks/trigger%2F{token}",
    ]
    with _gateway(gateway_setup, _compose_gateway()) as box:
        assert box.answer() == "200", box.logs()
        for path in spellings:
            assert box.fetch(path, port=8444, method="POST") != "000", box.logs()
        deadline = time.monotonic() + WAIT
        # The error log quotes request lines too: the token may stand in neither log.
        while box.logs().count("/*** HTTP/") < len(spellings):
            assert time.monotonic() < deadline, box.logs()
            time.sleep(0.5)
        logs = box.logs()
        assert token not in logs, logs
        assert "POST /api/hooks/trigger/*** HTTP/" in logs, logs
        # The other request lines stay as they were.
        assert f"GET {PROBE} HTTP/" in logs, logs


def test_the_access_log_shows_no_api_key_from_the_query(gateway_setup):
    # R-1990: the server still takes a key as query parameter; its value may stand in neither log.
    key = "K3y-" + uuid.uuid4().hex
    masked = [
        f"{PROBE}?api_key={key}",
        f"{PROBE}?page=2&API_KEY={key}",
        f"{PROBE}?api%5Fkey={key}",
        f"{PROBE}?%61pi_key={key}",
    ]
    kept = f"{PROBE}?page=2&q=x%20y"
    with _gateway(gateway_setup, _compose_gateway()) as box:
        assert box.answer() == "200", box.logs()
        for path in [*masked, kept]:
            assert box.fetch(path) == "200", box.logs()
        deadline = time.monotonic() + WAIT
        while box.logs().count(f"GET {PROBE}?*** HTTP/") < len(masked):
            assert time.monotonic() < deadline, box.logs()
            time.sleep(0.5)
        logs = box.logs()
        assert key not in logs, logs
        # A query without the key stays as it was.
        assert f"GET {kept} HTTP/" in logs, logs


def test_on_the_data_plane_no_log_shows_an_api_key_from_the_query(gateway_setup):
    # Without an upstream every request ends in 502, the case in which nginx quotes the request
    # line in the error log; a line without a protocol field (HTTP/0.9) goes through the mask too.
    key = "K3y-" + uuid.uuid4().hex
    paths = [f"/api/connections?api_key={key}", f"/api/notifications/stream?api_key={key}"]
    with _gateway(gateway_setup, _compose_gateway()) as box:
        assert box.answer() == "200", box.logs()
        for path in paths:
            assert box.fetch(path, port=443) == "502", box.logs()
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        with (
            socket.create_connection((box.address(), 443), timeout=WAIT) as raw,
            context.wrap_socket(raw) as tls,
        ):
            tls.sendall(f"GET {paths[0]}\r\n".encode())
            while tls.recv(4096):
                pass
        # The favicon of a page opened with such a URL, a second space before the target, which
        # nginx takes, and a query with a space (400).
        referer = f"Referer: https://gateway.test{paths[0]}\r\n"
        for line, header in (
            ("/favicon.ico", referer),
            (f" {paths[0]}", ""),
            (f"/api/x?a=1 &api_key={key}", ""),
        ):
            with (
                socket.create_connection((box.address(), 443), timeout=WAIT) as raw,
                context.wrap_socket(raw) as tls,
            ):
                tls.sendall(
                    f"GET {line} HTTP/1.1\r\nHost: x\r\n{header}Connection: close\r\n\r\n".encode()
                )
                while tls.recv(4096):
                    pass
        deadline = time.monotonic() + WAIT
        while box.logs().count("?***") < 5 or '"GET ***" 400' not in box.logs():
            assert time.monotonic() < deadline, box.logs()
            time.sleep(0.5)
        logs = box.logs()
        assert key not in logs, logs
        assert '"GET /api/connections?***" 502' in logs, logs
        # Without a referrer the field stays "-", as in nginx's own combined format.
        assert re.search(r'"GET /api/connections\?\*\*\*" 502 \d+ "-" ', logs), logs


def test_of_a_request_line_nginx_refuses_the_access_log_keeps_only_the_method(gateway_setup):
    secret = "S3cret-" + uuid.uuid4().hex
    hook = f"/api/hooks/trigger/{secret}"
    lines = {
        f"POST {hook} x HTTP/1.1": "POST ***",
        f"POST  {hook}/%zz HTTP/1.1": "POST ***",
        f"POST {hook} HTTP/x": "POST ***",
        f"GET\t/api/x?api_key={secret} HTTP/1.1": "***",
        f"{hook} HTTP/1.1": "***",
        f"GET /{'a' * 40000}?api_key={secret} HTTP/1.1": "GET ***",
        # Taken with two spaces before a target that dot segments lead out of the trigger path.
        f"POST  {hook}/../../x HTTP/1.1": "POST  /api/hooks/trigger/*** HTTP/1.1",
    }
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    with _gateway(gateway_setup, _compose_gateway()) as box:
        assert box.answer() == "200", box.logs()
        for line, logged in lines.items():
            before = box.logs().count(f'"{logged}" 4')
            with (
                socket.create_connection((box.address(), 8444), timeout=WAIT) as raw,
                context.wrap_socket(raw) as tls,
                # An answer before the whole line is read ends in a reset.
                contextlib.suppress(ConnectionError, ssl.SSLError),
            ):
                tls.sendall(f"{line}\r\nHost: x\r\nConnection: close\r\n\r\n".encode())
                while tls.recv(4096):
                    pass
            deadline = time.monotonic() + WAIT
            while box.logs().count(f'"{logged}" 4') == before:
                assert time.monotonic() < deadline, (line[:80], box.logs()[-2000:])
                time.sleep(0.5)
        assert secret not in box.logs()


@contextlib.contextmanager
def _upstream(setup: Setup, alias: str, port: int = 8080):
    """A container that answers every request on port with 200, reachable as alias in the
    module's network; yields its address there."""
    name = f"{setup.prefix}-{uuid.uuid4().hex[:8]}"
    conf = f"server {{ listen {port}; location / {{ return 200; }} }}"
    run = [setup.docker, "run", "-d", "--name", name, "--network", setup.network]
    run += ["--network-alias", alias, "--entrypoint", "sh", setup.tag, "-c"]
    main = f"events {{}} http {{ {conf} }}"
    run += [f"echo '{main}' > /tmp/stub.conf && exec nginx -c /tmp/stub.conf -g 'daemon off;'"]
    template = f'{{{{(index .NetworkSettings.Networks "{setup.network}").IPAddress}}}}'
    try:
        result = subprocess.run(run, capture_output=True, text=True)
        assert result.returncode == 0, result.stderr
        inspect = [setup.docker, "inspect", "--format", template, name]
        yield subprocess.run(inspect, capture_output=True, text=True).stdout.strip()
    finally:
        subprocess.run([setup.docker, "rm", "-f", name], capture_output=True)


# The second case: a lookup that fails with an error instead of an unknown name.
@pytest.mark.parametrize(
    "dns", [{}, {"dns_opt": [], "dns": ["192.0.2.1"]}], ids=["compose", "error"]
)
def test_a_server_back_on_another_address_is_reached_within_seconds(gateway_setup, dns):
    # As after a restart or recreate: the name stays, the address may not. The server runs before
    # the gateway, which so holds its address from the start for as long as the resolver allows.
    # The filler takes the freed address, should Docker hand out the lowest free one; it serves
    # nothing on the server's port. The pause lets the gateway look the name up while it is gone.
    def reached(box: Gateway, seconds: float) -> str:
        deadline = time.monotonic() + seconds
        while (status := box.fetch("/", port=443)) != "200" and time.monotonic() < deadline:
            time.sleep(0.3)
        return status

    with contextlib.ExitStack() as stack:
        with _upstream(gateway_setup, "server") as before:
            box = stack.enter_context(_gateway(gateway_setup, _compose_gateway() | dns))
            assert reached(box, WAIT) == "200", box.logs()
        time.sleep(7)
        stack.enter_context(_upstream(gateway_setup, "filler", port=8099))
        after = stack.enter_context(_upstream(gateway_setup, "server"))
        assert before and after and after != before
        # Well below the 30 s the gateway once kept an address; the setting is 5 s.
        assert reached(box, 15) == "200", box.logs()


def _fill(setup: Setup, volume: str, pems: Path, names: str = "*") -> None:
    """Copies the files names (a glob) of pems into volume as the ca-issuer leaves them.

    Over existing files at worst: in place (same inode) and in the same second (same mtime), the
    one case in which nginx would keep serving cached TLS objects across a reload.
    """
    uid = _issuer_uid()
    fill = (
        "ref=; [ -e /certs/gateway.key ] && touch -r /certs/gateway.key /tmp/ref && ref=1;"
        f' cp /pems/{names} /certs/ && {{ [ -z "$ref" ] || touch -r /tmp/ref /certs/*; }}'
        f" && chown -R {uid}:{uid} /certs && chmod 0644 /certs/*.pem"
        " && chmod 0600 /certs/gateway.key"
    )
    run = [setup.docker, "run", "--rm", "-v", f"{volume}:/certs", "-v", f"{pems}:/pems:ro"]
    run += ["--entrypoint", "sh", setup.tag, "-c", fill]
    result = subprocess.run(run, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def _served(box: Gateway) -> bytes:
    """The leaf the repo plane presents, DER."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    with (
        socket.create_connection((box.address(), 8445), timeout=WAIT) as raw,
        context.wrap_socket(raw) as tls,
    ):
        served = tls.getpeercert(binary_form=True)
    assert served, "no certificate presented"
    return served


def _leaf(pems: Path) -> bytes:
    pem = (pems / "gateway-fullchain.pem").read_bytes()
    return x509.load_pem_x509_certificate(pem).public_bytes(serialization.Encoding.DER)


def _started(box: Gateway) -> str:
    template = "{{.State.StartedAt}} {{.RestartCount}}"
    inspect = [box.docker, "inspect", "--format", template, box.name]
    return subprocess.run(inspect, capture_output=True, text=True).stdout.strip()


def test_renewed_tls_material_is_served_without_a_restart_and_a_torn_pair_waits(
    gateway_setup, tmp_path
):
    setup = gateway_setup
    sets = []
    for index in range(3):
        pems = tmp_path / f"pems{index}"
        pems.mkdir()
        _tls_material(pems)
        sets.append(pems)
    volume = f"{setup.prefix}-renew-{uuid.uuid4().hex[:8]}"
    created = subprocess.run([setup.docker, "volume", "create", volume], capture_output=True)
    assert created.returncode == 0, created.stderr
    try:
        _fill(setup, volume, sets[0])
        env = ("CERT_CHECK_INTERVAL=1",)
        with _gateway(setup, _compose_gateway(), certs=volume, env=env) as box:
            assert box.answer() == "200", box.logs()
            assert _served(box) == _leaf(sets[0])
            started = _started(box)

            def serves(pems: Path) -> bool:
                deadline = time.monotonic() + WAIT
                while time.monotonic() < deadline:
                    if _served(box) == _leaf(pems):
                        return True
                    time.sleep(0.5)
                return False

            _fill(setup, volume, sets[1])
            assert serves(sets[1]), box.logs()

            # Only the certificates of the third set: their key is still the second's.
            _fill(setup, volume, sets[2], "*.pem")
            deadline = time.monotonic() + WAIT
            while "nginx -t scheitert noch" not in box.logs():
                assert time.monotonic() < deadline, box.logs()
                time.sleep(0.5)
            assert _served(box) == _leaf(sets[1]), box.logs()
            assert box.running(), box.logs()

            _fill(setup, volume, sets[2], "gateway.key")
            assert serves(sets[2]), box.logs()
            assert _started(box) == started
            assert box.status(1)["Name"] == "nginx"
    finally:
        subprocess.run([setup.docker, "volume", "rm", "-f", volume], capture_output=True)


def _healthz_listener() -> tuple[str, list[Directive]]:
    """The port and block of the one server that listens on 127.0.0.1 only."""
    local = [
        (listen[0], block)
        for listen_args, block in ((_args(b, "listen"), b) for b in _servers().values())
        for listen in listen_args
        if listen[0].startswith("127.0.0.1:")
    ]
    assert len(local) == 1, local
    ((address, block),) = local
    assert _args(block, "listen") == [[address]], "no ssl, no default_server"
    return address.removeprefix("127.0.0.1:"), block


def _seconds(duration: str) -> int:
    value = re.fullmatch(r"(?:(\d+)m)?(?:(\d+)s)?", str(duration))
    assert value and any(value.groups()), duration
    return int(value[1] or 0) * 60 + int(value[2] or 0)


def test_the_gateway_healthcheck_asks_a_plain_listener_on_localhost_for_healthz():
    port, block = _healthz_listener()
    locations = {tuple(d.args): d.block for d in block if d.name == "location"}
    assert _args(locations[("=", "/healthz")], "return")[0][0] == "200"

    healthcheck = _compose_gateway()["healthcheck"]
    url = f"http://127.0.0.1:{port}/healthz"
    assert healthcheck["test"] == ["CMD", "wget", "-q", "-O", "/dev/null", url]
    # The entrypoint waits up to 120 s for the TLS material before nginx starts.
    assert _seconds(healthcheck["start_period"]) >= 120


def test_in_the_container_the_healthcheck_passes_and_the_listener_stays_local(gateway_setup):
    port, _ = _healthz_listener()
    command = _compose_gateway()["healthcheck"]["test"][1:]
    with _gateway(gateway_setup, _compose_gateway()) as box:
        assert box.answer() == "200", box.logs()
        check = box.exec(*command)
        assert check.returncode == 0, (check, box.logs())

        wrong = [arg.replace(f":{port}/", f":{int(port) + 1}/") for arg in command]
        assert wrong != command
        assert box.exec(*wrong).returncode != 0

        remote = ["wget", "-q", "-T", "3", "-O", "/dev/null", f"http://{box.name}:{port}/healthz"]
        result = subprocess.run(
            [box.docker, "exec", gateway_setup.client, *remote], capture_output=True, text=True
        )
        assert result.returncode != 0, result
