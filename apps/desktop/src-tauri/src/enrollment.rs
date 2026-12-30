// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//! Desktop mTLS enrollment (ADR 0001 §3.3 / A5).
//!
//! The desktop enrolls with a one-time token an admin minted out-of-band
//! (`POST /api/enrollment/token/for`, ADR 0003) — no prior login, so it works under
//! enforced mTLS. It generates an ECDSA P-256 keypair + CSR **on-device** (the
//! private key never leaves the host) and redeems the token at the gateway's
//! certless enroll plane. The ca-issuer signs an access-scoped client leaf; the
//! desktop pins the returned CA chain and presents the cert on every later request
//! (mTLS + CA-pinning in `build_client`), renews it at ~50% lifetime, and — after
//! login — can export a long-lived browser cert as a PKCS12.

use std::sync::Arc;
use zeroize::Zeroizing;

use rustls::client::danger::{HandshakeSignatureValid, ServerCertVerified, ServerCertVerifier};
use rustls::client::WebPkiServerVerifier;
use rustls::pki_types::pem::PemObject;
use rustls::pki_types::{CertificateDer, PrivateKeyDer, ServerName, UnixTime};
use rustls::{
    CertificateError, DigitallySignedStruct, Error as TlsError, RootCertStore, SignatureScheme,
};
use serde::{Deserialize, Serialize};
use url::Url;

use crate::context::AppContext;
use crate::error::AppError;
use crate::keyring_store::{self, SecretStore};
use crate::models::DeviceIdentity;
use crate::session::{SessionState, SignedIn};

// Three entries — the key is the only secret; cert/ca are public but kept in the same secure
// store so `build_client` can load the identity without an AppHandle. The chains exceed one
// Windows Credential Manager entry; `keyring_store` stores them in parts there (R-1948). Each
// workspace has its own identity: the entries lie behind its keyring prefix (`keyring_key`).
const KEYRING_KEY: &str = "enroll|key"; // the EC private key (PKCS#8 PEM)
const KEYRING_CERT: &str = "enroll|cert"; // fullchain: leaf + access intermediate
const KEYRING_CA: &str = "enroll|ca"; // chain: access intermediate + root

/// The fingerprint of a leaf this device reset while the server could not revoke
/// it (R-0224): the next enrollment names it as replaced, so its line goes then.
const KEYRING_REPLACES: &str = "enroll|replaces";

/// The grant the server returns from `POST /api/enrollment/token`. The host is
/// not carried — the desktop reuses the (already TLS-trusted) server URL it is
/// logged into + `enroll_port`, mirroring the Go agent.
#[derive(Deserialize)]
pub struct EnrollGrant {
    pub token: String,
    #[serde(rename = "subjectId")]
    pub subject_id: String,
    pub scope: String,
    #[serde(rename = "enrollPort")]
    pub enroll_port: u16,
}

/// Body for the ca-issuer `/enroll` (token + PEM CSR).
#[derive(Serialize)]
pub struct EnrollRequest<'a> {
    pub token: &'a str,
    pub csr: &'a str,
    /// Fingerprint of the certificate this device held before (R-0224): the issuer
    /// revokes its device line. Never sent for a browser export, which is a device
    /// of its own.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub replaces: Option<&'a str>,
}

// The token redeems a certificate once: no Debug output carries it.
impl std::fmt::Debug for EnrollGrant {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("EnrollGrant")
            .field("token", &"<redacted>")
            .field("subject_id", &self.subject_id)
            .field("scope", &self.scope)
            .field("enroll_port", &self.enroll_port)
            .finish()
    }
}

impl std::fmt::Debug for EnrollRequest<'_> {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("EnrollRequest")
            .field("token", &"<redacted>")
            .field("csr", &self.csr)
            .field("replaces", &self.replaces)
            .finish()
    }
}

/// Body for `/ca/renew` (CSR only; the issuer derives the identity from the
/// presented client cert, verified by the gateway — not from the CSR).
#[derive(Debug, Serialize)]
struct RenewRequest<'a> {
    csr: &'a str,
    proof: String,
}

/// What the renew proof signs before the CSR DER; the issuer checks the same bytes (R-1812).
const RENEW_PROOF_PREFIX: &[u8] = b"AdminHelper renew v1\0";

/// Renew once the leaf is half through its lifetime (ADR 0001 §3.3) — overlap so
/// a briefly unreachable issuer never locks the user out.
const RENEWAL_FRACTION: f64 = 0.5;

/// The gateway's certless enroll-plane port (ADR 0001 §3.2 / D11). The coupled
/// flow learns it from the server grant; the decoupled flow (ADR 0003) assumes
/// this default — matching the server's `ENROLL_PORT` default and the Go agent.
const DEFAULT_ENROLL_PORT: u16 = 8444;

/// What `/enroll` (and later `/renew`) returns (the bare `cert` leaf is ignored —
/// we present and pin chains).
///
/// * `fullchain` leaf + access intermediate (what we present in mTLS)
/// * `chain`     access intermediate + root (what we pin and verify against)
#[derive(Debug, Deserialize)]
pub struct IssuedIdentity {
    pub fullchain: String,
    pub chain: String,
}

/// A freshly generated on-device key (PKCS#8 PEM) and its CSR (PEM). The issuer
/// dictates the real identity (CN + scope) from the server-minted grant, so the
/// CSR subject is only cosmetic — a client cannot widen its identity via the CSR.
pub struct KeyAndCsr {
    pub key_pem: Zeroizing<String>,
    pub csr_pem: String,
}

/// Serialize a PEM CSR for `common_name` signed by `key_pair`. The issuer
/// dictates the real identity, so the CSR subject is only cosmetic.
fn build_csr(key_pair: &rcgen::KeyPair, common_name: &str) -> Result<String, AppError> {
    use rcgen::{CertificateParams, DistinguishedName, DnType};

    let mut params =
        CertificateParams::new(vec![]).map_err(|e| AppError::Validation(format!("CSR: {e}")))?;
    let mut dn = DistinguishedName::new();
    dn.push(DnType::CommonName, common_name);
    params.distinguished_name = dn;

    let csr = params
        .serialize_request(key_pair)
        .map_err(|e| AppError::Validation(format!("CSR signieren: {e}")))?;
    csr.pem()
        .map_err(|e| AppError::Validation(format!("CSR-PEM: {e}")))
}

/// Generate an ECDSA P-256 keypair and a CSR for `common_name` (D10: fits the
/// Windows keyring limit, modern, ideal for short-lived certs).
pub fn generate_key_and_csr(common_name: &str) -> Result<KeyAndCsr, AppError> {
    use rcgen::{KeyPair, PKCS_ECDSA_P256_SHA256};

    let key_pair = KeyPair::generate_for(&PKCS_ECDSA_P256_SHA256)
        .map_err(|e| AppError::Validation(format!("Schlüssel erzeugen: {e}")))?;
    let csr_pem = build_csr(&key_pair, common_name)?;

    Ok(KeyAndCsr {
        key_pem: Zeroizing::new(key_pair.serialize_pem()),
        csr_pem,
    })
}

