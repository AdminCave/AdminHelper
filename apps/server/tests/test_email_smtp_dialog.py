# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""send_email against a relay on the loopback (tests/smtp_peer.py): real sockets, real STARTTLS,
the commands in the order the relay saw them. test_email_sender.py pins the same guards on
smtplib mocks; this is the dialog that reaches a server, and what a relay's refusal does to it."""

import smtplib
import ssl

import pytest

import app.core.config as app_config
from ah_common.smtp import StartTlsNotSupported
from app.modules.notifications import sender

from .smtp_peer import SmtpPeer, make_cert


def _configure(monkeypatch, port, ca_file):
    monkeypatch.setattr(app_config, "SMTP_HOST", "127.0.0.1")
    monkeypatch.setattr(app_config, "SMTP_PORT", port)
    monkeypatch.setattr(app_config, "SMTP_FROM", "from@example.com")
    monkeypatch.setattr(app_config, "SMTP_USER", "u")
    monkeypatch.setattr(app_config, "SMTP_PASSWORD", "p")
    monkeypatch.setattr(sender, "SMTP_CA_FILE", str(ca_file))


def test_a_mail_goes_through_starttls_login_and_the_envelope(monkeypatch, tmp_path):
    cert, key = make_cert(tmp_path)
    with SmtpPeer(cert, key) as relay:
        _configure(monkeypatch, relay.port, cert)

        sender.send_email("to@example.com", "the subject", "the body")

    # EHLO again after STARTTLS: smtplib asks for the capabilities of the encrypted channel.
    assert relay.commands == [
        "EHLO",
        "STARTTLS",
        "EHLO",
        "AUTH",
        "MAIL",
        "RCPT",
        "DATA",
        "QUIT",
    ]
    assert relay.auth == "\x00u\x00p"
    assert relay.recipients == ["<to@example.com>"]
    assert b"Subject: the subject" in relay.data
    assert b"To: to@example.com" in relay.data


def test_a_refused_recipient_raises_and_no_data_is_sent(monkeypatch, tmp_path):
    cert, key = make_cert(tmp_path)
    with SmtpPeer(cert, key, replies={"RCPT": "550 5.1.1 no such user"}) as relay:
        _configure(monkeypatch, relay.port, cert)

        with pytest.raises(smtplib.SMTPRecipientsRefused) as err:
            sender.send_email("to@example.com", "s", "b")

    assert err.value.recipients["to@example.com"][0] == 550
    assert "DATA" not in relay.commands


def test_a_relay_without_starttls_gets_no_credentials(monkeypatch, tmp_path):
    cert, key = make_cert(tmp_path)
    with SmtpPeer(cert, key, starttls=False) as relay:
        _configure(monkeypatch, relay.port, cert)

        with pytest.raises(StartTlsNotSupported):
            sender.send_email("to@example.com", "s", "b")

    assert relay.auth is None
    assert "AUTH" not in relay.commands
    assert "MAIL" not in relay.commands


def test_a_relay_certificate_the_ca_file_does_not_vouch_for_gets_no_credentials(
    monkeypatch, tmp_path
):
    cert, key = make_cert(tmp_path, "relay")
    other_ca, _ = make_cert(tmp_path, "other")
    with SmtpPeer(cert, key) as relay:
        _configure(monkeypatch, relay.port, other_ca)

        with pytest.raises(ssl.SSLCertVerificationError):
            sender.send_email("to@example.com", "s", "b")

    assert relay.auth is None
    assert "AUTH" not in relay.commands
