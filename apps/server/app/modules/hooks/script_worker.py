# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""
Isolated worker process for hook scripts.

Started by script_runner.py as a subprocess. Receives the script and the
context via stdin (JSON), executes the script and returns the result via
stdout (JSON).

SECURITY MODEL: Hook scripts are TRUSTED code (creatable/editable by admins
only) and run with full Python/server privileges. The subprocess provides
crash/timeout isolation, but is NOT a security sandbox. The minimized env
(script_runner.py) reduces the secret footprint (no ADMIN_PASSWORD/
MONITOR_API_KEY/REDIS_URL), but a hook can still read DB creds (DATABASE_URL) and
the SECRET_KEY (via config or DATA_DIR). Whoever may write hooks can run
arbitrary code — like a plugin or cron job.
"""

import json
import sys
from typing import Any

import httpx
import psycopg
from sqlalchemy.exc import SQLAlchemyError

from ah_common.ssrf import UrlVerdict, check_target, pinned_client

# Cap the reflected body so a large internal response can't flood the worker's
# memory (the hook may echo it back through the result dict).
_MAX_BODY = 1_000_000

# An error of the database layer reports its type only: its text comes from the driver
# (SQLAlchemy, psycopg), not from the hook.
_DATABASE_ERRORS = (SQLAlchemyError, psycopg.Error)


def _read_capped_body(resp: httpx.Response) -> tuple[str, Any]:
    # Stream the body and abort once it exceeds _MAX_BODY, instead of resp.text loading the WHOLE
    # response into the worker's RAM first (a gigabyte target -> OOM, made worse when the hook
    # echoes it back through the result dict) and only THEN slicing it — the slice was too late
    # (4.70).
    body = b""
    for chunk in resp.iter_bytes():
        body += chunk
        if len(body) > _MAX_BODY:
            raise ValueError(f"Antwort zu gross (> {_MAX_BODY} Bytes)")
    text = body.decode(resp.encoding or "utf-8", "replace")
    try:
        parsed = json.loads(text) if text else None
    except ValueError:
        parsed = None
    return text, parsed


def _safe_http_get(url: str, headers: dict | None = None, timeout: int = 10) -> dict:
    # The URL can come straight from an attacker-controlled webhook payload, so guard
    # against SSRF and never follow a redirect into an internal target (3.37).
    target = check_target(url)
    # A rejection names the target by its host only: the text goes into the run's error and
    # logs, and a URL can carry a credential in its user info, path or query.
    if target.verdict is UrlVerdict.UNRESOLVED:
        raise ValueError(
            "Target host could not be resolved (DNS error or timeout), rejected by the SSRF guard: "
            f"{target.host or '?'}"
        )
    if target.verdict is not UrlVerdict.ALLOWED:
        raise ValueError(f"Zieladresse nicht erlaubt (SSRF-Schutz): {target.host or '?'}")
    # pinned_client connects to an address check_target checked, not to whatever a second
    # lookup answers (DNS rebinding).
    with (
        pinned_client(url, target) as client,
        client.stream(
            "GET", url, headers=headers or {}, timeout=timeout, follow_redirects=False
        ) as resp,
    ):
        text, j = _read_capped_body(resp)
        return {"status": resp.status_code, "body": text, "json": j}


def _safe_http_post(
    url: str, json_data: Any = None, headers: dict | None = None, timeout: int = 10
) -> dict:
    target = check_target(url)
    if target.verdict is UrlVerdict.UNRESOLVED:
        raise ValueError(
            "Target host could not be resolved (DNS error or timeout), rejected by the SSRF guard: "
            f"{target.host or '?'}"
        )
    if target.verdict is not UrlVerdict.ALLOWED:
        raise ValueError(f"Zieladresse nicht erlaubt (SSRF-Schutz): {target.host or '?'}")
    with (
        pinned_client(url, target) as client,
        client.stream(
            "POST",
            url,
            json=json_data,
            headers=headers or {},
            timeout=timeout,
            follow_redirects=False,
        ) as resp,
    ):
        text, j = _read_capped_body(resp)
        return {"status": resp.status_code, "body": text, "json": j}


def main() -> None:
    import uuid as _uuid

    # Every ORM model before the hook's first query, see app/model_registry.py: this worker
    # runs as its own script and would load only the connections model, whose
    # ForeignKey("servers.id") then fails the flush of save_connections (R-0469).
    from app import model_registry  # noqa: F401

    # Imported for every hook, not only one that uses connections: both helpers go into every
    # hook's namespace below and open a DB session only when called (connections/storage.py).
    from app.modules.connections.storage import load_connections, save_connections

    raw = sys.stdin.read()
    payload = json.loads(raw)

    script = payload["script"]
    context = payload.get("context", {})

    result: dict = {}
    logs: list[str] = []
    max_log_lines = 1000
    max_log_line_length = 4096

    def _log(msg: Any) -> None:
        line = str(msg)[:max_log_line_length]
        if len(logs) < max_log_lines:
            logs.append(line)

    def _print(*args: Any, sep: str = " ", end: str = "\n", **_kwargs: Any) -> None:
        line = sep.join(str(a) for a in args)[:max_log_line_length]
        if len(logs) < max_log_lines:
            logs.append(line)

    namespace: dict[str, Any] = {
        # Hooks are trusted admin code (see module docstring): full builtins.
        # exec() injects __builtins__ automatically when it is missing from
        # globals; the previously filtered __builtins__ was an INEFFECTIVE
        # pseudo-sandbox — every exposed function led back to the real builtins
        # via its __globals__ (__import__). 'print' is overridden so that output
        # ends up in the log.
        "print": _print,
        "load_connections": load_connections,
        "save_connections": save_connections,
        "http_get": _safe_http_get,
        "http_post": _safe_http_post,
        "uuid4": lambda: str(_uuid.uuid4()),
        "log": _log,
        "result": result,
        "logs": logs,
    }
    # Merge the event context WITHOUT letting it shadow an injected helper or the return
    # bindings: **context merged last would let a context key named result/logs/http_get/print
    # override the helper (or the result reference), breaking the hook silently. Reject a
    # collision instead — the current fixed context keys can't hit one, but a future event key
    # that matches a helper name would otherwise fail silently (4.71).
    _RESERVED = {
        "print",
        "load_connections",
        "save_connections",
        "http_get",
        "http_post",
        "uuid4",
        "log",
        "result",
        "logs",
    }
    try:
        for _k, _v in context.items():
            if _k in _RESERVED:
                raise ValueError(f"Kontext-Schluessel {_k!r} kollidiert mit einem Hook-Helfer")
            namespace[_k] = _v
        compiled = compile(script, "<hook_script>", "exec")
        exec(compiled, namespace)  # noqa: S102
        # Read result/logs back from the NAMESPACE, not the local names: a hook that rebinds
        # `result = {...}` (instead of result[...] = ...) only rebinds the namespace entry, so the
        # local `result` would stay the empty dict and the output would be silently lost
        # (success=True, result={}). Same for logs (4.71).
        output = {"success": True, "result": namespace["result"], "logs": namespace["logs"]}
    except Exception as exc:
        message = type(exc).__name__ if isinstance(exc, _DATABASE_ERRORS) else str(exc)
        output = {
            "success": False,
            "result": namespace["result"],
            # A new list: the script may have put its logs into result as well, and what a webhook
            # caller gets loses only the last line of this one (script_runner.py).
            "logs": [*namespace["logs"], f"Fehler: {message}"],
            "error": message,
        }

    # Result as JSON to stdout
    sys.stdout.write(json.dumps(output, default=str))


if __name__ == "__main__":
    main()