/// Build a CSR for an EXISTING on-device key (renewal reuses the key). Reusing
/// the key is what keeps the keyring swap crash-safe: the keyring cannot
/// atomically replace a key+cert pair, so minting a fresh key would risk leaving
/// a new key paired with the old cert if interrupted between the two writes — a
/// mismatch that breaks mTLS and locks the device out (F5 / ADR 0001 §3.3).
fn csr_for_existing_key(key_pem: &str, common_name: &str) -> Result<String, AppError> {
    let key_pair = rcgen::KeyPair::from_pem(key_pem)
        .map_err(|e| AppError::Validation(format!("Vorhandenen Schlüssel laden: {e}")))?;
    build_csr(&key_pair, common_name)
}

/// The proof of possession for `/ca/renew` (R-1812): the kept key signs the prefix and the
/// CSR DER, so a renew needs the key of the presented cert, not only the cert.
fn renew_proof(key_pem: &str, csr_pem: &str) -> Result<String, AppError> {
    use base64::Engine;
    use rcgen::SigningKey;
    use rustls::pki_types::CertificateSigningRequestDer;

    let key_pair = rcgen::KeyPair::from_pem(key_pem)
        .map_err(|e| AppError::Validation(format!("Load the existing key: {e}")))?;
    let csr = CertificateSigningRequestDer::from_pem_slice(csr_pem.as_bytes())
        .map_err(|e| AppError::Validation(format!("Read the CSR: {e}")))?;
    let signature = key_pair
        .sign(&[RENEW_PROOF_PREFIX, csr.as_ref()].concat())
        .map_err(|e| AppError::Validation(format!("Sign the renew: {e}")))?;
    Ok(base64::engine::general_purpose::STANDARD.encode(signature))
}

/// Derive the gateway enroll endpoint from the trusted server URL + the enroll
/// port (the server has no reliable view of its own public address).
pub fn enroll_endpoint(server_url: &str, port: u16) -> Result<String, AppError> {
    let mut url = Url::parse(server_url)
        .map_err(|e| AppError::Validation(format!("Server-URL ungültig: {e}")))?;
    url.set_port(Some(port))
        .map_err(|_| AppError::Validation("Enroll-Port nicht setzbar".to_string()))?;
    url.set_path("/enroll");
    url.set_query(None);
    Ok(url.to_string())
}

// ── Identity storage (keyring) ────────────────────────────────────────────

/// The keyring prefix of the workspace of this process (R-0431). The launcher
/// has no workspace and so no identity: an error, never a key without a prefix.
fn keyring_prefix(ctx: &AppContext) -> Result<String, AppError> {
    Ok(ctx.workspace()?.keyring_prefix())
}

/// The keyring key of the identity entry `entry` in the workspace of this process.
fn keyring_key(ctx: &AppContext, entry: &str) -> Result<String, AppError> {
    Ok(format!("{}{entry}", keyring_prefix(ctx)?))
}

// ── The identity as read once (R-0644) ────────────────────────────────────
//
// Every request built a client and read key, cert and CA chain from the system keyring
// for it; a keyring that answered slowly slowed every request, and one that failed once
// made requests go out without the device certificate. The entries are read once per
// context and again only after enrolling, renewing or resetting the identity, through
// `reload_identity`.

/// Key, fullchain and CA chain of the workspace of a context, as read; shared, so the
/// key is not copied for every request, and wiped when the last holder lets go.
struct HeldIdentity {
    key: Option<Zeroizing<String>>,
    cert: Option<String>,
    ca: Option<String>,
}

/// The identity a context holds ([`AppContext::identity`]).
#[derive(Default)]
pub struct IdentityCell(std::sync::Mutex<IdentitySlot>);

/// The held identity with the generation it was read in; a reload bumps the generation,
/// so a read that a reload overlapped does not keep its result.
#[derive(Default)]
struct IdentitySlot {
    generation: u64,
    held: Option<Arc<HeldIdentity>>,
}

impl IdentityCell {
    fn slot(&self) -> std::sync::MutexGuard<'_, IdentitySlot> {
        self.0.lock().unwrap_or_else(|e| e.into_inner())
    }
}

/// The identity of the workspace of this process, read once; none in the launcher. A keyring
/// read that fails is an error (not held, read again next time): a caller that wants the
/// identity must not go on as if the device had none (R-2163).
fn held_identity(ctx: &AppContext) -> Result<Option<Arc<HeldIdentity>>, AppError> {
    held_identity_with(ctx, |key| keyring_read(ctx, key))
}

fn keyring_read(ctx: &AppContext, key: &str) -> Result<Option<String>, AppError> {
    keyring_store::blocking(|| ctx.secrets().try_get(key))
}

fn held_identity_with(
    ctx: &AppContext,
    read: impl Fn(&str) -> Result<Option<String>, AppError>,
) -> Result<Option<Arc<HeldIdentity>>, AppError> {
    let Ok(prefix) = keyring_prefix(ctx) else {
        return Ok(None);
    };
    let generation = {
        let slot = ctx.identity().slot();
        if let Some(held) = &slot.held {
            return Ok(Some(Arc::clone(held)));
        }
        slot.generation
    };
    // No lock across the keyring: it may take its time, and the cell only guards itself.
    let entry = |name: &str| read(&format!("{prefix}{name}"));
    let read_all = || -> Result<Arc<HeldIdentity>, AppError> {
        Ok(Arc::new(HeldIdentity {
            key: entry(KEYRING_KEY)?.map(Zeroizing::new),
            cert: entry(KEYRING_CERT)?,
            ca: entry(KEYRING_CA)?,
        }))
    };
    match read_all() {
        Ok(held) => {
            let mut slot = ctx.identity().slot();
            if slot.generation == generation {
                slot.held = Some(Arc::clone(&held));
            }
            Ok(Some(held))
        }
        Err(e) => {
            let message = format!(
                "the device certificate could not be read from the keyring ({e}); \
                 no request goes to the server without it"
            );
            Err(match e {
                AppError::KeyringDamaged(_) => AppError::KeyringDamaged(message),
                _ => AppError::Keyring(message),
            })
        }
    }
}

/// [`held_identity`] for the readers that only show or offer what it holds: a failed read
/// there is no identity, the request that needs it reports the failure.
fn shown_identity(ctx: &AppContext) -> Option<Arc<HeldIdentity>> {
    held_identity(ctx).ok().flatten()
}

/// Drop the held identity and the cached http client (it bakes in the trust anchor), so the
/// next use reads what the keyring holds now: after enrolling, renewing and resetting.
pub(crate) fn reload_identity(ctx: &AppContext) {
    {
        let mut slot = ctx.identity().slot();
        slot.generation += 1;
        slot.held = None;
    }
    ctx.clients().invalidate();
}

/// Delete the identity entry `entry` of the workspace of this process, best effort;
/// the launcher has none to delete.
fn forget(ctx: &AppContext, entry: &str) {
    if let Ok(key) = keyring_key(ctx, entry) {
        let _ = ctx.secrets().delete(&key);
    }
}

/// Persist a renewed identity: key + fullchain + pinned CA chain. On renew the
/// key is unchanged (the cert is re-issued for the same key, see `renew`), so a
/// partial write can never produce a key/cert mismatch — the keyring's lack of
/// an atomic multi-entry swap is thereby moot. A new enrollment brings a new key
/// and goes through `replace_identity` instead.
fn store_identity(
    ctx: &AppContext,
    key_pem: &str,
    issued: &IssuedIdentity,
) -> Result<(), AppError> {
    let (prefix, secrets) = (keyring_prefix(ctx)?, ctx.secrets());
    secrets.set(&format!("{prefix}{KEYRING_KEY}"), key_pem)?;
    secrets.set(&format!("{prefix}{KEYRING_CERT}"), &issued.fullchain)?;
    secrets.set(&format!("{prefix}{KEYRING_CA}"), &issued.chain)?;
    // The held identity and the cached http client (it bakes in the previous trust anchor) go,
    // so the next build_client picks up the newly enrolled identity (5.1).
    reload_identity(ctx);
    Ok(())
}

