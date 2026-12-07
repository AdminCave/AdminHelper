# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""The keys behind the tests' CSRs and certificates, kept so that a renewal proves
possession of the presented certificate's key as agent and desktop do (R-1812): the
issuer refuses a renewal without that proof (R-1843)."""

import base64

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from app import pki
from app.issuer import RENEW_PROOF_PREFIX

_KEYS: dict[bytes, ec.EllipticCurvePrivateKey] = {}


def _spki(public_key) -> bytes:
    return public_key.public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )


def remember(key: ec.EllipticCurvePrivateKey) -> ec.EllipticCurvePrivateKey:
    _KEYS[_spki(key.public_key())] = key
    return key


def csr_pem(common_name: str) -> str:
    key = remember(pki.generate_key())
    csr = (
        x509.CertificateSigningRequestBuilder()
        .subject_name(x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, common_name)]))
        .sign(key, hashes.SHA256())
    )
    return csr.public_bytes(serialization.Encoding.PEM).decode()


def proof(key: ec.EllipticCurvePrivateKey, csr: str, prefix: bytes = RENEW_PROOF_PREFIX) -> str:
    der = x509.load_pem_x509_csr(csr.encode()).public_bytes(serialization.Encoding.DER)
    return base64.b64encode(key.sign(prefix + der, ec.ECDSA(hashes.SHA256()))).decode()


def renew_body(cert_pem: str, csr: str | None = None) -> dict[str, str]:
    """What a client sends to /renew with `cert_pem`: a fresh CSR and the proof by its key."""
    csr = csr or csr_pem("ignored")
    cert = x509.load_pem_x509_certificate(cert_pem.encode())
    return {"csr": csr, "proof": proof(_KEYS[_spki(cert.public_key())], csr)}
