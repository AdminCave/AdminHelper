# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Every string and list a request body takes carries a bound in the published schema, or
stands in `_KNOWN_UNBOUNDED` (R-2248).

A string without `maxLength` and a list without `maxItems` let a client send any amount.
The fields below are the ones that had no bound in the schema when this lint came in; some
are held by a validator or by the route instead. The list only shrinks: a new field gets a
bound in its model, and an entry whose field has one now (or is gone) is removed. The two
`mute.until` entries came later, when `date-time` stopped counting as bounded: no constraint
of the model holds there (`max_length` on a datetime raises `TypeError`), only a validator.
"""

_METHODS = {"get", "put", "post", "delete", "patch", "options", "head", "trace"}
# The one format whose parser bounds the length itself. `password`, `uri` or `path` do not, and
# neither do `date`, `date-time` and `time`: pydantic takes any number of fraction zeros.
_BOUNDED_FORMATS = {"uuid"}


def _unbounded(spec: dict) -> list[str]:
    schemas = spec.get("components", {}).get("schemas", {})
    found: set[str] = set()

    def walk(node, where: str, seen: frozenset) -> None:
        if not isinstance(node, dict):
            return
        ref = node.get("$ref")
        if isinstance(ref, str):
            name = ref.rsplit("/", 1)[-1]
            if name not in seen:
                walk(schemas.get(name, {}), where, seen | {name})
            return
        if node.get("type") == "string" and not (
            {"maxLength", "enum", "const"} & set(node) or node.get("format") in _BOUNDED_FORMATS
        ):
            found.add(where)
        if node.get("type") == "array" and "maxItems" not in node:
            found.add(where)
        for prop, sub in (node.get("properties") or {}).items():
            walk(sub, f"{where}.{prop}", seen)
        for key in ("anyOf", "oneOf", "allOf"):
            for sub in node.get(key) or []:
                walk(sub, where, seen)
        for sub in [node.get("items"), *(node.get("prefixItems") or [])]:
            walk(sub, f"{where}[]", seen)
        for sub in (node.get("patternProperties") or {}).values():
            walk(sub, f"{where}{{}}", seen)
        walk(node.get("additionalProperties"), f"{where}{{}}", seen)

    for path, item in spec.get("paths", {}).items():
        for method, op in item.items():
            if method not in _METHODS:
                continue
            for content in (op.get("requestBody") or {}).get("content", {}).values():
                walk(content.get("schema"), f"{method.upper()} {path}", frozenset())
    return sorted(found)


_KNOWN_UNBOUNDED = frozenset(
    {
        "POST /api/ansible/playbooks.filename",
        "POST /api/ansible/playbooks.tags",
        "POST /api/ansible/playbooks.tags[]",
        "POST /api/auth/bootstrap.token",
        "POST /api/auth/logout.refresh_token",
        "POST /api/auth/refresh.refresh_token",
        "POST /api/connections.keyPath",
        "POST /api/connections.lastUsed",
        "POST /api/connections.options.rdp.customSize",
        "POST /api/connections.serverId",
        "POST /api/enrollment/token/for.username",
        "POST /api/frp/server-config.auth_token",
        "POST /api/frp/server-config.dashboard_password",
        "POST /api/frp/server-config.dashboard_user",
        "POST /api/frp/server-config.name",
        "POST /api/frp/server-config.server_addr",
        "POST /api/frp/server-config.subdomain_host",
        "POST /api/frp/tunnels.auto_connection_username",
        "POST /api/frp/tunnels.connection_id",
        "POST /api/frp/tunnels.custom_domains",
        "POST /api/frp/tunnels.frp_config_id",
        "POST /api/frp/tunnels.local_ip",
        "POST /api/frp/tunnels.name",
        "POST /api/frp/tunnels.secret_key",
        "POST /api/frp/tunnels.server_id",
        "POST /api/frp/tunnels.tags",
        "POST /api/frp/tunnels.tags[]",
        "POST /api/hooks.event_triggers",
        "POST /api/hooks.event_triggers[]",
        "POST /api/hooks.schedule_interval",
        "POST /api/internal/events.body",
        "POST /api/notifications/read.ids",
        "POST /api/servers.hostname",
        "POST /api/servers.name",
        "POST /api/servers.tags",
        "POST /api/servers.tags[]",
        "PUT /api/ansible/playbooks/{playbook_id}.content",
        "PUT /api/ansible/playbooks/{playbook_id}.description",
        "PUT /api/ansible/playbooks/{playbook_id}.filename",
        "PUT /api/ansible/playbooks/{playbook_id}.name",
        "PUT /api/ansible/playbooks/{playbook_id}.tags",
        "PUT /api/ansible/playbooks/{playbook_id}.tags[]",
        "PUT /api/connections/{conn_id}.domain",
        "PUT /api/connections/{conn_id}.host",
        "PUT /api/connections/{conn_id}.keyPath",
        "PUT /api/connections/{conn_id}.lastUsed",
        "PUT /api/connections/{conn_id}.notes",
        "PUT /api/connections/{conn_id}.options.rdp.customSize",
        "PUT /api/connections/{conn_id}.serverId",
        "PUT /api/connections/{conn_id}.tags",
        "PUT /api/connections/{conn_id}.tags[]",
        "PUT /api/connections/{conn_id}.url",
        "PUT /api/connections/{conn_id}.username",
        "PUT /api/frp/server-config/{config_id}.auth_token",
        "PUT /api/frp/server-config/{config_id}.dashboard_password",
        "PUT /api/frp/server-config/{config_id}.dashboard_user",
        "PUT /api/frp/server-config/{config_id}.name",
        "PUT /api/frp/server-config/{config_id}.server_addr",
        "PUT /api/frp/server-config/{config_id}.subdomain_host",
        "PUT /api/frp/tunnels/{tunnel_id}.auto_connection_username",
        "PUT /api/frp/tunnels/{tunnel_id}.connection_id",
        "PUT /api/frp/tunnels/{tunnel_id}.custom_domains",
        "PUT /api/frp/tunnels/{tunnel_id}.local_ip",
        "PUT /api/frp/tunnels/{tunnel_id}.name",
        "PUT /api/frp/tunnels/{tunnel_id}.secret_key",
        "PUT /api/frp/tunnels/{tunnel_id}.tags",
        "PUT /api/frp/tunnels/{tunnel_id}.tags[]",
        "PUT /api/hooks/{hook_id}.event_triggers",
        "PUT /api/hooks/{hook_id}.event_triggers[]",
        "PUT /api/hooks/{hook_id}.schedule_interval",
        "PUT /api/notifications/incidents/{incident_id}/mute.until",
        "PUT /api/notifications/server-mutes/{server_id}.until",
        "PUT /api/servers/{server_id}.hostname",
        "PUT /api/servers/{server_id}.name",
        "PUT /api/servers/{server_id}.notes",
        "PUT /api/servers/{server_id}.tags",
        "PUT /api/servers/{server_id}.tags[]",
        "PUT /api/users/me/notification-prefs.disabled_channels",
        "PUT /api/users/me/notification-prefs.matrix{}",
        "PUT /api/users/me/notification-prefs.ntfy_url",
        "PUT /api/users/me/notification-prefs.quiet.end",
        "PUT /api/users/me/notification-prefs.quiet.start",
        "PUT /api/users/me/notification-prefs.webhook_url",
    }
)


def test_every_new_string_or_list_input_has_a_bound():
    from app.main import app

    new = sorted(set(_unbounded(app.openapi())) - _KNOWN_UNBOUNDED)
    assert new == [], "request body fields without maxLength/maxItems:\n  " + "\n  ".join(new)


def test_the_list_holds_no_field_that_is_bounded_or_gone():
    from app.main import app

    stale = sorted(_KNOWN_UNBOUNDED - set(_unbounded(app.openapi())))
    assert stale == [], "remove from _KNOWN_UNBOUNDED:\n  " + "\n  ".join(stale)


def test_the_lint_sees_an_unbounded_string_and_list():
    # Without this the lint would pass just as well for a walker that never reaches a field:
    # a body by $ref, an optional field in anyOf, a list item, a mapping value.
    spec = {
        "paths": {
            "/x": {
                "post": {
                    "requestBody": {
                        "content": {
                            "application/json": {"schema": {"$ref": "#/components/schemas/B"}}
                        }
                    }
                }
            }
        },
        "components": {
            "schemas": {
                "B": {
                    "properties": {
                        "a": {"anyOf": [{"type": "string"}, {"type": "null"}]},
                        "b": {"type": "array", "maxItems": 3, "items": {"type": "string"}},
                        "c": {"type": "array", "items": {"type": "string", "maxLength": 5}},
                        "d": {"type": "string", "maxLength": 5},
                        "e": {"type": "string", "enum": ["x"]},
                        "f": {"type": "string", "format": "date-time"},
                        "m": {"type": "string", "format": "date"},
                        "n": {"type": "string", "format": "uuid"},
                        "g": {"allOf": [{"$ref": "#/components/schemas/C"}]},
                        "h": {"type": "object", "additionalProperties": {"type": "string"}},
                        "j": {"type": "string", "format": "password"},
                        "k": {"type": "array", "maxItems": 1, "prefixItems": [{"type": "string"}]},
                        "l": {"type": "object", "patternProperties": {"^x": {"type": "string"}}},
                    }
                },
                "C": {"properties": {"i": {"type": "string"}}},
            }
        },
    }
    assert _unbounded(spec) == [
        "POST /x.a",
        "POST /x.b[]",
        "POST /x.c",
        "POST /x.f",
        "POST /x.g.i",
        "POST /x.h{}",
        "POST /x.j",
        "POST /x.k[]",
        "POST /x.l{}",
        "POST /x.m",
    ]