/// Replace whatever identity the keyring holds with a freshly enrolled one
/// (R-0220). Unlike `renew`, an enrollment brings a NEW key: written over an old
/// identity it would sit next to the OLD cert until the cert write lands, and a
/// crash in between is a mismatch that locks the device out under enforced mTLS.
/// So the old entries go first — the cert first, so the device stops counting as
/// enrolled (`is_enrolled`) before anything else changes — and a failed delete
/// stops before anything is written. The new cert goes last, so the device counts
/// as enrolled only once key, CA chain and cert are all in place. Every state a
/// crash can leave is the old identity untouched, no identity, or the new one.
/// The keyring calls come in as parameters, so a test can fail any one of them;
/// they get the entry names, the caller puts the workspace's prefix in front.
fn replace_identity(
    key_pem: &str,
    issued: &IssuedIdentity,
    mut delete: impl FnMut(&str) -> Result<(), AppError>,
    mut set: impl FnMut(&str, &str) -> Result<(), AppError>,
) -> Result<(), AppError> {
    for entry in [KEYRING_CERT, KEYRING_KEY, KEYRING_CA] {
        delete(entry)?;
    }
    set(KEYRING_KEY, key_pem)?;
    set(KEYRING_CA, &issued.chain)?;
    set(KEYRING_CERT, &issued.fullchain)
}

/// The stored identity of the workspace of this process as `(key_pem,
/// fullchain_pem, ca_pem)`, if enrolled; none in the launcher. An error when the keyring
/// read fails, so a caller does not call the device not enrolled. Used
/// internally and by the frpc visitor (F2) to present the desktop's access cert
/// on the frp plane (frps trusts the access intermediate).
pub(crate) fn load_identity(
    ctx: &AppContext,
) -> Result<Option<(Zeroizing<String>, String, String)>, AppError> {
    Ok(held_identity(ctx)?
        .and_then(|held| Some((held.key.clone()?, held.cert.clone()?, held.ca.clone()?))))
}

/// Whether the workspace of this process has an enrolled mTLS identity (key +
/// cert present); the launcher never has one. An error when the keyring read fails: then
/// no one can tell, and a request must not go without the identity (R-2163).
pub fn is_enrolled(ctx: &AppContext) -> Result<bool, AppError> {
    Ok(held_identity(ctx)?.is_some_and(|held| held.key.is_some() && held.cert.is_some()))
}

/// Whether the keyring `secrets` holds an entry of the identity behind `prefix`, the keyring
/// prefix of a workspace this process does not serve: for the launcher, before the
/// URL of a workspace names another server. Not the leaf a reset remembers
/// (`enroll|replaces`): without an identity, a purge asks no server. A keyring
/// that does not answer is an error, as then no one can tell.
pub fn holds_identity(secrets: &dyn SecretStore, prefix: &str) -> Result<bool, AppError> {
    for entry in [KEYRING_KEY, KEYRING_CERT, KEYRING_CA] {
        if secrets.try_get(&format!("{prefix}{entry}"))?.is_some() {
            return Ok(true);
        }
    }
    Ok(false)
}

/// SHA-256 (lowercase hex) of the root of the internal CA — the LAST
/// certificate of the enrolled chain (`enroll|ca` = intermediate + root). The
/// provisioning tab embeds it as the agent's `--ca-fp`, turning the agent's
/// first contact into a verified handshake instead of blind TOFU: the gateway
/// presents the root in its TLS chain (leaf + intermediate + root), and the
/// root survives every intermediate rotation. `None` until enrolled. An error when the
/// keyring read fails, or the chain of an enrolled device is missing or has no readable
/// root: "not enrolled" would hand out a command without the pin.
pub fn pinned_ca_fingerprint(ctx: &AppContext) -> Result<Option<String>, AppError> {
    pinned_ca_fingerprint_with(ctx, |key| keyring_read(ctx, key))
}

fn pinned_ca_fingerprint_with(
    ctx: &AppContext,
    read: impl Fn(&str) -> Result<Option<String>, AppError>,
) -> Result<Option<String>, AppError> {
    let held = held_identity_with(ctx, read)?;
    let Some(held) = held else {
        return Ok(None);
    };
    let Some(chain) = held.ca.as_ref() else {
        if held.key.is_some() && held.cert.is_some() {
            return Err(AppError::Validation(
                "the CA certificate of this enrolled device is missing from the keyring"
                    .to_string(),
            ));
        }
        return Ok(None);
    };
    match root_fingerprint_of_chain(chain) {
        Some(fingerprint) => Ok(Some(fingerprint)),
        None => Err(AppError::Validation(
            "the CA certificate stored for this device cannot be read".to_string(),
        )),
    }
}

/// The fingerprint of the last PEM certificate in `chain_pem`.
fn root_fingerprint_of_chain(chain_pem: &str) -> Option<String> {
    let cert = CertificateDer::pem_slice_iter(chain_pem.as_bytes())
        .last()?
        .ok()?;
    Some(crate::tofu::fingerprint(cert.as_ref()))
}

/// The fingerprint of the first PEM certificate in `chain_pem`. Split out so it
/// is unit-testable without a keyring.
fn ca_fingerprint_of_chain(chain_pem: &str) -> Option<String> {
    let cert = CertificateDer::pem_slice_iter(chain_pem.as_bytes())
        .next()?
        .ok()?;
    Some(crate::tofu::fingerprint(cert.as_ref()))
}

/// SHA-256 (lowercase hex) of the stored leaf: the fullchain begins with it. An error when
/// the keyring read fails, so no caller takes it for "no leaf"; an entry that is damaged for
/// good is lost, and a leaf beside it still counts.
fn leaf_fingerprint(ctx: &AppContext) -> Result<Option<String>, AppError> {
    let cert = match held_identity(ctx) {
        Ok(held) => held.and_then(|held| held.cert.clone()),
        Err(AppError::KeyringDamaged(_)) => {
            unless_damaged(keyring_read(ctx, &keyring_key(ctx, KEYRING_CERT)?))?
        }
        Err(error) => return Err(error),
    };
    Ok(cert
        .filter(|cert| parse_leaf(cert).is_ok())
        .and_then(|cert| ca_fingerprint_of_chain(&cert)))
}

/// `read`, with a damaged entry as none: it must not keep a device from being reset or
/// enrolled anew, the only ways to be rid of it.
fn unless_damaged(read: Result<Option<String>, AppError>) -> Result<Option<String>, AppError> {
    match read {
        Err(AppError::KeyringDamaged(_)) => Ok(None),
        read => read,
    }
}

/// Whether there is a leaf entry without a certificate to read from it: damaged, or no
/// certificate. For a device [`leaf_fingerprint`] found no leaf of.
fn leaf_unreadable(ctx: &AppContext) -> Result<bool, AppError> {
    let Ok(key) = keyring_key(ctx, KEYRING_CERT) else {
        return Ok(false);
    };
    match keyring_read(ctx, &key) {
        Err(AppError::KeyringDamaged(_)) => Ok(true),
        read => Ok(read?.is_some()),
    }
}

