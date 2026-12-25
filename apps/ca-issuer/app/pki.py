# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""ECDSA two-tier PKI engine for the ca-issuer (ADR 0001).

Pure crypto: builds a Root CA, scoped Intermediate CAs, and signs leaf
certificates from CSRs. No disk, no DB, no env — storage and orchestration
live in the issuer layer. ECDSA P-256 throughout (D10: fits the 2560-byte
Windows-keyring limit; faster than RSA for short-lived certs).

Hierarchy (ADR 0001 §3.1):

    Root CA  -> Intermediate "tunnel"   (frps + agent/visitor mTLS)
             -> Intermediate "access"   (web/desktop server leaf + client certs)
             -> Intermediate "internal" (future service-to-service mTLS)
"""

from __future__ import annotations

import datetime
import hashlib
import ipaddress
from dataclasses import dataclass

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

# --- Policy constants --------------------------------------------------------

CURVE = ec.SECP256R1  # P-256 (D10)
_HASH = hashes.SHA256()

VALIDITY_DAYS_ROOT = 3650  # 10 years, cold
VALIDITY_DAYS_INTERMEDIATE = 1825  # 5 years
# Leaf lifetimes per audience (D5): native short + auto-renew, browser long + manual.
LEAF_DAYS_NATIVE = 90
LEAF_DAYS_BROWSER = 365
# Gateway/frps TLS leaf: long-lived because there is no client-side auto-renew
# for a server leaf. The issuer re-mints it on boot once it is past half its life
# (storage._leaf_needs_remint, F4), so a stack restart refreshes it well before
# expiry. Clients pin the Root, not the leaf, so the rotation is transparent (D2).
LEAF_DAYS_GATEWAY = 365
# Intermediates with fewer days left than this are logged as a WARNING: half a year to
# rotate, which needs the separately kept root passphrase.
EXPIRY_WARN_DAYS = 180
# The root's WARNING comes earlier (R-1021): a new root reaches the clients only with
# their renewals, so a year leaves time to stage it, wait for them and switch.
ROOT_WARN_DAYS = 365

# A new root key is encrypted with at least this many characters; an existing one loads
# whatever its passphrase (installations that run keep starting).
MIN_ROOT_PASSPHRASE_LEN = 20

SCOPES = ("tunnel", "access", "internal")

_ORG = "AdminHelper"


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.UTC)


def _name(common_name: str) -> x509.Name:
    return x509.Name(
        [
            x509.NameAttribute(NameOID.COMMON_NAME, common_name),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, _ORG),
        ]
    )


# --- Keys --------------------------------------------------------------------


def generate_key() -> ec.EllipticCurvePrivateKey:
    return ec.generate_private_key(CURVE())


def key_to_pem(key: ec.EllipticCurvePrivateKey, passphrase: bytes | None = None) -> bytes:
    """Serialize a private key to PEM. With a passphrase the key is encrypted
    at rest (used for the cold Root key, D7); intermediates stay unencrypted
    so they can sign unattended (protected by container isolation + 0600)."""
    if passphrase:
        enc: serialization.KeySerializationEncryption = serialization.BestAvailableEncryption(
            passphrase
        )
    else:
        enc = serialization.NoEncryption()
    return key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=enc,
    )


def key_from_pem(pem: bytes, passphrase: bytes | None = None) -> ec.EllipticCurvePrivateKey:
    key = serialization.load_pem_private_key(pem, password=passphrase)
    if not isinstance(key, ec.EllipticCurvePrivateKey):
        raise ValueError("Erwartet wurde ein EC-Schlüssel")
    return key


def cert_to_pem(cert: x509.Certificate) -> bytes:
    return cert.public_bytes(serialization.Encoding.PEM)


def cert_from_pem(pem: bytes) -> x509.Certificate:
    return x509.load_pem_x509_certificate(pem)


def chain_pem(*certs: x509.Certificate) -> bytes:
    """Concatenate certs in the given order (leaf first for a presentation
    fullchain, root last for a trust bundle)."""
    return b"".join(cert_to_pem(c) for c in certs)


def trust_generation(pem: bytes) -> str:
    """The generation of a trust bundle (R-1054): SHA-256 over the DER bytes of its
    certificates in their order, lowercase hex. Agent and desktop hash the `chain` they
    hold the same way and renew once GET /trust answers another one; the test vector in
    tests/test_trust_generation.py pins the definition for all three."""
    certs = x509.load_pem_x509_certificates(pem)
    return hashlib.sha256(
        b"".join(c.public_bytes(serialization.Encoding.DER) for c in certs)
    ).hexdigest()


# --- Validity ----------------------------------------------------------------


class IssuerNotValid(ValueError):
    """The issuing certificate is expired or not yet valid, so it must not sign."""


def days_left(cert: x509.Certificate, now: datetime.datetime | None = None) -> int:
    """Whole days until `cert` expires, rounded down; negative once it has."""
    if now is None:
        now = _now()
    return (cert.not_valid_after_utc - now).days


def _not_after(
    issuer: x509.Certificate, lifetime_days: int, now: datetime.datetime
) -> datetime.datetime:
    """notAfter of a certificate `issuer` signs at `now`: the wanted lifetime, cut
    to the issuer's own end, because no client accepts a certificate past the end
    of one that signed it. An issuer outside its validity does not sign at all."""
    start, end = issuer.not_valid_before_utc, issuer.not_valid_after_utc
    if not start <= now < end:
        state = "expired" if now >= end else "not yet valid"
        raise IssuerNotValid(
            f"issuer {read_identity(issuer)[0]!r} is {state} "
            f"(notBefore {start.isoformat()}, notAfter {end.isoformat()})"
        )
    return min(now + datetime.timedelta(days=lifetime_days), end)


# --- CA construction ---------------------------------------------------------


def _ca_key_usage() -> x509.KeyUsage:
    return x509.KeyUsage(
        digital_signature=True,
        key_cert_sign=True,
        crl_sign=True,
        content_commitment=False,
        key_encipherment=False,
        data_encipherment=False,
        key_agreement=False,
        encipher_only=False,
        decipher_only=False,
    )


def build_root_ca(
    common_name: str = "AdminHelper Root CA",
    label: str | None = None,
) -> tuple[x509.Certificate, ec.EllipticCurvePrivateKey]:
    """`label` is appended to the CN ("AdminHelper Root CA 2036-02-01"). A root renewal
    passes one (R-1021): the old and the new root are trusted side by side for a while,
    and a client finds the issuer of a certificate by its name."""
    key = generate_key()
    if label:
        common_name = f"{common_name} {label}"
    name = _name(common_name)
    now = _now()
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now)
        .not_valid_after(now + datetime.timedelta(days=VALIDITY_DAYS_ROOT))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .add_extension(_ca_key_usage(), critical=True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .sign(key, _HASH)
    )
    return cert, key


def build_cross_cert(
    new_root: x509.Certificate,
    old_root: x509.Certificate,
    old_key: ec.EllipticCurvePrivateKey,
) -> x509.Certificate:
    """The cross certificate of a root renewal (R-1021): subject, public key and SKI of
    `new_root`, signed by `old_root`. A client that trusts only the old root builds
    leaf -> intermediate -> cross -> old root, one that trusts the new root stops at the
    new root, because the intermediate names it as issuer either way. path_length=1 leaves
    room for the intermediate and nothing more. It ends with the earlier of both roots;
    an old root outside its validity does not sign it (IssuerNotValid)."""
    now = _now()
    end = min(_not_after(old_root, VALIDITY_DAYS_ROOT, now), new_root.not_valid_after_utc)
    ski = new_root.extensions.get_extension_for_class(x509.SubjectKeyIdentifier).value
    return (
        x509.CertificateBuilder()
        .subject_name(new_root.subject)
        .issuer_name(old_root.subject)
        .public_key(new_root.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now)
        .not_valid_after(end)
        .add_extension(x509.BasicConstraints(ca=True, path_length=1), critical=True)
        .add_extension(_ca_key_usage(), critical=True)
        .add_extension(ski, critical=False)
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(old_key.public_key()),
            critical=False,
        )
        .sign(old_key, _HASH)
    )


def cross_problem(
    cert: x509.Certificate, new_root: x509.Certificate, old_root: x509.Certificate
) -> str | None:
    """Why `cert` is not a cross certificate as build_cross_cert issues it for `new_root`
    under `old_root` (subject and key of the new root, a CA with path_length=1, signed by
    the old root), or None if it is; its validity in time is left to the caller."""
    if cert.subject != new_root.subject or _spki(cert) != _spki(new_root):
        return f"it does not carry the name and key of root {read_identity(new_root)[0]!r}"
    try:
        constraints = cert.extensions.get_extension_for_class(x509.BasicConstraints).value
    except (x509.ExtensionNotFound, x509.DuplicateExtension, ValueError):
        constraints = None
    if constraints is None or not constraints.ca or constraints.path_length != 1:
        return "it is not a CA with path_length=1"
    try:
        cert.verify_directly_issued_by(old_root)
    except InvalidSignature:
        detail = "the signature does not verify"
    except (ValueError, TypeError) as exc:
        detail = str(exc)
    else:
        return None
    return f"it is not signed by root {read_identity(old_root)[0]!r} ({detail})"


def _spki(cert: x509.Certificate) -> bytes:
    return cert.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )


def _intermediate_cn(scope: str) -> str:
    return f"AdminHelper {scope.capitalize()} Intermediate"


def build_intermediate_ca(
    scope: str,
    root_cert: x509.Certificate,
    root_key: ec.EllipticCurvePrivateKey,
    label: str | None = None,
) -> tuple[x509.Certificate, ec.EllipticCurvePrivateKey]:
    """`label` is appended to the CN ("AdminHelper Access Intermediate 2031-05-04"). A
    rotation passes one so each generation of a scope has its own subject: a client
    sending only its leaf is matched to its issuer by name in a trust bundle that
    holds the current and the retired generations side by side."""
    if scope not in SCOPES:
        raise ValueError(f"Unbekannter Scope '{scope}'. Erlaubt: {', '.join(SCOPES)}")
    key = generate_key()
    common_name = _intermediate_cn(scope)
    if label:
        common_name = f"{common_name} {label}"
    subject = _name(common_name)
    now = _now()
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(root_cert.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now)
        .not_valid_after(_not_after(root_cert, VALIDITY_DAYS_INTERMEDIATE, now))
        # path_length=0: this intermediate may sign leaves but no further CAs.
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(_ca_key_usage(), critical=True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(root_key.public_key()),
            critical=False,
        )
        .sign(root_key, _HASH)
    )
    return cert, key


def intermediate_problem(
    cert: x509.Certificate, scope: str, root_cert: x509.Certificate
) -> str | None:
    """Why `cert` is not an intermediate of `scope` as build_intermediate_ca issues one
    under `root_cert` (the scope's CN with or without a label, a CA restricted to signing
    leaves, signed by `root_cert`), or None if it is; its validity in time is left to the
    caller. A signature check alone would let the self-signed root or another scope's
    intermediate pass as one of `scope`'s."""
    base = _intermediate_cn(scope)
    name = read_identity(cert)[0] or ""
    if name != base and not (name.startswith(f"{base} ") and name[len(base) + 1 :]):
        return f"its CN is not {base!r}, with or without a label"
    try:
        constraints = cert.extensions.get_extension_for_class(x509.BasicConstraints).value
    except (x509.ExtensionNotFound, x509.DuplicateExtension, ValueError):
        constraints = None
    if constraints is None or not constraints.ca or constraints.path_length != 0:
        return "it is not a CA restricted to signing leaves (BasicConstraints ca, path_length=0)"
    try:
        cert.verify_directly_issued_by(root_cert)
    except InvalidSignature:
        detail = "the signature does not verify"
    except (ValueError, TypeError) as exc:
        detail = str(exc)
    else:
        return None
    return f"it is not signed by root {read_identity(root_cert)[0]!r} ({detail})"


