# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Tiny admin-API client for the E2E orchestrators: seed + query over the
self-signed test gateway (cert verification is intentionally skipped — this only
ever talks to a throwaway local stack). Used via lib_e2e_stack.sh's e2e_api().

    AH_E2E_TOKEN=<token> e2e_api.py <base_url> <op> [args...]

The admin token comes from the environment: an argument shows up in ps (R-1847).

ops:
    server <name> <hostname>                       -> prints the new server id
    config <name> <server_addr> <bind_port>        -> prints the new FRP config id
    tunnel <server_id> <config_id> <name> <port>   -> prints the new tunnel id
    count-tunnels <server_id>                       -> prints the tunnel count
    visitor-port <name>                            -> prints the visitor port of tunnel <name>
    provision-token <server_id>                    -> prints a fresh provision token
    connection <name> <kind> <host> <port> <user>  -> prints the new connection id
    connection-pinned <name> <kind> <host> <port> <user>  -> the same without trustCert
    web-connection <name> <url>                    -> prints the new web connection id
    devices <username>                             -> prints "<id> <revoked reason or ->" per device
    findings <server_id>                           -> prints "<instance key> <kind>" per open finding
"""

import json
import os
import ssl
import sys
import urllib.parse
import urllib.request


def _call(base, token, method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        base + path, data=data, method=method, headers={"Content-Type": "application/json"}
    )
    if token:
        req.add_header("Authorization", "Bearer " + token)
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    with urllib.request.urlopen(req, context=ctx, timeout=20) as resp:
        return json.load(resp)


def main(argv):
    base, token, op, *rest = argv
    if op == "server":
        name, hostname = rest
        print(
            _call(base, token, "POST", "/api/servers", {"name": name, "hostname": hostname})["id"]
        )
    elif op == "config":
        name, server_addr, bind_port = rest
        print(
            _call(
                base,
                token,
                "POST",
                "/api/frp/server-config",
                {"name": name, "server_addr": server_addr, "bind_port": int(bind_port)},
            )["id"]
        )
    elif op == "tunnel":
        server_id, config_id, name, local_port = rest
        print(
            _call(
                base,
                token,
                "POST",
                "/api/frp/tunnels",
                {
                    "server_id": server_id,
                    "frp_config_id": config_id,
                    "name": name,
                    "tunnel_type": "stcp",
                    "protocol": "ssh",
                    "local_port": int(local_port),
                },
            )["id"]
        )
    elif op == "count-tunnels":
        (server_id,) = rest
        tunnels = _call(base, token, "GET", "/api/frp/tunnels")
        print(sum(1 for t in tunnels if server_id in (t.get("serverId"), t.get("server_id"))))
    elif op == "visitor-port":
        # Empty if no tunnel has that name or it has no visitor port (not STCP). The name a
        # tunnel was created with is its label; `name` is the display name (R-1210).
        (name,) = rest
        tunnels = _call(base, token, "GET", "/api/frp/tunnels")
        print(
            next(
                (
                    t.get("visitorPort") or ""
                    for t in tunnels
                    if t.get("label", t.get("name")) == name
                ),
                "",
            )
        )
    elif op == "tunnel-conn":
        # STCP tunnel linked to a connection (so the desktop resolves the
        # connection through it). protocol is ssh/rdp/web.
        server_id, config_id, name, local_port, protocol, connection_id = rest
        print(
            _call(
                base,
                token,
                "POST",
                "/api/frp/tunnels",
                {
                    "server_id": server_id,
                    "frp_config_id": config_id,
                    "name": name,
                    "tunnel_type": "stcp",
                    "protocol": protocol,
                    "local_port": int(local_port),
                    "connection_id": connection_id,
                },
            )["id"]
        )
    elif op == "provision-token":
        (server_id,) = rest
        print(_call(base, token, "POST", f"/api/servers/{server_id}/provision/token", {})["token"])
    elif op in ("connection", "connection-pinned"):
        # server_id is optional and defaults to "": without it the row carries no
        # serverId, and a per-server read-back would count 0 before AND after an
        # upgrade — an assertion that cannot fail (upgrade_path_test.sh).
        # connection-pinned leaves trustCert off: the RDP tab of AdminHelper then asks
        # to confirm the certificate and pins it (R-1098).
        name, kind, host, port, user, *maybe_server = rest
        server_id = maybe_server[0] if maybe_server else ""
        print(
            _call(
                base,
                token,
                "POST",
                "/api/connections",
                # trustCert=True so an RDP open passes /cert:ignore to xfreerdp3
                # (otherwise the headless TLS handshake stalls on a cert prompt).
                {
                    "name": name,
                    "kind": kind,
                    "host": host,
                    "port": int(port),
                    "username": user,
                    "trustCert": op == "connection",
                    **({"serverId": server_id} if server_id else {}),
                },
            )["id"]
        )
    elif op == "count-connections":
        # Read-back for the upgrade path: a migration that drops or duplicates
        # rows in a NON-EMPTY table is invisible to every suite that starts fresh.
        (server_id,) = rest
        conns = _call(base, token, "GET", "/api/connections")
        print(sum(1 for c in conns if server_id in (c.get("serverId"), c.get("server_id"))))
    elif op == "web-connection":
        name, url = rest
        print(
            _call(
                base, token, "POST", "/api/connections", {"name": name, "kind": "web", "url": url}
            )["id"]
        )
    elif op == "devices":
        # The devices of a user (R-0224), one line each: the id and how the device was
        # revoked (self, admin, replaced), "-" while it is not.
        (username,) = rest
        users = _call(base, token, "GET", "/api/users")
        user_id = next((u["id"] for u in users if u["username"] == username), None)
        if user_id is None:
            sys.exit(f"no user {username}")
        for device in _call(base, token, "GET", f"/api/users/{user_id}/devices"):
            print(device["id"], device["revoked_reason"] or "-")
    elif op == "findings":
        # The open findings of the agent's discovery on a server (arch-monitoring-ui T11),
        # one line each, read the way the desktop reads them: through the server's proxy.
        (server_id,) = rest
        query = urllib.parse.urlencode({"server_id": server_id, "status": "open"})
        for finding in _call(base, token, "GET", f"/api/monitoring/findings?{query}"):
            print(finding["instanceKey"], finding["kind"])
    else:
        sys.exit(f"unknown op: {op}")


if __name__ == "__main__":
    if len(sys.argv) < 3:
        raise SystemExit(__doc__)
    token = os.environ.get("AH_E2E_TOKEN")
    if not token:
        raise SystemExit("e2e_api.py: AH_E2E_TOKEN is not set")
    main([sys.argv[1], token, *sys.argv[2:]])