/// What an enrollment that failed after it took the place of an unreadable leaf adds to its error.
pub const OLD_LEAF_UNREADABLE: &str = "the old certificate of this device could not be read and \
     stays valid at the server until an administrator revokes it";

/// Whether the held identity has a damaged entry or a leaf that is no certificate. A keyring
/// that fails to answer stays an error.
fn identity_unusable(ctx: &AppContext) -> Result<bool, AppError> {
    match held_identity(ctx) {
        Err(AppError::KeyringDamaged(_)) => Ok(true),
        held => Ok(held?
            .and_then(|held| held.cert.as_deref().map(|cert| parse_leaf(cert).is_err()))
            .unwrap_or(false)),
    }
}

/// The client an enrollment goes through: [`crate::http_client::build_client`]. A damaged key
/// or leaf ([`identity_unusable`]) must not keep the device from enrolling anew: then without a
/// client certificate, and the server still has to match the CA this device pinned. A CA entry
/// that is damaged itself is an error; only one that is missing leaves nothing to pin.
fn enroll_client(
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

/// Whether an enrollment that names no old leaf (`replaces`) takes the place of one nobody could
/// read: it stays valid at the server, and only an administrator can revoke it.
fn replaces_unreadable(ctx: &AppContext, replaces: Option<&str>) -> Result<bool, AppError> {
    if replaces.is_some() {
        return Ok(false);
    }
    let remembered = keyring_read(ctx, &keyring_key(ctx, KEYRING_REPLACES)?);
    Ok(matches!(remembered, Err(AppError::KeyringDamaged(_))) || leaf_unreadable(ctx)?)
}

/// What the settings and the renewal read from a leaf: its common name, if it
/// carries a readable one, and its validity in seconds since the epoch.
struct Leaf {
    common_name: Option<String>,
    not_before: i64,
    not_after: i64,
}

/// Parse the leaf, the first certificate of `cert_pem` (a fullchain begins with it).
fn parse_leaf(cert_pem: &str) -> Result<Leaf, AppError> {
    let leaf = CertificateDer::pem_slice_iter(cert_pem.as_bytes())
        .next()
        .ok_or_else(|| AppError::Validation("Kein Zertifikat im PEM".to_string()))?
        .map_err(|e| AppError::Validation(format!("Zertifikat nicht lesbar: {e}")))?;
    let (_, cert) = x509_parser::parse_x509_certificate(&leaf)
        .map_err(|e| AppError::Validation(format!("Zertifikat parsen: {e}")))?;
    let common_name = cert
        .subject()
        .iter_common_name()
        .next()
        .and_then(|cn| cn.as_str().ok())
        .map(str::to_owned);
    Ok(Leaf {
        common_name,
        not_before: cert.validity().not_before.timestamp(),
        not_after: cert.validity().not_after.timestamp(),
    })
}

/// Name and expiry of the device certificate in `cert_pem`. The name is the
/// leaf's CN, which the issuer sets to the enrolled subject.
fn identity_of(cert_pem: &str) -> Result<DeviceIdentity, AppError> {
    let leaf = parse_leaf(cert_pem)?;
    let name = leaf
        .common_name
        .ok_or_else(|| AppError::Validation("device certificate has no common name".to_string()))?;
    let not_after = chrono::DateTime::from_timestamp(leaf.not_after, 0)
        .ok_or_else(|| AppError::Validation("device certificate expiry out of range".to_string()))?
        .to_rfc3339();
    Ok(DeviceIdentity { name, not_after })
}

/// Whether the leaf of `cert_pem` has expired at `now` (seconds since the epoch). A leaf
/// that does not parse is not called expired: the handshake will tell.
fn leaf_expired_at(cert_pem: &str, now: i64) -> bool {
    parse_leaf(cert_pem).is_ok_and(|leaf| leaf.not_after <= now)
}

/// Whether this workspace holds an identity whose leaf has expired at `now`. A login with
/// it would only meet the gateway's certificate error page (R-1689).
pub(crate) fn held_leaf_expired_at(ctx: &AppContext, now: i64) -> bool {
    shown_identity(ctx)
        .and_then(|held| held.key.as_ref().and(held.cert.clone()))
        .is_some_and(|cert| leaf_expired_at(&cert, now))
}

/// Name and expiry of this device's enrolled certificate for the settings.
/// `None` without key or cert (the rule of `is_enrolled`); an error when the
/// stored cert does not parse or has no CN.
pub fn device_identity(ctx: &AppContext) -> Result<Option<DeviceIdentity>, AppError> {
    let Some(held) = held_identity(ctx)? else {
        return Ok(None);
    };
    let (Some(_), Some(cert_pem)) = (&held.key, &held.cert) else {
        return Ok(None);
    };
    identity_of(cert_pem).map(Some)
}

/// What an enrollment is for: this device's own identity, or a browser
/// certificate exported from it.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum EnrollmentKind {
    Device,
    Browser,
}

/// What an enrollment names as replaced (R-0224). The device's own enrollment
/// replaces the leaf it holds, else one it reset while the server was out of reach.
/// A browser certificate is a device of its own and replaces nothing — naming the
/// desktop's leaf there would revoke the desktop.
fn replaces_for(
    kind: EnrollmentKind,
    held: Option<String>,
    pending: Option<String>,
) -> Option<String> {
    match kind {
        EnrollmentKind::Device => held.or(pending),
        EnrollmentKind::Browser => None,
    }
}

/// What an enrollment of `kind` names as replaced, read from the keyring; an error when the
/// read fails (see [`leaf_fingerprint`]). Nothing in the launcher, which holds no entries.
fn pending_replaces(ctx: &AppContext, kind: EnrollmentKind) -> Result<Option<String>, AppError> {
    let Ok(key) = keyring_key(ctx, KEYRING_REPLACES) else {
        return Ok(None);
    };
    let leaf = leaf_fingerprint(ctx)?;
    let remembered = unless_damaged(keyring_read(ctx, &key))?;
    Ok(replaces_for(kind, leaf, remembered))
}

/// Once the new identity is stored, the remembered leaf has been named and is done
/// with; after a failed store it stays for the next enrollment.
fn settle_replaces(ctx: &AppContext, stored: &Result<(), AppError>) {
    if stored.is_ok() {
        forget(ctx, KEYRING_REPLACES);
    }
}

/// How resetting the device identity went (R-0224).
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub enum ResetOutcome {
    /// The server revoked the device (or had already refused its certificate).
    Revoked,
    /// Deleted here only: the server could not be asked. The next enrollment of
    /// this device names the old certificate as replaced.
    LocalOnly,
    /// Deleted here only, and no later enrollment replaces it: the stored certificate could
    /// not be read, so neither the server nor the next enrollment learns which one it was.
    Unreadable,
    /// There was no identity to revoke.
    NotEnrolled,
}

/// Reset the device identity: revoke it at the server with this very certificate,
/// then delete it here. The revocation goes first, because without the key the
/// device can no longer prove which certificate it means.
pub async fn reset_identity(ctx: &AppContext, server_url: &str) -> Result<ResetOutcome, AppError> {
    let fingerprint = on_blocking_thread(ctx, leaf_fingerprint).await??;
    let unreadable = fingerprint.is_none() && on_blocking_thread(ctx, leaf_unreadable).await??;
    let outcome = reset_with(
        fingerprint,
        || revoke_on_server(ctx, server_url),
        || async { on_blocking_thread(ctx, clear_identity).await? },
        |fingerprint| async move {
            on_blocking_thread(ctx, move |ctx| {
                ctx.secrets()
                    .set(&keyring_key(ctx, KEYRING_REPLACES)?, &fingerprint)
            })
            .await?
        },
    )
    .await?;
    Ok(match outcome {
        ResetOutcome::NotEnrolled if unreadable => ResetOutcome::Unreadable,
        outcome => outcome,
    })
}

