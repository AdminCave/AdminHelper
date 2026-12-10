# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""R-2000: the FRP auth token, dashboard password and STCP secrets are sealed in the database
(app.core.secretbox.SealedString) and plain everywhere else; revision 5fd798499b04 seals the
stored rows and its downgrade opens them. A value that does not open is an error, never ''."""

import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

import app.core.config as app_config
from app.core import secretbox
from app.core.auth import create_access_token
from app.modules.frp.config_generator import generate_frps_toml, generate_visitor_toml
from app.modules.frp.models import FrpServerConfig, FrpTunnel
from app.modules.servers.models import Server
from tests.token_claims import claims_for

SERVER_DIR = Path(__file__).resolve().parents[1]
REVISION = "5fd798499b04"
PREVIOUS = "6a4e9feea1c5"

TOKEN = "frps-auth-token-0123456789abcdef"
PASSWORD = "dashboard-password-0123456789"
SECRET = "stcp-secret-key-0123456789abcdef"


def _seed(db) -> None:
    db.add(Server(id="s1", name="web01"))
    db.add(
        FrpServerConfig(
            id="c1",
            name="C",
            server_addr="frps.example.net",
            bind_port=7000,
            auth_token=TOKEN,
            dashboard_port=7500,
            dashboard_user="admin",
            dashboard_password=PASSWORD,
        )
    )
    db.flush()
    db.add(
        FrpTunnel(
            id="t1",
            server_id="s1",
            frp_config_id="c1",
            name="",
            tunnel_type="stcp",
            protocol="ssh",
            local_port=22,
            secret_key=SECRET,
            visitor_port=6001,
        )
    )
    db.commit()


def _raw(conn) -> dict[str, str | None]:
    token, password = conn.execute(
        text("SELECT auth_token, dashboard_password FROM frp_server_config WHERE id = 'c1'")
    ).one()
    secret = conn.execute(text("SELECT secret_key FROM frp_tunnels WHERE id = 't1'")).scalar_one()
    return {"auth_token": token, "dashboard_password": password, "secret_key": secret}


def test_the_columns_hold_no_plain_text_and_the_model_reads_it_back(db_session):
    _seed(db_session)

    raw = _raw(db_session.connection())
    for column, plain in (
        ("auth_token", TOKEN),
        ("dashboard_password", PASSWORD),
        ("secret_key", SECRET),
    ):
        assert plain not in raw[column]
        assert secretbox.is_sealed_text(raw[column])

    db_session.expire_all()
    config = db_session.get(FrpServerConfig, "c1")
    assert (config.auth_token, config.dashboard_password) == (TOKEN, PASSWORD)
    assert db_session.get(FrpTunnel, "t1").secret_key == SECRET
    assert f'auth.token = "{TOKEN}"' in generate_frps_toml(config)
    assert f'secretKey = "{SECRET}"' in generate_visitor_toml(config, config.tunnels)


def test_a_none_stays_none(db_session):
    _seed(db_session)
    db_session.get(FrpServerConfig, "c1").dashboard_password = None
    db_session.commit()

    assert _raw(db_session.connection())["dashboard_password"] is None
    db_session.expire_all()
    assert db_session.get(FrpServerConfig, "c1").dashboard_password is None


@pytest.mark.parametrize(
    "stored",
    [
        pytest.param("plain-left-in-the-column", id="plain"),
        pytest.param(
            secretbox.seal_text(SECRET, "frp_server_config.auth_token"), id="other-column"
        ),
        pytest.param("sb1:not-base64!", id="broken"),
    ],
)
def test_a_value_that_does_not_open_is_an_error_not_an_empty_secret(db_session, stored):
    _seed(db_session)
    db_session.execute(
        text("UPDATE frp_tunnels SET secret_key = :v WHERE id = 't1'"), {"v": stored}
    )
    db_session.commit()
    db_session.expire_all()

    tunnel = db_session.get(FrpTunnel, "t1")
    with pytest.raises(secretbox.SealedValueError):
        tunnel.secret_key  # noqa: B018 - the read is the point


def _bearer(username: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(claims_for(username))}"}


def test_after_a_secret_key_change_only_reading_a_secret_fails(
    test_client, db_session, admin_user, monkeypatch
):
    # The server list loads every tunnel of a server; it must not need their secrets, and the
    # way out (a new token, a deleted tunnel) must not need the old values either.
    _seed(db_session)
    monkeypatch.setattr(app_config, "SECRET_KEY", "another-secret-key-0123456789")
    db_session.expire_all()

    resp = test_client.get("/api/servers", headers=_bearer("admin"))
    assert resp.status_code == 200, resp.text
    assert [t["id"] for s in resp.json() for t in s.get("frpTunnels", [])] == ["t1"]

    config = db_session.get(FrpServerConfig, "c1")
    with pytest.raises(secretbox.SealedValueError):
        config.auth_token  # noqa: B018 - the read is the point
    config.auth_token = "a-new-frps-auth-token-0123456789"
    db_session.delete(db_session.get(FrpTunnel, "t1"))
    db_session.commit()
    db_session.expire_all()
    assert db_session.get(FrpServerConfig, "c1").auth_token == "a-new-frps-auth-token-0123456789"
    assert db_session.get(FrpTunnel, "t1") is None


def test_a_value_sealed_under_another_secret_key_does_not_open(monkeypatch):
    sealed = secretbox.seal_text(SECRET, "frp_tunnels.secret_key")
    monkeypatch.setattr(app_config, "SECRET_KEY", "another-secret-key-0123456789")

    with pytest.raises(secretbox.SealedValueError, match="SECRET_KEY"):
        secretbox.unseal_text(sealed, "frp_tunnels.secret_key")


# --- the migration ----------------------------------------------------------------------


@pytest.fixture()
def before_upgrade(pg_engine, monkeypatch):
    admin_url = pg_engine.url
    dbname = f"alembic_frpseal_{uuid.uuid4().hex[:8]}"
    admin_engine = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    with admin_engine.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{dbname}"'))
    url = admin_url.set(database=dbname).render_as_string(hide_password=False)
    # env.py reads app.core.config.DATABASE_URL at execution time — patch the attribute.
    monkeypatch.setattr(app_config, "DATABASE_URL", url)
    cfg = Config(str(SERVER_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(SERVER_DIR / "alembic"))
    engine = create_engine(url)
    try:
        command.upgrade(cfg, PREVIOUS)
        with engine.begin() as conn:
            conn.execute(text("INSERT INTO servers (id, name) VALUES ('s1', 'web01')"))
            conn.execute(
                text(
                    "INSERT INTO frp_server_config (id, name, server_addr, bind_port, auth_token,"
                    " dashboard_port, dashboard_user, dashboard_password)"
                    " VALUES ('c1', 'C', 'frps.example.net', 7000, :token, 7500, 'admin', :pw)"
                ),
                {"token": TOKEN, "pw": PASSWORD},
            )
            conn.execute(
                text(
                    "INSERT INTO frp_tunnels (id, server_id, frp_config_id, name, tunnel_type,"
                    " protocol, local_ip, local_port, visitor_port, secret_key, enabled)"
                    " VALUES ('t1', 's1', 'c1', '', 'stcp', 'ssh', '127.0.0.1', 22, 6001, :secret,"
                    " true)"
                ),
                {"secret": SECRET},
            )
            conn.execute(
                text(
                    "INSERT INTO frp_tunnels (id, server_id, frp_config_id, name, tunnel_type,"
                    " protocol, local_port, custom_domains)"
                    " VALUES ('t2', 's1', 'c1', '', 'https', 'web', 443, 'web01.example.net')"
                )
            )
        yield cfg, engine
    finally:
        engine.dispose()
        with admin_engine.connect() as conn:
            conn.execute(text(f'DROP DATABASE "{dbname}"'))
        admin_engine.dispose()


def _plain_generator_output() -> tuple[str, str]:
    """The configs the generator wrote from the plain rows before the upgrade."""
    config = FrpServerConfig(
        id="c1",
        name="C",
        server_addr="frps.example.net",
        bind_port=7000,
        auth_token=TOKEN,
        dashboard_port=7500,
        dashboard_user="admin",
        dashboard_password=PASSWORD,
    )
    tunnel = FrpTunnel(
        id="t1",
        server_id="s1",
        frp_config_id="c1",
        name="",
        tunnel_type="stcp",
        protocol="ssh",
        local_ip="127.0.0.1",
        local_port=22,
        secret_key=SECRET,
        visitor_port=6001,
        enabled=True,
    )
    return generate_frps_toml(config), generate_visitor_toml(config, [tunnel])


def test_the_upgrade_seals_the_rows_and_the_generator_writes_the_same(before_upgrade):
    cfg, engine = before_upgrade
    expected = _plain_generator_output()

    command.upgrade(cfg, REVISION)

    with engine.connect() as conn:
        raw = _raw(conn)
        https_secret = conn.execute(
            text("SELECT secret_key FROM frp_tunnels WHERE id = 't2'")
        ).scalar_one()
    assert all(secretbox.is_sealed_text(value) for value in raw.values())
    assert TOKEN not in raw["auth_token"] and SECRET not in raw["secret_key"]
    assert https_secret is None
    with Session(engine) as db:
        config = db.get(FrpServerConfig, "c1")
        stcp = [t for t in config.tunnels if t.id == "t1"]
        assert generate_frps_toml(config) == expected[0]
        assert generate_visitor_toml(config, stcp) == expected[1]


def test_the_downgrade_opens_the_rows_and_a_second_upgrade_seals_once(before_upgrade):
    cfg, engine = before_upgrade
    command.upgrade(cfg, REVISION)

    command.downgrade(cfg, PREVIOUS)
    with engine.connect() as conn:
        assert _raw(conn) == {
            "auth_token": TOKEN,
            "dashboard_password": PASSWORD,
            "secret_key": SECRET,
        }

    command.upgrade(cfg, REVISION)
    with engine.connect() as conn:
        sealed = _raw(conn)
    assert secretbox.unseal_text(sealed["secret_key"], "frp_tunnels.secret_key") == SECRET


def test_the_downgrade_stops_at_a_value_that_does_not_open(before_upgrade, monkeypatch):
    cfg, engine = before_upgrade
    command.upgrade(cfg, REVISION)
    monkeypatch.setattr(app_config, "SECRET_KEY", "another-secret-key-0123456789")

    with pytest.raises(secretbox.SealedValueError):
        command.downgrade(cfg, PREVIOUS)
    with engine.connect() as conn:
        assert all(secretbox.is_sealed_text(value) for value in _raw(conn).values())