def intermediate_problem_among(
    cert: x509.Certificate, scope: str, roots: tuple[x509.Certificate, ...]
) -> str | None:
    """None if `cert` is an intermediate of `scope` under one of `roots`
    (intermediate_problem), else why it is under none of them."""
    problems = [intermediate_problem(cert, scope, root) for root in roots]
    if None in problems:
        return None
    return "; ".join(dict.fromkeys(p for p in problems if p))


def root_problem(cert: x509.Certificate) -> str | None:
    """Why `cert` is not a root as build_root_ca issues one (a CA, signed by itself), or
    None if it is; its validity in time is left to the caller."""
    try:
        constraints = cert.extensions.get_extension_for_class(x509.BasicConstraints).value
    except (x509.ExtensionNotFound, x509.DuplicateExtension, ValueError):
        constraints = None
    if constraints is None or not constraints.ca:
        return "it is not a CA"
    try:
        cert.verify_directly_issued_by(cert)
    except InvalidSignature:
        detail = "the signature does not verify"
    except (ValueError, TypeError) as exc:
        detail = str(exc)
    else:
        return None
    return f"it is not self-signed ({detail})"


# --- Leaf signing ------------------------------------------------------------


@dataclass(frozen=True)
class LeafSpec:
    """What kind of leaf to mint from a CSR."""

    lifetime_days: int
    server_auth: bool = False
    client_auth: bool = True
    # Identity is dictated by the issuer (from the server-minted grant), NOT
    # taken from the CSR — otherwise a client could request a cert for any
    # identity. If subject_cn is None the CSR's subject is used (server-leaf case).
    subject_cn: str | None = None
    # Scope ("tunnel"/"access"/"internal") embedded as an OU so /renew can read
    # it back from the verified client cert without a DB lookup.
    scope: str | None = None
    dns_names: tuple[str, ...] = ()
    ip_addresses: tuple[str, ...] = ()


