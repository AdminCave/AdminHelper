# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""A user's change to a template alert rule outlives the template sync (R-2007):
a changed field stays the user's, a deleted rule stays deleted, and the fields the
user left alone keep following the template."""

import json
import uuid

import pytest

from app import template_sync
from app.models import (
    MonitorAlertRule,
    MonitorAlertRuleTombstone,
    MonitorSeedState,
    MonitorTemplate,
    MonitorTemplateAssignment,
)
from app.server_cleanup import cleanup_server
from app.template_sync import apply_template, remove_template, restore_checks, sync_template

MAIL_DEF = {
    "def_id": "mail",
    "name": "Mail {{server_name}}",
    "channel": "email",
    "channel_config": {"to": "ops@example.test"},
    "cooldown_minutes": 30,
}


@pytest.fixture()
def env(client_db, monkeypatch):
    client, factory = client_db
    monkeypatch.setattr(template_sync, "add_check", lambda *a: None)
    monkeypatch.setattr(template_sync, "remove_check", lambda *a: None)
    with factory() as db:
        db.add(MonitorSeedState(slug=template_sync.OVERRIDE_BASELINE_KEY))
        tpl = MonitorTemplate(
            id=str(uuid.uuid4()),
            name="Linux Base",
            check_definitions="[]",
            alert_definitions=json.dumps([MAIL_DEF]),
        )
        db.add(tpl)
        db.commit()
        apply_template(db, tpl, "srv-1", "web01.example", "Web 01")
        db.commit()
        rule_id = db.query(MonitorAlertRule).one().id
        template_id = tpl.id
    return client, factory, template_id, rule_id


def _sync(factory, template_id, **changes):
    with factory() as db:
        tpl = db.get(MonitorTemplate, template_id)
        if changes:
            defs = json.loads(tpl.alert_definitions)
            defs[0].update(changes)
            tpl.alert_definitions = json.dumps(defs)
            db.commit()
        sync_template(db, tpl)
        db.commit()


def _rule(factory, rule_id):
    with factory() as db:
        return db.get(MonitorAlertRule, rule_id)


def test_a_rule_the_user_switched_off_stays_off_after_a_sync(env):
    client, factory, template_id, rule_id = env
    assert client.post(f"/alerts/{rule_id}/toggle").status_code == 200
    _sync(factory, template_id)
    assert _rule(factory, rule_id).enabled is False


def test_a_renamed_rule_keeps_its_name_and_follows_the_template_elsewhere(env):
    client, factory, template_id, rule_id = env
    assert client.put(f"/alerts/{rule_id}", json={"name": "Mine"}).status_code == 200
    _sync(factory, template_id, name="New {{server_name}}", cooldown_minutes=60)
    rule = _rule(factory, rule_id)
    assert rule.name == "Mine"
    assert rule.cooldown_minutes == 60
    assert json.loads(rule.overridden_fields) == ["name"]


def test_setting_a_field_back_to_the_template_value_hands_it_back(env):
    client, factory, template_id, rule_id = env
    client.put(f"/alerts/{rule_id}", json={"cooldown_minutes": 5})
    client.put(f"/alerts/{rule_id}", json={"cooldown_minutes": 30})
    assert json.loads(_rule(factory, rule_id).overridden_fields) == []
    _sync(factory, template_id, cooldown_minutes=45)
    assert _rule(factory, rule_id).cooldown_minutes == 45


def test_a_changed_channel_config_is_kept(env):
    client, factory, template_id, rule_id = env
    cfg = {"to": "me@example.test"}
    client.put(f"/alerts/{rule_id}", json={"channel_config": cfg})
    _sync(factory, template_id, channel_config={"to": "team@example.test"})
    assert json.loads(_rule(factory, rule_id).channel_config) == cfg


def test_channel_and_channel_config_are_kept_together(env):
    # A kept config without its channel would pair a new template channel with a
    # config it cannot use, and the alert would go nowhere.
    client, factory, template_id, rule_id = env
    cfg = {"to": "me@example.test"}
    client.put(f"/alerts/{rule_id}", json={"channel_config": cfg})
    assert json.loads(_rule(factory, rule_id).overridden_fields) == ["channel", "channel_config"]
    _sync(factory, template_id, channel="webhook", channel_config={"url": "https://example.test"})
    rule = _rule(factory, rule_id)
    assert (rule.channel, json.loads(rule.channel_config)) == ("email", cfg)
    with factory() as db:
        rule = db.get(MonitorAlertRule, rule_id)
        rule.overridden_fields = "[]"
        template_sync.mark_rule_overrides(db, rule, {"channel": "email"})
        assert json.loads(rule.overridden_fields) == ["channel", "channel_config"]


def test_cleanup_server_drops_the_servers_rule_tombstones(env):
    client, factory, _template_id, rule_id = env
    assert client.delete(f"/alerts/{rule_id}").status_code == 204
    with factory() as db:
        assert db.query(MonitorAlertRuleTombstone).count() == 1
        cleanup_server(db, "srv-1")
        db.commit()
        assert db.query(MonitorAlertRuleTombstone).count() == 0


def test_a_rule_the_template_dropped_is_deleted_by_the_sync(env):
    client, factory, template_id, rule_id = env
    # A rule the user changed goes too: the template no longer has it.
    assert client.post(f"/alerts/{rule_id}/toggle").status_code == 200
    with factory() as db:
        db.get(MonitorTemplate, template_id).alert_definitions = "[]"
        db.commit()
    _sync(factory, template_id)
    with factory() as db:
        assert db.query(MonitorAlertRule).count() == 0
        # Not the user's delete: a definition added again gets its rule back.
        assert db.query(MonitorAlertRuleTombstone).count() == 0


def test_a_deleted_template_rule_is_not_created_again(env):
    client, factory, template_id, rule_id = env
    assert client.delete(f"/alerts/{rule_id}").status_code == 204
    _sync(factory, template_id, name="Renamed {{server_name}}")
    with factory() as db:
        assert db.query(MonitorAlertRule).count() == 0
        assert db.query(MonitorAlertRuleTombstone).count() == 1


def test_restore_and_unassign_drop_the_rule_tombstones(env):
    client, factory, template_id, rule_id = env
    client.delete(f"/alerts/{rule_id}")
    with factory() as db:
        tpl = db.get(MonitorTemplate, template_id)
        assignment = db.query(MonitorTemplateAssignment).one()
        restore_checks(db, tpl, assignment, send_clears=lambda clears: None)
        assert db.query(MonitorAlertRule).count() == 1
        assert db.query(MonitorAlertRuleTombstone).count() == 0

        db.query(MonitorAlertRule).delete()
        db.commit()
        rule = MonitorAlertRule(
            id="r-x",
            name="x",
            channel="email",
            channel_config="{}",
            match_server_id="srv-1",
            template_id=template_id,
            template_def_id="mail",
        )
        template_sync.tombstone_rule(db, rule)
        db.commit()
        remove_template(db, template_id, "srv-1", send_clears=lambda clears: None)
        assert db.query(MonitorAlertRuleTombstone).count() == 0


def test_a_hand_made_rule_gets_no_marks_and_no_tombstone(client_db):
    client, factory = client_db
    created = client.post(
        "/alerts", json={"name": "Hand", "channel": "email", "channel_config": {"to": "a@x.de"}}
    )
    assert created.status_code in (200, 201)
    rid = created.json()["id"]
    client.put(f"/alerts/{rid}", json={"name": "Hand 2"})
    assert json.loads(_rule(factory, rid).overridden_fields) == []
    client.delete(f"/alerts/{rid}")
    with factory() as db:
        assert db.query(MonitorAlertRuleTombstone).count() == 0
