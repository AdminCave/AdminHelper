# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""A TLS proxy in front of a web server (R-1925): when the certificate the agent was served
differs from the one the monitoring service sees outside, the check `certificate` of
web_domain rates at most info, and the check `outside` learns the agent's hash to rate the
expiry itself; same or missing hashes rate as before."""

import json
import time
from datetime import timedelta

import pytest

from app import check_engine
from app.core.time import utcnow_naive
from app.models import MonitorCheck, MonitorState
from app.web_proxy import FRESH_S, differ, inside_sha256, sha256_or_none

INSIDE = "a" * 64
OUTSIDE = "b" * 64
DOMAIN = "svc.example.org"
_CERTIFICATE = {
    "sensor": "app",
    "target": {"kind": "vhost"},
    "params": {"view": "web_vhost_cert"},
    "interval_s": 3600,
    "fields": ["served_days_left", "hostname_ok", "chain_ok"],
    "rules": [
        {"field": "served_days_left", "op": "lt", "value": 14, "level": "warning"},
        {"field": "served_days_left", "op": "lt", "value": 3, "level": "critical"},
        {"field": "hostname_ok", "op": "eq", "value": False, "level": "critical"},
    ],
}
_OUTSIDE = {"sensor": "tls", "host": DOMAIN, "params": {"expiry": False}}


def _add(
    factory, check_id, config, *, key, check_type="probe", instance=DOMAIN, module="web_domain"
):
    with factory() as db:
        db.add(
            MonitorCheck(
                id=check_id,
                server_id="srv-1",
                name=check_id,
                check_type=check_type,
                config=json.dumps(config),
                enabled=True,
                consecutive_fails=1,
                consecutive_oks=1,
                module_id=module,
                module_instance=instance,
                module_check_key=key,
            )
        )
        db.commit()


def _outside_saw(factory, sha256, *, age_s=60, check_id="chk-outside", instance=DOMAIN):
    _add(factory, check_id, _OUTSIDE, key="outside", check_type="central", instance=instance)
    with factory() as db:
        db.add(
            MonitorState(
                check_id=check_id,
                status="ok",
                details=json.dumps({"host": DOMAIN, "sha256": sha256}),
                last_check=utcnow_naive() - timedelta(seconds=age_s),
            )
        )
        db.commit()


def _push(client, values, check_id="chk-cert"):
    result = {
        "ts": int(time.time()),
        "duration_ms": 9,
        "status": "ok",
        "values": values,
        "error": "",
    }
    r = client.post("/agent/srv-1/report", json={"probes": {check_id: result}})
    assert r.status_code == 200, r.text


def _rated(factory, check_id="chk-cert"):
    with factory() as db:
        state = db.query(MonitorState).filter_by(check_id=check_id).one()
        return state.status, state.message, json.loads(state.details).get("fingerprints")


def _backend(served=INSIDE, **values):
    """A backend certificate made out to another name, as behind a TLS proxy."""
    return {"served_days_left": 200, "hostname_ok": False, "chain_ok": False, **values} | (
        {"served_sha256": served} if served is not None else {}
    )


def test_a_backend_certificate_behind_a_proxy_is_a_hint_not_an_alarm(client_db):
    client, factory = client_db
    _add(factory, "chk-cert", _CERTIFICATE, key="certificate")
    _outside_saw(factory, OUTSIDE)

    _push(client, _backend())

    status, message, prints = _rated(factory)
    assert status == "info"
    assert message.startswith("Behind a TLS proxy")
    assert "hostname_ok = false" in message
    assert prints == {"served": INSIDE, "public": OUTSIDE}


def test_an_expiring_backend_certificate_behind_a_proxy_is_a_hint(client_db):
    client, factory = client_db
    _add(factory, "chk-cert", _CERTIFICATE, key="certificate")
    _outside_saw(factory, OUTSIDE)

    _push(client, _backend(served_days_left=1, hostname_ok=True))

    assert _rated(factory)[0] == "info"


def test_an_ok_result_behind_a_proxy_stays_ok(client_db):
    client, factory = client_db
    _add(factory, "chk-cert", _CERTIFICATE, key="certificate")
    _outside_saw(factory, OUTSIDE)

    _push(client, _backend(hostname_ok=True))

    assert _rated(factory)[0] == "ok"


@pytest.mark.parametrize(
    ("outside", "age_s", "served", "public"),
    [
        (INSIDE, 60, INSIDE, INSIDE),  # the same certificate: no proxy
        (OUTSIDE, FRESH_S + 60, INSIDE, None),  # the outside run is old
        (None, 60, INSIDE, None),  # outside never reached the domain
        (OUTSIDE, 60, None, OUTSIDE),  # an agent before served_sha256
        (OUTSIDE.upper(), 60, INSIDE, None),  # not the form either side writes
    ],
)
def test_without_two_fresh_different_hashes_the_check_rates_as_before(
    client_db, outside, age_s, served, public
):
    client, factory = client_db
    _add(factory, "chk-cert", _CERTIFICATE, key="certificate")
    _outside_saw(factory, outside, age_s=age_s)

    _push(client, _backend(served=served))

    status, _, prints = _rated(factory)
    assert status == "critical"
    assert prints == {"served": served, "public": public}


def test_without_an_outside_check_the_check_rates_as_before(client_db):
    client, factory = client_db
    _add(factory, "chk-cert", _CERTIFICATE, key="certificate")

    _push(client, _backend())

    assert _rated(factory)[::2] == ("critical", {"served": INSIDE, "public": None})


def test_only_the_outside_check_of_the_same_instance_counts(client_db):
    client, factory = client_db
    _add(factory, "chk-cert", _CERTIFICATE, key="certificate")
    _outside_saw(factory, OUTSIDE, instance="web.example.org")

    _push(client, _backend())

    assert _rated(factory)[0] == "critical"


def test_a_stored_fingerprints_key_counts_for_nothing(client_db):
    """Only the router says what was served and seen: a config of another check that carries
    the key itself is rated as before, and carries no fingerprints."""
    client, factory = client_db
    stored = {**_CERTIFICATE, "_fingerprints": {"served": INSIDE, "public": OUTSIDE}}
    _add(factory, "chk-cert", stored, key="certificate", module="other")

    _push(client, _backend())

    assert _rated(factory)[::2] == ("critical", None)


@pytest.mark.parametrize(
    ("value", "want"),
    [
        (INSIDE, INSIDE),
        (INSIDE.upper(), None),
        (INSIDE[:-1], None),
        (INSIDE + "\n", None),
        (42, None),
    ],
)
def test_only_a_sha256_in_lowercase_hex_counts(value, want):
    assert sha256_or_none(value) == want


def test_hashes_differ_only_when_both_are_there():
    assert differ(INSIDE, OUTSIDE)
    assert not differ(INSIDE, INSIDE)
    assert not differ(INSIDE, None)
    assert not differ(None, OUTSIDE)


# --- the check outside learns the hash the agent was served ---


def _inside(factory, check_id="chk-outside"):
    with factory() as db:
        return inside_sha256(db, db.get(MonitorCheck, check_id))


def test_the_outside_check_gets_the_hash_of_a_fresh_certificate_run(client_db):
    client, factory = client_db
    _add(factory, "chk-cert", _CERTIFICATE, key="certificate")
    _outside_saw(factory, OUTSIDE)
    _push(client, _backend())

    with factory() as db:
        check = db.get(MonitorCheck, "chk-outside")
        context = check_engine._load_context(db, check, json.loads(check.config))

    assert context.inside_sha256 == INSIDE


def test_an_old_certificate_run_hands_no_hash(client_db):
    client, factory = client_db
    _add(factory, "chk-cert", _CERTIFICATE, key="certificate")
    _outside_saw(factory, OUTSIDE)
    _push(client, _backend())
    with factory() as db:
        state = db.query(MonitorState).filter_by(check_id="chk-cert").one()
        state.last_check = utcnow_naive() - timedelta(seconds=FRESH_S + 60)
        db.commit()

    assert _inside(factory) is None


def test_a_certificate_run_without_the_hash_hands_none(client_db):
    client, factory = client_db
    _add(factory, "chk-cert", _CERTIFICATE, key="certificate")
    _outside_saw(factory, OUTSIDE)
    _push(client, _backend(served=None))

    assert _inside(factory) is None


def test_only_the_certificate_check_of_the_same_instance_hands_its_hash(client_db):
    client, factory = client_db
    _add(factory, "chk-cert", _CERTIFICATE, key="certificate", instance="other.example.org")
    _outside_saw(factory, OUTSIDE)
    _push(client, _backend())

    assert _inside(factory) is None


def test_no_other_check_gets_a_hash(client_db):
    client, factory = client_db
    _add(factory, "chk-cert", _CERTIFICATE, key="certificate")
    _outside_saw(factory, OUTSIDE)
    _push(client, _backend())

    assert _inside(factory, "chk-cert") is None