/// Runs the keyring step `work` on a blocking thread: a keyring that waits (a locked Secret
/// Service, an open unlock prompt) would otherwise hold an async worker of the runtime.
async fn on_blocking_thread<T, W>(ctx: &AppContext, work: W) -> Result<T, AppError>
where
    T: Send + 'static,
    W: FnOnce(&AppContext) -> T + Send + 'static,
{
    let ctx = ctx.clone();
    tauri::async_runtime::spawn_blocking(move || work(&ctx))
        .await
        .map_err(|e| {
            AppError::Io(std::io::Error::other(format!(
                "a keyring call of the device identity did not finish: {e}"
            )))
        })
}

/// The order of `reset_identity`, with the keyring and the server call as
/// parameters, so a test can see the order and choose the server's answer. A leaf the server
/// did not revoke is remembered before the delete, the last moment that knows it: if that
/// fails, nothing is deleted. A delete that fails here is an error that says whether the
/// server revoked it.
async fn reset_with<F, Fut, C, CFut, M, MFut>(
    fingerprint: Option<String>,
    revoke: F,
    clear: C,
    remember: M,
) -> Result<ResetOutcome, AppError>
where
    F: FnOnce() -> Fut,
    Fut: std::future::Future<Output = Result<bool, AppError>>,
    C: FnOnce() -> CFut,
    CFut: std::future::Future<Output = Result<(), AppError>>,
    M: FnOnce(String) -> MFut,
    MFut: std::future::Future<Output = Result<(), AppError>>,
{
    let Some(fingerprint) = fingerprint else {
        clear()
            .await
            .map_err(|err| not_deleted(ResetOutcome::NotEnrolled, err))?;
        return Ok(ResetOutcome::NotEnrolled);
    };
    let outcome = if matches!(revoke().await, Ok(true)) {
        ResetOutcome::Revoked
    } else {
        remember(fingerprint).await.map_err(|err| {
            AppError::Keyring(format!(
                "resetting the device identity: the server did not revoke it, and noting it for \
                 the next registration failed, so it was not deleted; {err}"
            ))
        })?;
        ResetOutcome::LocalOnly
    };
    clear().await.map_err(|err| not_deleted(outcome, err))?;
    Ok(outcome)
}

fn not_deleted(outcome: ResetOutcome, err: AppError) -> AppError {
    AppError::Keyring(match outcome {
        ResetOutcome::Revoked => format!(
            "resetting the device identity: the server revoked it, but deleting it on this \
             device failed; {err}"
        ),
        _ => format!("resetting the device identity: deleting it on this device failed; {err}"),
    })
}

/// `POST /api/enrollment/self/revoke` with the enrolled mTLS client: the
/// certificate is the proof, no JWT. The CA pin keeps the call on our server.
async fn revoke_on_server(ctx: &AppContext, server_url: &str) -> Result<bool, AppError> {
    // Only over https, on loopback too: over plain http anyone on the path, or any
    // program of this machine on that port, could answer "revoked" without the CA
    // pin, and the leaf would not be remembered. The reset is then LocalOnly.
    crate::validation::validate_https_url(server_url)?;
    let client = enrolled_client(ctx)?;
    let url = format!(
        "{}/api/enrollment/self/revoke",
        server_url.trim_end_matches('/')
    );
    let resp = client.post(&url).send().await?;
    let status = resp.status().as_u16();
    let body = crate::http_client::error_text(resp, crate::http_client::MAX_AUTH_ANSWER).await;
    Ok(revoked_by(status, &body))
}

/// Whether the server's answer means the device is revoked: done now (2xx), or
/// refused already as revoked (403 whose `code` is ERR_CERT_REVOKED).
fn revoked_by(status: u16, body: &str) -> bool {
    (200..300).contains(&status)
        || (status == 403 && AppError::http(status, body).code() == "ERR_CERT_REVOKED")
}

/// Forget the enrolled mTLS identity. NOT called on logout (that would lock the
/// user out under enforced mTLS — the cert is needed to reach the login). Invoked
/// by the explicit "reset device identity" settings action (`reset_device_identity`)
/// — the recovery path after a server reinstall / PKI re-creation.
pub fn clear_identity(ctx: &AppContext) -> Result<(), AppError> {
    clear_identity_with(ctx, |key| ctx.secrets().delete(key))
}

/// [`clear_identity`] with the keyring delete as a parameter, so a test can make it fail.
/// Every entry is tried and the first failure returned: one that fails leaves no other
/// behind. The probe entry goes too: a run that ended inside [`probe_keyring`] left it. The
/// launcher has none to delete.
fn clear_identity_with(
    ctx: &AppContext,
    delete: impl Fn(&str) -> Result<(), AppError>,
) -> Result<(), AppError> {
    let mut deleted = Ok(());
    for entry in [KEYRING_KEY, KEYRING_CERT, KEYRING_CA, KEYRING_PROBE] {
        if let Ok(key) = keyring_key(ctx, entry) {
            let result = delete(&key);
            if deleted.is_ok() {
                deleted = result;
            }
        }
    }
    // Drop the held identity and the cached mTLS client so the next build_client falls back to
    // the non-enrolled path (5.1).
    reload_identity(ctx);
    deleted
}

/// Forget every identity entry of the workspace of this process, the leaf it
/// remembers for its next enrollment (`enroll|replaces`) and a leftover probe
/// entry too: for the purge of the workspace (R-0431), after which no
/// enrollment of it follows. Unlike
/// `clear_identity`, a delete that fails stops the purge at once, while
/// the workspace is still there to delete again; the launcher has no entries.
pub fn purge_identity(ctx: &AppContext) -> Result<(), AppError> {
    for entry in [
        KEYRING_CERT,
        KEYRING_KEY,
        KEYRING_CA,
        KEYRING_REPLACES,
        KEYRING_PROBE,
    ] {
        ctx.secrets().delete(&keyring_key(ctx, entry)?)?;
    }
    reload_identity(ctx);
    Ok(())
}

// ── Enrollment orchestration ──────────────────────────────────────────────

/// Decoupled enrollment (ADR 0003): enroll with a one-time token an admin minted
/// out-of-band (`POST /api/enrollment/token/for`) and handed over — **without** a
/// prior login. Skips `mint_token` (the token already exists), so it works under
/// enforced mTLS where a certless client cannot reach the login on `:443`. The
/// issuer dictates the cert CN from the token's subject (issuer.py:
/// `subject_cn=grant.subject_id`), so the CSR CN here is only a placeholder.
/// TLS trust follows the same setting as the login: with `allow_self_signed`
/// the first contact TOFU-pins the gateway leaf (same leaf as `:443`), like the
/// agent's first enrollment; without it the public-CA path applies — against
/// the standard install's own-PKI gateway that fails as ERR_TLS_UNKNOWN_ISSUER
/// (error.rs), which the login screen answers with its trust dialog (retry with
/// the setting on). Assumes the default enroll port; a non-default port must be
/// reachable under that name.
/// True if it took the place of an old leaf nobody could read ([`replaces_unreadable`]).
pub async fn enroll_with_token(
    ctx: &AppContext,
    server_url: &str,
    token: &str,
    allow_self_signed: bool,
) -> Result<bool, AppError> {
    let endpoint = enroll_endpoint(server_url, DEFAULT_ENROLL_PORT)?;
    enroll_at(ctx, &endpoint, server_url, token, allow_self_signed).await
}

