// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//! The HTTP clients that present the identity and pin the CA it came with.

use std::sync::Arc;

use rustls::client::danger::{HandshakeSignatureValid, ServerCertVerified, ServerCertVerifier};
use rustls::client::WebPkiServerVerifier;
use rustls::pki_types::pem::PemObject;
use rustls::pki_types::{CertificateDer, PrivateKeyDer, ServerName, UnixTime};
use rustls::{
    CertificateError, DigitallySignedStruct, Error as TlsError, RootCertStore, SignatureScheme,
};

use crate::context::AppContext;
use crate::error::AppError;

use super::identity::{identity_unusable, keyring_key, keyring_read, load_identity, KEYRING_CA};

/// The client an enrollment goes through: [`crate::http_client::build_client`]. A damaged key
/// or leaf ([`identity_unusable`]) must not keep the device from enrolling anew: then without a
/// client certificate, and the server still has to match the CA this device pinned. A CA entry
/// that is damaged itself is an error; only one that is missing leaves nothing to pin.
pub(super) fn enroll_client(
    ctx: &AppContext,
    server_url: &str,
    allow_self_signed: bool,
) -> Result<reqwest::Client, AppError> {
    if !identity_unusable(ctx)? {
        return crate::http_client::build_client(ctx, server_url, allow_self_signed);
    }
    match keyring_read(ctx, &keyring_key(ctx, KEYRING_CA)?)? {
        Some(ca) => {
            crate::validation::validate_server_url_secure(server_url)?;
            ca_pinned_client(&ca, None)
        }
        None => {
            crate::http_client::build_client_without_identity(ctx, server_url, allow_self_signed)
        }
    }
}

// ── mTLS client (CA-pinning, hostname-agnostic) ───────────────────────────

/// Server verifier that pins the enrolled CA chain: it accepts a server cert
/// that chains to the pinned CA but, unlike standard validation, does NOT check
/// the hostname — the pin is the CA, the way TOFU treats the leaf as the
/// identity. So an enrolled device never breaks because it reaches the server by
/// a host/IP outside the gateway leaf's SANs, while still rejecting any cert that
/// does not chain to our CA (and surviving gateway leaf rotation, D2).
#[derive(Debug)]
pub(super) struct CaPinVerifier {
    pub(super) inner: Arc<WebPkiServerVerifier>,
}

