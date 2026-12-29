#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""vm.py — ephemeral Proxmox VMs for AdminHelper's heavy test tiers.

    python3 scripts/vm/vm.py <verb> [options]

Verbs: doctor clone wait ssh sync run pull snap rollback delsnap destroy reap
list bake import. Python 3 standard library only — no proxmoxer, no pvesh, no qm: the
REST API is the whole surface, and a dependency for ~25 endpoints buys nothing a
hermetic test could not give us (spec: docs/features/harness-stufe-2.md).

Configuration comes from ~/.config/adminhelper/pve.env (a 0600 file of KEY=VALUE
lines, read, never sourced — where the token belongs) and from
.claude/settings.local.json -> "env" (gitignored, the fallback). pve.env wins over
the settings file, and a real environment variable of the same name wins over
both, so a runner can inject its own without a file (R-0229). Keys:

    AH_PVE_URL NODE TOKEN CA STORAGE BRIDGE POOL VMID_RANGE IMPORT_STORAGE
    AH_VM_SSH_KEY MAX LINKED REMOTE_DIR

State lives on the hypervisor, as tags: every VM this tool creates carries
`ah` plus `role-…`, `lane-…`, `sc-…`, `ttl-<epoch>`, `tpl-…`. A VM without the
`ah` tag is none of our business — every destructive verb refuses it (exit 2),
which is what keeps a wrong VMID from eating a homelab VM.

Exit codes: 0 ok · 1 the thing you ran failed (a remote command's own exit) ·
2 usage, or a refusal to touch something that is not ours · 74 infrastructure
(API, capacity, no IP, missing privilege) — the class heavy.sh sorts away as
`infra` instead of reporting a red test.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import lzma
import os
import re
import shlex
import shutil
import ssl
import stat
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# Everything this tool caches locally. Gitignored, and small on purpose: the
# hypervisor's tags are the state, this is only what ssh and the wrappers need.
# Overridable by the same name scripts/vm/lib.sh uses, so the shell side and
# this one can never disagree about whose lane a VM is on.
VM_STATE_DIR = os.environ.get("AH_VM_STATE_DIR") or os.path.join(ROOT, ".vm")

# Time bounds. Every one of them exists because something hung once: an
# unbounded HTTP call, a UPID poll that never ended, a lock that never cleared.
HTTP_TIMEOUT = 30  # seconds per request
TASK_POLL_MIN = 1.0  # UPID poll backoff 1 s -> 5 s
TASK_POLL_MAX = 5.0
TASK_LIMIT = 300  # clone/snapshot/destroy tasks; a bake's `run` has its own
LOCK_RETRY_LIMIT = 60  # window for "can't lock file"; measured collisions clear in ~12 s
CLONE_LIMIT_LINKED = 300  # measured: 2 s
CLONE_LIMIT_FULL = 1800  # measured: ~11 min on the thin pool
WAIT_TIMEOUT = 900  # agent ping -> IP -> ssh
AGENT_POLL = 5
SSH_CONNECT_TIMEOUT = 5
UPLOAD_TIMEOUT = 300  # per socket operation; pveproxy answers only once the whole body is in
RSYNC_IO_TIMEOUT = 300  # seconds without any data moving before rsync gives up
UPLOAD_CHUNK = 1024 * 1024

# A locked config is not an error worth failing on: PVE holds the lock for a few
# seconds after `rollback --start`, and it surfaces in TWO shapes — as HTTP 500
# ("VM is locked (rollback)") and, more treacherously, as a task that was
# accepted with a UPID and 200 and then ended with `exitstatus: can't lock file`.
# Retrying only on the HTTP shape would miss the one that looks like success
# (see scripts/vm/tests/README.md).
LOCK_MARKERS = ("can't lock file", "VM is locked")

DEFAULTS = {
    "AH_PVE_VMID_RANGE": "3000-3999",
    "AH_VM_SSH_KEY": "~/.config/adminhelper/vm_ed25519",
    # The capstone holds seven leases at once, so a cap below that would break
    # the very run it is meant to protect. It is a runaway guard, not a budget.
    "AH_VM_MAX": "8",
    "AH_VM_LINKED": "1",
    "AH_VM_REMOTE_DIR": "~/adminhelper",
}
# This user's Proxmox access, beside the token files runner-env.sh reads: a file
# only its owner can read, so the token no longer has to sit in the `env` block
# Claude Code exports into every session (R-0229). Expanded when it is read, so a
# test can point it elsewhere.
PVE_ENV_FILE = "~/.config/adminhelper/pve.env"
# The only keys either file may set; vm.py reads no others, and lib.sh exports
# exactly these.
FILE_KEY = re.compile(r"AH_(PVE|VM)_[A-Za-z0-9_]+")
# White space in pve.env is what bash's read and runner-env.sh strip: the ASCII kind.
ASCII_SPACE = " \t\r\v\f"
# Keys that only ever come from the file or the environment, so they need no
# default. Presence is not checked here — Config.__getitem__ raises on access,
# which is what keeps `vm.py list` from demanding a bake profile.
ENV_KEYS = (
    "AH_PVE_URL",
    "AH_PVE_NODE",
    "AH_PVE_TOKEN",
    "AH_PVE_CA",
    "AH_PVE_STORAGE",
    "AH_PVE_BRIDGE",
    "AH_PVE_POOL",
    # Only `import` and the privilege check of `doctor` read it.
    "AH_PVE_IMPORT_STORAGE",
)


class VmError(Exception):
    """Base for everything main() turns into an exit code."""

    code = 1


class Usage(VmError):
    """Bad arguments, or a refusal to touch a VM that is not ours."""

    code = 2


class Infra(VmError):
    """The hypervisor, the network or the capacity said no."""

    code = 74


# ── configuration ────────────────────────────────────────────────────────────
def read_pve_env(path: str) -> dict:
    """The AH_PVE_*/AH_VM_* lines of pve.env.

    The AH_PVE_* lines are read as runner-env.sh reads them, and hooks_test holds the
    two to one result: lines end at \n, white space is the ASCII kind, one pair of
    quotes goes, an empty value is no value, a file with a NUL byte or one that is no
    UTF-8 is refused (R-0253). AH_VM_* is read only here; runner-env.sh sets AH_VM_MAX
    itself.

    {} when the file does not exist. Otherwise it must be a regular file, no link,
    mode 600, owned by this user, in a directory group and others cannot write —
    a token file somebody else can read or replace is a finding, not a fallback,
    so anything else is a Usage error. No message names a value from the file.
    """
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return {}
    except OSError as exc:
        raise Usage("cannot read %s: %s" % (path, exc.strerror)) from exc
    if stat.S_ISLNK(st.st_mode):
        raise Usage("%s is a symlink — a token file must be a regular file" % path)
    if not stat.S_ISREG(st.st_mode):
        raise Usage("%s is not a regular file" % path)
    mode = stat.S_IMODE(st.st_mode)
    if mode != 0o600:
        raise Usage("%s is mode %o, must be 600 — chmod 600 %s" % (path, mode, shlex.quote(path)))
    if st.st_uid != os.getuid():
        raise Usage("%s belongs to somebody else" % path)
    folder = os.path.dirname(path)
    try:
        dmode = stat.S_IMODE(os.stat(folder).st_mode)
    except OSError as exc:
        raise Usage("cannot read %s: %s" % (folder, exc.strerror)) from exc
    if dmode & 0o022:
        raise Usage(
            "%s is mode %o — group and others must not write here (chmod 700 %s)"
            % (folder, dmode, shlex.quote(folder))
        )
    try:
        # newline="": text mode would make a lone \r a line end, bash read does not.
        with open(path, encoding="utf-8", newline="") as fh:
            text = fh.read()
    except (OSError, UnicodeDecodeError) as exc:
        raise Usage("cannot read %s: %s" % (path, type(exc).__name__)) from exc
    if "\0" in text:
        raise Usage("%s contains a NUL byte" % path)
    lines = text.split("\n")
    values = {}
    for line in lines:
        line = line.strip(ASCII_SPACE)
        if line.startswith("export") and line[6:7] and line[6] in ASCII_SPACE:
            line = line[6:].lstrip(ASCII_SPACE)
        key, sep, value = line.partition("=")
        if not sep or not FILE_KEY.fullmatch(key):
            continue  # a comment, a blank line or a key that is none of ours
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if value:  # empty counts as unset, as it does in the environment
            values[key] = value  # a later line wins
    return values


def file_values(root: str = ROOT) -> dict:
    """The AH_PVE_*/AH_VM_* values of both files, pve.env over settings.local.json.

    Config.load puts the environment on top; vm_load_env in lib.sh exports the same
    values, so the shell side and this one cannot disagree about where a key is from.
    """
    path = os.path.join(root, ".claude", "settings.local.json")
    try:
        with open(path) as fh:
            values = {
                k: v for k, v in json.load(fh).get("env", {}).items() if FILE_KEY.fullmatch(k)
            }
    except FileNotFoundError:
        values = {}
    except (OSError, ValueError, AttributeError, TypeError) as exc:
        # AttributeError/TypeError cover a settings file whose top level is
        # not an object — a broken config must not surface as a traceback.
        raise Usage("cannot read %s: %s" % (path, exc)) from exc
    values.update(read_pve_env(os.path.expanduser(PVE_ENV_FILE)))
    return values


class Config:
    def __init__(self, values: dict):
        self.values = values

    @classmethod
    def load(cls, root: str = ROOT, environ=None) -> Config:
        environ = os.environ if environ is None else environ
        values = dict(DEFAULTS)
        values.update(file_values(root))
        # The environment wins over the file so `ah-runner` (stage 4) can hand a
        # job its own token without writing one to disk.
        for key in list(values) + list(ENV_KEYS):
            if environ.get(key):
                values[key] = environ[key]
        return cls({k: str(v) for k, v in values.items()})

    def __getitem__(self, key: str) -> str:
        value = self.values.get(key, "")
        if not value:
            raise Usage(
                "%s is not configured (%s, or .claude/settings.local.json -> env)"
                % (key, PVE_ENV_FILE)
            )
        return value

    def get(self, key: str, default: str = "") -> str:
        return self.values.get(key) or default

    def flag(self, key: str, default: bool) -> bool:
        raw = self.values.get(key)
        if raw in (None, ""):
            return default
        # A JSON `false` in settings.local.json arrives here as "False" — casing
        # is not the author's mistake to pay for.
        return raw.strip().lower() not in ("0", "false", "no", "off")

    def path(self, key: str) -> str:
        return os.path.expanduser(self[key])

    def vmid_range(self) -> tuple[int, int]:
        raw = self["AH_PVE_VMID_RANGE"]
        match = re.fullmatch(r"\s*(\d+)\s*-\s*(\d+)\s*", raw)
        if not match:
            raise Usage("AH_PVE_VMID_RANGE must read '<low>-<high>', got %r" % raw)
        low, high = int(match.group(1)), int(match.group(2))
        if low >= high:
            raise Usage("AH_PVE_VMID_RANGE is empty or inverted: %r" % raw)
        return low, high


# ── HTTP ─────────────────────────────────────────────────────────────────────
class Api:
    """The Proxmox REST surface: one request method, one task waiter."""

    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.node = cfg["AH_PVE_NODE"]
        self.base = cfg["AH_PVE_URL"].rstrip("/") + "/api2/json"
        self._ctx = None

    def context(self) -> ssl.SSLContext:
        if self._ctx is None:
            ca = self.cfg.path("AH_PVE_CA")
            if not os.path.exists(ca):
                raise Usage("AH_PVE_CA does not exist: %s" % ca)
            ctx = ssl.create_default_context(cafile=ca)
            # The homelab root CA carries no keyUsage extension, which Python
            # 3.13 rejects under VERIFY_X509_STRICT. Dropping that one flag keeps
            # full chain + hostname verification (so AH_PVE_URL must use a name
            # from the certificate's SAN); the alternative on offer elsewhere,
            # verify_mode = CERT_NONE, would not.
            ctx.verify_flags &= ~ssl.VERIFY_X509_STRICT
            self._ctx = ctx
        return self._ctx

    def request(
        self,
        method: str,
        path: str,
        params: dict | None = None,
        body: dict | None = None,
        lock_retry: bool = False,
    ):
        """One call, exactly one retry. Returns the unwrapped `data` value.

        `lock_retry` is for the calls that produce no task and can still lose
        the race against a config lock — `PUT config` above all, which is how a
        fresh clone gets its tags and how `run --extend` renews a lease. Without
        it those would surface the recorded HTTP 500 "VM is locked (rollback)"
        as a hard exit 74 (fixtures/err_vm_locked.json).
        """
        if lock_retry:
            return self._while_locked(lambda: self._send(method, path, params, body))
        return self._send(method, path, params, body)

    def _send(self, method: str, path: str, params: dict | None, body: dict | None):
        url = self.base + path
        # PVE answers DELETE-with-a-body with 501 "Unexpected content for method
        # 'DELETE'" — so a DELETE's parameters go into the query string, always.
        if method == "DELETE" and body:
            params = dict(params or {}, **body)
            body = None
        if params:
            url += "?" + urllib.parse.urlencode(params)
        data = urllib.parse.urlencode(body).encode() if body else None

        for attempt in (0, 1):
            try:
                return self._once(method, url, data)
            except Infra as exc:
                # One retry covers a restarting pveproxy and a dropped
                # connection. It is safe even for `clone`, whose only
                # non-idempotent effect is pinned to an explicit `newid`: the
                # second attempt would hit "config file already exists" rather
                # than build a second VM.
                if attempt == 0 and getattr(exc, "retryable", False):
                    time.sleep(1)
                    continue
                # `retried` is how the caller tells "the VMID was already taken"
                # apart from "our own first attempt landed and only its answer
                # was lost" — the second one leaves a VM behind.
                exc.retried = attempt > 0
                raise

    def _once(self, method: str, url: str, data, headers: dict | None = None, timeout=HTTP_TIMEOUT):
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Authorization", "PVEAPIToken=" + self.cfg["AH_PVE_TOKEN"])
        for name, value in (headers or {}).items():
            req.add_header(name, value)
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=self.context()) as resp:
                return _unwrap(resp.read().decode())
        except urllib.error.HTTPError as exc:
            raise _http_error(exc, method, url) from exc
        except (urllib.error.URLError, OSError, ValueError) as exc:
            err = Infra("%s %s: %s" % (method, _redact(url), exc))
            err.retryable = True
            raise err from exc

    def upload(self, storage: str, content: str, path: str, filename: str, sha256: str) -> str:
        """Stream one file into a storage as `filename`; returns the UPID of PVE's copy task.

        Exactly one attempt, unlike `_send`: the body is a generator the first
        attempt has used up. pveproxy refuses a chunked body, so the length goes
        in front; it checks the sha256 itself before the file lands, and the
        file part has to come after the fields it is checked against.
        """
        boundary = "ah-" + uuid.uuid4().hex
        fields = (("content", content), ("checksum-algorithm", "sha256"), ("checksum", sha256))
        head = "".join(
            '--%s\r\nContent-Disposition: form-data; name="%s"\r\n\r\n%s\r\n' % (boundary, k, v)
            for k, v in fields
        )
        head += (
            '--%s\r\nContent-Disposition: form-data; name="filename"; filename="%s"\r\n'
            "Content-Type: application/octet-stream\r\n\r\n" % (boundary, filename)
        )
        head_bytes = head.encode()
        tail = ("\r\n--%s--\r\n" % boundary).encode()

        def body():
            yield head_bytes
            with open(path, "rb") as fh:
                while chunk := fh.read(UPLOAD_CHUNK):
                    yield chunk
            yield tail

        size = len(head_bytes) + os.path.getsize(path) + len(tail)
        return self._once(
            "POST",
            self.base + "/nodes/%s/storage/%s/upload" % (self.node, storage),
            body(),
            headers={
                "Content-Type": "multipart/form-data; boundary=" + boundary,
                "Content-Length": str(size),
            },
            timeout=UPLOAD_TIMEOUT,
        )

    # ── tasks ────────────────────────────────────────────────────────────────
    def wait_task(self, upid: str, limit: int = TASK_LIMIT) -> dict:
        """Poll a UPID to `stopped`. Raises Infra unless it ended OK."""
        deadline = time.monotonic() + limit
        delay = TASK_POLL_MIN
        quoted = urllib.parse.quote(upid, safe="")
        while True:
            status = self._send(
                "GET", "/nodes/%s/tasks/%s/status" % (self.node, quoted), None, None
            )
            if status.get("status") == "stopped":
                exitstatus = status.get("exitstatus") or ""
                if exitstatus != "OK":
                    raise Infra("task %s failed: %s" % (status.get("type", "?"), exitstatus))
                return status
            if time.monotonic() >= deadline:
                raise Infra("task %s did not finish within %ds" % (status.get("type", "?"), limit))
            time.sleep(delay)
            delay = min(delay * 2, TASK_POLL_MAX)

    def task(
        self,
        method: str,
        path: str,
        params: dict | None = None,
        body: dict | None = None,
        limit: int = TASK_LIMIT,
    ) -> dict:
        """Submit a task-producing call and wait for it, retrying while locked."""

        def submit():
            upid = self._send(method, path, params, body)
            return self.wait_task(upid, limit)

        return self._while_locked(submit)

    def _while_locked(self, call):
        """Repeat `call` while the config lock is the only thing in the way."""
        deadline = time.monotonic() + LOCK_RETRY_LIMIT
        while True:
            try:
                return call()
            except Infra as exc:
                if not (_is_lock(str(exc)) and time.monotonic() < deadline):
                    raise
                time.sleep(2)


