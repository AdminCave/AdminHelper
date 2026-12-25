# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Limits compose sets on every service of the shipped stack.

No process in any container gains privileges on exec (no-new-privileges): setuid bits and file
capabilities stay without effect. The entrypoints that drop to an unprivileged user (setpriv,
su-exec, nginx's workers) do so from root through system calls and are not affected.

Every service has a process limit (pids_limit), generous by the structure of the service, so
that a runaway process (a hook script that forks without end, say) exhausts its own container
and not the host. The server's must leave room for one thread pool per uvicorn worker and the
hook processes on top.

Every service also has a memory limit (mem_limit), far above what it needs idle, so that a leak or
a runaway query uses up its own container's memory and not the host's.

The monitoring checks run `ping` as the image's app user. Under no-new-privileges a setuid or
file-capability `ping` gains nothing and falls back to ICMP datagram sockets, which the kernel
grants only to the groups in net.ipv4.ping_group_range; compose sets the range itself, whatever
the engine defaults to.

Every service drops all capabilities and adds back only those its entrypoint needs as root
before it switches to its own user: CHOWN and DAC_OVERRIDE to hand its mounted paths to that
user, SETUID and SETGID for the switch, for postgres also FOWNER (its entrypoint changes the
mode of directories the user postgres holds already). None adds a capability outside Docker's
default set, which leaves DAC_READ_SEARCH out on purpose (DAC_OVERRIDE walks the user's
directories as well).
The gateway's nginx master and frps keep theirs (test_gateway_container.py,
test_compose_frps.py).

The gateway sits on front, with the server, and on pki, with the ca-issuer: not on default,
where victoria and monitoring answer without authentication.

Every service caps its logs with the same json-file options (x-logging).

The tunnel edge network frpedge, on which frps sits alone, runs without IP masquerading: frps
only accepts connections, so its published ports keep working, and the packets it sends itself
leave the host with the container's address. The other networks keep Docker's default.

redis has no auth and sits on a network of its own, internal, with its two users server and
scheduler: no other service reaches it. It runs redis-server itself as the image's user redis, not
the image's entrypoint, which loads every module the image ships.

The CA root passphrase reaches the ca-issuer as a compose secret, a file under /run/secrets, and
not as an environment variable: no service's environment carries it, so it stays out of
`docker inspect` and /proc/<pid>/environ. Compose takes the secret from CA_ROOT_PASSPHRASE in
the project's .env; without that line `docker compose up` aborts, so .env.example keeps it
active (update.sh adds missing active lines to an existing .env). Compose leaves a secret's
content out of the configuration hash it compares on `up`, so the ca-issuer carries a label that
only says whether a value is set: emptying the value changes the label, `up -d` recreates the
container, and the old passphrase file goes with it.

The server always trusts the gateway service, by its name, to forward the client address:
compose puts `gateway` in front of whatever TRUSTED_PROXIES the .env adds, so the per-address
rate limits, ALLOWED_IPS and the audit log see the client rather than the gateway. The
scheduler runs the same image but takes no HTTP requests and trusts no proxy.

Only the base file is read: docker-compose.test.yml carries `!override`, which `yaml.safe_load`
refuses, and the shipped topology is the base file anyway.
"""

import re
from pathlib import Path

import yaml

_ROOT = Path(__file__).resolve().parents[3]
_COMPOSE = _ROOT / "docker-compose.yml"
_ENV_EXAMPLE = _ROOT / ".env.example"
_NO_NEW_PRIVILEGES = "no-new-privileges:true"
_MASQUERADE = "com.docker.network.bridge.enable_ip_masquerade"
_PASSPHRASE_SECRET = "ca_root_passphrase"
_PASSPHRASE_LABEL = "com.admincave.adminhelper.ca-root-passphrase-present"
# ${VAR:+word}: `word` when the value is set and not empty, else nothing. Unset or empty, the
# server trusts the gateway alone; set, the gateway and the entries of the .env.
_SERVER_TRUSTED_PROXIES = "gateway${TRUSTED_PROXIES:+,${TRUSTED_PROXIES}}"
# Compose reads the units of a byte value as powers of 1024: 8g is 8 GiB.
_BYTE_UNITS = {"k": 1024, "m": 1024**2, "g": 1024**3}


def _compose() -> dict:
    return yaml.safe_load(_COMPOSE.read_text(encoding="utf-8"))


def _services() -> dict:
    return _compose()["services"]


def _entries(service: dict, key: str) -> dict[str, str]:
    """A service's `environment:` or `labels:`, list form (`- KEY=value`) or mapping form."""
    entries = service.get(key) or {}
    if isinstance(entries, dict):
        return {name: "" if value is None else str(value) for name, value in entries.items()}
    return dict(entry.split("=", 1) if "=" in entry else (entry, "") for entry in entries)