impl ServerCertVerifier for CaPinVerifier {
    fn verify_server_cert(
        &self,
        end_entity: &CertificateDer<'_>,
        intermediates: &[CertificateDer<'_>],
        server_name: &ServerName<'_>,
        ocsp_response: &[u8],
        now: UnixTime,
    ) -> Result<ServerCertVerified, TlsError> {
        let verified = match self.inner.verify_server_cert(
            end_entity,
            intermediates,
            server_name,
            ocsp_response,
            now,
        ) {
            Ok(verified) => verified,
            // webpki validates the chain to a trust anchor BEFORE the name, so a
            // name error means the chain already validated against our pinned CA —
            // accept it (hostname intentionally not enforced). rustls 0.23 reports
            // this as either NotValidForName or the richer NotValidForNameContext.
            Err(TlsError::InvalidCertificate(
                CertificateError::NotValidForName | CertificateError::NotValidForNameContext { .. },
            )) => ServerCertVerified::assertion(),
            // The presented cert does NOT chain to the CA pinned at enrollment:
            // no path to the pinned anchor (UnknownIssuer) or the leaf signature
            // does not verify against it (BadSignature — what a single-leaf chain
            // under a foreign CA actually yields). Either an on-path attacker, or
            // the server's PKI was re-created (a reinstall) — we cannot tell the
            // two apart, so fail closed with an explicit, danger-aware message
            // that names the recovery action, mirroring the TOFU leaf-pin message.
            // Temporal errors (Expired/NotYetValid) fall through unchanged — a
            // different problem the identity reset would not fix.
            Err(TlsError::InvalidCertificate(
                CertificateError::UnknownIssuer | CertificateError::BadSignature,
            )) => return Err(TlsError::General(
                // ERR_CA_PIN_MISMATCH is the stable contract the login screen keys
                // the "reset device identity" recovery off (Login.svelte), so that
                // action never depends on the German prose below staying verbatim.
                "ERR_CA_PIN_MISMATCH: AdminHelper: Das Server-Zertifikat wird nicht mehr von der \
                     bei der Geräte-Registrierung gepinnten CA gedeckt (mögliche MITM-Attacke). \
                     Wurde der Server neu installiert oder die PKI neu erzeugt, in den \
                     Einstellungen die Geräte-Identität zurücksetzen und neu registrieren."
                    .to_string(),
            )),
            Err(err) => return Err(err),
        };
        // The pinned root also signs the tunnel intermediate, whose frps leaf is a
        // serverAuth leaf too: only a leaf of the access intermediate is the gateway.
        issued_by_access_intermediate(end_entity)?;
        Ok(verified)
    }

    fn verify_tls12_signature(
        &self,
        message: &[u8],
        cert: &CertificateDer<'_>,
        dss: &DigitallySignedStruct,
    ) -> Result<HandshakeSignatureValid, TlsError> {
        self.inner.verify_tls12_signature(message, cert, dss)
    }

    fn verify_tls13_signature(
        &self,
        message: &[u8],
        cert: &CertificateDer<'_>,
        dss: &DigitallySignedStruct,
    ) -> Result<HandshakeSignatureValid, TlsError> {
        self.inner.verify_tls13_signature(message, cert, dss)
    }

    fn supported_verify_schemes(&self) -> Vec<SignatureScheme> {
        self.inner.supported_verify_schemes()
    }
}

/// The CN the ca-issuer gives the access intermediate; a rotation appends
/// " <label>" (apps/ca-issuer/app/pki.py, build_intermediate_ca).
const ACCESS_INTERMEDIATE_CN: &str = "AdminHelper Access Intermediate";

/// Accept only a leaf issued by the access intermediate, as the agent does
/// (apps/agent/internal/httpclient, isAccessIntermediate). Called after the chain
/// validated, so the issuer name is the subject of a CA under the pinned root.
fn issued_by_access_intermediate(end_entity: &CertificateDer<'_>) -> Result<(), TlsError> {
    let (_, cert) = x509_parser::parse_x509_certificate(end_entity.as_ref())
        .map_err(|_| TlsError::InvalidCertificate(CertificateError::BadEncoding))?;
    let issuer = cert
        .issuer()
        .iter_common_name()
        .next()
        .and_then(|cn| cn.as_str().ok())
        .unwrap_or("");
    let access = issuer == ACCESS_INTERMEDIATE_CN
        || issuer
            .strip_prefix(ACCESS_INTERMEDIATE_CN)
            .is_some_and(|rest| rest.starts_with(' '));
    if access {
        Ok(())
    } else {
        Err(TlsError::General(format!(
            "the presented server certificate is not issued by the access intermediate \
             (issuer {issuer:?}): not the gateway of this server"
        )))
    }
}

/// Build the mTLS client from PEM material: present the client cert and verify
/// the server against the pinned CA (hostname-agnostic, ring provider matched to
/// the rest of the app). Split out from `enrolled_client` so it is unit-testable
/// without a keyring.
pub(super) fn build_mtls_client(
    key_pem: &str,
    cert_pem: &str,
    ca_pem: &str,
) -> Result<reqwest::Client, AppError> {
    let client_certs: Vec<CertificateDer<'static>> =
        CertificateDer::pem_slice_iter(cert_pem.as_bytes())
            .collect::<Result<_, _>>()
            .map_err(|e| AppError::Validation(format!("Client-Zertifikat nicht lesbar: {e}")))?;
    let client_key: PrivateKeyDer<'static> = PrivateKeyDer::from_pem_slice(key_pem.as_bytes())
        .map_err(|e| AppError::Validation(format!("Client-Schlüssel nicht lesbar: {e}")))?;
    ca_pinned_client(ca_pem, Some((client_certs, client_key)))
}

/// A client that verifies the server against the pinned CA in `ca_pem` and presents
/// `client_auth`, if there is one.
fn ca_pinned_client(
    ca_pem: &str,
    client_auth: Option<(Vec<CertificateDer<'static>>, PrivateKeyDer<'static>)>,
) -> Result<reqwest::Client, AppError> {
    let mut roots = RootCertStore::empty();
    for cert in CertificateDer::pem_slice_iter(ca_pem.as_bytes()) {
        let cert = cert.map_err(|e| AppError::Validation(format!("CA-Kette nicht lesbar: {e}")))?;
        roots
            .add(cert)
            .map_err(|e| AppError::Validation(format!("CA ungültig: {e}")))?;
    }
    let verifier =
        WebPkiServerVerifier::builder_with_provider(Arc::new(roots), crate::tofu::ring_provider())
            .build()
            .map_err(|e| AppError::Validation(format!("CA-Verifier: {e}")))?;

    let tls = rustls::ClientConfig::builder_with_provider(crate::tofu::ring_provider())
        .with_safe_default_protocol_versions()
        .map_err(|e| AppError::Connection(format!("TLS-Konfiguration: {e}")))?
        .dangerous()
        .with_custom_certificate_verifier(Arc::new(CaPinVerifier { inner: verifier }));
    let tls = match client_auth {
        Some((certs, key)) => tls
            .with_client_auth_cert(certs, key)
            .map_err(|e| AppError::Validation(format!("Client-Auth: {e}")))?,
        None => tls.with_no_client_auth(),
    };

    crate::http_client::with_timeouts(reqwest::Client::builder())
        .tls_backend_preconfigured(tls)
        .build()
        .map_err(AppError::from)
}

/// The reqwest client for the enrolled state: present our client cert + CA-pin
/// the server.
pub fn enrolled_client(ctx: &AppContext) -> Result<reqwest::Client, AppError> {
    let (key_pem, cert_pem, ca_pem) = load_identity(ctx)?
        .ok_or_else(|| AppError::Keyring("Keine enrollte Identität".to_string()))?;
    build_mtls_client(&key_pem, &cert_pem, &ca_pem)
}