/// [`enroll_with_token`] against `endpoint`, which a test points at its own listener.
async fn enroll_at(
    ctx: &AppContext,
    endpoint: &str,
    server_url: &str,
    token: &str,
    allow_self_signed: bool,
) -> Result<bool, AppError> {
    // Before the token reaches the server: the launcher has nowhere to keep an
    // identity, a keyring that cannot hold one would lose it, and a redeemed
    // one-time token is spent.
    let prefix = keyring_prefix(ctx)?;
    let probed = prefix.clone();
    on_blocking_thread(ctx, move |ctx| {
        probe_keyring(ctx.secrets().as_ref(), &probed)
    })
    .await??;
    let key_and_csr = generate_key_and_csr("adminhelper-enrollment")?;
    let replaces = pending_replaces(ctx, EnrollmentKind::Device)?;
    let unreadable = replaces_unreadable(ctx, replaces.as_deref())?;
    let issued = redeem(
        ctx,
        endpoint,
        token,
        &key_and_csr.csr_pem,
        replaces.as_deref(),
        server_url,
        allow_self_signed,
    )
    .await?;
    let key_pem = key_and_csr.key_pem;
    let stored = on_blocking_thread(ctx, move |ctx| {
        replace_identity(
            &key_pem,
            &issued,
            |entry| ctx.secrets().delete(&format!("{prefix}{entry}")),
            |entry, value| ctx.secrets().set(&format!("{prefix}{entry}"), value),
        )
    })
    .await
    .and_then(|stored| stored);
    // Even a failed replace may have deleted the old entries: drop the held identity and the
    // cached client either way, so the next build_client sees what is there (5.1).
    reload_identity(ctx);
    settle_replaces(ctx, &stored);
    match stored {
        // The damaged entry may be gone with the failed replace: the next enrollment would not
        // know of it.
        Err(error) if unreadable => {
            Err(AppError::Keyring(format!("{error}; {OLD_LEAF_UNREADABLE}")))
        }
        stored => stored.map(|()| unreadable),
    }
}

/// The probe entry of [`probe_keyring`], beside the identity entries.
const KEYRING_PROBE: &str = "enroll|probe";

/// Longer than the longest chain the identity stores (`KEYRING_CERT`, three certificates
/// with an RSA root), so a store that refuses the chains refuses the probe too.
const PROBE_LEN: usize = 8 * 1024;

/// Write an entry of chain length under `prefix` to `secrets`, read it back and delete it: a
/// keyring that cannot hold the identity fails here, before a one-time token is spent (R-2039).
fn probe_keyring(secrets: &dyn SecretStore, prefix: &str) -> Result<(), AppError> {
    let key = format!("{prefix}{KEYRING_PROBE}");
    let value = "p".repeat(PROBE_LEN);
    secrets.set(&key, &value)?;
    let read = secrets.try_get(&key);
    let deleted = secrets.delete(&key);
    if read?.as_deref() != Some(value.as_str()) {
        return Err(AppError::Keyring(
            "the keyring did not return the entry it was given".to_string(),
        ));
    }
    deleted
}

/// Mint the long-lived browser grant (`?browser=true`, D5) with the session's token —
/// the only token the desktop mints itself; its own identity comes from a
/// one-time token an admin handed over (`enroll_with_token`, ADR 0003). The grant
/// comes with the session it was minted for: its server, where the certificate is
/// enrolled, and the certificate choice of that sign-in.
async fn mint_token(
    ctx: &AppContext,
    session: &SessionState,
) -> Result<(EnrollGrant, SignedIn), AppError> {
    // Through authed_send: the session's server, token and certificate choice, never a
    // URL or a trust setting from the webview, so no frontend can carry the bearer token
    // to a foreign host (3.18) — nor have build_client pin a foreign cert on first use
    // (TOFU) before the first enrollment. A 401 renews the session once, like every other
    // request.
    let (resp, minted_for) =
        crate::session::authed_send(ctx, session, |server_url, allow_self_signed| {
            let client = crate::http_client::build_client(ctx, server_url, allow_self_signed)?;
            let base = server_url.trim_end_matches('/');
            Ok(client.post(format!("{base}/api/enrollment/token?browser=true")))
        })
        .await?;
    if !resp.status().is_success() {
        let status = resp.status();
        let text = crate::diagnostics::redact_body(
            &crate::http_client::error_text(resp, crate::http_client::MAX_AUTH_ANSWER).await,
        );
        return Err(AppError::Validation(format!(
            "Enrollment-Token anfordern fehlgeschlagen ({status}): {text}"
        )));
    }
    let minted = crate::http_client::read_json(
        resp,
        crate::http_client::MAX_AUTH_ANSWER,
        "enrollment token",
    )
    .await?;
    Ok((minted, minted_for))
}

async fn redeem(
    ctx: &AppContext,
    endpoint: &str,
    token: &str,
    csr_pem: &str,
    replaces: Option<&str>,
    server_url: &str,
    allow_self_signed: bool,
) -> Result<IssuedIdentity, AppError> {
    // build_client pins by the login host; the gateway presents the same leaf on
    // the enroll plane, so that pin applies to this call too.
    let resp = enroll_client(ctx, server_url, allow_self_signed)?
        .post(endpoint)
        .json(&EnrollRequest {
            token,
            csr: csr_pem,
            replaces,
        })
        .send()
        .await?;
    if !resp.status().is_success() {
        let status = resp.status();
        let text = crate::diagnostics::redact_body(
            &crate::http_client::error_text(resp, crate::http_client::MAX_AUTH_ANSWER).await,
        );
        return Err(AppError::Validation(format!(
            "Enrollment am ca-issuer fehlgeschlagen ({status}): {text}"
        )));
    }
    let issued: IssuedIdentity = crate::http_client::read_json(
        resp,
        crate::http_client::MAX_AUTH_ANSWER,
        "enrollment answer",
    )
    .await?;
    if issued.fullchain.is_empty() || issued.chain.is_empty() {
        return Err(AppError::Validation(
            "Unvollständige Enrollment-Antwort (fullchain/chain fehlt)".to_string(),
        ));
    }
    Ok(issued)
}

// ── Renewal ────────────────────────────────────────────────────────────────

/// Whether the leaf in `cert_pem` is past `fraction` of its lifetime at
/// `now_unix` (seconds since the epoch). `now` is a parameter so the decision is
/// deterministically testable.
fn needs_renewal(cert_pem: &str, fraction: f64, now_unix: i64) -> Result<bool, AppError> {
    let Leaf {
        not_before,
        not_after,
        ..
    } = parse_leaf(cert_pem)?;
    let total = not_after - not_before;
    if total <= 0 {
        return Ok(true); // malformed / already expired -> renew
    }
    Ok((now_unix - not_before) as f64 >= total as f64 * fraction)
}

fn now_unix() -> i64 {
    use std::time::{SystemTime, UNIX_EPOCH};
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs() as i64)
        .unwrap_or(0)
}