_SWITCH_USER = ["CHOWN", "DAC_OVERRIDE", "SETGID", "SETUID"]
# Every service with the capabilities it adds back; a new service has to be listed here.
_CAP_ADD = {
    "postgres": ["CHOWN", "DAC_OVERRIDE", "FOWNER", "SETGID", "SETUID"],
    "db-init": [],
    "server": _SWITCH_USER,
    "scheduler": _SWITCH_USER,
    "gateway": ["CHOWN", "DAC_OVERRIDE", "SETGID", "SETUID"],
    "ca-issuer": _SWITCH_USER,
    "redis": [],
    "frps": ["DAC_OVERRIDE", "KILL", "SETGID", "SETUID"],
    "monitoring": _SWITCH_USER,
    "victoria": [],
    "pg-backup": [],
}


def test_no_process_in_any_service_gains_privileges_on_exec():
    services = _services()
    hardened = {
        name
        for name, service in services.items()
        if _NO_NEW_PRIVILEGES in service.get("security_opt", [])
    }
    assert hardened == set(services)


def test_every_service_has_a_process_limit_and_the_server_room_for_its_workers():
    limits = {name: service.get("pids_limit") for name, service in _services().items()}

    # type() rather than isinstance(): a YAML `true` is a bool, which isinstance counts as int.
    assert {name: limit for name, limit in limits.items() if type(limit) is not int} == {}
    assert {name: limit for name, limit in limits.items() if limit < 128} == {}
    assert limits["server"] >= 2048


def test_every_service_has_a_memory_limit_of_at_least_128m():
    limits = {name: service.get("mem_limit") for name, service in _services().items()}

    malformed = {
        name: limit
        for name, limit in limits.items()
        if not (isinstance(limit, str) and re.fullmatch(r"[1-9][0-9]*[kmg]", limit))
    }
    assert malformed == {}
    sizes = {name: int(limit[:-1]) * _BYTE_UNITS[limit[-1]] for name, limit in limits.items()}
    assert {name: limit for name, limit in limits.items() if sizes[name] < 128 * 1024**2} == {}


def test_the_names_of_the_gateways_upstreams_stay_in_dockers_dns():
    # Without the option Docker passes the name of a stopped service on to the host's DNS servers.
    assert _services()["gateway"].get("dns_opt") == ["ndots:1"]


def test_services_without_an_outside_target_ask_only_dockers_dns():
    services = _services()
    for name in ("db-init", "pg-backup"):
        assert services[name].get("dns_opt") == ["ndots:1"], name
        # Without it a host's search domain is appended, and that name does go on to its DNS.
        assert services[name].get("dns_search") == ".", name


def test_every_service_drops_all_capabilities_and_adds_back_only_its_own():
    services = _services()

    assert {
        name: s.get("cap_drop") for name, s in services.items() if s.get("cap_drop") != ["ALL"]
    } == {}
    assert {name: sorted(s.get("cap_add", [])) for name, s in services.items()} == _CAP_ADD
    # Docker's default set, as moby's oci/caps/defaults.go lists it.
    docker_defaults = {
        "CHOWN",
        "DAC_OVERRIDE",
        "FSETID",
        "FOWNER",
        "MKNOD",
        "NET_RAW",
        "SETGID",
        "SETUID",
        "SETFCAP",
        "SETPCAP",
        "NET_BIND_SERVICE",
        "SYS_CHROOT",
        "KILL",
        "AUDIT_WRITE",
    }
    outside = {n: sorted(set(s.get("cap_add", [])) - docker_defaults) for n, s in services.items()}
    assert {n: caps for n, caps in outside.items() if caps} == {}


def test_the_gateway_shares_no_network_with_victoria_or_monitoring():
    compose = _compose()
    services = compose["services"]
    front = {name for name, s in services.items() if "front" in s.get("networks", [])}
    gateway = set(services["gateway"]["networks"])

    assert gateway == {"front", "pki"}
    assert front == {"gateway", "server"}
    # Not internal: the gateway publishes its ports.
    assert (compose["networks"]["front"] or {}).get("internal", False) is False
    for name in ("victoria", "monitoring"):
        assert gateway.isdisjoint(services[name].get("networks", ["default"])), name


def test_every_service_caps_its_logs():
    compose = _compose()
    capped = compose["x-logging"]

    assert capped["options"].get("max-size")
    assert {
        n: s.get("logging") for n, s in compose["services"].items() if s.get("logging") != capped
    } == {}


def test_the_monitoring_app_user_may_open_icmp_datagram_sockets():
    sysctls = _services()["monitoring"].get("sysctls", {})
    assert sysctls.get("net.ipv4.ping_group_range") == "0 2147483647"


def test_frpedge_runs_without_ip_masquerading_and_holds_frps_alone():
    compose = _compose()
    frpedge = compose["networks"]["frpedge"] or {}
    on_frpedge = {
        name
        for name, service in compose["services"].items()
        if "frpedge" in service.get("networks", [])
    }

    # The string: compose refuses a YAML bool as a driver option.
    assert (frpedge.get("driver_opts") or {}).get(_MASQUERADE) == "false"
    # Not internal: frps is the public edge and needs its published ports.
    assert frpedge.get("internal", False) is False
    assert on_frpedge == {"frps"}


