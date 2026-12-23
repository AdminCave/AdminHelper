# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""One template check and one template alert rule per template, server and def_id
(R-2003): the constraint, and a sync that meets the row a sync running at the same
time just created."""

import json
import uuid

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app import template_sync
from app.models import MonitorAlertRule, MonitorCheck, MonitorSeedState, MonitorTemplate
from app.template_sync import apply_template, sync_template

PING_DEF = {
    "def_id": "ping",
    "name": "Ping {{server_name}}",
    "check_type": "ping",
    "config": {"host": "{{hostname}}"},
}
MAIL_DEF = {
    "def_id": "mail",
    "name": "Mail {{server_name}}",
    "channel": "email",
    "channel_config": {"to": "ops@example.test"},
}


@pytest.fixture()
def factory(monkeypatch, db_engine):
    factory = sessionmaker(bind=db_engine)
    with factory() as setup:
        setup.add(MonitorSeedState(slug=template_sync.OVERRIDE_BASELINE_KEY))
        setup.commit()
    monkeypatch.setattr(template_sync, "add_check", lambda *a: None)
    monkeypatch.setattr(template_sync, "remove_check", lambda *a: None)
    return factory


def _check(template_id, server_id="srv-1", def_id="ping"):
    return MonitorCheck(
        id=str(uuid.uuid4()),
        name="Ping",
        check_type="ping",
        config="{}",
        server_id=server_id,
        template_id=template_id,
        template_def_id=def_id,
    )


def _rule(template_id, server_id="srv-1", def_id="mail"):
    return MonitorAlertRule(
        id=str(uuid.uuid4()),
        name="Mail",
        channel="email",
        channel_config="{}",
        match_server_id=server_id,
        template_id=template_id,
        template_def_id=def_id,
    )


def test_a_second_template_check_of_the_same_definition_is_refused(factory):
    with factory() as db:
        db.add(_check("t1"))
        db.commit()
        db.add(_check("t1"))
        with pytest.raises(IntegrityError):
            db.commit()


def test_a_second_template_rule_of_the_same_definition_is_refused(factory):
    with factory() as db:
        db.add(_rule("t1"))
        db.commit()
        db.add(_rule("t1"))
        with pytest.raises(IntegrityError):
            db.commit()


def test_hand_made_rows_and_other_servers_stay_free(factory):
    with factory() as db:
        db.add_all([_check(None, def_id=None), _check(None, def_id=None)])
        db.add_all([_check("t1"), _check("t1", server_id="srv-2"), _check("t1", def_id="http")])
        db.add_all([_rule(None, def_id=None), _rule(None, def_id=None), _rule("t1")])
        db.commit()
        assert db.query(MonitorCheck).count() == 5
        assert db.query(MonitorAlertRule).count() == 3


def test_a_sync_meeting_the_rows_of_a_concurrent_sync_keeps_them_and_goes_on(factory, monkeypatch):
    with factory() as db:
        tpl = MonitorTemplate(
            id=str(uuid.uuid4()),
            name="Linux Base",
            check_definitions="[]",
            alert_definitions="[]",
        )
        db.add(tpl)
        db.commit()
        apply_template(db, tpl, "srv-1", "web01.example", "Web 01")
        db.commit()
        tpl.check_definitions = json.dumps([PING_DEF])
        tpl.alert_definitions = json.dumps([MAIL_DEF])
        db.commit()
        template_id = tpl.id

        # The other sync commits its rows after this one read what exists and before it
        # creates: the moment substitute_variables runs for a definition.
        substitute = template_sync.substitute_variables
        planted = set()

        def racing(obj, variables):
            def_id = obj.get("def_id") if isinstance(obj, dict) else None
            if def_id in ("ping", "mail") and def_id not in planted:
                planted.add(def_id)
                with factory() as other:
                    other.add(_check(template_id) if def_id == "ping" else _rule(template_id))
                    other.commit()
            return substitute(obj, variables)

        monkeypatch.setattr(template_sync, "substitute_variables", racing)
        result = sync_template(db, tpl)
        db.commit()

        assert planted == {"ping", "mail"}
        assert result["created"] == 0
        assert db.query(MonitorCheck).filter_by(template_id=template_id).count() == 1
        assert db.query(MonitorAlertRule).filter_by(template_id=template_id).count() == 1