def _leaf_subject(spec: LeafSpec, csr: x509.CertificateSigningRequest) -> x509.Name:
    if spec.subject_cn is None:
        return csr.subject
    attrs = [
        x509.NameAttribute(NameOID.COMMON_NAME, spec.subject_cn),
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, _ORG),
    ]
    if spec.scope:
        attrs.append(x509.NameAttribute(NameOID.ORGANIZATIONAL_UNIT_NAME, spec.scope))
    return x509.Name(attrs)


def read_identity(cert: x509.Certificate) -> tuple[str | None, str | None]:
    """Extract (CN, scope-OU) from a leaf — used on renewal to re-issue the
    same identity/scope from the verified client cert."""

    def _first(oid):
        attrs = cert.subject.get_attributes_for_oid(oid)
        return attrs[0].value if attrs else None

    return _first(NameOID.COMMON_NAME), _first(NameOID.ORGANIZATIONAL_UNIT_NAME)


def check_csr_key(csr: x509.CertificateSigningRequest) -> None:
    """Raise ValueError unless the CSR carries an ECDSA key on CURVE: every client of
    the issuer (agent, desktop) generates one, and no other key type is signed (D10)."""
    key = csr.public_key()
    if not isinstance(key, ec.EllipticCurvePublicKey) or not isinstance(key.curve, CURVE):
        raise ValueError("CSR key must be ECDSA P-256")