def test_the_other_networks_keep_ip_masquerading():
    networks = _compose()["networks"]
    options = {
        name: (networks[name] or {}).get("driver_opts") or {}
        for name in ("default", "front", "pki", "redis")
    }
    assert {name: opts[_MASQUERADE] for name, opts in options.items() if _MASQUERADE in opts} == {}


def test_redis_sits_on_an_internal_network_of_its_own_with_server_and_scheduler():
    compose = _compose()
    members = {
        name: service.get("networks", ["default"])
        for name, service in compose["services"].items()
        if "redis" in service.get("networks", [])
    }

    assert (compose["networks"]["redis"] or {}).get("internal") is True
    assert members == {
        "redis": ["redis"],
        "server": ["default", "redis", "front"],
        "scheduler": ["default", "redis"],
    }


def test_redis_runs_redis_server_itself_as_the_user_redis():
    redis = _services()["redis"]

    # Not the image's docker-entrypoint.sh: it adds a --loadmodule for every module of the image.
    assert redis.get("entrypoint") == ["redis-server"]
    assert redis.get("user") == "redis"
    assert redis.get("cap_drop") == ["ALL"]
    assert "cap_add" not in redis
    assert not any("loadmodule" in arg for arg in redis.get("command", []))


def test_no_service_carries_the_ca_root_passphrase_in_its_environment():
    carriers = {
        name
        for name, service in _services().items()
        if "CA_ROOT_PASSPHRASE" in _entries(service, "environment")
    }
    assert carriers == set()


def test_the_ca_issuer_reads_the_passphrase_from_a_secret_taken_from_the_env_file():
    compose = _compose()
    ca_issuer = compose["services"]["ca-issuer"]

    assert (
        _entries(ca_issuer, "environment").get("CA_ROOT_PASSPHRASE_FILE")
        == f"/run/secrets/{_PASSPHRASE_SECRET}"
    )
    # The short form: compose mounts it as /run/secrets/<name>, the path above.
    assert _PASSPHRASE_SECRET in ca_issuer.get("secrets", [])
    assert (compose.get("secrets") or {}).get(_PASSPHRASE_SECRET) == {
        "environment": "CA_ROOT_PASSPHRASE"
    }


def test_emptying_the_passphrase_changes_a_label_of_the_ca_issuer():
    label = _entries(_services()["ca-issuer"], "labels").get(_PASSPHRASE_LABEL, "")

    # ${VAR:+word}: `word` when the value is set and not empty, else the empty string. The
    # word must not be the value itself, or the passphrase would land in the labels.
    assert re.fullmatch(r"\$\{CA_ROOT_PASSPHRASE:\+[^${}]+\}", label), (
        f"{_PASSPHRASE_LABEL}: {label!r}"
    )


def test_env_example_keeps_the_passphrase_line_active_and_empty():
    lines = _ENV_EXAMPLE.read_text(encoding="utf-8").splitlines()
    assert [line for line in lines if line.startswith("CA_ROOT_PASSPHRASE=")] == [
        "CA_ROOT_PASSPHRASE="
    ]


def test_the_server_always_trusts_the_gateway_and_takes_further_proxies_from_the_env_file():
    environment = _entries(_services()["server"], "environment")
    assert environment.get("TRUSTED_PROXIES") == _SERVER_TRUSTED_PROXIES


def test_the_scheduler_trusts_no_proxy():
    assert "TRUSTED_PROXIES" not in _entries(_services()["scheduler"], "environment")


def test_pg_backup_runs_only_in_the_backup_profile():
    """The daily DB backup ships as a service an update keeps (R-1713): COMPOSE_PROFILES=backup
    in .env switches it on, without it `docker compose up` leaves it out. Its hardening is
    checked with every other service above."""
    assert _services()["pg-backup"].get("profiles") == ["backup"]


def test_pg_backup_reaches_only_its_own_dump_directory():
    """backups/ holds the archives of backup.sh, which restore.sh and update.sh take as the host's
    own (R-1841): the container gets only backups/pg, as the image's postgres (70:70, which
    install.sh and update.sh hand that directory to) and without capabilities."""
    services = _services()
    pg_backup = services["pg-backup"]
    assert "./backups/pg:/backups" in pg_backup["volumes"]
    assert pg_backup.get("user") == "70:70"
    assert pg_backup.get("cap_drop") == ["ALL"]
    for name, service in services.items():
        for volume in service.get("volumes", []):
            source = (
                volume.split(":", 1)[0] if isinstance(volume, str) else volume.get("source", "")
            )
            assert source.rstrip("/") not in ("./backups", "backups"), name


def test_pg_backup_writes_owner_only_files():
    """The dumps hold the whole database: the script the service runs sets umask 077 before
    its first pg_dump, as backup.sh keeps its archives owner-only."""
    script = (_ROOT / "scripts" / "pg-backup.sh").read_text(encoding="utf-8")
    code = [line.strip() for line in script.splitlines() if not line.lstrip().startswith("#")]
    first_dump = next(i for i, line in enumerate(code) if line.startswith("pg_dump"))
    assert "umask 077" in code[:first_dump]