/// Renew the enrolled identity: present the CURRENT cert (mTLS) to
/// `<server_url>/ca/renew` with a fresh CSR, then store the new key + cert. The
/// issuer re-uses the presented cert's identity, so the CSR subject is cosmetic.
async fn renew(ctx: &AppContext, server_url: &str) -> Result<(), AppError> {
    renew_with(ctx, enrolled_client(ctx)?, server_url).await
}

/// [`renew`] over `client`, which a test points at its own listener.
async fn renew_with(
    ctx: &AppContext,
    client: reqwest::Client,
    server_url: &str,
) -> Result<(), AppError> {
    // Reuse the existing private key (see `csr_for_existing_key`): the keyring
    // cannot atomically swap a key+cert pair, so keeping the key stable means
    // every crash state stays consistent — the cert always matches the key.
    let (key_pem, _, _) = load_identity(ctx)?
        .ok_or_else(|| AppError::Keyring("Keine enrollte Identität".to_string()))?;
    let csr_pem = csr_for_existing_key(&key_pem, "renew")?;
    let proof = renew_proof(&key_pem, &csr_pem)?;
    let url = format!("{}/ca/renew", server_url.trim_end_matches('/'));
    let resp = client
        .post(&url)
        .json(&RenewRequest {
            csr: &csr_pem,
            proof,
        })
        .send()
        .await?;
    if !resp.status().is_success() {
        let status = resp.status();
        let text = crate::diagnostics::redact_body(
            &crate::http_client::error_text(resp, crate::http_client::MAX_AUTH_ANSWER).await,
        );
        return Err(AppError::Validation(format!(
            "Zertifikat-Renew fehlgeschlagen ({status}): {text}"
        )));
    }
    let issued: IssuedIdentity =
        crate::http_client::read_json(resp, crate::http_client::MAX_AUTH_ANSWER, "renewal answer")
            .await?;
    if issued.fullchain.is_empty() || issued.chain.is_empty() {
        return Err(AppError::Validation(
            "Unvollständige Renew-Antwort".to_string(),
        ));
    }
    // Same key, new cert + chain — the pair stays consistent through the write.
    on_blocking_thread(ctx, move |ctx| store_identity(ctx, &key_pem, &issued)).await?
}

/// Why [`maybe_renew`] renewed the identity.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Renewal {
    /// The leaf is past [`RENEWAL_FRACTION`] of its lifetime.
    HalfLife,
    /// The issuer names another trust generation than that of the pinned chain, after a
    /// rotation of the root or the intermediates (R-1054).
    NewTrust,
}

impl std::fmt::Display for Renewal {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(match self {
            Renewal::HalfLife => "half of its lifetime has passed",
            Renewal::NewTrust => "the issuer has a new trust generation",
        })
    }
}

/// One renewal at a time: the sign-in and the hourly check (`renewal.rs`) may meet, and
/// both would renew for the same new trust generation.
static RENEWING: tokio::sync::Mutex<()> = tokio::sync::Mutex::const_new(());

/// Renew the enrolled identity if it is due and return why, or none. A no-op when not
/// enrolled. A leaf that is not yet at half of its lifetime asks the issuer for its trust
/// generation and is due when that differs from the pinned chain's; a server without the
/// route leaves it at the half. Best-effort at the call site — a transient issuer outage
/// must not lock the user out (the current cert is still valid).
pub async fn maybe_renew(ctx: &AppContext, server_url: &str) -> Result<Option<Renewal>, AppError> {
    maybe_renew_with(
        ctx,
        server_url,
        RENEW_BUDGET,
        |url| fetch_trust_generation(ctx, url),
        |url| renew(ctx, url),
    )
    .await
}

/// How long [`maybe_renew`] may take in all, the wait for [`RENEWING`] included. The HTTP
/// timeouts bound each connect and each read, not a server that answers slowly, and the
/// sign-in waits for the check (R-1216). Cut off inside `renew`, the issuer may have signed a
/// cert the desktop does not store; the held one stays valid.
const RENEW_BUDGET: std::time::Duration = std::time::Duration::from_secs(30);