def sign_leaf(
    csr: x509.CertificateSigningRequest,
    issuer_cert: x509.Certificate,
    issuer_key: ec.EllipticCurvePrivateKey,
    spec: LeafSpec,
) -> x509.Certificate:
    """Sign a CSR into a non-CA leaf under the given intermediate.

    The subject comes from the CSR; the public key comes from the CSR (the
    private key never leaves the requesting device). EKU/KeyUsage and lifetime
    are dictated by the issuer per `spec` — the CSR cannot widen them. The
    lifetime is cut to the end of `issuer_cert`, so a leaf minted shortly before
    its intermediate expires is shorter than `spec.lifetime_days`; an
    intermediate that is expired or not yet valid raises IssuerNotValid."""
    if not csr.is_signature_valid:
        raise ValueError("CSR-Signatur ist ungültig")
    check_csr_key(csr)

    ekus = []
    if spec.server_auth:
        ekus.append(ExtendedKeyUsageOID.SERVER_AUTH)
    if spec.client_auth:
        ekus.append(ExtendedKeyUsageOID.CLIENT_AUTH)
    if not ekus:
        raise ValueError("Leaf braucht mindestens server_auth oder client_auth")

    now = _now()
    builder = (
        x509.CertificateBuilder()
        .subject_name(_leaf_subject(spec, csr))
        .issuer_name(issuer_cert.subject)
        .public_key(csr.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now)
        .not_valid_after(_not_after(issuer_cert, spec.lifetime_days, now))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            # ECDSA: digital_signature only (no key_encipherment — that's RSA).
            x509.KeyUsage(
                digital_signature=True,
                key_cert_sign=False,
                crl_sign=False,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(x509.ExtendedKeyUsage(ekus), critical=False)
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(issuer_key.public_key()),
            critical=False,
        )
    )

    san = _build_san(spec)
    if san is not None:
        builder = builder.add_extension(san, critical=False)

    return builder.sign(issuer_key, _HASH)