def _unwrap(text: str):
    try:
        return json.loads(text).get("data")
    except ValueError:
        # Some error paths answer in plain text (the DELETE-with-body 501 does).
        return text


def _http_error(exc: urllib.error.HTTPError, method: str, url: str) -> VmError:
    raw = ""
    # A body we cannot read must not mask the status.
    with contextlib.suppress(Exception):
        raw = exc.read().decode(errors="replace")
    message = raw
    try:
        message = json.loads(raw).get("message") or raw
    except ValueError:
        pass
    message = message.strip()
    if exc.code == 403:
        # "Permission check failed (/vms/100, VM.Audit)" — name the missing
        # privilege, because that is the one thing an operator must act on.
        match = re.search(r"\(([^,]+),\s*([^)]+)\)", message)
        if match:
            return Infra("privilege: %s missing on %s" % (match.group(2), match.group(1)))
        return Infra("privilege: %s" % message)
    err = Infra("%s %s: HTTP %d %s" % (method, _redact(url), exc.code, message))
    err.retryable = exc.code >= 500 and not _is_lock(message)
    return err


def _is_lock(message: str) -> bool:
    return any(marker in message for marker in LOCK_MARKERS)


def _redact(url: str) -> str:
    """Paths are fine in a log; a query string may carry an ssh key."""
    return url.split("?", 1)[0]


# ── the pool's own vocabulary ────────────────────────────────────────────────
PROFILES_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "profiles.json")
OURS = "ah"  # the tag that separates our VMs from the homelab's
RESERVE_MB = 4096  # RAM the node keeps for itself, whatever we plan
# Storage types that can hold a linked clone and a snapshot. File-based stores
# manage both only with qcow2 images, which the status endpoint does not reveal —
# they are reported as capable and the first clone would say otherwise.
SNAPSHOT_STORAGE = {"lvmthin", "zfspool", "rbd", "btrfs", "dir", "nfs", "cifs"}
# Privileges each verb needs, by the path the ACL hangs on.
NEEDED_PRIVILEGES = {
    "pool": (
        "VM.Allocate",
        "VM.Audit",
        "VM.Clone",
        "VM.Config.CPU",
        "VM.Config.Cloudinit",
        "VM.Config.Disk",
        "VM.Config.Memory",
        "VM.Config.Network",
        "VM.Config.Options",
        "VM.GuestAgent.Audit",
        "VM.PowerMgmt",
        "VM.Snapshot",
        "VM.Snapshot.Rollback",
    ),
    "storage": ("Datastore.AllocateSpace", "Datastore.Audit"),
    "node": ("Sys.Audit", "VM.Audit"),
    # `import`: the upload needs AllocateTemplate, `import-from` reads the file with Audit.
    "import": ("Datastore.AllocateTemplate", "Datastore.Audit"),
}


def load_profiles(path: str = PROFILES_FILE) -> dict:
    try:
        with open(path) as fh:
            return json.load(fh)
    except (OSError, ValueError) as exc:
        raise Usage("cannot read %s: %s" % (path, exc)) from exc


def tags_of(vm_entry: dict) -> set:
    """Tags are a SET: PVE hands them back sorted alphabetically, never as given."""
    return {t for t in (vm_entry.get("tags") or "").split(";") if t}


def tag_value(tags: set, prefix: str, default: str = "") -> str:
    for tag in tags:
        if tag.startswith(prefix):
            return tag[len(prefix) :]
    return default


def pool_vms(cfg: Config, api: Api) -> list:
    """Every VM the token can see in our pool, tags included.

    /pools/<pool> would read more naturally, but it answers without tags — and
    tags are the only state this tool has (see scripts/vm/tests/README.md).
    """
    pool = cfg["AH_PVE_POOL"]
    entries = api.request("GET", "/cluster/resources", params={"type": "vm"}) or []
    return [v for v in entries if v.get("pool") == pool]


def newest_template(vms: list, template_tag: str) -> dict | None:
    """The template carrying `template_tag`, newest `built-<yyyymmdd>` first."""
    candidates = [v for v in vms if v.get("template") and template_tag in tags_of(v)]
    if not candidates:
        return None
    return max(candidates, key=lambda v: (tag_value(tags_of(v), "built-"), v["vmid"]))


def role_shape(profiles: dict, role: str) -> dict:
    shape = profiles["roles"].get(role)
    if not shape:
        raise Usage("unknown role %r — known: %s" % (role, ", ".join(sorted(profiles["roles"]))))
    return shape


# ── verbs ────────────────────────────────────────────────────────────────────
VERBS = (
    "doctor",
    "clone",
    "wait",
    "ssh",
    "sync",
    "run",
    "pull",
    "snap",
    "rollback",
    "delsnap",
    "destroy",
    "reap",
    "list",
    "bake",
    "import",
)


def parse_duration(text: str) -> int:
    """`8h`, `20m`, `90s`, `2d` -> seconds. A bare number is seconds."""
    match = re.fullmatch(r"\s*(\d+)\s*([smhd]?)\s*", text or "")
    if not match:
        raise Usage("cannot read a duration from %r (try 8h, 20m, 90s)" % text)
    return int(match.group(1)) * {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}[match.group(2)]


def tag_safe(value: str) -> str:
    """Tags are a `;`-separated set of lowercase words. Anything that goes into
    one — or is matched against one — passes through here, so that `--lane Main`
    finds lane `main` and a stray `;` cannot smuggle in a second tag."""
    return re.sub(r"[^a-z0-9-]", "-", (value or "").lower()).strip("-")


GIT_REDIRECTS = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")


def own_state(path: str) -> bool:
    """`path` is the checkout's own .vm, the state the guard below is about."""
    return os.path.realpath(path) == os.path.realpath(os.path.join(ROOT, ".vm"))


def require_untracked_state() -> None:
    """The checkout's own .vm is gitignored state: in a checkout that tracks paths
    under .vm it is not read, whether the lane comes from --lane, AH_LANE or the
    lane file, and a git that cannot say counts as tracked. A state dir elsewhere is
    its caller's to vouch for. lib.sh's vm_lane refuses the same way."""
    try:
        # Without an inherited GIT_DIR/GIT_WORK_TREE/GIT_INDEX_FILE: git would read
        # another index, and tracked paths would pass as untracked.
        env = {k: v for k, v in os.environ.items() if k not in GIT_REDIRECTS}
        listed = subprocess.run(
            ["git", "-C", ROOT, "ls-files", "--", ".vm"],
            capture_output=True,
            text=True,
            timeout=60,
            env=env,
        )
        tracked = listed.returncode != 0 or bool(listed.stdout.strip())
    except (OSError, subprocess.SubprocessError):
        tracked = True
    if tracked:
        raise Usage("this checkout tracks paths under .vm — state there is not read")


def linked_worktree() -> bool:
    """The checkout is one that `git worktree add` made: its git dir is not the common
    one. A git that cannot say counts as linked, the stricter answer."""
    env = {k: v for k, v in os.environ.items() if k not in GIT_REDIRECTS}
    try:
        out = subprocess.run(
            ["git", "-C", ROOT, "rev-parse", "--git-dir", "--git-common-dir"],
            capture_output=True,
            text=True,
            timeout=60,
            env=env,
        )
    except (OSError, subprocess.TimeoutExpired):
        return True
    dirs = out.stdout.split("\n")[:2]
    if out.returncode != 0 or len(dirs) != 2:
        return True
    git_dir, common = (os.path.realpath(os.path.join(ROOT, d)) for d in dirs)
    return git_dir != common


def current_lane(override: str | None = None, environ=None) -> str:
    """--lane, else AH_LANE, else .vm/lane, else `main` (the shared checkout).

    A worktree that `git worktree add` made, with its own .vm and no lane at all, is
    refused: worktree-setup.sh writes .vm/lane, and one made by hand would otherwise run
    on the main checkout's lane without saying so — its reap and sweeps included."""
    environ = os.environ if environ is None else environ
    own = own_state(VM_STATE_DIR)
    if own:
        require_untracked_state()
    lane = override or environ.get("AH_LANE") or ""
    if not lane:
        try:
            with open(os.path.join(VM_STATE_DIR, "lane")) as fh:
                lane = fh.read().strip()
        except OSError:
            lane = ""
    if not tag_safe(lane) and own and linked_worktree():
        raise Usage(
            "this worktree has no .vm/lane — set AH_LANE=<lane>, or AH_LANE=main to run"
            " on the main checkout's lane on purpose"
        )
    return tag_safe(lane) or "main"