/// [`maybe_renew`] with the budget, the trust query and the renewal as parameters, for the
/// tests.
async fn maybe_renew_with<'a, Q, QFut, R, RFut>(
    ctx: &AppContext,
    server_url: &'a str,
    budget: std::time::Duration,
    query_trust: Q,
    renew_identity: R,
) -> Result<Option<Renewal>, AppError>
where
    Q: FnOnce(&'a str) -> QFut,
    QFut: std::future::Future<Output = Result<Option<String>, AppError>>,
    R: FnOnce(&'a str) -> RFut,
    RFut: std::future::Future<Output = Result<(), AppError>>,
{
    tokio::time::timeout(
        budget,
        renew_if_due_locked(ctx, server_url, query_trust, renew_identity),
    )
    .await
    .map_err(|_| {
        AppError::Connection(format!(
            "certificate renewal: no result within {} s",
            budget.as_secs_f32()
        ))
    })?
}

async fn renew_if_due_locked<'a, Q, QFut, R, RFut>(
    ctx: &AppContext,
    server_url: &'a str,
    query_trust: Q,
    renew_identity: R,
) -> Result<Option<Renewal>, AppError>
where
    Q: FnOnce(&'a str) -> QFut,
    QFut: std::future::Future<Output = Result<Option<String>, AppError>>,
    R: FnOnce(&'a str) -> RFut,
    RFut: std::future::Future<Output = Result<(), AppError>>,
{
    // The identity is read under the lock: a renewal that held it before has stored its own.
    let _renewing = RENEWING.lock().await;
    let Some((_, cert_pem, ca_pem)) = load_identity(ctx)? else {
        return Ok(None);
    };
    if needs_renewal(&cert_pem, RENEWAL_FRACTION, now_unix())? {
        renew_identity(server_url).await?;
        return Ok(Some(Renewal::HalfLife));
    }
    let issuer = query_trust(server_url)
        .await
        .map_err(|e| AppError::Connection(format!("trust generation: {e}")))?;
    let Some(issuer) = issuer else {
        return Ok(None);
    };
    if trust_generation(&ca_pem)? == issuer {
        return Ok(None);
    }
    renew_identity(server_url).await?;
    // Should the desktop and the issuer ever compute the generation differently, every
    // check renews again; this names that loop.
    let renewed = load_identity(ctx)
        .and_then(|held| held.map(|(_, _, ca)| trust_generation(&ca)).transpose());
    match renewed {
        Ok(Some(held)) if held != issuer => log::warn!(
            "the renewed CA chain has trust generation {held}, the issuer named {issuer}; the next check renews again"
        ),
        Err(e) => log::warn!("trust generation of the renewed CA chain: {e}"),
        _ => {}
    }
    Ok(Some(Renewal::NewTrust))
}

// ── Trust generation (R-1054) ─────────────────────────────────────────────

/// What a `/ca/trust` answer may hold; the answer itself, `{"generation":"<64 hex>"}`, is
/// 81 bytes.
const MAX_TRUST_ANSWER: usize = 4 << 10;

/// The trust generation of a PEM bundle: SHA-256 over the DER bytes of its certificates in
/// their order, as lowercase hex. Other PEM sections and text around them do not count. The
/// ca-issuer computes the same over the `chain` it hands out, which the desktop pins as
/// `enroll|ca`.
fn trust_generation(bundle: &str) -> Result<String, AppError> {
    let unreadable = |n: usize, e: &dyn std::fmt::Display| {
        AppError::Validation(format!("certificate {n} of the trust bundle: {e}"))
    };
    let mut der = Vec::new();
    for (i, cert) in CertificateDer::pem_slice_iter(bundle.as_bytes()).enumerate() {
        let cert = cert.map_err(|e| unreadable(i + 1, &e))?;
        let (rest, _) =
            x509_parser::parse_x509_certificate(&cert).map_err(|e| unreadable(i + 1, &e))?;
        if !rest.is_empty() {
            return Err(unreadable(i + 1, &"trailing data"));
        }
        der.extend_from_slice(&cert);
    }
    if der.is_empty() {
        return Err(AppError::Validation(
            "the trust bundle holds no certificate".to_string(),
        ));
    }
    Ok(crate::tofu::fingerprint(&der))
}

/// The trust generation the issuer names for this device's scope, asked over mTLS with
/// the enrolled identity.
async fn fetch_trust_generation(
    ctx: &AppContext,
    server_url: &str,
) -> Result<Option<String>, AppError> {
    trust_generation_at(&enrolled_client(ctx)?, server_url).await
}

/// The trust generation at `<server_url>/ca/trust`. None means the server does not know the
/// route: a 404, or a 200 that is no JSON, because behind a gateway without the location the
/// server answers every unknown path outside its API with the web UI.
async fn trust_generation_at(
    client: &reqwest::Client,
    server_url: &str,
) -> Result<Option<String>, AppError> {
    let url = format!("{}/ca/trust", server_url.trim_end_matches('/'));
    let mut resp = client.get(&url).send().await?;
    let status = resp.status();
    let json = resp
        .headers()
        .get(reqwest::header::CONTENT_TYPE)
        .and_then(|value| value.to_str().ok())
        .and_then(|value| value.split(';').next())
        .is_some_and(|media| media.trim().eq_ignore_ascii_case("application/json"));
    if status == reqwest::StatusCode::NOT_FOUND || (status == reqwest::StatusCode::OK && !json) {
        return Ok(None);
    }
    let mut body = Vec::new();
    while let Some(chunk) = resp.chunk().await? {
        body.extend_from_slice(&chunk);
        if body.len() > MAX_TRUST_ANSWER {
            break;
        }
    }
    if status != reqwest::StatusCode::OK {
        let text = String::from_utf8_lossy(&body[..body.len().min(MAX_TRUST_ANSWER)]);
        return Err(AppError::Validation(format!(
            "the issuer answered {status}: {}",
            crate::diagnostics::redact_body(&text)
        )));
    }
    if body.len() > MAX_TRUST_ANSWER {
        return Err(AppError::Validation(format!(
            "the answer exceeds {MAX_TRUST_ANSWER} bytes"
        )));
    }
    #[derive(Deserialize)]
    struct Answer {
        generation: String,
    }
    let answer: Answer = serde_json::from_slice(&body)
        .map_err(|e| AppError::Validation(format!("parse the answer: {e}")))?;
    let hex = |b: u8| b.is_ascii_digit() || (b'a'..=b'f').contains(&b);
    if answer.generation.len() != 64 || !answer.generation.bytes().all(hex) {
        return Err(AppError::Validation(format!(
            "the answer names no trust generation: {:?}",
            answer.generation
        )));
    }
    Ok(Some(answer.generation))
}

// ── mTLS client (CA-pinning, hostname-agnostic) ───────────────────────────

/// Server verifier that pins the enrolled CA chain: it accepts a server cert
/// that chains to the pinned CA but, unlike standard validation, does NOT check
/// the hostname — the pin is the CA, the way TOFU treats the leaf as the
/// identity. So an enrolled device never breaks because it reaches the server by
/// a host/IP outside the gateway leaf's SANs, while still rejecting any cert that
/// does not chain to our CA (and surviving gateway leaf rotation, D2).
#[derive(Debug)]
struct CaPinVerifier {
    inner: Arc<WebPkiServerVerifier>,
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
fn build_mtls_client(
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

// ── Browser PKCS12 export (A5c) ───────────────────────────────────────────

/// Package a leaf cert + its PKCS#8 key as a password-protected PKCS12 (.p12)
/// for import into a browser's certificate store. The key is opaque PKCS8 bytes
/// to the builder, so the ECDSA leaf packages fine. Split out for a structural
/// round-trip test.
/// The p12 crate emits a classic PKCS12 container (PBE-SHA1/RC2, low iteration count),
/// so the .p12's key-encryption KDF is weak. The file carries a long-lived browser
/// client key and is written to disk, so a short/weak export password would be a
/// realistic offline brute-force target if the file leaks — require a strong one to
/// keep the wrapping robust despite the weak KDF (3.58).
fn check_export_password(password: &str) -> Result<(), AppError> {
    if password.chars().count() < 12 {
        return Err(AppError::Validation(
            "Export-Passwort zu kurz (mindestens 12 Zeichen)".to_string(),
        ));
    }
    Ok(())
}

fn package_pkcs12(
    key_pem: &str,
    cert_pem: &str,
    password: &str,
    friendly_name: &str,
) -> Result<Vec<u8>, AppError> {
    check_export_password(password)?; // defense in depth; export_browser_p12 checks early
    let cert = CertificateDer::pem_slice_iter(cert_pem.as_bytes())
        .next()
        .ok_or_else(|| AppError::Validation("Kein Zertifikat im PEM".to_string()))?
        .map_err(|e| AppError::Validation(format!("Zertifikat nicht lesbar: {e}")))?;
    let key = PrivateKeyDer::from_pem_slice(key_pem.as_bytes())
        .map_err(|e| AppError::Validation(format!("Schlüssel nicht lesbar: {e}")))?;
    let pfx = p12::PFX::new(
        cert.as_ref(),
        key.secret_der(),
        None,
        password,
        friendly_name,
    )
    .ok_or_else(|| AppError::Validation("PKCS12 erstellen fehlgeschlagen".to_string()))?;
    Ok(pfx.to_der())
}

/// Enroll a long-lived browser cert (D5: the browser cannot auto-renew) at the
/// signed-in server and return it as a PKCS12 blob for the user to import. Does
/// NOT touch the desktop's own keyring identity — this is a cert FOR the browser.
/// The enrollment reaches the server with the certificate choice of the sign-in.
pub async fn export_browser_p12(
    ctx: &AppContext,
    session: &SessionState,
    password: &str,
) -> Result<Vec<u8>, AppError> {
    // Fail fast before minting + enrolling a throwaway long-lived cert (3.58).
    check_export_password(password)?;
    // Before minting as well: a keyring that cannot be read would leave the token unused.
    let replaces = pending_replaces(ctx, EnrollmentKind::Browser)?;
    let (grant, minted_for) = mint_token(ctx, session).await?;
    if grant.scope != "access" {
        return Err(AppError::Validation(format!(
            "Unerwarteter Enrollment-Scope '{}' (erwartet 'access')",
            grant.scope
        )));
    }
    let key_and_csr = generate_key_and_csr(&grant.subject_id)?;
    let endpoint = enroll_endpoint(&minted_for.server_url, grant.enroll_port)?;
    let issued = redeem(
        ctx,
        &endpoint,
        &grant.token,
        &key_and_csr.csr_pem,
        replaces.as_deref(),
        &minted_for.server_url,
        minted_for.allow_self_signed,
    )
    .await?;
    package_pkcs12(
        &key_and_csr.key_pem,
        &issued.fullchain,
        password,
        &grant.subject_id,
    )
}

#[cfg(test)]
mod tests;