def build_server_leaf(
    issuer_cert: x509.Certificate,
    issuer_key: ec.EllipticCurvePrivateKey,
    common_name: str,
    dns_names: tuple[str, ...] = (),
    ip_addresses: tuple[str, ...] = (),
    lifetime_days: int = LEAF_DAYS_GATEWAY,
) -> tuple[x509.Certificate, ec.EllipticCurvePrivateKey]:
    """Mint a fresh server-auth leaf (key generated here) under the given
    intermediate. Unlike the CSR-driven client flow, the issuer both creates the
    key and signs the cert — used to provision the gateway's TLS material, which
    no on-device CSR exists for (ADR 0001 §3.2). The gateway thereby holds a
    leaf, never a signing key (D6 intact)."""
    key = generate_key()
    csr = x509.CertificateSigningRequestBuilder().subject_name(_name(common_name)).sign(key, _HASH)
    spec = LeafSpec(
        lifetime_days=lifetime_days,
        server_auth=True,
        client_auth=False,
        subject_cn=common_name,
        dns_names=tuple(dns_names),
        ip_addresses=tuple(ip_addresses),
    )
    return sign_leaf(csr, issuer_cert, issuer_key, spec), key


def _build_san(spec: LeafSpec) -> x509.SubjectAlternativeName | None:
    entries: list[x509.GeneralName] = [x509.DNSName(d) for d in spec.dns_names]
    for ip in spec.ip_addresses:
        entries.append(x509.IPAddress(ipaddress.ip_address(ip)))
    return x509.SubjectAlternativeName(entries) if entries else None


def check_new_root_passphrase(passphrase: bytes) -> None:
    """Raise ValueError unless `passphrase` may encrypt a new root key."""
    # Characters, not bytes: ten umlauts are twenty bytes.
    if len(passphrase.decode("utf-8", "replace")) < MIN_ROOT_PASSPHRASE_LEN:
        raise ValueError(f"the root passphrase needs at least {MIN_ROOT_PASSPHRASE_LEN} characters")