def capacity_report(cfg: Config, api: Api, vms: list, need_mb: int, label: str):
    """(spare_mb, detail) — shared by `doctor` and by every verb that clones."""
    node = api.request("GET", "/nodes/%s/status" % cfg["AH_PVE_NODE"])
    free_mb = (node.get("memory", {}).get("free") or 0) // 1024**2
    # What our VMs may still take, not what they were configured for: a running
    # VM's touched RAM is already out of `free`, so charging its full maxmem
    # again would refuse clones the node can carry — while charging nothing
    # would hand out the 5 GB a freshly booted 6 GB box has not claimed yet. For
    # a stopped VM `mem` is 0 and the term is its maxmem. `mem` rides the same
    # lagging resource list as the tags do: a guard rail, not a promise.
    ours = [v for v in vms if OURS in tags_of(v) and not v.get("template")]
    owed = [(v, max(0, (v.get("maxmem") or 0) - (v.get("mem") or 0)) // 1024**2) for v in ours]
    owed_mb = sum(mb for _, mb in owed)
    spare = free_mb - RESERVE_MB - owed_mb - need_mb
    detail = "%d MiB free - %d reserve - %d owed by ours - %d for %s = %d MiB" % (
        free_mb,
        RESERVE_MB,
        owed_mb,
        need_mb,
        label,
        spare,
    )
    if spare < 0 and owed_mb:
        detail += " (ours: %s)" % ", ".join(
            "%d %s %d MiB" % (v["vmid"], v.get("name", "?"), mb) for v, mb in owed if mb
        )
    return spare, detail


def free_vmid(cfg: Config, vms: list) -> int:
    """The smallest free VMID in the clone band — the lower hundred of the range.

    Templates live in the upper hundred so a bake never collides with a lease.
    """
    low, high = cfg.vmid_range()
    last = min(low + 99, high)  # a range narrower than 100 must not run past it
    taken = {v["vmid"] for v in vms}
    for vmid in range(low, last + 1):
        if vmid not in taken:
            return vmid
    raise Infra("no free VMID in %d-%d — the clone band is full" % (low, last))


def free_template_vmid(cfg: Config, vms: list) -> int:
    """The smallest free VMID in the template band — the upper hundred.

    Templates live apart from leases so a bake can never collide with a running
    box, and so `doctor` can say which hundred is which.
    """
    low, high = cfg.vmid_range()
    first = max(low, high - 99)  # a range narrower than 200 must not reach below it
    taken = {v["vmid"] for v in vms}
    for vmid in range(first, high + 1):
        if vmid not in taken:
            return vmid
    raise Infra("no free VMID in %d-%d — the template band is full" % (first, high))


def find_vm(cfg: Config, api: Api, ref: str, vms: list | None = None) -> dict:
    """A VMID or a name, resolved inside our pool — and nowhere else."""
    vms = pool_vms(cfg, api) if vms is None else vms
    if str(ref).isdigit():
        matches = [v for v in vms if v["vmid"] == int(ref)]
    else:
        matches = [v for v in vms if v.get("name") == ref]
    if not matches:
        raise Usage("no VM %r in pool %s" % (ref, cfg["AH_PVE_POOL"]))
    if len(matches) > 1:
        raise Usage("%r names %d VMs: %s" % (ref, len(matches), [v["vmid"] for v in matches]))
    return matches[0]


def guest_user(cfg: Config, api: Api, vmid: int) -> str:
    """The cloud-init user, inherited from the template — not a config value.

    Templates we bake carry `adminhelper`; an older one may carry any other name,
    and a lease has to use whatever ITS template brought. Reading it off the VM
    is what made the guest-user change a template swap instead of a config sweep.
    """
    config = api.request("GET", "/nodes/%s/qemu/%d/config" % (cfg["AH_PVE_NODE"], vmid))
    user = config.get("ciuser")
    if not user:
        raise Infra("VM %d has no ciuser — the template is not cloud-init ready" % vmid)
    return str(user)


def fresh_entry(cfg: Config, api: Api, vmid: int) -> dict | None:
    """status/current, shaped like a /cluster/resources entry.

    The resource list lags (scripts/vm/tests/README.md: it served a previous
    tenant's name for a recycled VMID while the tags were already current).
    Deciding to destroy something from a cache is how the wrong VM dies, and how
    a lease renewed a second ago gets reaped anyway. `None` means the VM is
    already gone.
    """
    try:
        current = api.request(
            "GET", "/nodes/%s/qemu/%d/status/current" % (cfg["AH_PVE_NODE"], vmid)
        )
    except VmError as exc:
        # Already gone — another lane's sweep, an expired lease, a `qm destroy`
        # by hand. Not an error, and above all not a reason to abandon the rest
        # of a teardown: `purge_vm` reads the same wording the same way.
        if "qemu-server/%d.conf" % vmid in str(exc):
            return None
        # PVE checks the permission before the existence: a VMID without a VM has
        # no pool to inherit one from, and a deleted box reads as a missing
        # privilege (R-1860). Ours only while the pool lists it.
        if str(exc).startswith("privilege: ") and all(
            v["vmid"] != vmid for v in pool_vms(cfg, api)
        ):
            return None
        raise
    current = current or {}
    return {
        "vmid": vmid,
        "name": current.get("name", ""),
        "tags": current.get("tags", ""),
        "status": current.get("status", "?"),
        "template": current.get("template", 0),
        "_current": current,
    }


def purge_vm(cfg: Config, api: Api, vmid: int, current: dict | None = None):
    """Stop if need be, then delete with the disks. PVE refuses to delete a
    running VM ("VM 3000 is running - destroy failed"), so the stop is not
    optional. A VM that is already gone is a success, not an error — the clone
    rollback runs on paths where it may never have been created."""
    node = cfg["AH_PVE_NODE"]
    try:
        if current is None:
            current = api.request("GET", "/nodes/%s/qemu/%d/status/current" % (node, vmid))
        if (current or {}).get("status") != "stopped":
            api.task("POST", "/nodes/%s/qemu/%d/status/stop" % (node, vmid))
    except VmError:
        pass  # a VM that cannot be read or stopped may still be deletable
    try:
        api.task(
            "DELETE",
            "/nodes/%s/qemu/%d" % (node, vmid),
            params={"purge": 1, "destroy-unreferenced-disks": 1},
        )
    except VmError as exc:
        # Exactly PVE's own wording for this VM's config file. A looser test
        # such as "does not exist" also matches "storage 'raid5' does not
        # exist", and would report a VM as removed while it is still standing.
        if "qemu-server/%d.conf" % vmid not in str(exc):
            raise


# ── doctor ───────────────────────────────────────────────────────────────────
class Checks:
    """Collects `ok|FAIL <name>: <detail>` lines; one FAIL decides the exit code."""

    def __init__(self):
        self.lines: list[dict] = []

    def add(self, ok: bool, name: str, detail: str):
        self.lines.append({"check": name, "ok": bool(ok), "detail": detail})
        return ok

    def run(self, name: str, probe):
        """A check that raises is a FAIL, not the end of the examination — the
        whole point of `doctor` is to say everything that is wrong in one pass."""
        try:
            ok, detail = probe()
        except VmError as exc:
            return self.add(False, name, str(exc))
        return self.add(ok, name, detail)

    @property
    def failed(self) -> bool:
        return any(not line["ok"] for line in self.lines)


def verb_doctor(cfg: Config, api: Api, args) -> int:
    profiles = load_profiles()
    roles = [r.strip() for r in (args.roles or "").split(",") if r.strip()]
    checks = Checks()
    state: dict = {}

    def api_check():
        version = api.request("GET", "/version")
        return True, "PVE %s on node %s" % (version.get("version", "?"), cfg["AH_PVE_NODE"])

    def privilege_check():
        granted = api.request("GET", "/access/permissions") or {}
        paths = {
            "pool": "/pool/" + cfg["AH_PVE_POOL"],
            "storage": "/storage/" + cfg["AH_PVE_STORAGE"],
            "node": "/nodes/" + cfg["AH_PVE_NODE"],
        }
        # Only a pool that imports its own templates names an import storage.
        if cfg.get("AH_PVE_IMPORT_STORAGE"):
            paths["import"] = "/storage/" + cfg["AH_PVE_IMPORT_STORAGE"]
        missing = []
        for kind, path in paths.items():
            # The value is the ACL's propagate flag, not whether the privilege is
            # granted: a grant on the import storage alone reads 0 and still counts.
            have = set(granted.get(path) or {})
            missing += ["%s on %s" % (n, path) for n in NEEDED_PRIVILEGES[kind] if n not in have]
        if missing:
            return False, "missing " + ", ".join(missing)
        return True, "all privileges on %s" % ", ".join(sorted(paths.values()))

    def storage_check():
        storage = cfg["AH_PVE_STORAGE"]
        status = api.request("GET", "/nodes/%s/storage/%s/status" % (cfg["AH_PVE_NODE"], storage))
        kind = status.get("type", "?")
        capable = kind in SNAPSHOT_STORAGE
        free_gb = (status.get("avail") or 0) / 1024**3
        yes_no = "yes" if capable else "no"
        detail = "%s is %s, linked=%s snapshots=%s, %.0f GiB free" % (
            storage,
            kind,
            yes_no,
            yes_no,
            free_gb,
        )
        # A store that cannot do either is a supported way to run (full clones,
        # no snapshots) — it is only wrong while AH_VM_LINKED asks for the
        # opposite. T6 refuses the individual snapshot verbs at the time.
        if not capable and cfg.flag("AH_VM_LINKED", True):
            return False, detail + " — set AH_VM_LINKED=0 for full clones"
        return True, detail

    def vms():
        """The pool, fetched once. A failure is cached too — three checks need
        this list, and each must say it is missing rather than read `ok` off an
        empty default."""
        if "vms" not in state:
            try:
                state["vms"] = pool_vms(cfg, api)
            except VmError as exc:
                state["vms"] = None
                state["vms_error"] = str(exc)
        if state["vms"] is None:
            raise Infra("cluster resources unavailable: %s" % state["vms_error"])
        return state["vms"]

    def template_check():
        found, missing = [], []
        for profile, meta in sorted(profiles["profiles"].items()):
            template = newest_template(vms(), meta["template_tag"])
            if template is None:
                missing.append(profile)
                continue
            state.setdefault("templates", {})[profile] = template
            built = tag_value(tags_of(template), "built-") or "undated"
            found.append("%s %s (%d)" % (profile, built, template["vmid"]))
        if missing:
            return False, "no template tagged for %s; have %s" % (
                ", ".join(missing),
                ", ".join(found) or "none",
            )
        return True, ", ".join(found)

    def template_config_check():
        templates = state.get("templates") or {}
        if not templates:
            return False, "no template to inspect"
        complaints = []
        for profile, template in sorted(templates.items()):
            config = api.request(
                "GET", "/nodes/%s/qemu/%d/config" % (cfg["AH_PVE_NODE"], template["vmid"])
            )
            # PVE stores the property string "enabled=1" or the bare boolean "1".
            agent = str(config.get("agent") or "")
            if "enabled=1" not in agent and agent.strip() != "1":
                complaints.append("%s: no guest agent" % profile)
            bridge = cfg["AH_PVE_BRIDGE"]
            nets = [str(v) for k, v in config.items() if k.startswith("net")]
            # Exact, comma-separated: a substring test lets vmbr1 match vmbr10.
            if not any("bridge=" + bridge in n.split(",") for n in nets):
                complaints.append("%s: not on bridge %s" % (profile, bridge))
        if complaints:
            return False, "; ".join(complaints)
        return True, "guest agent on, bridge %s, %d template(s)" % (
            cfg["AH_PVE_BRIDGE"],
            len(templates),
        )

    def vmid_check():
        low, high = cfg.vmid_range()
        taken = {v["vmid"] for v in vms() if low <= v["vmid"] <= high}
        free = next((i for i in range(low, low + 100) if i not in taken), None)
        if free is None:
            return False, "no free VMID in %d-%d (clone band full)" % (low, low + 99)
        return True, "%d-%d: %d taken, next clone %d, templates %d-%d" % (
            low,
            high,
            len(taken),
            free,
            high - 99,
            high,
        )

    def capacity_check():
        need_mb = sum(role_shape(profiles, r)["memory"] for r in roles)
        spare, detail = capacity_report(cfg, api, vms(), need_mb, ",".join(roles) or "nothing")
        return spare >= 0, detail

    for role in roles:
        role_shape(profiles, role)  # a typo in --roles is a usage error, not a FAIL line

    checks.run("api", api_check)
    checks.run("privileges", privilege_check)
    checks.run("storage", storage_check)
    checks.run("templates", template_check)
    checks.run("template-config", template_config_check)
    checks.run("vmids", vmid_check)
    checks.run("capacity", capacity_check)

    if args.as_json:
        print(json.dumps({"ok": not checks.failed, "checks": checks.lines}, indent=2))
    else:
        for line in checks.lines:
            print("%-4s %s: %s" % ("ok" if line["ok"] else "FAIL", line["check"], line["detail"]))
    return 74 if checks.failed else 0


# ── clone / wait ─────────────────────────────────────────────────────────────
def verb_clone(cfg: Config, api: Api, args) -> int:
    profiles = load_profiles()
    meta = profiles["profiles"].get(args.profile)
    if not meta:
        raise Usage(
            "unknown profile %r — known: %s"
            % (args.profile, ", ".join(sorted(profiles["profiles"])))
        )
    shape = role_shape(profiles, args.role)
    memory = args.memory or shape["memory"]
    cores = args.cores or shape["cores"]
    lane = current_lane(override=args.lane)
    ttl_seconds = parse_duration(args.ttl)
    # Read before anything is created: a VM whose key never made it in is
    # unreachable, and finding that out after the clone means a purge for
    # nothing. Everything argparse cannot check is checked here.
    key = public_key(cfg)
    # A tag list is separated by ';' — an unfiltered scenario could smuggle a
    # second ttl- into it, and tags are read as a SET, so which one wins would
    # be luck. The lane is cleaned the same way one function up.
    scenario = tag_safe(args.scenario)
    if args.scenario and not scenario:
        raise Usage("--scenario %r has nothing usable in it" % args.scenario)

    vms = pool_vms(cfg, api)
    ours_here = [
        v
        for v in vms
        if OURS in tags_of(v)
        and not v.get("template")
        and tag_value(tags_of(v), "lane-", "main") == lane
    ]
    raw_cap = cfg.get("AH_VM_MAX", "0") or "0"
    if not str(raw_cap).strip().isdigit():
        raise Usage("AH_VM_MAX must be a number, got %r" % raw_cap)
    cap = int(raw_cap)
    if cap and len(ours_here) >= cap:
        raise Infra(
            "AH_VM_MAX=%d reached on lane %s: %s"
            % (cap, lane, ", ".join("%d %s" % (v["vmid"], v.get("name", "?")) for v in ours_here))
        )
    spare, detail = capacity_report(cfg, api, vms, memory, args.role)
    if spare < 0:
        raise Infra("capacity: " + detail)

    template = newest_template(vms, meta["template_tag"])
    if template is None:
        raise Infra(
            "no template tagged %s in pool %s — bake one"
            % (meta["template_tag"], cfg["AH_PVE_POOL"])
        )
    newid = free_vmid(cfg, vms)
    name = args.name or "ah-%s-%s-%04x" % (args.role, lane, os.getpid() & 0xFFFF)
    tags = [
        OURS,
        "role-" + args.role,
        "lane-" + lane,
        "tpl-" + args.profile,
        "ttl-%d" % (int(time.time()) + ttl_seconds),
    ]
    if scenario:
        tags.append("sc-" + scenario)

    create_vm(
        cfg,
        api,
        template=template["vmid"],
        newid=newid,
        name=name,
        tags=tags,
        memory=memory,
        cores=cores,
        key=key,
    )
    print("%d %s" % (newid, name))
    return 0


def submit_new_vm(cfg: Config, api: Api, newid: int, label: str, submit) -> str:
    """Submit the call that creates VM `newid`; returns its UPID.

    Submit and wait are split on purpose. A rejected submit created nothing —
    and "config file already exists" may well mean a parallel lane grabbed the
    same free VMID a moment earlier, so purging on that would destroy someone
    else's VM. Once the UPID is out, the VM is ours whatever happens next: a
    task that outruns our patience keeps running on the server and finishes an
    UNTAGGED VM, which `destroy` and `reap` would then refuse to touch forever.
    That one belongs in the caller's purge.
    """
    try:
        return submit()
    except VmError as exc:
        # "config file already exists" after a RETRY means our own first attempt
        # landed and only its answer was lost — the VM at newid is ours, carries
        # no tags yet, and nothing would ever look at it again. Without a retry
        # the same message means a parallel lane took the VMID, and purging it
        # would destroy their VM.
        if getattr(exc, "retried", False) and "already exists" in str(exc):
            try:
                purge_vm(cfg, api, newid)
            except VmError as cleanup:
                raise Infra(
                    "%s was retried and may have landed; cleaning %d up failed too: %s"
                    % (label, newid, cleanup)
                ) from exc
            raise Infra("%s failed: %s (the retry's leftover was removed)" % (label, exc)) from exc
        raise Infra("%s failed: %s" % (label, exc)) from exc


def create_vm(
    cfg: Config,
    api: Api,
    template: int,
    newid: int,
    name: str,
    tags: list,
    memory: int,
    cores: int,
    key: str,
    ciuser: str | None = None,
    upgrade: bool = False,
    disk_grow: dict | None = None,
) -> None:
    """Clone, tag, key and start one VM — and leave nothing behind if it fails.

    Shared by `clone` and by `bake`, which needs the same rollback for a VM it
    puts in the template band instead of the lease band.
    """
    node = cfg["AH_PVE_NODE"]
    linked = cfg.flag("AH_VM_LINKED", True)
    body = {"newid": newid, "name": name, "full": 0 if linked else 1, "pool": cfg["AH_PVE_POOL"]}
    if not linked:
        body["storage"] = cfg["AH_PVE_STORAGE"]
    # lock_retry, because the source template can be locked by a second lane
    # cloning from it (or by T8 tagging it) — and a submit that is refused has
    # created nothing to clean up (submit_new_vm).
    upid = submit_new_vm(
        cfg,
        api,
        newid,
        "clone of %d into %d" % (template, newid),
        lambda: api.request(
            "POST", "/nodes/%s/qemu/%d/clone" % (node, template), body=body, lock_retry=True
        ),
    )

    try:
        api.wait_task(upid, limit=CLONE_LIMIT_LINKED if linked else CLONE_LIMIT_FULL)
        config = {
            "tags": ";".join(tags),
            "agent": "enabled=1",
            "memory": memory,
            "cores": cores,
            "ipconfig0": "ip=dhcp",
            # PVE stores this value url-encoded and decodes it once on the way
            # into cloud-init; urlencode's own escaping is the second layer.
            "sshkeys": urllib.parse.quote(key, safe=""),
            # Explicit both ways: PVE's default 1 writes `package_upgrade: true`
            # into every clone's cloud-init, and a newer openssh-server unpacked
            # by that first-boot upgrade takes ssh away for ~50 s, well after
            # `wait` has already seen it. Leases run on the template's packages;
            # only a bake upgrades, and it waits for cloud-init to finish.
            "ciupgrade": 1 if upgrade else 0,
        }
        if ciuser:
            config["ciuser"] = ciuser
        api.request("PUT", "/nodes/%s/qemu/%d/config" % (node, newid), body=config, lock_retry=True)
        if disk_grow:
            # Before the first boot: growfs runs only then (rc.d KEYWORD firstboot)
            # and takes the root partition up to the end of the bigger disk (R-1853).
            api.task(
                "PUT",
                "/nodes/%s/qemu/%d/resize" % (node, newid),
                body={"disk": disk_grow["disk"], "size": disk_grow["by"]},
            )
        api.task("POST", "/nodes/%s/qemu/%d/status/start" % (node, newid))
    except BaseException as exc:
        # BaseException, not VmError: a Ctrl-C between the clone and the tags
        # leaves exactly the same untagged leftover as a failed API call would.
        # The interrupt is re-raised as itself afterwards.
        try:
            purge_vm(cfg, api, newid)
        except VmError as cleanup:
            raise Infra("%s; and the cleanup of %d failed too: %s" % (exc, newid, cleanup)) from exc
        if isinstance(exc, VmError):
            raise Infra("%s (VM %d was removed again)" % (exc, newid)) from exc
        raise


def public_key(cfg: Config) -> str:
    path = cfg.path("AH_VM_SSH_KEY") + ".pub"
    try:
        with open(path) as fh:
            return fh.read().strip()
    except OSError as exc:
        raise Usage(
            "no public key at %s — create the pair with "
            "`ssh-keygen -t ed25519 -f %s -N ''`" % (path, cfg.path("AH_VM_SSH_KEY"))
        ) from exc


def vm_ipv4(api: Api, node: str, vmid: int) -> str:
    """The guest's own IPv4, loopback and link-local and IPv6 filtered out."""
    interfaces = api.request("GET", "/nodes/%s/qemu/%d/agent/network-get-interfaces" % (node, vmid))
    for iface in (interfaces or {}).get("result", []):
        if iface.get("name") == "lo":
            continue
        for address in iface.get("ip-addresses", []):
            ip = address.get("ip-address", "")
            if address.get("ip-address-type") != "ipv4":
                continue
            if ip.startswith(("127.", "169.254.")):
                continue
            return ip
    return ""


def verb_wait(cfg: Config, api: Api, args) -> int:
    entry = find_vm(cfg, api, args.vm)
    print(wait_for(cfg, api, entry["vmid"], args.timeout))
    return 0


def wait_for(cfg: Config, api: Api, vmid: int, timeout: int) -> str:
    """Guest agent, then an address, then ssh — one deadline for all three."""
    node = cfg["AH_PVE_NODE"]
    deadline = time.monotonic() + timeout

    last = "no answer yet"
    while True:
        try:
            api.request("POST", "/nodes/%s/qemu/%d/agent/ping" % (node, vmid))
            break
        except VmError as exc:
            # "VM is not running" right after start, "QEMU guest agent is not
            # running" while it boots — both are HTTP 500 and both are normal.
            last = str(exc)
        if time.monotonic() >= deadline:
            raise Infra("no ip: guest agent of %d silent after %ds (%s)" % (vmid, timeout, last))
        time.sleep(AGENT_POLL)

    ip = ""
    while True:
        try:
            ip = vm_ipv4(api, node, vmid)
        except VmError as exc:
            # The agent answered the ping a moment ago; a 500 here is the same
            # kind of hiccup and deserves the same patience, not a hard stop.
            last = str(exc)
        if ip:
            break
        if time.monotonic() >= deadline:
            raise Infra("no ip: %d has no IPv4 after %ds (%s)" % (vmid, timeout, last))
        time.sleep(AGENT_POLL)

    user = guest_user(cfg, api, vmid)
    while True:
        # Bounded by what is left of our own timeout: ConnectTimeout covers the
        # TCP handshake, not a host that accepts and then stalls in the key
        # exchange — and an unbounded ssh would outlive the deadline it is
        # supposed to honour.
        left = max(1, int(deadline - time.monotonic()))
        if run_ssh(cfg, user, ip, ["true"], timeout=left) == 0:
            break
        if time.monotonic() >= deadline:
            raise Infra("no ssh: %s@%s refused for %ds" % (user, ip, timeout))
        time.sleep(AGENT_POLL)

    return ip


def ssh_options(cfg: Config) -> list:
    return [
        "-o",
        "BatchMode=yes",
        "-o",
        "ConnectTimeout=%d" % SSH_CONNECT_TIMEOUT,
        # No host-key memory, on purpose. These VMs live for minutes, every bake
        # wipes /etc/ssh/ssh_host_* so each clone invents new keys, and the pool
        # hands the same DHCP address out again — a remembered key is therefore
        # guaranteed to be wrong sooner or later, and then `wait` burns its whole
        # timeout and `run` dies at 255 until somebody deletes the file by hand.
        # Pinning bought nothing either: with accept-new we trusted whatever
        # answered the first time anyway.
        "-o",
        "StrictHostKeyChecking=no",
        "-o",
        "UserKnownHostsFile=/dev/null",
        "-o",
        "LogLevel=ERROR",  # or every single call prints a host-key warning
        "-i",
        cfg.path("AH_VM_SSH_KEY"),
    ]


def run_ssh(cfg: Config, user: str, ip: str, command: list, timeout: int | None = None) -> int:
    argv = ["ssh", *ssh_options(cfg), "%s@%s" % (user, ip), *command]
    try:
        return subprocess.call(argv, timeout=timeout)
    except subprocess.TimeoutExpired:
        return 255
    except OSError as exc:
        raise Infra("cannot run ssh: %s" % exc) from exc


# ── ssh / sync / run / pull ──────────────────────────────────────────────────
RSYNC_EXCLUDE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "rsync-exclude.txt")


class Target:
    """A VM resolved once per invocation: id, guest user, address.

    Each of those is an API round trip, and `run --sync --out` needs all three
    three times over.
    """

    def __init__(self, cfg: Config, api: Api, ref: str):
        self.cfg, self.api = cfg, api
        entry = find_vm(cfg, api, ref)
        self.vmid = entry["vmid"]
        self.tags = tags_of(entry)
        self._ip = ""
        self._user = ""

    @property
    def ip(self) -> str:
        if not self._ip:
            self._ip = vm_ipv4(self.api, self.cfg["AH_PVE_NODE"], self.vmid)
            if not self._ip:
                raise Infra(
                    "no ip: %d has no IPv4 — is it running? try `vm.py wait %d`"
                    % (self.vmid, self.vmid)
                )
        return self._ip

    @property
    def user(self) -> str:
        if not self._user:
            self._user = guest_user(self.cfg, self.api, self.vmid)
        return self._user

    @property
    def at(self) -> str:
        # Address first: "no ip, run wait" is the more useful of the two
        # failures, and asking for the guest user of an unreachable VM is noise.
        ip = self.ip
        return "%s@%s" % (self.user, ip)

    @property
    def shell(self) -> str:
        """The login shell `run` wraps a command in: bash, unless the profile the
        box was cloned from (its `tpl-` tag) names another — OPNsense has no bash."""
        meta = load_profiles()["profiles"].get(tag_value(self.tags, "tpl-"), {})
        return meta.get("shell", "bash")


def remote_dir(cfg: Config) -> str:
    """The checkout's path on the guest. Expanded by the guest's own shell, so
    a `~` works and a path with spaces does not — which is why it is a config
    value with a sane default and not something a caller passes per run."""
    return cfg.get("AH_VM_REMOTE_DIR", "~/adminhelper").rstrip("/")


def rsync(cfg: Config, args: list, what: str) -> None:
    ssh_cmd = " ".join(shlex.quote(part) for part in ["ssh", *ssh_options(cfg)])
    # --timeout: a transfer that stalls ends as a failed sync instead of holding
    # the nightly run until its outer limit (rsync's default is no limit).
    argv = ["rsync", "-az", "--timeout=%d" % RSYNC_IO_TIMEOUT, "-e", ssh_cmd, *args]
    try:
        code = subprocess.call(argv)
    except OSError as exc:
        raise Infra("cannot run rsync: %s" % exc) from exc
    if code != 0:
        raise Infra("%s failed: rsync exited %d" % (what, code))


def verb_ssh(cfg: Config, api: Api, args) -> int:
    target = Target(cfg, api, args.vm)
    command = list(args.cmd or [])
    if not command:
        # No command: hand the terminal over, and hand back whatever the shell
        # exits with. An interactive session has no timeout worth guessing.
        return run_ssh(
            cfg, target.user, target.ip, ["-t", "cd %s || true; exec $SHELL -l" % remote_dir(cfg)]
        )
    return run_ssh(cfg, target.user, target.ip, command)


def require_own_lane(cfg: Config, api: Api, vmid: int, expect_name: str | None = None) -> None:
    """run and sync write onto a box (rsync --delete, suites), so only onto one of
    this lane, read from fresh state: the pool hands a freed VMID out again, and the
    listing may still show its last tenant. A box of another lane takes
    AH_LANE=<lane> to mean it. With --expect-name the box must also carry that name."""
    current = fresh_entry(cfg, api, vmid)
    if current is None:
        if expect_name is not None:
            raise Usage("%d is gone, not %s — refusing" % (vmid, expect_name))
        return
    require_selected(current, [("lane-", "on lane", current_lane())])
    if expect_name is not None:
        require_name(current, expect_name)


def verb_sync(cfg: Config, api: Api, args) -> int:
    target = Target(cfg, api, args.vm)
    require_own_lane(cfg, api, target.vmid, args.expect_name)
    _sync(cfg, target, delete=not args.no_delete)
    return 0


def _sync(cfg: Config, target: Target, delete: bool) -> None:
    argv = ["--exclude-from", RSYNC_EXCLUDE]
    if delete:
        argv.append("--delete")
    # ROOT, not "./": from a subdirectory this would push a partial tree and
    # --delete the rest away, and every anchored exclude (apps/server/data,
    # apps/web/test-results) would silently stop matching.
    argv += [ROOT + "/", "%s:%s/" % (target.at, remote_dir(cfg))]
    rsync(cfg, argv, "sync")


def verb_run(cfg: Config, api: Api, args) -> int:
    command = list(args.cmd or [])
    if not command:
        raise Usage("run needs a command: vm.py run <vm> -- <command>")
    target = Target(cfg, api, args.vm)
    require_own_lane(cfg, api, target.vmid, args.expect_name)
    if args.extend:
        extend_lease(cfg, api, target, args.extend)
    if args.sync:
        _sync(cfg, target, delete=True)

    # Joined with spaces, exactly as ssh itself would: the guest's shell parses
    # the result, so `-- 'bash scripts/tests/run.sh lint'` and
    # `-- bash scripts/tests/run.sh lint` mean the same thing.
    #
    # And a LOGIN shell, because the toolchains are not on a bare ssh's PATH:
    # go comes from /etc/profile.d/go.sh and cargo from ~/.profile sourcing
    # ~/.cargo/env, and `ssh host cmd` reads neither. Without it run.sh
    # dep-gates itself into `go=no cargo=no`, skips those suites and still
    # exits 0 — a green run that checked less. `ssh` stays the raw handle.
    remote = "%s -lc %s" % (
        target.shell,
        shlex.quote("cd %s && %s" % (remote_dir(cfg), " ".join(command))),
    )
    started = time.monotonic()
    code = run_ssh(cfg, target.user, target.ip, [remote], timeout=args.timeout)
    if code == 255:
        # ssh's own failure code, which run_ssh also uses for a timeout. Passing
        # either through would report infrastructure as a test result — and the
        # weekly triage reads these lines, so they must say which it was.
        if args.timeout and time.monotonic() - started >= args.timeout:
            raise Infra(
                "timeout: %s exceeded %ds on %s" % (" ".join(command), args.timeout, target.at)
            )
        raise Infra("ssh to %s failed (255) while running: %s" % (target.at, " ".join(command)))
    if args.out:
        os.makedirs(args.out, exist_ok=True)
        # Nothing creates .ah-out until a suite writes into it, and rsync
        # answers a missing source with exit 23 — which would turn "the suite
        # produced no artifacts" into an infrastructure failure and bury the
        # remote exit code we are about to return.
        made = run_ssh(
            cfg, target.user, target.ip, ["mkdir -p %s/.ah-out" % remote_dir(cfg)], timeout=60
        )
        if made != 0:
            raise Infra("cannot create %s/.ah-out on %s" % (remote_dir(cfg), target.at))
        rsync(
            cfg,
            ["%s:%s/.ah-out/" % (target.at, remote_dir(cfg)), args.out.rstrip("/") + "/"],
            "out",
        )
    # The remote exit code IS the answer: a red suite must stay red here.
    return code


def verb_pull(cfg: Config, api: Api, args) -> int:
    target = Target(cfg, api, args.vm)
    os.makedirs(args.dir, exist_ok=True)
    rsync(
        cfg,
        ["%s:%s/%s" % (target.at, remote_dir(cfg), args.glob), args.dir.rstrip("/") + "/"],
        "pull",
    )
    return 0


def extend_lease(cfg: Config, api: Api, target: Target, duration: str) -> None:
    """Move the ttl- tag, keeping every other tag as it was.

    Read fresh, for the same reason `destroy` and `reap` do: this writes the
    WHOLE tag set back, and the resource list lags. A tag another run set in the
    meantime would be undone — and a VMID recycled since would be handed its
    predecessor's tags, lane included.
    """
    current = fresh_entry(cfg, api, target.vmid)
    if current is None:
        raise Infra("%d is gone — nothing to extend" % target.vmid)
    tags = tags_of(current)
    if OURS not in tags:
        raise Usage(
            "%d is not ours (no `%s` tag) — refusing to touch its lease" % (target.vmid, OURS)
        )
    kept = sorted(t for t in tags if not t.startswith("ttl-"))
    kept.append("ttl-%d" % (int(time.time()) + parse_duration(duration)))
    api.request(
        "PUT",
        "/nodes/%s/qemu/%d/config" % (cfg["AH_PVE_NODE"], target.vmid),
        body={"tags": ";".join(kept)},
        lock_retry=True,
    )


# ── snapshots, destruction, the reaper ───────────────────────────────────────
def require_ours(entry: dict) -> dict:
    """Fail closed. A VMID is four digits, a typo is one keystroke, and the pool
    holds homelab VMs and templates this tool did not build."""
    vmid = entry["vmid"]
    if entry.get("template"):
        raise Usage("%d is a template — those are Kevin's to delete, not ours" % vmid)
    if OURS not in tags_of(entry):
        raise Usage(
            "%d (%s) carries no `%s` tag — it is not ours, refusing"
            % (vmid, entry.get("name", "?"), OURS)
        )
    return entry


def snapshots_possible(cfg: Config, api: Api) -> tuple[bool, str]:
    status = api.request(
        "GET", "/nodes/%s/storage/%s/status" % (cfg["AH_PVE_NODE"], cfg["AH_PVE_STORAGE"])
    )
    kind = status.get("type", "?")
    return kind in SNAPSHOT_STORAGE, kind


def require_snapshots(cfg: Config, api: Api) -> None:
    possible, kind = snapshots_possible(cfg, api)
    if not possible:
        raise Infra(
            "storage %s is %s and cannot snapshot — `vm.py doctor` says so too"
            % (cfg["AH_PVE_STORAGE"], kind)
        )


def _snapshot_target(cfg: Config, api: Api, ref: str) -> int:
    require_snapshots(cfg, api)
    return require_ours(find_vm(cfg, api, ref))["vmid"]


def verb_snap(cfg: Config, api: Api, args) -> int:
    vmid = _snapshot_target(cfg, api, args.vm)
    body = {"snapname": args.name}
    if args.ram:
        body["vmstate"] = 1
    api.task("POST", "/nodes/%s/qemu/%d/snapshot" % (cfg["AH_PVE_NODE"], vmid), body=body)
    return 0


def verb_rollback(cfg: Config, api: Api, args) -> int:
    vmid = _snapshot_target(cfg, api, args.vm)
    body = {"start": 1} if args.start else None
    api.task(
        "POST",
        "/nodes/%s/qemu/%d/snapshot/%s/rollback" % (cfg["AH_PVE_NODE"], vmid, args.name),
        body=body,
    )
    return 0


def verb_delsnap(cfg: Config, api: Api, args) -> int:
    vmid = _snapshot_target(cfg, api, args.vm)
    api.task("DELETE", "/nodes/%s/qemu/%d/snapshot/%s" % (cfg["AH_PVE_NODE"], vmid, args.name))
    return 0


def destroy_selectors(args) -> list:
    """(prefix, flag, value) for each of --scenario/--lane/--role that was given."""
    selectors = []
    for prefix, flag, raw in (
        ("sc-", "--scenario", args.scenario),
        ("lane-", "--lane", args.lane),
        ("role-", "--role", args.role),
    ):
        if raw is None:
            continue
        clean = tag_safe(raw)
        # An empty value would compare equal to the default and select every VM
        # WITHOUT that tag — `destroy --lane main --scenario '+++'` would take
        # the lane's scenario-less VMs. Refuse instead of guessing.
        if not clean:
            raise Usage("%s %r has nothing usable in it" % (flag, raw))
        selectors.append((prefix, flag, clean))
    return selectors


def selector_value(tags: set, prefix: str) -> str:
    return tag_value(tags, prefix, "main" if prefix == "lane-" else "")


def select_vms(cfg: Config, vms: list, args) -> list:
    """The VMs a `destroy` names, by id/name or by tag. Named VMs are not widened
    by a selector given with them: verb_destroy holds each one against it."""
    chosen: dict = {}
    for ref in args.vm or []:
        entry = find_vm(cfg, None, ref, vms=vms)
        chosen[entry["vmid"]] = entry
    selectors = destroy_selectors(args)
    if selectors and not args.vm:
        for entry in vms:
            tags = tags_of(entry)
            if OURS not in tags or entry.get("template"):
                continue
            if all(selector_value(tags, prefix) == value for prefix, _, value in selectors):
                chosen[entry["vmid"]] = entry
    return [chosen[vmid] for vmid in sorted(chosen)]


def require_selected(entry: dict, selectors: list) -> dict:
    """A VM named together with --lane/--scenario/--role must carry them. reap.sh
    names its warm slots with its lane: a slot of another lane is not its to take."""
    tags = tags_of(entry)
    for prefix, flag, value in selectors:
        # Every value of the prefix, not the first of a set: with two lane tags,
        # which one comes first depends on the hash seed.
        have = sorted(t[len(prefix) :] for t in tags if t.startswith(prefix))
        if not have and prefix == "lane-":
            have = ["main"]
        if have != [value]:
            carries = ", ".join(prefix + h for h in have) or "no %s tag" % prefix
            raise Usage(
                "%d is not %s %s (it carries %s) — refusing" % (entry["vmid"], flag, value, carries)
            )
    return entry


def require_no_scenario(entry: dict) -> dict:
    """reap.sh names its warm slots with --no-scenario: a warm box never carries a
    scenario tag, and a VMID that a scenario's box took over since is not the slot's."""
    scenarios = sorted(t for t in tags_of(entry) if t.startswith("sc-"))
    if scenarios:
        raise Usage(
            "%d carries %s, not a warm box — refusing" % (entry["vmid"], ", ".join(scenarios))
        )
    return entry


def require_name(entry: dict, name: str) -> dict:
    """iter.sh and reap.sh name a warm slot with the name warm.sh recorded from
    clone. Only fresh state may answer it: the resource list can show a recycled
    VMID under its last tenant's name (scripts/vm/tests/README.md)."""
    have = entry.get("name", "")
    if have != name:
        raise Usage("%d is named %s, not %s — refusing" % (entry["vmid"], have or "nothing", name))
    return entry


def verb_destroy(cfg: Config, api: Api, args) -> int:
    if not (args.vm or args.scenario or args.lane or args.role):
        raise Usage("destroy needs VMs, or one of --scenario/--lane/--role")
    # It only holds VMs named with it: alone it would select every VM without a
    # scenario, and next to --scenario it says the opposite.
    if args.no_scenario and not args.vm:
        raise Usage("--no-scenario holds named VMs only — name them")
    if args.no_scenario and args.scenario:
        raise Usage("--no-scenario and --scenario contradict each other")
    # One name for one VM: it is the name warm.sh recorded for one slot.
    if args.expect_name is not None and len(args.vm) != 1:
        raise Usage("--expect-name holds exactly one named VM")
    vms = pool_vms(cfg, api)
    chosen = select_vms(cfg, vms, args)
    selectors = destroy_selectors(args) if args.vm else []
    # Everything is checked BEFORE the first destruction, and checked against
    # FRESH state rather than the resource cache that picked it: a refusal
    # halfway through would leave a scenario partly torn down, and a stale name
    # would kill the wrong VM.
    confirmed = []
    for entry in chosen:
        current = fresh_entry(cfg, api, entry["vmid"])
        if current is None:
            print("already gone %d %s" % (entry["vmid"], entry.get("name", "")))
            continue
        require_ours(current)
        require_selected(current, selectors)
        if args.no_scenario:
            require_no_scenario(current)
        if args.expect_name is not None:
            require_name(current, args.expect_name)
        confirmed.append(current)
    failures = []
    for entry in confirmed:
        try:
            purge_vm(cfg, api, entry["vmid"], current=entry["_current"])
        except VmError as exc:
            # Keep going: stopping here would leave the rest of a scenario
            # standing, which is the state this verb exists to avoid.
            failures.append("%d: %s" % (entry["vmid"], exc))
            continue
        print("destroyed %d %s" % (entry["vmid"], entry["name"]))
    if not confirmed:
        print("nothing to destroy")
    if failures:
        raise Infra("could not destroy " + "; ".join(failures))
    return 0


def expired(entry: dict, now: int) -> bool:
    ttl = tag_value(tags_of(entry), "ttl-")
    return bool(ttl) and ttl.isdigit() and int(ttl) < now


def reap_lane(cfg: Config, api: Api, lane: str | None, dry_run: bool = False) -> list:
    """Destroy our expired VMs. `lane=None` means every lane."""
    now = int(time.time())
    doomed = []
    for entry in pool_vms(cfg, api):
        tags = tags_of(entry)
        # Templates never carry `ah`, but say it out loud: a reaper that eats a
        # template takes every linked clone's backing store with it.
        if OURS not in tags or entry.get("template"):
            continue
        if lane is not None and tag_value(tags, "lane-", "main") != lane:
            continue
        if expired(entry, now):
            doomed.append(entry)
    if dry_run:
        return doomed
    taken = []
    for entry in doomed:
        # Re-read: the listing is a cache, and `run --extend` may have renewed
        # this very lease a second ago — for exactly the reason it was expiring.
        current = fresh_entry(cfg, api, entry["vmid"])
        if current is None:
            continue  # someone else got there first; the sweep goes on
        tags = tags_of(current)
        # `ah` and `template` again, not only the ttl: during a bake the fresh
        # clone becomes a template while the resource list still shows it as a
        # tagged VM whose lease ran out mid-bake. This line is what keeps the
        # reaper off a brand new template.
        if OURS not in tags or current["template"] or not expired(current, int(time.time())):
            continue
        purge_vm(cfg, api, entry["vmid"], current=current["_current"])
        taken.append(entry)
    return taken


def verb_reap(cfg: Config, api: Api, args) -> int:
    lane = None if args.every_lane else current_lane()
    doomed = reap_lane(cfg, api, lane, dry_run=args.dry_run)
    for entry in doomed:
        print(
            "%s %d %s (lane %s)"
            % (
                "would reap" if args.dry_run else "reaped",
                entry["vmid"],
                entry.get("name", ""),
                tag_value(tags_of(entry), "lane-", "main"),
            )
        )
    if not doomed:
        print("nothing expired%s" % ("" if lane is None else " on lane " + lane))
    elif args.dry_run:
        print("(from the listing, without the fresh re-read the real sweep does)")
    return 0


def warm_vmids(path: str | None = None) -> set:
    """The VMIDs .vm/warm.env claims as long-lived. Written by the wrappers."""
    path = path or os.path.join(VM_STATE_DIR, "warm.env")
    if own_state(os.path.dirname(path)):
        require_untracked_state()
    kept = set()
    try:
        with open(path) as fh:
            for line in fh:
                key, _, value = line.partition("=")
                # Only the bare role slots hold a VMID. The file also carries
                # server_sid, server_ptok and friends, and a four-digit one of
                # those would quietly excuse a genuinely leaked VM.
                if "_" in key.strip():
                    continue
                value = value.strip()
                if value.isdigit():
                    kept.add(int(value))
    except OSError:
        pass
    return kept


def worktree_warm_vmids() -> set:
    """The warm slots of the repository's other worktrees (`git worktree list`): a box
    is no leak while any checkout's warm.env claims it, the main checkout's for a
    worktree on lane main, a worker's for the main checkout. Read only from the
    checkout's own .vm: a state dir elsewhere (the tests, worktree-teardown.sh) answers for
    itself. A worktree git cannot list, or a warm.env that cannot be read, adds
    nothing."""
    if not own_state(VM_STATE_DIR):
        return set()
    env = {k: v for k, v in os.environ.items() if k not in GIT_REDIRECTS}
    try:
        out = subprocess.run(
            ["git", "-C", ROOT, "worktree", "list", "--porcelain"],
            capture_output=True,
            text=True,
            timeout=60,
            env=env,
        )
    except (OSError, subprocess.TimeoutExpired):
        return set()
    if out.returncode != 0:
        return set()
    mine = os.path.realpath(os.path.join(VM_STATE_DIR, "warm.env"))
    kept = set()
    for line in out.stdout.splitlines():
        if not line.startswith("worktree "):
            continue
        path = os.path.join(line[len("worktree ") :], ".vm", "warm.env")
        if os.path.realpath(path) != mine:
            kept |= warm_vmids(path)
    return kept


def left_of(ttl: str, now: int) -> str:
    if not ttl or not ttl.isdigit():
        return "no ttl"
    seconds = int(ttl) - now
    if seconds < 0:
        return "EXPIRED"
    hours, rest = divmod(seconds, 3600)
    return "%dh%02dm" % (hours, rest // 60) if hours else "%dm" % (rest // 60)


def verb_list(cfg: Config, api: Api, args) -> int:
    now = int(time.time())
    lane_filter = tag_safe(args.lane) if args.lane else ""
    mine = current_lane()
    scenario = os.environ.get("AH_VM_SCENARIO", "")
    warm = warm_vmids() | worktree_warm_vmids()

    rows, strangers, leaks = [], 0, []
    for entry in sorted(pool_vms(cfg, api), key=lambda v: v["vmid"]):
        tags = tags_of(entry)
        if OURS not in tags or entry.get("template"):
            strangers += 1
            continue
        lane = tag_value(tags, "lane-", "main")
        row = {
            "vmid": entry["vmid"],
            "name": entry.get("name", ""),
            "role": tag_value(tags, "role-"),
            "lane": lane,
            "scenario": tag_value(tags, "sc-"),
            "status": entry.get("status", "?"),
            "ttl": left_of(tag_value(tags, "ttl-"), now),
            "ip": "",
        }
        if entry.get("status") == "running":
            try:
                row["ip"] = vm_ipv4(api, cfg["AH_PVE_NODE"], entry["vmid"])
            except VmError:
                pass  # best effort: a booting guest has no agent yet
        # A VM of our own lane that no warm slot and no running scenario claims
        # is a leak — the one thing this listing exists to catch. Checked before
        # --lane narrows the display: a filter is for reading, not for looking
        # away.
        # role-bake is claimed by the bake that is running — for 45 minutes.
        claimed = (
            entry["vmid"] in warm
            or row["role"] == "bake"
            or (scenario and row["scenario"] == scenario)
        )
        if lane == mine and not claimed:
            leaks.append(row)
        if lane_filter and lane != lane_filter:
            continue
        rows.append(row)

    if args.as_json:
        print(
            json.dumps(
                {"vms": rows, "untagged": strangers, "leaked": [r["vmid"] for r in leaks]}, indent=2
            )
        )
    else:
        for row in rows:
            print(
                "%(vmid)-5d %(name)-24s %(role)-9s lane=%(lane)-8s sc=%(scenario)-10s "
                "%(status)-8s %(ttl)-8s %(ip)s" % row
            )
        print("%d ours, %d not ours" % (len(rows), strangers))
    if leaks:
        raise Infra(
            "leaked on lane %s: %s — neither warm nor part of scenario %r"
            % (mine, ", ".join(str(r["vmid"]) for r in leaks), scenario)
        )
    return 0


# ── bake ─────────────────────────────────────────────────────────────────────
BAKE_USER = "adminhelper"  # the guest user every template we build from now on has
BAKE_TTL = 4 * 3600  # generous: a full bake measured ~45 min, and a reaped bake is a lost hour
CLOUD_INIT_LIMIT = 1800  # the first-boot upgrade of a base image months behind takes minutes
BOOTSTRAP_LIMIT = 2700
WARMUP_LIMIT = 1800
# run.sh step ids of the unit layer that only test: the warm-up leaves them out.
# The python ones install the venv's packages, so the template keeps an empty
# venv and a lease's first python step installs them.
WARMUP_EXCLUDE = (
    "monitoring-pytest",
    "ca-issuer-pytest",
    "server-pytest",
    "schemathesis",
    "scripts",
    "vm-pytest",
    "dev-pytest",
)
CLEAN_LIMIT = 600
SHUTDOWN_LIMIT = 300
TEMPLATE_VISIBLE_LIMIT = 60  # how long to wait for the resource cache to show our own template
CLEAN_SCRIPT = (
    "sudo apt-get clean && "
    "sudo cloud-init clean --logs && "
    "(docker system prune -af || true) && "
    # A cloned machine-id makes two guests answer to the same DHCP lease.
    "sudo truncate -s0 /etc/machine-id && "
    "sudo rm -f /etc/ssh/ssh_host_*"
)


def await_template(cfg: Config, api: Api, template_tag: str, newid: int, profile: str) -> None:
    """Wait until `clone --profile` would find the template just built at `newid`.

    The resource list is a cache, and it lagged behind the fresh template by
    seconds in the T12 run: `bake` said done and the very next `clone
    --profile <what was just baked>` answered "no template tagged …". Waiting
    for our own result to become visible is what makes the two commands
    composable. `bake` and `import` both end here.
    """
    deadline = time.monotonic() + TEMPLATE_VISIBLE_LIMIT
    while True:
        try:
            # One snapshot per round, and inside the guard: the template is
            # built, tagged and ours by now, so a listing that cannot be read
            # must not throw that away — nor eat the caller's result line.
            vms = pool_vms(cfg, api)
        except VmError as exc:
            print(
                "note: %d is built and tagged; the resource list could not be read (%s)"
                % (newid, exc)
            )
            break
        seen = newest_template(vms, template_tag)
        if seen is not None and seen["vmid"] == newid:
            break
        # "Visible" has to mean what `clone` means by it — a template carrying
        # our tag. During the lag the entry IS in the list, with its old fields
        # (still a running VM, still wearing its lease tags), and a bare VMID
        # test would end the wait on exactly the case it exists for.
        mine = any(
            v["vmid"] == newid and v.get("template") and template_tag in tags_of(v) for v in vms
        )
        if mine and seen is not None:
            print(
                "note: %d is built, but %d wins the tie-break for %s — "
                "`clone --profile %s` would take %d"
                % (newid, seen["vmid"], template_tag, profile, seen["vmid"])
            )
            break
        if time.monotonic() >= deadline:
            print(
                "note: %d is built and tagged, but the cluster resource list still does not "
                "show it — give it a moment before cloning from it" % newid
            )
            break
        time.sleep(2)


def bake_linux(cfg: Config, api: Api, newid: int, meta: dict) -> None:
    """cloud-init, sync, bootstrap_linux.sh, warm-up, clean — as the bake's own user."""
    wait_for(cfg, api, newid, WAIT_TIMEOUT)
    target = Target(cfg, api, str(newid))
    # Before the sync: the upgrade restarts sshd, and the rsync and every
    # step below open a new connection. Exit 2 is "degraded" — finished,
    # with a recoverable error — and counts as done.
    print("--- cloud-init")
    code = run_ssh(
        cfg, target.user, target.ip, ["cloud-init status --wait"], timeout=CLOUD_INIT_LIMIT
    )
    if code not in (0, 2):
        raise Infra(
            "cloud-init did not finish on %d (cloud-init status --wait exited %d)" % (newid, code)
        )
    _sync(cfg, target, delete=True)
    steps = [
        (
            "bootstrap",
            "AH_BOOTSTRAP_PROFILE=%s bash scripts/vm/bootstrap_linux.sh" % meta["bootstrap"],
            BOOTSTRAP_LIMIT,
            True,
        ),
        # Not a test run: this is what fills ~/.cargo, ~/go and node_modules,
        # so the first lease off this template does not spend 20 minutes
        # building what the template could have carried. Tolerant, the way
        # the old bake was — one flaky unit test must not throw away the
        # half hour of bootstrap above it — and its exit code is printed, so
        # a warm-up that warmed nothing is visible rather than silent.
        # The pure test steps run first in the layer and carry no cache the
        # template keeps; with them the warm-up outgrew WARMUP_LIMIT and never
        # reached cargo and npm (R-1794).
        (
            "warm the caches",
            "AH_ALLOW_REAL=1 bash scripts/tests/run.sh unit --exclude %s"
            % " ".join(WARMUP_EXCLUDE),
            WARMUP_LIMIT,
            False,
        ),
        ("clean", CLEAN_SCRIPT, CLEAN_LIMIT, True),
    ]
    for label, command, limit, gate in steps:
        print("--- %s" % label)
        # A login shell, for the reason verb_run spells out: without it the
        # warm-up finds neither go nor cargo, warms nothing and exits 0.
        code = run_ssh(
            cfg,
            target.user,
            target.ip,
            ["bash -lc %s" % shlex.quote("cd %s && %s" % (remote_dir(cfg), command))],
            timeout=limit,
        )
        if code != 0:
            if gate:
                raise Infra("%s failed on %d (exit %d)" % (label, newid, code))
            print("    %s exited %d — kept going, the template is just colder" % (label, code))


# ── bake: OPNsense ───────────────────────────────────────────────────────────
OPNSENSE_RELEASE = "26.7"
# The first boot of the new base renders every template, makes the host keys and
# may apply a staged base/kernel set with a second reboot.
OPNSENSE_BOOT_LIMIT = 900
# Both run as BAKE_USER through the firewall's /bin/sh (there is no bash), with
# a PATH of their own: what a non-login ssh command gets is sshd's choice.
OPNSENSE_PATH = "PATH=/sbin:/bin:/usr/sbin:/usr/bin:/usr/local/sbin:/usr/local/bin; export PATH\n"
OPNSENSE_CHECK = OPNSENSE_PATH + (
    """
fail() { echo "check: $*" >&2; exit 1; }
# The sshd that serves the firewall is the openssh-portable package's, not the
# base one first on PATH; its -T writes the keywords in mixed case.
SSHD=/usr/local/sbin/sshd
[ "$(opnsense-version -a)" = %(release)s ] || fail "not OPNsense %(release)s: $(opnsense-version)"
for p in os-qemu-guest-agent rsync sudo; do pkg info -e "$p" || fail "package $p is missing"; done
sudo -n true || fail "no passwordless sudo"
sudo -n $SSHD -T | grep -qix 'passwordauthentication no' || fail "sshd takes passwords"
sudo -n $SSHD -T | grep -qix 'permitrootlogin no' || fail "sshd takes root"
sudo -n pfctl -s info | grep -q '^Status: Enabled' || fail "pf is not enabled"
df -h /
"""
    % {"release": OPNSENSE_RELEASE}
)
# What a clone must not inherit. base-freebsd's user (%(user)s, filled in at the
# call) outlives the firewall's account sync, which only prunes uids from 2000
# up, and with it its home with the synced checkout and its key, and the
# NOPASSWD rule nuageinit wrote for it (the firewall runs no nuageinit that
# would rewrite it). /etc/rc makes a new hostid, the ssh plugin new host keys
# under /conf/sshd. forget-webgui-cert.php drops the web GUI certificate of the
# first boot, so each lease makes its own key; the config backups carry it too.
# base-freebsd's /etc/rc.conf lines go as well: the firewall configures its
# services, interfaces and hostname itself (rc.conf.d), and a probe lease came up
# with guest agent, address and sshd without them.
# user and forget are shell-quoted at the call; rc_conf is joined unquoted from
# the fixed names in OPNSENSE_DROP_RC_CONF, so it must never take a variable value.
OPNSENSE_FORGET_CERT = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "opnsense", "forget-webgui-cert.php"
)
OPNSENSE_CLEAN = OPNSENSE_PATH + (
    "sudo -n php -r %(forget)s /conf/config.xml && "
    "sudo -n sh -c 'rm -f /conf/backup/config-*.xml' && "
    "if id %(user)s >/dev/null 2>&1; then sudo -n pw userdel -n %(user)s -r; fi && "
    "sudo -n pkg clean -ay && "
    "sudo -n sysrc -x %(rc_conf)s && "
    "sudo -n rm -rf /var/cache/nuageinit /tmp/opnsense-bootstrap && "
    "sudo -n rm -f /conf/sshd/ssh_host_* /etc/hostid /var/db/dhclient.leases.* "
    "/var/log/nuageinit.log /usr/local/etc/sudoers.d/90-nuageinit-users /firstboot "
    "/etc/rc.conf.d/firstboot_pkg_upgrade"
)
# What base-freebsd's image and import (seed_user_data) put into /etc/rc.conf.
OPNSENSE_DROP_RC_CONF = (
    "hostname",
    "firstboot_pkg_upgrade_enable",
    "firstboot_pkg_upgrade_repos",
    "growfs_enable",
    "sshd_enable",
    "sshd_rsa_enable",
    "nuageinit_enable",
    "dumpdev",
    "ifconfig_DEFAULT",
    "qemu_guest_agent_enable",
)


def opnsense_clean(user: str) -> str:
    """OPNSENSE_CLEAN for base-freebsd's user, with the PHP of forget-webgui-cert.php
    inline (`php -r` takes no opening tag): the checkout goes with that user."""
    with open(OPNSENSE_FORGET_CERT, encoding="utf-8") as f:
        php = f.read().split("\n", 1)[1]
    return OPNSENSE_CLEAN % {
        "user": shlex.quote(user),
        "forget": shlex.quote(php),
        "rc_conf": " ".join(OPNSENSE_DROP_RC_CONF),
    }


def bake_opnsense(cfg: Config, api: Api, newid: int, key: str) -> None:
    """base-freebsd → OPNsense: bootstrap as its user, reboot, check and clean as ours.

    The firewall keeps its users in /conf/config.xml, which bootstrap.sh writes
    with `adminhelper` and the pool key in it; cloud-init has no say there. So
    the template's ciuser — what every lease's `guest_user` reads — is switched
    to that user between the two boots.
    """
    node = cfg["AH_PVE_NODE"]
    ip = wait_for(cfg, api, newid, WAIT_TIMEOUT)
    target = Target(cfg, api, str(newid))
    print("--- first boot")
    # /etc/rc removes /firstboot once nuageinit and every first-boot script ran.
    code = run_ssh(
        cfg,
        target.user,
        ip,
        ["while [ -e /firstboot ]; do sleep 5; done"],
        timeout=CLOUD_INIT_LIMIT,
    )
    if code != 0:
        raise Infra("first boot did not finish on %d (exit %d)" % (newid, code))
    _sync(cfg, target, delete=True)
    print("--- bootstrap OPNsense %s" % OPNSENSE_RELEASE)
    command = "cd %s && sudo -n env AH_OPNSENSE_KEY=%s sh scripts/vm/opnsense/bootstrap.sh %s" % (
        remote_dir(cfg),
        shlex.quote(key),
        OPNSENSE_RELEASE,
    )
    code = run_ssh(cfg, target.user, ip, [command], timeout=BOOTSTRAP_LIMIT)
    if code != 0:
        raise Infra("bootstrap failed on %d (exit %d)" % (newid, code))

    print("--- reboot into OPNsense")
    api.task(
        "POST",
        "/nodes/%s/qemu/%d/status/shutdown" % (node, newid),
        # Whether the base image's guest agent still answers after `pkg
        # delete -fa` or not: bootstrap.sh ended in `sync`, so a forced stop
        # after the grace period loses nothing.
        body={"forceStop": 1, "timeout": 240},
        limit=SHUTDOWN_LIMIT,
    )
    api.request(
        "PUT",
        "/nodes/%s/qemu/%d/config" % (node, newid),
        body={"ciuser": BAKE_USER},
        lock_retry=True,
    )
    api.task("POST", "/nodes/%s/qemu/%d/status/start" % (node, newid))
    ip = wait_for(cfg, api, newid, OPNSENSE_BOOT_LIMIT)
    for label, script, limit in (
        ("check", OPNSENSE_CHECK, 120),
        ("clean", opnsense_clean(target.user), CLEAN_LIMIT),
    ):
        print("--- %s" % label)
        code = run_ssh(cfg, BAKE_USER, ip, [script], timeout=limit)
        if code != 0:
            raise Infra("%s failed on %d (exit %d)" % (label, newid, code))


def verb_bake(cfg: Config, api: Api, args) -> int:
    profiles = load_profiles()
    meta = profiles["profiles"].get(args.profile)
    if not meta:
        raise Usage(
            "unknown profile %r — known: %s"
            % (args.profile, ", ".join(sorted(profiles["profiles"])))
        )
    if not meta.get("bootstrap"):
        raise Usage(
            "%s is a base image, not something to bake — try %s"
            % (
                args.profile,
                ", ".join(sorted(p for p, m in profiles["profiles"].items() if m.get("bootstrap"))),
            )
        )
    key = public_key(cfg)
    shape = role_shape(profiles, "bake")
    node = cfg["AH_PVE_NODE"]
    day = time.strftime("%Y%m%d")

    vms = pool_vms(cfg, api)
    source_tag = args.from_tag or profiles["profiles"][meta["base"]]["template_tag"]
    source = newest_template(vms, source_tag)
    if source is None:
        raise Infra("no template tagged %s in pool %s" % (source_tag, cfg["AH_PVE_POOL"]))
    spare, detail = capacity_report(cfg, api, vms, shape["memory"], "bake")
    if spare < 0:
        raise Infra("capacity: " + detail)

    # In the template band from the start: a bake that succeeds becomes a
    # template where it stands, and one that fails is cleaned up from there.
    newid = free_template_vmid(cfg, vms)
    name = "ah-tpl-%s-%s" % (args.profile, day)
    opnsense = meta["bootstrap"] == "opnsense"
    create_vm(
        cfg,
        api,
        template=source["vmid"],
        newid=newid,
        name=name,
        tags=[
            OURS,
            "role-bake",
            "lane-" + current_lane(),
            "ttl-%d" % (int(time.time()) + BAKE_TTL),
        ],
        memory=shape["memory"],
        cores=shape["cores"],
        key=key,
        # D20: templates we build carry our own guest user. Only here — every
        # other path reads ciuser off the VM (never from a config value), which
        # is what made the change a template swap and not a config sweep.
        # OPNsense starts from base-freebsd's own user: the firewall's config
        # creates `adminhelper` itself, and bake_opnsense switches ciuser over.
        ciuser=None if opnsense else BAKE_USER,
        # The template is where the packages get current; every lease off it
        # boots without an upgrade of its own. OPNsense deletes every package
        # of the base image anyway.
        upgrade=not opnsense,
        disk_grow=meta.get("disk_grow"),
    )
    print("baking %s from %d in VM %d" % (args.profile, source["vmid"], newid))

    try:
        if opnsense:
            bake_opnsense(cfg, api, newid, key)
        else:
            bake_linux(cfg, api, newid, meta)
        api.task(
            "POST",
            "/nodes/%s/qemu/%d/status/shutdown" % (node, newid),
            # forceStop after four minutes: a guest that will not stop (a docker
            # container holding on) is not worth 45 minutes of bootstrap, and
            # the disk is already clean either way.
            body={"forceStop": 1, "timeout": 240},
            limit=SHUTDOWN_LIMIT,
        )
        api.task("POST", "/nodes/%s/qemu/%d/template" % (node, newid))
        # Only now, and only on the finished template: the lease tags come off
        # so no reaper will ever look at it again.
        api.request(
            "PUT",
            "/nodes/%s/qemu/%d/config" % (node, newid),
            body={"tags": "%s;built-%s" % (meta["template_tag"], day)},
            lock_retry=True,
        )
    except BaseException as exc:
        try:
            purge_vm(cfg, api, newid)
        except VmError as cleanup:
            raise Infra("%s; and the cleanup of %d failed too: %s" % (exc, newid, cleanup)) from exc
        if isinstance(exc, VmError):
            raise Infra("%s (VM %d was removed again)" % (exc, newid)) from exc
        raise

    await_template(cfg, api, meta["template_tag"], newid, args.profile)
    print("%d %s %s;built-%s" % (newid, name, meta["template_tag"], day))
    return 0


# ── import ───────────────────────────────────────────────────────────────────
IMPORT_USER = "freebsd"  # the guest user the imported template carries (ciuser)
# Where downloaded images are kept between imports; expanded on use, so a test
# can point it elsewhere.
IMAGE_CACHE = "~/.cache/adminhelper/vm-images"
UPLOAD_LIMIT = 1800  # PVE's copy out of its upload directory into the storage
SEED_LIMIT = 60
ISO_TOOLS = ("genisoimage", "mkisofs", "xorrisofs")
IMPORT_PACKAGES = ("sudo", "bash", "rsync", "qemu-guest-agent")
IMPORT_CHECK = """
fail() { echo "check: $*" >&2; exit 1; }
for p in %(packages)s; do pkg info -e "$p" || fail "package $p is not installed"; done
sudo -n true || fail "no passwordless sudo"
bash -lc true || fail "no bash"
sudo -n sshd -T | grep -qx 'passwordauthentication no' || fail "sshd takes passwords"
sudo -n sshd -T | grep -qx 'permitrootlogin no' || fail "sshd takes root"
grep -qx 'firstboot_pkg_upgrade_enable="NO"' /etc/rc.conf.d/firstboot_pkg_upgrade \\
    || fail "firstboot_pkg_upgrade is still on"
[ "$(sysrc -n qemu_guest_agent_enable)" = YES ] || fail "qemu-guest-agent is not enabled"
[ "$(sysrc -f /boot/loader.conf -n virtio_console_load)" = YES ] \\
    || fail "virtio_console is not loaded at boot"
df -h /
""" % {"packages": " ".join(IMPORT_PACKAGES)}
# What a clone must not inherit: the keys, ids and leases of this one boot, the
# bake's own ssh key, and any password. /firstboot makes nuageinit run again on
# each clone, which is where the clone's own key and hostname come from.
IMPORT_CLEAN = (
    "sudo -n pkg clean -ay && "
    "sudo -n rm -rf /var/cache/nuageinit && "
    "sudo -n rm -f /var/log/nuageinit.log /etc/ssh/ssh_host_* /etc/hostid /etc/machine-id "
    "/var/db/dhclient.leases.* && "
    "sudo -n pw usermod %s -h - && "
    "sudo -n pw usermod root -h - && "
    'rm -f "$HOME/.ssh/authorized_keys" && '
    "sudo -n touch /firstboot" % IMPORT_USER
)


def file_sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        while chunk := fh.read(UPLOAD_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def cached_image(image: dict) -> str:
    """The profile's image in the local cache, checked against its pinned sha256 on every use.

    A copy that does not match (a download cut short, a re-rolled release under
    the same name) is fetched again; a download that does not match either ends
    the import — nothing unverified ever reaches the hypervisor.
    """
    cache = os.path.expanduser(IMAGE_CACHE)
    os.makedirs(cache, mode=0o700, exist_ok=True)
    url = image["url"]
    path = os.path.join(cache, os.path.basename(urllib.parse.urlsplit(url).path))
    if os.path.exists(path) and file_sha256(path) == image["sha256"]:
        return path
    print("downloading %s" % url)
    fd, part = tempfile.mkstemp(dir=cache, suffix=".part")
    try:
        digest = hashlib.sha256()
        with (
            os.fdopen(fd, "wb") as out,
            urllib.request.urlopen(urllib.request.Request(url), timeout=HTTP_TIMEOUT) as resp,
        ):
            while chunk := resp.read(UPLOAD_CHUNK):
                digest.update(chunk)
                out.write(chunk)
        if digest.hexdigest() != image["sha256"]:
            raise Infra(
                "%s has sha256 %s, the profile pins %s" % (url, digest.hexdigest(), image["sha256"])
            )
        os.replace(part, path)
    except (urllib.error.URLError, OSError) as exc:
        raise Infra("cannot download %s: %s" % (url, exc)) from exc
    finally:
        if os.path.exists(part):
            os.remove(part)
    return path


def unpack_image(source: str, target: str) -> str:
    """xz-unpack `source` into `target`; returns the sha256 of what was written."""
    digest = hashlib.sha256()
    try:
        with lzma.open(source) as src, open(target, "wb") as out:
            while chunk := src.read(UPLOAD_CHUNK):
                digest.update(chunk)
                out.write(chunk)
    except (lzma.LZMAError, OSError) as exc:
        raise Infra("cannot unpack %s: %s" % (source, exc)) from exc
    return digest.hexdigest()


def iso_tool() -> str:
    for name in ISO_TOOLS:
        found = shutil.which(name)
        if found:
            return found
    raise Infra("no tool for the seed image — install genisoimage or xorriso")


def seed_user_data(hostname: str, key: str) -> str:
    """The cloud-config of the import boot, for FreeBSD's nuageinit.

    JSON is YAML, and json.dumps quotes what a hand-written YAML would have to.
    nuageinit only warns when a package fails, so `IMPORT_CHECK` looks again.
    """
    config = {
        "hostname": hostname,
        "ssh_pwauth": False,
        "packages": list(IMPORT_PACKAGES),
        # No "default" entry: that one is created with a known password.
        "users": [
            {
                "name": IMPORT_USER,
                "groups": "wheel",
                "shell": "/bin/sh",
                "sudo": "ALL=(ALL) NOPASSWD: ALL",
                "ssh_authorized_keys": [key],
            }
        ],
        # Every clone would otherwise upgrade its packages on its first boot,
        # and leases run on the template's packages (create_vm, ciupgrade).
        "write_files": [
            {
                "path": "/etc/rc.conf.d/firstboot_pkg_upgrade",
                "content": 'firstboot_pkg_upgrade_enable="NO"\n',
            }
        ],
        # The guest agent talks over a virtio console, which FreeBSD does not
        # load on its own; without the agent, `wait` never learns the address.
        "runcmd": [
            "sysrc -f /boot/loader.conf virtio_console_load=YES",
            "kldload -n virtio_console",
            "sysrc qemu_guest_agent_enable=YES",
            "service qemu-guest-agent start",
        ],
    }
    return "#cloud-config\n" + json.dumps(config, indent=2) + "\n"


def seed_image(tool: str, target: str, hostname: str, key: str) -> str:
    """A config-2 seed (OpenStack config drive) at `target`; returns its sha256.

    config-2 and not PVE's own drive: that one can carry neither packages nor
    commands, and its snippets would need rights on a snippet storage. nuageinit
    looks for config-2 before cidata, so the PVE drive of the same VM (nocloud
    during the import) stays unread.
    """
    work = tempfile.mkdtemp(dir=os.path.dirname(target))
    try:
        latest = os.path.join(work, "openstack", "latest")
        os.makedirs(latest)
        with open(os.path.join(latest, "meta_data.json"), "w") as fh:
            json.dump({"uuid": str(uuid.uuid4()), "hostname": hostname}, fh)
        with open(os.path.join(latest, "user_data"), "w") as fh:
            fh.write(seed_user_data(hostname, key))
        argv = [tool, "-quiet", "-o", target, "-V", "config-2", "-J", "-r", work]
        try:
            done = subprocess.run(argv, capture_output=True, text=True, timeout=SEED_LIMIT)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise Infra("cannot build the seed image with %s: %s" % (tool, exc)) from exc
        if done.returncode != 0:
            raise Infra(
                "%s exited %d: %s" % (os.path.basename(tool), done.returncode, done.stderr.strip())
            )
    finally:
        shutil.rmtree(work)
    return file_sha256(target)


def verb_import(cfg: Config, api: Api, args) -> int:
    """A vendor's cloud image, made into a base template in the pool.

    Only FreeBSD's nuageinit images so far: the seed, the check and the
    clean-up are written for them. The disks and the cloud-init drive all come
    with the create call, because the token holds no VM.Config.CDROM to add a
    drive later.
    """
    profiles = load_profiles()
    meta = profiles["profiles"].get(args.profile)
    if not meta:
        raise Usage(
            "unknown profile %r — known: %s"
            % (args.profile, ", ".join(sorted(profiles["profiles"])))
        )
    image = meta.get("image")
    if not image:
        raise Usage(
            "%s has no image to import — try %s"
            % (
                args.profile,
                ", ".join(sorted(p for p, m in profiles["profiles"].items() if m.get("image"))),
            )
        )
    if not image["url"].endswith(".qcow2.xz"):
        raise Usage("%s: only an xz-packed qcow2 image can be imported" % args.profile)
    store = cfg["AH_PVE_IMPORT_STORAGE"]
    key = public_key(cfg)
    shape = role_shape(profiles, "bake")
    tool = iso_tool()
    lane = current_lane()
    node = cfg["AH_PVE_NODE"]
    day = time.strftime("%Y%m%d")
    name = "ah-tpl-%s-%s" % (args.profile, day)

    vms = pool_vms(cfg, api)
    spare, detail = capacity_report(cfg, api, vms, shape["memory"], "import")
    if spare < 0:
        raise Infra("capacity: " + detail)

    # Fixed names: a second import overwrites the first one's upload, and the
    # token cannot delete either (that takes Datastore.Allocate).
    disk = "ah-%s.qcow2" % args.profile
    seed = "ah-%s-seed.raw" % args.profile
    source = cached_image(image)
    work = tempfile.mkdtemp(dir=os.path.dirname(source))
    try:
        print("unpacking %s" % os.path.basename(source))
        disk_sha = unpack_image(source, os.path.join(work, disk))
        seed_sha = seed_image(tool, os.path.join(work, seed), name, key)
        for filename, sha in ((disk, disk_sha), (seed, seed_sha)):
            print("uploading %s to %s" % (filename, store))
            upid = api.upload(store, "import", os.path.join(work, filename), filename, sha)
            api.wait_task(upid, limit=UPLOAD_LIMIT)
    finally:
        shutil.rmtree(work)

    vms = pool_vms(cfg, api)
    newid = free_template_vmid(cfg, vms)
    vmstore = cfg["AH_PVE_STORAGE"]
    body = {
        "vmid": newid,
        "name": name,
        "pool": cfg["AH_PVE_POOL"],
        "tags": ";".join(
            [OURS, "role-bake", "lane-" + lane, "ttl-%d" % (int(time.time()) + BAKE_TTL)]
        ),
        "ostype": "other",
        "memory": shape["memory"],
        "cores": shape["cores"],
        "agent": "enabled=1",
        "net0": "virtio,bridge=%s" % cfg["AH_PVE_BRIDGE"],
        "virtio0": "%s:0,import-from=%s:import/%s" % (vmstore, store, disk),
        "virtio1": "%s:0,import-from=%s:import/%s" % (vmstore, store, seed),
        "boot": "order=virtio0",
        "ide2": "%s:cloudinit" % vmstore,
        "citype": "nocloud",
        "ciuser": IMPORT_USER,
        "ciupgrade": 0,
        "ipconfig0": "ip=dhcp",
        "sshkeys": urllib.parse.quote(key, safe=""),
    }
    upid = submit_new_vm(
        cfg,
        api,
        newid,
        "creating %d" % newid,
        lambda: api.request("POST", "/nodes/%s/qemu" % node, body=body),
    )
    print("importing %s in VM %d" % (args.profile, newid))

    try:
        api.wait_task(upid, limit=CLONE_LIMIT_FULL)
        api.task("POST", "/nodes/%s/qemu/%d/status/start" % (node, newid))
        ip = wait_for(cfg, api, newid, CLOUD_INIT_LIMIT)
        steps = [
            # /etc/rc removes /firstboot once every first-boot script is through.
            ("first boot", "while [ -e /firstboot ]; do sleep 5; done", CLOUD_INIT_LIMIT),
            ("check", IMPORT_CHECK, 120),
            ("clean", IMPORT_CLEAN, CLEAN_LIMIT),
        ]
        for label, script, limit in steps:
            print("--- %s" % label)
            code = run_ssh(cfg, IMPORT_USER, ip, [script], timeout=limit)
            if code != 0:
                raise Infra("%s failed on %d (exit %d)" % (label, newid, code))
        api.task(
            "POST",
            "/nodes/%s/qemu/%d/status/shutdown" % (node, newid),
            body={"forceStop": 1, "timeout": 240},
            limit=SHUTDOWN_LIMIT,
        )
        # The seed goes, or every clone would boot this import's config-2 a
        # second time; the clones get theirs from PVE's drive, as config-2.
        api.request(
            "PUT",
            "/nodes/%s/qemu/%d/config" % (node, newid),
            body={"delete": "virtio1", "force": 1, "citype": "configdrive2"},
            lock_retry=True,
        )
        api.task("POST", "/nodes/%s/qemu/%d/template" % (node, newid))
        api.request(
            "PUT",
            "/nodes/%s/qemu/%d/config" % (node, newid),
            body={"tags": "%s;built-%s" % (meta["template_tag"], day)},
            lock_retry=True,
        )
    except BaseException as exc:
        try:
            purge_vm(cfg, api, newid)
        except VmError as cleanup:
            raise Infra("%s; and the cleanup of %d failed too: %s" % (exc, newid, cleanup)) from exc
        if isinstance(exc, VmError):
            raise Infra("%s (VM %d was removed again)" % (exc, newid)) from exc
        raise

    await_template(cfg, api, meta["template_tag"], newid, args.profile)
    print("%d %s %s;built-%s" % (newid, name, meta["template_tag"], day))
    return 0


def _stub(name):
    def verb(cfg, api, args):
        raise Usage("%s is not implemented yet" % name)

    return verb


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="vm.py", description=__doc__.splitlines()[0])
    parser.add_argument(
        "--as-lane",
        metavar="<lane>",
        help="act as that lane for this call, as AH_LANE=<lane> would (before the verb)",
    )
    sub = parser.add_subparsers(dest="verb", metavar="<verb>")

    doctor = sub.add_parser("doctor", help="check config, rights, templates and capacity")
    doctor.add_argument(
        "--roles", default="probe", help="comma-separated roles the capacity check must fit"
    )
    doctor.add_argument("--json", action="store_true", dest="as_json")

    clone = sub.add_parser("clone", help="clone a template into a tagged, running VM")
    clone.add_argument("--profile", required=True)
    clone.add_argument("--role", required=True)
    clone.add_argument("--lane")
    clone.add_argument("--scenario")
    clone.add_argument("--ttl", default="8h")
    clone.add_argument("--memory", type=int)
    clone.add_argument("--cores", type=int)
    clone.add_argument("--name")

    wait = sub.add_parser("wait", help="wait for guest agent, IP and ssh")
    wait.add_argument("vm")
    wait.add_argument("--timeout", type=int, default=WAIT_TIMEOUT)

    shell = sub.add_parser("ssh", help="ssh into a VM (interactive without a command)")
    shell.add_argument("vm")
    shell.add_argument("cmd", nargs="*")

    sync = sub.add_parser("sync", help="rsync the checkout onto a VM")
    sync.add_argument("vm")
    sync.add_argument("--no-delete", action="store_true")
    sync.add_argument("--expect-name")

    run = sub.add_parser("run", help="run a command in the synced checkout")
    run.add_argument("vm")
    run.add_argument("--sync", action="store_true")
    run.add_argument("--timeout", type=int)
    run.add_argument("--out")
    run.add_argument("--extend")
    run.add_argument("--expect-name")
    run.add_argument("cmd", nargs="*")

    pull = sub.add_parser("pull", help="copy files off a VM")
    pull.add_argument("vm")
    pull.add_argument("glob")
    pull.add_argument("dir")

    snap = sub.add_parser("snap", help="take a snapshot")
    snap.add_argument("vm")
    snap.add_argument("name")
    snap.add_argument("--ram", action="store_true")

    rollback = sub.add_parser("rollback", help="roll a VM back to a snapshot")
    rollback.add_argument("vm")
    rollback.add_argument("name")
    rollback.add_argument("--start", action="store_true")

    delsnap = sub.add_parser("delsnap", help="delete a snapshot")
    delsnap.add_argument("vm")
    delsnap.add_argument("name")

    destroy = sub.add_parser("destroy", help="stop and purge VMs we own")
    destroy.add_argument("vm", nargs="*")
    destroy.add_argument("--scenario")
    destroy.add_argument("--lane")
    destroy.add_argument("--role")
    destroy.add_argument("--no-scenario", action="store_true")
    destroy.add_argument("--expect-name")

    reap = sub.add_parser("reap", help="destroy expired VMs")
    reap.add_argument("--all", action="store_true", dest="every_lane")
    reap.add_argument("--dry-run", action="store_true")

    listing = sub.add_parser("list", help="show our VMs and their leases")
    listing.add_argument("--json", action="store_true", dest="as_json")
    listing.add_argument("--lane")

    bake = sub.add_parser("bake", help="build a template from the base image")
    bake.add_argument("--profile", required=True)
    bake.add_argument("--from", dest="from_tag")

    imp = sub.add_parser("import", help="import a vendor's cloud image as a base template")
    imp.add_argument("--profile", required=True)

    return parser


VERB_TABLE = {name: _stub(name) for name in VERBS}
VERB_TABLE["doctor"] = verb_doctor
VERB_TABLE["clone"] = verb_clone
VERB_TABLE["wait"] = verb_wait
VERB_TABLE["ssh"] = verb_ssh
VERB_TABLE["sync"] = verb_sync
VERB_TABLE["run"] = verb_run
VERB_TABLE["pull"] = verb_pull
VERB_TABLE["snap"] = verb_snap
VERB_TABLE["rollback"] = verb_rollback
VERB_TABLE["delsnap"] = verb_delsnap
VERB_TABLE["destroy"] = verb_destroy
VERB_TABLE["reap"] = verb_reap
VERB_TABLE["list"] = verb_list
VERB_TABLE["bake"] = verb_bake
VERB_TABLE["import"] = verb_import


def auto_reap(cfg: Config, api: Api, verb: str, dry_run: bool = False) -> None:
    """Every verb that changes something sweeps its own lane afterwards.

    This is the whole reaper: no timer, no cron on the hypervisor, nothing that
    runs without someone asking for it — and still no expired VM survives a
    working day. `list`, `doctor` and `reap --dry-run` are exempt because a report
    must not have side effects. A sweep that fails is reported and swallowed: it is not the
    caller's result.
    """
    if dry_run or verb in ("list", "doctor") or os.environ.get("AH_VM_NO_AUTOREAP") == "1":
        return
    try:
        for entry in reap_lane(cfg, api, current_lane()):
            sys.stderr.write(
                "vm.py: reaped expired %d %s\n" % (entry["vmid"], entry.get("name", ""))
            )
    except VmError as exc:
        sys.stderr.write("vm.py: the lane sweep did not finish: %s\n" % exc)


def split_command(argv: list) -> tuple:
    """Cut the argument list at the first `--`; everything after it is a command.

    Not argparse's job, on purpose: only Python 3.13 learned to drop that `--`
    before a `nargs="*"` positional, and on 3.12 — the box, and the CI runner —
    the very syntax the ledger specifies (`run <vm> --sync -- <cmd>`) died with
    "unrecognized arguments". Doing it here makes the CLI behave the same on
    both, and `argparse.REMAINDER` is no alternative: after a positional it
    swallows every later option.
    """
    if "--" not in argv:
        return argv, []
    cut = argv.index("--")
    return argv[:cut], argv[cut + 1 :]


def apply_as_lane(args) -> None:
    """--as-lane <lane> before the verb stands for AH_LANE=<lane> for this call. It is a
    form an allow rule for `python3 scripts/vm/vm.py` takes, and an AH_LANE=… prefix is
    not: a worktree made by hand names its lane this way."""
    if args.as_lane is None:
        return
    lane = tag_safe(args.as_lane)
    if not lane:
        raise Usage("--as-lane %r has nothing usable in it" % args.as_lane)
    os.environ["AH_LANE"] = lane


def main(argv=None) -> int:
    parser = build_parser()
    argv = list(sys.argv[1:] if argv is None else argv)
    argv, command = split_command(argv)
    args = parser.parse_args(argv)
    if command:
        if not hasattr(args, "cmd"):
            parser.error("%s takes no command after `--`" % (args.verb or "vm.py"))
        args.cmd = list(args.cmd or []) + command
    if not args.verb:
        parser.print_help()
        return 2
    try:
        apply_as_lane(args)
        cfg = Config.load()
        api = Api(cfg)
        interrupted = False
        try:
            return VERB_TABLE[args.verb](cfg, api, args) or 0
        except KeyboardInterrupt:
            interrupted = True
            raise
        finally:
            # Also after a failure: a `clone` refused for capacity is exactly
            # the moment the expired VMs eating that capacity must go, or the
            # next attempt fails the same way.
            if not interrupted:
                auto_reap(cfg, api, args.verb, getattr(args, "dry_run", False))
    except VmError as exc:
        sys.stderr.write("vm.py: %s\n" % exc)
        return exc.code
    except KeyboardInterrupt:
        sys.stderr.write("vm.py: interrupted\n")
        return 2


if __name__ == "__main__":
    sys.exit(main())
