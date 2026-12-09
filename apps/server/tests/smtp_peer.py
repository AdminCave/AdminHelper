# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""A small SMTP relay on the loopback for the e-mail sender tests: real sockets, real STARTTLS
with a throwaway certificate, the commands it saw written down in order. It speaks only what
smtplib needs (EHLO, STARTTLS, AUTH PLAIN, MAIL, RCPT, DATA, RSET, QUIT)."""

import base64
import datetime
import ipaddress
import socket
import ssl
import threading
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

# Every wait on the peer is a wait on a condition: the bound is generous, a green run never
# gets near it.
_WAIT = 30.0


def make_cert(directory: Path, name: str = "relay") -> tuple[Path, Path]:
    """A self-signed certificate for localhost and 127.0.0.1, usable as its own trust anchor
    (SMTP_CA_FILE). Returns (certificate, key) as PEM files under `directory`."""
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"smtp-peer-{name}")])
    now = datetime.datetime.now(datetime.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .add_extension(
            x509.SubjectAlternativeName(
                [x509.DNSName("localhost"), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]
            ),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )
    cert_path = directory / f"{name}.pem"
    key_path = directory / f"{name}.key"
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    return cert_path, key_path


class SmtpPeer:
    """Serves connections one after the other until closed.

    starttls: offer STARTTLS (False = a relay that only speaks clear text).
    replies: command verb -> the reply line that replaces the default, e.g.
    {"RCPT": "550 5.1.1 no such user"}.
    """

    def __init__(self, cert: Path, key: Path, *, starttls: bool = True, replies=None):
        self._tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self._tls.load_cert_chain(cert, key)
        self._offer_starttls = starttls
        self._replies = dict(replies or {})
        self.commands: list[str] = []  # verbs in the order they arrived
        self.auth: str | None = None  # the decoded AUTH PLAIN payload
        self.recipients: list[str] = []
        self.data: bytes = b""
        self._listener = socket.create_server(("127.0.0.1", 0))
        self._listener.settimeout(0.1)  # the poll step of the stop flag, not a bound
        self.port = self._listener.getsockname()[1]
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._serve, daemon=True)

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()
        self._thread.join(_WAIT)
        self._listener.close()
        assert not self._thread.is_alive(), "the SMTP peer did not stop"

    def _serve(self):
        while not self._stop.is_set():
            try:
                conn, _ = self._listener.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            conn.settimeout(_WAIT)
            try:
                self._session(conn)
            except (OSError, ssl.SSLError):
                pass  # a client that hangs up on a failed handshake is part of the test
            finally:
                conn.close()

    def _reply(self, verb: str, default: str) -> bytes:
        return (self._replies.get(verb, default) + "\r\n").encode()

    def _session(self, conn: socket.socket):
        reader = conn.makefile("rb")
        tls_on = False
        conn.sendall(b"220 localhost ESMTP\r\n")
        while True:
            line = reader.readline()
            if not line:
                return
            text = line.decode("utf-8", "replace").rstrip("\r\n")
            verb = text.split(" ", 1)[0].upper()
            self.commands.append(verb)
            if verb == "EHLO":
                lines = ["250-localhost"]
                if self._offer_starttls and not tls_on:
                    lines.append("250-STARTTLS")
                lines.append("250 AUTH PLAIN")
                conn.sendall(("\r\n".join(lines) + "\r\n").encode())
            elif verb == "STARTTLS":
                conn.sendall(self._reply(verb, "220 ready to start TLS"))
                conn = self._tls.wrap_socket(conn, server_side=True)
                reader = conn.makefile("rb")
                tls_on = True
            elif verb == "AUTH":
                self.auth = base64.b64decode(text.split(" ")[-1]).decode()
                conn.sendall(self._reply(verb, "235 2.7.0 authenticated"))
            elif verb == "MAIL":
                conn.sendall(self._reply(verb, "250 ok"))
            elif verb == "RCPT":
                self.recipients.append(text.split(":", 1)[1].strip())
                conn.sendall(self._reply(verb, "250 ok"))
            elif verb == "DATA":
                conn.sendall(self._reply(verb, "354 end data with <CR><LF>.<CR><LF>"))
                body = b""
                while not body.endswith(b"\r\n.\r\n"):
                    chunk = reader.readline()
                    if not chunk:
                        return
                    body += chunk
                self.data = body
                conn.sendall(self._reply("DATA-END", "250 queued"))
            elif verb == "QUIT":
                conn.sendall(b"221 bye\r\n")
                return
            else:
                conn.sendall(self._reply(verb, "250 ok"))
