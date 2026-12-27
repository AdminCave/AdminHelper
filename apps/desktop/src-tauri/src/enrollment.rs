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
use crate::keyring_store;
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
fn keyring_prefix() -> Result<String, AppError> {
    Ok(crate::workspace::current()?.keyring_prefix())
}

/// The keyring key of the identity entry `entry` in the workspace of this process.
fn keyring_key(entry: &str) -> Result<String, AppError> {
    Ok(format!("{}{entry}", keyring_prefix()?))
}

// ── The identity as read once (R-0644) ────────────────────────────────────
//
// Every request built a client and read key, cert and CA chain from the system keyring
// for it; a keyring that answered slowly slowed every request, and one that failed once
// made requests go out without the device certificate. The entries are read once per
// process (per thread in test builds, like keyring_store::memory) and again only after
// enrolling, renewing or resetting the identity, through `reload_identity`.

/// Key, fullchain and CA chain of the workspace behind `prefix`, as read; shared, so the
/// key is not copied for every request, and wiped when the last holder lets go.
struct HeldIdentity {
    prefix: String,
    key: Option<Zeroizing<String>>,
    cert: Option<String>,
    ca: Option<String>,
}

/// The held identity with the generation it was read in; a reload bumps the generation,
/// so a read that a reload overlapped does not keep its result.
#[derive(Default)]
struct IdentityCell {
    generation: u64,
    held: Option<Arc<HeldIdentity>>,
}

#[cfg(not(test))]
fn with_cell<T>(f: impl FnOnce(&mut IdentityCell) -> T) -> T {
    static CELL: std::sync::Mutex<IdentityCell> = std::sync::Mutex::new(IdentityCell {
        generation: 0,
        held: None,
    });
    f(&mut CELL.lock().unwrap_or_else(|e| e.into_inner()))
}

// Per thread and per in-memory keyring: a test thread runs many tests, each with a keyring
// of its own, and what one held must not reach the next.
#[cfg(test)]
fn with_cell<T>(f: impl FnOnce(&mut IdentityCell) -> T) -> T {
    thread_local! {
        static CELL: std::cell::RefCell<(u64, IdentityCell)> =
            std::cell::RefCell::new((0, IdentityCell::default()));
    }
    CELL.with(|cell| {
        let mut cell = cell.borrow_mut();
        let epoch = keyring_store::memory_epoch();
        if cell.0 != epoch {
            *cell = (epoch, IdentityCell::default());
        }
        f(&mut cell.1)
    })
}

/// The identity of the workspace of this process, read once; none in the launcher. A keyring
/// read that fails is an error (not held, read again next time): a caller that wants the
/// identity must not go on as if the device had none (R-2163).
fn held_identity() -> Result<Option<Arc<HeldIdentity>>, AppError> {
    held_identity_with(keyring_read)
}

fn keyring_read(key: &str) -> Result<Option<String>, AppError> {
    keyring_store::blocking(|| keyring_store::try_get(key))
}

fn held_identity_with(
    read: impl Fn(&str) -> Result<Option<String>, AppError>,
) -> Result<Option<Arc<HeldIdentity>>, AppError> {
    let Ok(prefix) = keyring_prefix() else {
        return Ok(None);
    };
    let (generation, held) = with_cell(|cell| (cell.generation, cell.held.clone()));
    if let Some(held) = held.filter(|held| held.prefix == prefix) {
        return Ok(Some(held));
    }
    // No lock across the keyring: it may take its time, and the cell only guards itself.
    let entry = |name: &str| read(&format!("{prefix}{name}"));
    let read_all = || -> Result<Arc<HeldIdentity>, AppError> {
        Ok(Arc::new(HeldIdentity {
            prefix: prefix.clone(),
            key: entry(KEYRING_KEY)?.map(Zeroizing::new),
            cert: entry(KEYRING_CERT)?,
            ca: entry(KEYRING_CA)?,
        }))
    };
    match read_all() {
        Ok(held) => {
            with_cell(|cell| {
                if cell.generation == generation {
                    cell.held = Some(Arc::clone(&held));
                }
            });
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
fn shown_identity() -> Option<Arc<HeldIdentity>> {
    held_identity().ok().flatten()
}

/// Drop the held identity and the cached http client (it bakes in the trust anchor), so the
/// next use reads what the keyring holds now: after enrolling, renewing and resetting.
pub(crate) fn reload_identity() {
    with_cell(|cell| {
        cell.generation += 1;
        cell.held = None;
    });
    crate::http_client::invalidate_client_cache();
}

/// Delete the identity entry `entry` of the workspace of this process, best effort;
/// the launcher has none to delete.
fn forget(entry: &str) {
    if let Ok(key) = keyring_key(entry) {
        let _ = keyring_store::delete(&key);
    }
}

/// Persist a renewed identity: key + fullchain + pinned CA chain. On renew the
/// key is unchanged (the cert is re-issued for the same key, see `renew`), so a
/// partial write can never produce a key/cert mismatch — the keyring's lack of
/// an atomic multi-entry swap is thereby moot. A new enrollment brings a new key
/// and goes through `replace_identity` instead.
fn store_identity(key_pem: &str, issued: &IssuedIdentity) -> Result<(), AppError> {
    let prefix = keyring_prefix()?;
    keyring_store::set(&format!("{prefix}{KEYRING_KEY}"), key_pem)?;
    keyring_store::set(&format!("{prefix}{KEYRING_CERT}"), &issued.fullchain)?;
    keyring_store::set(&format!("{prefix}{KEYRING_CA}"), &issued.chain)?;
    // The held identity and the cached http client (it bakes in the previous trust anchor) go,
    // so the next build_client picks up the newly enrolled identity (5.1).
    reload_identity();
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
pub(crate) fn load_identity() -> Result<Option<(Zeroizing<String>, String, String)>, AppError> {
    Ok(held_identity()?
        .and_then(|held| Some((held.key.clone()?, held.cert.clone()?, held.ca.clone()?))))
}

/// Whether the workspace of this process has an enrolled mTLS identity (key +
/// cert present); the launcher never has one. An error when the keyring read fails: then
/// no one can tell, and a request must not go without the identity (R-2163).
pub fn is_enrolled() -> Result<bool, AppError> {
    Ok(held_identity()?.is_some_and(|held| held.key.is_some() && held.cert.is_some()))
}

/// Whether the keyring holds an entry of the identity behind `prefix`, the keyring
/// prefix of a workspace this process does not serve: for the launcher, before the
/// URL of a workspace names another server. Not the leaf a reset remembers
/// (`enroll|replaces`): without an identity, a purge asks no server. A keyring
/// that does not answer is an error, as then no one can tell.
pub fn holds_identity(prefix: &str) -> Result<bool, AppError> {
    for entry in [KEYRING_KEY, KEYRING_CERT, KEYRING_CA] {
        if keyring_store::try_get(&format!("{prefix}{entry}"))?.is_some() {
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
pub fn pinned_ca_fingerprint() -> Result<Option<String>, AppError> {
    pinned_ca_fingerprint_with(keyring_read)
}

fn pinned_ca_fingerprint_with(
    read: impl Fn(&str) -> Result<Option<String>, AppError>,
) -> Result<Option<String>, AppError> {
    let held = held_identity_with(read)?;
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
fn leaf_fingerprint() -> Result<Option<String>, AppError> {
    let cert = match held_identity() {
        Ok(held) => held.and_then(|held| held.cert.clone()),
        Err(AppError::KeyringDamaged(_)) => {
            unless_damaged(keyring_read(&keyring_key(KEYRING_CERT)?))?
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
fn leaf_unreadable() -> Result<bool, AppError> {
    let Ok(key) = keyring_key(KEYRING_CERT) else {
        return Ok(false);
    };
    match keyring_read(&key) {
        Err(AppError::KeyringDamaged(_)) => Ok(true),
        read => Ok(read?.is_some()),
    }
}

/// What an enrollment that failed after it took the place of an unreadable leaf adds to its error.
pub const OLD_LEAF_UNREADABLE: &str = "the old certificate of this device could not be read and \
     stays valid at the server until an administrator revokes it";

/// Whether the held identity has a damaged entry or a leaf that is no certificate. A keyring
/// that fails to answer stays an error.
fn identity_unusable() -> Result<bool, AppError> {
    match held_identity() {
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
    if !identity_unusable()? {
        return crate::http_client::build_client(ctx, server_url, allow_self_signed);
    }
    match keyring_read(&keyring_key(KEYRING_CA)?)? {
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
fn replaces_unreadable(replaces: Option<&str>) -> Result<bool, AppError> {
    if replaces.is_some() {
        return Ok(false);
    }
    let remembered = keyring_read(&keyring_key(KEYRING_REPLACES)?);
    Ok(matches!(remembered, Err(AppError::KeyringDamaged(_))) || leaf_unreadable()?)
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
pub(crate) fn held_leaf_expired_at(now: i64) -> bool {
    shown_identity()
        .and_then(|held| held.key.as_ref().and(held.cert.clone()))
        .is_some_and(|cert| leaf_expired_at(&cert, now))
}

/// Name and expiry of this device's enrolled certificate for the settings.
/// `None` without key or cert (the rule of `is_enrolled`); an error when the
/// stored cert does not parse or has no CN.
pub fn device_identity() -> Result<Option<DeviceIdentity>, AppError> {
    let Some(held) = held_identity()? else {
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
fn pending_replaces(kind: EnrollmentKind) -> Result<Option<String>, AppError> {
    let Ok(key) = keyring_key(KEYRING_REPLACES) else {
        return Ok(None);
    };
    let leaf = leaf_fingerprint()?;
    let remembered = unless_damaged(keyring_read(&key))?;
    Ok(replaces_for(kind, leaf, remembered))
}

/// Once the new identity is stored, the remembered leaf has been named and is done
/// with; after a failed store it stays for the next enrollment.
fn settle_replaces(stored: &Result<(), AppError>) {
    if stored.is_ok() {
        forget(KEYRING_REPLACES);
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
pub async fn reset_identity(server_url: &str) -> Result<ResetOutcome, AppError> {
    let fingerprint = off_worker(leaf_fingerprint).await??;
    let unreadable = fingerprint.is_none() && off_worker(leaf_unreadable).await??;
    let outcome = reset_with(
        fingerprint,
        || revoke_on_server(server_url),
        || async { off_worker(clear_identity).await? },
        |fingerprint| async move {
            off_worker(move || keyring_store::set(&keyring_key(KEYRING_REPLACES)?, &fingerprint))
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
/// Service, an open unlock prompt) would otherwise hold an async worker of the runtime. Tests
/// run it in place, because their in-memory keyring and workspace are per thread.
async fn off_worker<T, W>(work: W) -> Result<T, AppError>
where
    T: Send + 'static,
    W: FnOnce() -> T + Send + 'static,
{
    #[cfg(test)]
    return Ok(work());
    #[cfg(not(test))]
    on_blocking_thread(work).await
}

/// The path of `off_worker` outside tests, apart so a test can run it with work that needs no
/// per-thread fake.
async fn on_blocking_thread<T, W>(work: W) -> Result<T, AppError>
where
    T: Send + 'static,
    W: FnOnce() -> T + Send + 'static,
{
    tauri::async_runtime::spawn_blocking(work)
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
async fn revoke_on_server(server_url: &str) -> Result<bool, AppError> {
    // Only over https, on loopback too: over plain http anyone on the path, or any
    // program of this machine on that port, could answer "revoked" without the CA
    // pin, and the leaf would not be remembered. The reset is then LocalOnly.
    crate::validation::validate_https_url(server_url)?;
    let client = enrolled_client()?;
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
pub fn clear_identity() -> Result<(), AppError> {
    clear_identity_with(keyring_store::delete)
}

/// [`clear_identity`] with the keyring delete as a parameter, so a test can make it fail.
/// Every entry is tried and the first failure returned: one that fails leaves no other
/// behind. The probe entry goes too: a run that ended inside [`probe_keyring`] left it. The
/// launcher has none to delete.
fn clear_identity_with(delete: impl Fn(&str) -> Result<(), AppError>) -> Result<(), AppError> {
    let mut deleted = Ok(());
    for entry in [KEYRING_KEY, KEYRING_CERT, KEYRING_CA, KEYRING_PROBE] {
        if let Ok(key) = keyring_key(entry) {
            let result = delete(&key);
            if deleted.is_ok() {
                deleted = result;
            }
        }
    }
    // Drop the held identity and the cached mTLS client so the next build_client falls back to
    // the non-enrolled path (5.1).
    reload_identity();
    deleted
}

/// Forget every identity entry of the workspace of this process, the leaf it
/// remembers for its next enrollment (`enroll|replaces`) and a leftover probe
/// entry too: for the purge of the workspace (R-0431), after which no
/// enrollment of it follows. Unlike
/// `clear_identity`, a delete that fails stops the purge at once, while
/// the workspace is still there to delete again; the launcher has no entries.
pub fn purge_identity() -> Result<(), AppError> {
    for entry in [
        KEYRING_CERT,
        KEYRING_KEY,
        KEYRING_CA,
        KEYRING_REPLACES,
        KEYRING_PROBE,
    ] {
        keyring_store::delete(&keyring_key(entry)?)?;
    }
    reload_identity();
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
    let prefix = keyring_prefix()?;
    let probed = prefix.clone();
    off_worker(move || probe_keyring(&probed)).await??;
    let key_and_csr = generate_key_and_csr("adminhelper-enrollment")?;
    let replaces = pending_replaces(EnrollmentKind::Device)?;
    let unreadable = replaces_unreadable(replaces.as_deref())?;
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
    let stored = off_worker(move || {
        replace_identity(
            &key_pem,
            &issued,
            |entry| keyring_store::delete(&format!("{prefix}{entry}")),
            |entry, value| keyring_store::set(&format!("{prefix}{entry}"), value),
        )
    })
    .await
    .and_then(|stored| stored);
    // Even a failed replace may have deleted the old entries: drop the held identity and the
    // cached client either way, so the next build_client sees what is there (5.1).
    reload_identity();
    settle_replaces(&stored);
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

/// Write an entry of chain length under `prefix`, read it back and delete it: a keyring
/// that cannot hold the identity fails here, before a one-time token is spent (R-2039).
fn probe_keyring(prefix: &str) -> Result<(), AppError> {
    let key = format!("{prefix}{KEYRING_PROBE}");
    let value = "p".repeat(PROBE_LEN);
    keyring_store::set(&key, &value)?;
    let read = keyring_store::try_get(&key);
    let deleted = keyring_store::delete(&key);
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
async fn renew(server_url: &str) -> Result<(), AppError> {
    renew_with(enrolled_client()?, server_url).await
}

/// [`renew`] over `client`, which a test points at its own listener.
async fn renew_with(client: reqwest::Client, server_url: &str) -> Result<(), AppError> {
    // Reuse the existing private key (see `csr_for_existing_key`): the keyring
    // cannot atomically swap a key+cert pair, so keeping the key stable means
    // every crash state stays consistent — the cert always matches the key.
    let (key_pem, _, _) = load_identity()?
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
    off_worker(move || store_identity(&key_pem, &issued)).await?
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
pub async fn maybe_renew(server_url: &str) -> Result<Option<Renewal>, AppError> {
    maybe_renew_with(server_url, RENEW_BUDGET, fetch_trust_generation, renew).await
}

/// How long [`maybe_renew`] may take in all, the wait for [`RENEWING`] included. The HTTP
/// timeouts bound each connect and each read, not a server that answers slowly, and the
/// sign-in waits for the check (R-1216). Cut off inside `renew`, the issuer may have signed a
/// cert the desktop does not store; the held one stays valid.
const RENEW_BUDGET: std::time::Duration = std::time::Duration::from_secs(30);

/// [`maybe_renew`] with the budget, the trust query and the renewal as parameters, for the
/// tests.
async fn maybe_renew_with<'a, Q, QFut, R, RFut>(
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
        renew_if_due_locked(server_url, query_trust, renew_identity),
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
    let Some((_, cert_pem, ca_pem)) = load_identity()? else {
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
    let renewed =
        load_identity().and_then(|held| held.map(|(_, _, ca)| trust_generation(&ca)).transpose());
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
async fn fetch_trust_generation(server_url: &str) -> Result<Option<String>, AppError> {
    trust_generation_at(&enrolled_client()?, server_url).await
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
/// the server. Loads the identity from the keyring (no AppHandle needed).
pub fn enrolled_client() -> Result<reqwest::Client, AppError> {
    let (key_pem, cert_pem, ca_pem) = load_identity()?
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
    let replaces = pending_replaces(EnrollmentKind::Browser)?;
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
mod tests {
    use super::*;
    use crate::workspace::{self, Workspace, WorkspaceId};
    use std::sync::atomic::{AtomicUsize, Ordering};

    #[test]
    fn generate_key_and_csr_yields_ec_key_and_csr_pem() {
        let a = generate_key_and_csr("user-01").unwrap();
        assert!(
            a.key_pem.contains("PRIVATE KEY"),
            "kein Key-PEM: {}",
            a.key_pem.as_str()
        );
        assert!(
            a.csr_pem.contains("CERTIFICATE REQUEST"),
            "kein CSR-PEM: {}",
            a.csr_pem
        );
    }

    #[test]
    fn the_renew_proof_verifies_with_the_kept_key_over_prefix_and_csr() {
        use base64::Engine;
        use ring::signature::{UnparsedPublicKey, ECDSA_P256_SHA256_ASN1};
        use rustls::pki_types::CertificateSigningRequestDer;

        let a = generate_key_and_csr("user-01").unwrap();
        let csr_pem = csr_for_existing_key(&a.key_pem, "renew").unwrap();
        let proof = renew_proof(&a.key_pem, &csr_pem).unwrap();
        let signature = base64::engine::general_purpose::STANDARD
            .decode(&proof)
            .unwrap();
        let csr = CertificateSigningRequestDer::from_pem_slice(csr_pem.as_bytes()).unwrap();
        let public = rcgen::KeyPair::from_pem(&a.key_pem)
            .unwrap()
            .public_key_raw()
            .to_vec();
        let key = UnparsedPublicKey::new(&ECDSA_P256_SHA256_ASN1, public);
        let message = [RENEW_PROOF_PREFIX, csr.as_ref()].concat();
        assert!(key.verify(&message, &signature).is_ok());
        // Bound to this CSR and to this key.
        assert!(key.verify(csr.as_ref(), &signature).is_err());
        let other = generate_key_and_csr("user-01").unwrap();
        let other_proof = renew_proof(&other.key_pem, &csr_pem).unwrap();
        let other_signature = base64::engine::general_purpose::STANDARD
            .decode(&other_proof)
            .unwrap();
        assert!(key.verify(&message, &other_signature).is_err());
    }

    // The vector the issuer checks too (apps/ca-issuer/tests/test_renew_proof_vector.py): a
    // RENEW_PROOF_PREFIX that drifts from the issuer's fails here instead of every renew with a
    // 403 (R-1812).
    #[test]
    fn the_shared_renew_proof_vector_verifies_with_our_prefix() {
        use base64::Engine;
        use ring::signature::{UnparsedPublicKey, ECDSA_P256_SHA256_ASN1};
        use rustls::pki_types::CertificateSigningRequestDer;

        let vector: serde_json::Value = serde_json::from_str(include_str!(
            "../../../ca-issuer/tests/fixtures/renew_proof_vector.json"
        ))
        .unwrap();
        let field = |name: &str| vector[name].as_str().unwrap().replace("\r\n", "\n");
        let cert_pem = field("cert");
        let pem = x509_parser::pem::Pem::read(std::io::Cursor::new(cert_pem.as_bytes()))
            .unwrap()
            .0;
        let (_, cert) = x509_parser::parse_x509_certificate(&pem.contents).unwrap();
        let public = cert.public_key().subject_public_key.data.to_vec();
        let csr_pem = field("csr");
        let csr = CertificateSigningRequestDer::from_pem_slice(csr_pem.as_bytes()).unwrap();
        let signature = base64::engine::general_purpose::STANDARD
            .decode(field("proof"))
            .unwrap();
        let key = UnparsedPublicKey::new(&ECDSA_P256_SHA256_ASN1, public);
        let message = [RENEW_PROOF_PREFIX, csr.as_ref()].concat();
        assert!(key.verify(&message, &signature).is_ok());
    }

    #[test]
    fn each_keypair_is_fresh() {
        // No two on-device keys may be identical.
        let a = generate_key_and_csr("x").unwrap();
        let b = generate_key_and_csr("x").unwrap();
        assert_ne!(a.key_pem, b.key_pem);
    }

    #[test]
    fn renew_reuses_the_existing_key() {
        // F5: renewal must NOT mint a new key — the CSR it submits must carry the
        // SAME public key as the stored key, so a crash during the keyring write
        // can never leave a new key paired with the old cert (mismatch → lockout).
        use x509_parser::prelude::FromDer;

        let original = generate_key_and_csr("device").unwrap();
        let want_spki = rcgen::PublicKeyData::subject_public_key_info(
            &rcgen::KeyPair::from_pem(&original.key_pem).unwrap(),
        );

        let csr_pem = csr_for_existing_key(&original.key_pem, "renew").unwrap();
        let (pem, _) =
            x509_parser::pem::Pem::read(std::io::Cursor::new(csr_pem.as_bytes())).unwrap();
        let (_, csr) =
            x509_parser::certification_request::X509CertificationRequest::from_der(&pem.contents)
                .unwrap();
        let got_spki = csr.certification_request_info.subject_pki.raw;

        assert_eq!(
            got_spki,
            want_spki.as_slice(),
            "Renew muss den vorhandenen Schlüssel wiederverwenden, nicht neu erzeugen"
        );
    }

    /// A keyring double for `replace_identity`: the entries plus a budget of
    /// calls after which every call fails — a crash between two writes.
    struct FakeKeyring {
        entries: std::collections::HashMap<String, String>,
        budget: usize,
    }

    impl FakeKeyring {
        fn with(entries: &[(&str, &str)], budget: usize) -> std::cell::RefCell<Self> {
            std::cell::RefCell::new(Self {
                entries: entries
                    .iter()
                    .map(|(k, v)| (k.to_string(), v.to_string()))
                    .collect(),
                budget,
            })
        }

        fn spend(&mut self) -> Result<(), AppError> {
            if self.budget == 0 {
                return Err(AppError::Keyring("simulated crash".to_string()));
            }
            self.budget -= 1;
            Ok(())
        }
    }

    const OLD: [(&str, &str); 3] = [
        (KEYRING_KEY, "old-key"),
        (KEYRING_CERT, "old-cert"),
        (KEYRING_CA, "old-ca"),
    ];

    fn replace_on(store: &std::cell::RefCell<FakeKeyring>) -> Result<(), AppError> {
        let issued = IssuedIdentity {
            fullchain: "new-cert".to_string(),
            chain: "new-ca".to_string(),
        };
        replace_identity(
            "new-key",
            &issued,
            |k| {
                let mut s = store.borrow_mut();
                s.spend()?;
                // A missing entry is success, as in keyring_store::delete.
                s.entries.remove(k);
                Ok(())
            },
            |k, v| {
                let mut s = store.borrow_mut();
                s.spend()?;
                s.entries.insert(k.to_string(), v.to_string());
                Ok(())
            },
        )
    }

    #[test]
    fn replace_identity_never_pairs_a_new_key_with_the_old_cert() {
        // R-0220: whatever call the crash hits, the keyring holds the old identity,
        // no identity, or the new one — never a key of one identity next to the
        // cert of the other, which locks the device out under enforced mTLS, and
        // never key and cert (is_enrolled) without the CA chain load_identity needs.
        for budget in 0..=6 {
            let store = FakeKeyring::with(&OLD, budget);
            let result = replace_on(&store);
            let s = store.borrow();
            let key = s.entries.get(KEYRING_KEY).map(String::as_str);
            let cert = s.entries.get(KEYRING_CERT).map(String::as_str);
            let ca = s.entries.get(KEYRING_CA).map(String::as_str);
            if (1..=5).contains(&budget) {
                // The first delete went through and the new identity is not complete.
                assert!(
                    key.is_none() || cert.is_none(),
                    "budget {budget}: an identity is left, key {key:?}, cert {cert:?}"
                );
            }
            if let (Some(key), Some(cert)) = (key, cert) {
                let identity = cert.split('-').next();
                assert_eq!(
                    key.split('-').next(),
                    identity,
                    "budget {budget}: key {key} next to cert {cert}"
                );
                assert_eq!(
                    ca.and_then(|ca| ca.split('-').next()),
                    identity,
                    "budget {budget}: cert {cert} next to CA {ca:?}"
                );
            }
            assert_eq!(result.is_ok(), budget >= 6, "budget {budget}");
        }
    }

    #[test]
    fn replace_identity_writes_nothing_when_a_delete_fails() {
        // Only the delete fails here and every write would go through: a failed
        // delete has to stop the replace before the first write, whichever entry
        // it hits — else the old cert could stay next to the new key.
        let issued = IssuedIdentity {
            fullchain: "new-cert".to_string(),
            chain: "new-ca".to_string(),
        };
        for failing in [KEYRING_CERT, KEYRING_KEY, KEYRING_CA] {
            let mut writes: Vec<String> = Vec::new();
            let result = replace_identity(
                "new-key",
                &issued,
                |k| {
                    if k == failing {
                        Err(AppError::Keyring("delete failed".to_string()))
                    } else {
                        Ok(())
                    }
                },
                |k, _| {
                    writes.push(k.to_string());
                    Ok(())
                },
            );
            assert!(result.is_err(), "{failing}: the replace went on");
            assert!(writes.is_empty(), "{failing}: wrote {writes:?}");
        }
    }

    #[test]
    fn replace_identity_without_an_old_identity_stores_the_new_one() {
        let store = FakeKeyring::with(&[], 6);
        replace_on(&store).unwrap();
        let s = store.borrow();
        assert_eq!(
            s.entries.get(KEYRING_KEY).map(String::as_str),
            Some("new-key")
        );
        assert_eq!(
            s.entries.get(KEYRING_CERT).map(String::as_str),
            Some("new-cert")
        );
        assert_eq!(
            s.entries.get(KEYRING_CA).map(String::as_str),
            Some("new-ca")
        );
    }

    // ── R-0224: replaces and the reset ─────────────────────────────────────

    #[test]
    fn the_enroll_body_names_the_replaced_certificate_only_when_there_is_one() {
        let with = serde_json::to_value(EnrollRequest {
            token: "t",
            csr: "c",
            replaces: Some("ab12"),
        })
        .unwrap();
        assert_eq!(with["replaces"], "ab12");
        let without = serde_json::to_value(EnrollRequest {
            token: "t",
            csr: "c",
            replaces: None,
        })
        .unwrap();
        assert!(without.get("replaces").is_none(), "{without}");
    }

    #[test]
    fn an_enrollment_replaces_the_held_leaf_before_a_remembered_one() {
        let held = Some("held".to_string());
        let remembered = Some("remembered".to_string());
        let device = EnrollmentKind::Device;
        assert_eq!(replaces_for(device, held.clone(), remembered.clone()), held);
        assert_eq!(replaces_for(device, None, remembered.clone()), remembered);
        assert_eq!(replaces_for(device, None, None), None);
    }

    #[test]
    fn a_browser_export_replaces_nothing_even_while_the_desktop_holds_a_leaf() {
        let held = Some("desktop-leaf".to_string());
        let remembered = Some("remembered".to_string());
        assert_eq!(
            replaces_for(EnrollmentKind::Browser, held, remembered),
            None
        );
    }

    #[test]
    fn the_server_answer_counts_as_revoked_when_done_or_already_refused() {
        assert!(revoked_by(204, ""));
        assert!(revoked_by(
            403,
            r#"{"detail":"ERR_CERT_REVOKED: no longer valid","code":"ERR_CERT_REVOKED"}"#
        ));
        // Only the field `code` counts, not the code somewhere in the text.
        assert!(!revoked_by(
            403,
            r#"{"detail":"server ERR_CERT_REVOKED","code":"ERR_CERT_USER_MISMATCH"}"#
        ));
        // A server without `code` (before R-0664) names it as prefix of `detail`.
        assert!(revoked_by(
            403,
            r#"{"detail":"ERR_CERT_REVOKED: no longer valid"}"#
        ));
        assert!(!revoked_by(
            403,
            r#"{"detail":"Kein gültiges Client-Zertifikat"}"#
        ));
        assert!(!revoked_by(409, "no device"));
        assert!(!revoked_by(502, ""));
    }

    #[tokio::test]
    async fn on_blocking_thread_returns_the_value_from_another_thread() {
        let caller = std::thread::current().id();
        let (value, worker) = on_blocking_thread(|| (7, std::thread::current().id()))
            .await
            .unwrap();
        assert_eq!(value, 7);
        assert_ne!(worker, caller);
    }

    #[tokio::test]
    async fn on_blocking_thread_turns_a_panic_into_an_error() {
        let err = on_blocking_thread(|| -> u8 { panic!("keyring gone") })
            .await
            .unwrap_err();
        assert!(matches!(err, AppError::Io(_)), "{err:?}");
        assert!(err.to_string().contains("did not finish"), "{err}");
    }

    #[tokio::test]
    async fn a_reset_revokes_at_the_server_before_it_deletes_here() {
        let calls = std::cell::RefCell::new(Vec::new());
        let outcome = reset_with(
            Some("fp".to_string()),
            || async {
                calls.borrow_mut().push("revoke");
                Ok(true)
            },
            || async {
                calls.borrow_mut().push("clear");
                Ok(())
            },
            |_| async {
                calls.borrow_mut().push("remember");
                Ok(())
            },
        )
        .await
        .unwrap();
        assert_eq!(outcome, ResetOutcome::Revoked);
        assert_eq!(*calls.borrow(), vec!["revoke", "clear"]);
    }

    #[tokio::test]
    async fn a_reset_the_server_did_not_take_deletes_and_remembers_the_leaf() {
        for answer in [
            Ok(false),
            Err(AppError::Connection("unreachable".to_string())),
        ] {
            let calls = std::cell::RefCell::new(Vec::new());
            let remembered = std::cell::RefCell::new(None);
            let outcome = reset_with(
                Some("fp".to_string()),
                || async { answer },
                || async {
                    calls.borrow_mut().push("clear");
                    Ok(())
                },
                |fp: String| async {
                    calls.borrow_mut().push("remember");
                    *remembered.borrow_mut() = Some(fp);
                    Ok(())
                },
            )
            .await
            .unwrap();
            assert_eq!(outcome, ResetOutcome::LocalOnly);
            assert_eq!(*calls.borrow(), vec!["remember", "clear"]);
            assert_eq!(remembered.borrow().as_deref(), Some("fp"));
        }
    }

    #[tokio::test]
    async fn a_reset_that_cannot_remember_the_leaf_deletes_nothing() {
        let cleared = std::cell::Cell::new(false);
        let err = reset_with(
            Some("fp".to_string()),
            || async { Ok(false) },
            || async {
                cleared.set(true);
                Ok(())
            },
            |_| async { Err(AppError::Keyring("full".to_string())) },
        )
        .await
        .unwrap_err();
        assert_eq!(err.code(), "ERR_KEYRING");
        let said = err.to_string();
        assert!(
            said.contains("not deleted") && said.contains("full"),
            "{said}"
        );
        assert!(!cleared.get(), "the identity went without a trace");
    }

    #[tokio::test]
    async fn a_reset_without_an_identity_asks_no_server() {
        let calls = std::cell::RefCell::new(Vec::new());
        let outcome = reset_with(
            None,
            || async {
                calls.borrow_mut().push("revoke");
                Ok(true)
            },
            || async {
                calls.borrow_mut().push("clear");
                Ok(())
            },
            |_| async {
                calls.borrow_mut().push("remember");
                Ok(())
            },
        )
        .await
        .unwrap();
        assert_eq!(outcome, ResetOutcome::NotEnrolled);
        assert_eq!(*calls.borrow(), vec!["clear"]);
    }

    // R-0871: a delete that fails is no reset; the error says whether the server revoked it.
    #[tokio::test]
    async fn a_reset_whose_delete_fails_is_an_error() {
        for (answer, said) in [
            (Ok(true), "the server revoked it, but deleting it"),
            (Ok(false), "deleting it on this device failed"),
        ] {
            let result = reset_with(
                Some("fp".to_string()),
                || async { answer },
                || async { Err(AppError::Keyring("locked".to_string())) },
                |_| async { Ok(()) },
            )
            .await;
            let err = result
                .expect_err("a failed delete reported success")
                .to_string();
            assert!(err.contains(said) && err.contains("locked"), "{err}");
        }
        let result = reset_with(
            None,
            || async { Ok(true) },
            || async { Err(AppError::Keyring("locked".to_string())) },
            |_| async { Ok(()) },
        )
        .await;
        assert!(result.is_err());
    }

    #[test]
    fn the_reset_outcome_reaches_the_ui_in_camel_case() {
        assert_eq!(
            serde_json::to_value(ResetOutcome::LocalOnly).unwrap(),
            "localOnly"
        );
        assert_eq!(
            serde_json::to_value(ResetOutcome::NotEnrolled).unwrap(),
            "notEnrolled"
        );
        assert_eq!(
            serde_json::to_value(ResetOutcome::Unreadable).unwrap(),
            "unreadable"
        );
        assert_eq!(
            serde_json::to_value(ResetOutcome::Revoked).unwrap(),
            "revoked"
        );
    }

    #[test]
    fn ca_fingerprint_is_the_first_chain_cert() {
        use rcgen::{CertificateParams, KeyPair, PKCS_ECDSA_P256_SHA256};

        // The helper takes the FIRST cert of a chain: the leaf of a fullchain
        // (`leaf_fingerprint`); the pinned CA is the root, see the test below.
        let make = || {
            let key = KeyPair::generate_for(&PKCS_ECDSA_P256_SHA256).unwrap();
            CertificateParams::new(vec![])
                .unwrap()
                .self_signed(&key)
                .unwrap()
        };
        let inter = make();
        let root = make();
        let chain = format!("{}{}", inter.pem(), root.pem());

        let got = ca_fingerprint_of_chain(&chain).unwrap();
        assert_eq!(got, crate::tofu::fingerprint(inter.der()));
        assert_ne!(got, crate::tofu::fingerprint(root.der()));
        assert_eq!(ca_fingerprint_of_chain("kein pem"), None);
    }

    #[test]
    fn pinned_ca_fingerprint_is_the_root() {
        use rcgen::{CertificateParams, KeyPair, PKCS_ECDSA_P256_SHA256};

        let make = || {
            let key = KeyPair::generate_for(&PKCS_ECDSA_P256_SHA256).unwrap();
            CertificateParams::new(vec![])
                .unwrap()
                .self_signed(&key)
                .unwrap()
        };
        let inter = make();
        let root = make();

        let got = root_fingerprint_of_chain(&format!("{}{}", inter.pem(), root.pem())).unwrap();
        assert_eq!(got, crate::tofu::fingerprint(root.der()));
        assert_ne!(got, crate::tofu::fingerprint(inter.der()));
        assert_eq!(
            root_fingerprint_of_chain(&root.pem()),
            Some(crate::tofu::fingerprint(root.der()))
        );
        assert_eq!(root_fingerprint_of_chain("kein pem"), None);
    }

    #[test]
    fn enroll_endpoint_swaps_port_and_path() {
        assert_eq!(
            enroll_endpoint("https://srm.example:443/api", 8444).unwrap(),
            "https://srm.example:8444/enroll"
        );
        assert_eq!(
            enroll_endpoint("https://srm.example", 8444).unwrap(),
            "https://srm.example:8444/enroll"
        );
    }

    #[test]
    fn decoupled_enroll_targets_the_default_enroll_plane() {
        // ADR 0003: the token-direct flow has no server grant, so it must derive
        // the enroll plane from the default port — the certless :8444 /enroll.
        assert_eq!(DEFAULT_ENROLL_PORT, 8444);
        assert_eq!(
            enroll_endpoint("https://srm.example", DEFAULT_ENROLL_PORT).unwrap(),
            "https://srm.example:8444/enroll"
        );
    }

    #[test]
    fn neither_grant_nor_request_shows_its_token_in_debug_output() {
        let grant: EnrollGrant = serde_json::from_str(
            r#"{"token":"grant-secret","subjectId":"admin","scope":"access","enrollPort":8444}"#,
        )
        .unwrap();
        let shown = format!("{grant:?}");
        assert!(!shown.contains("grant-secret"), "{shown}");
        assert!(shown.contains("admin"), "{shown}");

        let request = EnrollRequest {
            token: "request-secret",
            csr: "CSR",
            replaces: None,
        };
        let shown = format!("{request:?}");
        assert!(!shown.contains("request-secret"), "{shown}");
        assert!(shown.contains("CSR"), "{shown}");
    }

    #[test]
    fn enroll_grant_deserializes_server_response() {
        let grant: EnrollGrant = serde_json::from_str(
            r#"{"token":"t","subjectId":"admin","scope":"access","enrollPort":8444}"#,
        )
        .unwrap();
        assert_eq!(grant.subject_id, "admin");
        assert_eq!(grant.scope, "access");
        assert_eq!(grant.enroll_port, 8444);
    }

    /// Answer one request on a fresh loopback port with `response`; the handle yields the
    /// request head.
    async fn answer_once(response: String) -> (String, tokio::task::JoinHandle<String>) {
        use tokio::io::{AsyncReadExt, AsyncWriteExt};

        let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
        let url = format!("http://127.0.0.1:{}", listener.local_addr().unwrap().port());
        let request = tokio::spawn(async move {
            let (mut tcp, _) = listener.accept().await.unwrap();
            let mut head = Vec::new();
            let mut buf = [0u8; 1024];
            while !head.windows(4).any(|w| w == b"\r\n\r\n") {
                let n = tcp.read(&mut buf).await.unwrap();
                if n == 0 {
                    break;
                }
                head.extend_from_slice(&buf[..n]);
            }
            tcp.write_all(response.as_bytes()).await.unwrap();
            let _ = tcp.shutdown().await;
            String::from_utf8_lossy(&head).into_owned()
        });
        (url, request)
    }

    #[tokio::test]
    async fn the_browser_grant_is_minted_on_the_session_server_with_its_token() {
        let grant = r#"{"token":"t","subjectId":"ops-admin","scope":"access","enrollPort":8444}"#;
        let (server, request) = answer_once(format!(
            "HTTP/1.1 200 OK\r\ncontent-length: {}\r\nconnection: close\r\n\r\n{grant}",
            grant.len()
        ))
        .await;
        let session = SessionState::default();
        session
            .set(
                server.clone(),
                "access-1".to_string(),
                "refresh-1".to_string(),
                "ops-admin".to_string(),
                true,
            )
            .await;

        let (minted, minted_for) = mint_token(&AppContext::blank(), &session).await.unwrap();

        let request = request.await.unwrap();
        assert!(
            request.starts_with("POST /api/enrollment/token?browser=true HTTP/1.1\r\n"),
            "{request}"
        );
        assert!(
            request
                .lines()
                .any(|line| line.eq_ignore_ascii_case("authorization: Bearer access-1")),
            "{request}"
        );
        assert_eq!(minted.subject_id, "ops-admin");
        // The certificate is enrolled where the grant was minted, with the certificate
        // choice of that sign-in.
        assert_eq!(minted_for.server_url, server);
        assert!(minted_for.allow_self_signed);
    }

    fn json_response(status: &str, body: &str) -> String {
        format!(
            "HTTP/1.1 {status}\r\ncontent-type: application/json\r\ncontent-length: {}\r\nconnection: close\r\n\r\n{body}",
            body.len()
        )
    }

    #[tokio::test]
    async fn redeem_posts_json_to_the_endpoint_and_returns_the_issued_chains() {
        let (url, request) = answer_once(json_response(
            "200 OK",
            r#"{"fullchain":"LEAF+ACCESS","chain":"ACCESS+ROOT"}"#,
        ))
        .await;
        let issued = redeem(
            &AppContext::blank(),
            &format!("{url}/enroll"),
            "tok-1",
            "CSR-PEM",
            Some("ab:cd"),
            &url,
            false,
        )
        .await
        .unwrap();
        assert_eq!(issued.fullchain, "LEAF+ACCESS");
        assert_eq!(issued.chain, "ACCESS+ROOT");
        let head = request.await.unwrap();
        assert!(head.starts_with("POST /enroll HTTP/1.1\r\n"), "{head}");
        assert!(
            head.lines()
                .any(|l| l.eq_ignore_ascii_case("content-type: application/json")),
            "{head}"
        );
    }

    #[tokio::test]
    async fn redeem_names_the_status_of_a_refusal_and_masks_secrets_in_its_body() {
        let (url, _request) = answer_once(json_response(
            "403 Forbidden",
            r#"{"detail":"token expired","refresh":"Bearer abc.def.ghi"}"#,
        ))
        .await;
        let err = redeem(
            &AppContext::blank(),
            &format!("{url}/enroll"),
            "tok",
            "CSR",
            None,
            &url,
            false,
        )
        .await
        .unwrap_err();
        assert!(matches!(err, AppError::Validation(_)), "{err:?}");
        let message = err.to_string();
        assert!(message.contains("403"), "{message}");
        assert!(message.contains("token expired"), "{message}");
        assert!(!message.contains("abc.def.ghi"), "{message}");
    }

    #[tokio::test]
    async fn redeem_refuses_an_oversized_answer_by_its_size() {
        let body = "x".repeat(crate::http_client::MAX_AUTH_ANSWER + 1);
        let (url, _request) = answer_once(json_response("200 OK", &body)).await;

        let err = redeem(
            &AppContext::blank(),
            &format!("{url}/enroll"),
            "tok",
            "CSR",
            None,
            &url,
            false,
        )
        .await
        .unwrap_err();

        assert!(err.to_string().contains("larger than 64 KiB"), "{err}");
    }

    #[tokio::test]
    async fn an_oversized_grant_is_refused_by_its_size() {
        let body = "x".repeat(crate::http_client::MAX_AUTH_ANSWER + 1);
        let (server, _request) = answer_once(json_response("200 OK", &body)).await;
        let session = SessionState::default();
        session
            .set(
                server.clone(),
                "access-1".to_string(),
                "refresh-1".to_string(),
                "ops-admin".to_string(),
                true,
            )
            .await;

        let Err(err) = mint_token(&AppContext::blank(), &session).await else {
            panic!("an oversized grant was taken");
        };

        assert!(err.to_string().contains("larger than 64 KiB"), "{err}");
    }

    #[tokio::test]
    async fn redeem_refuses_an_answer_without_a_chain() {
        for body in [
            r#"{"fullchain":"","chain":"ACCESS+ROOT"}"#,
            r#"{"fullchain":"LEAF","chain":""}"#,
        ] {
            let (url, _request) = answer_once(json_response("200 OK", body)).await;
            let err = redeem(
                &AppContext::blank(),
                &format!("{url}/enroll"),
                "tok",
                "CSR",
                None,
                &url,
                false,
            )
            .await
            .unwrap_err();
            assert!(
                matches!(&err, AppError::Validation(m) if m.contains("Unvollständige")),
                "{body}: {err:?}"
            );
        }
    }

    #[tokio::test]
    async fn a_keyring_that_refuses_writes_spends_no_token() {
        // No memory guard: the keyring of a test build refuses every write.
        let _standard = workspace::enter(standard());
        // Nobody accepts: a request that went out would sit in the backlog when enroll_at
        // returns. The timeout only keeps such a run from waiting for an answer forever.
        let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        listener.set_nonblocking(true).unwrap();
        let url = format!("http://127.0.0.1:{}", listener.local_addr().unwrap().port());

        let outcome = tokio::time::timeout(
            std::time::Duration::from_secs(10),
            enroll_at(
                &AppContext::blank(),
                &format!("{url}/enroll"),
                &url,
                "one-time",
                false,
            ),
        )
        .await;

        let accepted = listener.accept();
        assert!(
            matches!(&accepted, Err(e) if e.kind() == std::io::ErrorKind::WouldBlock),
            "the token reached the endpoint: {accepted:?}"
        );
        let err = outcome.expect("enroll_at returned").unwrap_err();
        assert!(matches!(err, AppError::Keyring(_)), "{err:?}");
    }

    #[tokio::test]
    async fn the_keyring_probe_leaves_no_entry_and_lets_the_token_through() {
        let _keyring = keyring_store::memory();
        let _standard = workspace::enter(standard());
        let (url, request) = answer_once(json_response(
            "200 OK",
            r#"{"fullchain":"LEAF+ACCESS","chain":"ACCESS+ROOT"}"#,
        ))
        .await;

        enroll_at(
            &AppContext::blank(),
            &format!("{url}/enroll"),
            &url,
            "one-time",
            false,
        )
        .await
        .unwrap();

        assert!(request
            .await
            .unwrap()
            .starts_with("POST /enroll HTTP/1.1\r\n"));
        assert_eq!(
            keyring_store::get(KEYRING_CERT).as_deref(),
            Some("LEAF+ACCESS")
        );
        assert_eq!(keyring_store::get(KEYRING_PROBE), None);
    }

    #[test]
    fn the_probe_overwrites_a_stale_entry_and_removes_it() {
        let _keyring = keyring_store::memory();
        // The value stored under the probe key before is overwritten, read back and gone.
        keyring_store::set(KEYRING_PROBE, "stale").unwrap();
        probe_keyring("").unwrap();
        assert_eq!(keyring_store::get(KEYRING_PROBE), None);
    }

    #[tokio::test]
    async fn minting_without_a_session_is_refused_with_the_known_error() {
        let result = mint_token(&AppContext::blank(), &SessionState::default()).await;

        let message = result.err().map(|e| e.to_string());
        assert_eq!(
            message.as_deref(),
            Some("Keine aktive Sitzung — Anfrage abgelehnt")
        );
    }

    #[test]
    fn needs_renewal_decides_by_lifetime_fraction() {
        use rcgen::{date_time_ymd, CertificateParams, KeyPair, PKCS_ECDSA_P256_SHA256};

        let make = |nb, na| -> String {
            let key = KeyPair::generate_for(&PKCS_ECDSA_P256_SHA256).unwrap();
            let mut p = CertificateParams::new(vec![]).unwrap();
            p.not_before = nb;
            p.not_after = na;
            p.self_signed(&key).unwrap().pem()
        };

        let nb = date_time_ymd(2026, 1, 1);
        let na = date_time_ymd(2026, 12, 31); // ~1 year
        let cert = make(nb, na);

        // ~9 % elapsed -> not due.
        assert!(!needs_renewal(&cert, 0.5, date_time_ymd(2026, 2, 1).unix_timestamp()).unwrap());
        // ~58 % elapsed -> due.
        assert!(needs_renewal(&cert, 0.5, date_time_ymd(2026, 8, 1).unix_timestamp()).unwrap());
        // Degenerate window (not_before == not_after) -> due.
        let degen = make(nb, nb);
        assert!(needs_renewal(&degen, 0.5, nb.unix_timestamp()).unwrap());
    }

    #[test]
    fn package_pkcs12_roundtrips_ec_key_with_password() {
        use rcgen::{CertificateParams, DnType, KeyPair, PKCS_ECDSA_P256_SHA256};

        // A self-signed EC leaf — enough to exercise the PKCS12 packaging.
        let key = KeyPair::generate_for(&PKCS_ECDSA_P256_SHA256).unwrap();
        let mut p = CertificateParams::new(vec![]).unwrap();
        p.distinguished_name.push(DnType::CommonName, "user-01");
        let cert = p.self_signed(&key).unwrap();

        let der = package_pkcs12(
            &key.serialize_pem(),
            &cert.pem(),
            "s3cret-p4ssw0rd",
            "AdminHelper",
        )
        .unwrap();

        // The .p12 must round-trip: MAC valid under the password (and only it),
        // and both the cert and the (EC) key extractable.
        let pfx = p12::PFX::parse(&der).unwrap();
        assert!(pfx.verify_mac("s3cret-p4ssw0rd"));
        assert!(!pfx.verify_mac("wrong"));
        assert_eq!(pfx.cert_x509_bags("s3cret-p4ssw0rd").unwrap().len(), 1);
        assert_eq!(pfx.key_bags("s3cret-p4ssw0rd").unwrap().len(), 1);
    }

    #[test]
    fn package_pkcs12_rejects_short_password() {
        use rcgen::{CertificateParams, KeyPair, PKCS_ECDSA_P256_SHA256};

        // 3.58: the weak PKCS12 KDF makes a short export password an offline
        // brute-force target, so it is refused before packaging. Use VALID PEM so only
        // the length check can error — otherwise the test would pass vacuously (old
        // code without the check would fail on the bogus PEM with the same error kind).
        let key = KeyPair::generate_for(&PKCS_ECDSA_P256_SHA256).unwrap();
        let cert = CertificateParams::new(vec![])
            .unwrap()
            .self_signed(&key)
            .unwrap();
        let err =
            package_pkcs12(&key.serialize_pem(), &cert.pem(), "short", "AdminHelper").unwrap_err();
        assert!(matches!(err, AppError::Validation(_)));
    }

    // Real-handshake proof of the enrolled mTLS client: an in-process TLS server
    // that REQUIRES a client cert (trusting a test CA) and presents a server cert
    // under the same CA. The client built by build_mtls_client must present its
    // cert, accept the server because it chains to the pinned CA — even when the
    // hostname does not match (connect by IP, server SAN is "localhost") — and
    // reject a server cert under a foreign CA.
    mod mtls {
        use super::*;

        use rcgen::{
            BasicConstraints, CertificateParams, DnType, ExtendedKeyUsagePurpose, IsCa, KeyPair,
            PKCS_ECDSA_P256_SHA256,
        };
        use rustls::server::WebPkiClientVerifier;
        use rustls::ServerConfig;
        use tokio::net::TcpListener;

        use crate::test_tls::{get, serve_once};

        struct Ca {
            cert: rcgen::Certificate,
            params: CertificateParams,
            key: KeyPair,
        }

        // Pinned and issuing at once, so it carries the access intermediate's CN:
        // the desktop takes only a server leaf of that intermediate.
        fn make_ca() -> Ca {
            let key = KeyPair::generate_for(&PKCS_ECDSA_P256_SHA256).unwrap();
            let mut params = CertificateParams::new(vec![]).unwrap();
            params.is_ca = IsCa::Ca(BasicConstraints::Unconstrained);
            params
                .distinguished_name
                .push(DnType::CommonName, "AdminHelper Access Intermediate");
            let cert = params.self_signed(&key).unwrap();
            Ca { cert, params, key }
        }

        /// (cert_pem, key_pem) for a leaf signed by `ca`.
        fn make_leaf(
            ca: &Ca,
            cn: &str,
            sans: Vec<String>,
            eku: ExtendedKeyUsagePurpose,
        ) -> (String, String) {
            let key = KeyPair::generate_for(&PKCS_ECDSA_P256_SHA256).unwrap();
            let mut params = CertificateParams::new(sans).unwrap();
            params.distinguished_name.push(DnType::CommonName, cn);
            params.extended_key_usages.push(eku);
            let issuer = rcgen::Issuer::from_params(&ca.params, &ca.key);
            let cert = params.signed_by(&key, &issuer).unwrap();
            (cert.pem(), key.serialize_pem())
        }

        fn server_config(ca: &Ca, srv_cert_pem: &str, srv_key_pem: &str) -> Arc<ServerConfig> {
            let mut roots = RootCertStore::empty();
            roots.add(ca.cert.der().clone()).unwrap();
            let verifier = WebPkiClientVerifier::builder_with_provider(
                Arc::new(roots),
                crate::tofu::ring_provider(),
            )
            .build()
            .unwrap();
            let certs: Vec<CertificateDer<'static>> =
                CertificateDer::pem_slice_iter(srv_cert_pem.as_bytes())
                    .collect::<Result<_, _>>()
                    .unwrap();
            let key = PrivateKeyDer::from_pem_slice(srv_key_pem.as_bytes()).unwrap();
            let config = ServerConfig::builder_with_provider(crate::tofu::ring_provider())
                .with_safe_default_protocol_versions()
                .unwrap()
                .with_client_cert_verifier(verifier)
                .with_single_cert(certs, key)
                .unwrap();
            Arc::new(config)
        }

        #[tokio::test(flavor = "multi_thread", worker_threads = 2)]
        async fn presents_cert_and_pins_ca_ignoring_hostname() {
            let ca = make_ca();
            let (srv_cert, srv_key) = make_leaf(
                &ca,
                "server",
                vec!["localhost".to_string()],
                ExtendedKeyUsagePurpose::ServerAuth,
            );
            let (cli_cert, cli_key) =
                make_leaf(&ca, "user-01", vec![], ExtendedKeyUsagePurpose::ClientAuth);

            let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
            let port = listener.local_addr().unwrap().port();
            tokio::spawn(serve_once(
                listener,
                server_config(&ca, &srv_cert, &srv_key),
            ));

            let client = build_mtls_client(&cli_key, &cli_cert, &ca.cert.pem()).unwrap();
            assert_eq!(get(&client, port).await, Ok(reqwest::StatusCode::OK));
        }

        #[tokio::test(flavor = "multi_thread", worker_threads = 2)]
        async fn rejects_server_cert_under_a_foreign_ca() {
            let ca = make_ca();
            let foreign = make_ca();
            // Server cert is signed by the FOREIGN CA; the client pins OUR ca.
            let (srv_cert, srv_key) = make_leaf(
                &foreign,
                "server",
                vec!["localhost".to_string()],
                ExtendedKeyUsagePurpose::ServerAuth,
            );
            // The server still trusts OUR ca for client auth, so the client cert
            // is accepted server-side; the rejection must come from the client.
            let (cli_cert, cli_key) =
                make_leaf(&ca, "user-01", vec![], ExtendedKeyUsagePurpose::ClientAuth);

            let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
            let port = listener.local_addr().unwrap().port();
            tokio::spawn(serve_once(
                listener,
                server_config(&ca, &srv_cert, &srv_key),
            ));

            let client = build_mtls_client(&cli_key, &cli_cert, &ca.cert.pem()).unwrap();
            assert_eq!(get(&client, port).await, Err(()));
        }

        #[tokio::test(flavor = "multi_thread", worker_threads = 2)]
        async fn an_enrollment_beside_a_damaged_entry_keeps_the_pinned_ca() {
            let (ca, foreign) = (make_ca(), make_ca());
            let (cert, key) =
                make_leaf(&ca, "user-01", vec![], ExtendedKeyUsagePurpose::ClientAuth);
            for (entry, value) in [
                (KEYRING_KEY, keyring_store::DAMAGED),
                (KEYRING_CERT, keyring_store::DAMAGED),
                (KEYRING_CERT, "no PEM"),
            ] {
                for (issuer, trusted) in [(&ca, true), (&foreign, false)] {
                    let _keyring = keyring_store::memory();
                    let _standard = workspace::enter(standard());
                    keyring_store::set(KEYRING_KEY, &key).unwrap();
                    keyring_store::set(KEYRING_CERT, &cert).unwrap();
                    keyring_store::set(KEYRING_CA, &ca.cert.pem()).unwrap();
                    keyring_store::set(entry, value).unwrap();
                    reload_identity();
                    let (srv_cert, srv_key) = make_leaf(
                        issuer,
                        "server",
                        vec!["localhost".to_string()],
                        ExtendedKeyUsagePurpose::ServerAuth,
                    );
                    let config = ServerConfig::builder_with_provider(crate::tofu::ring_provider())
                        .with_safe_default_protocol_versions()
                        .unwrap()
                        .with_no_client_auth()
                        .with_single_cert(
                            CertificateDer::pem_slice_iter(srv_cert.as_bytes())
                                .collect::<Result<_, _>>()
                                .unwrap(),
                            PrivateKeyDer::from_pem_slice(srv_key.as_bytes()).unwrap(),
                        )
                        .unwrap();
                    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
                    let port = listener.local_addr().unwrap().port();
                    let url = format!("https://127.0.0.1:{port}");
                    tokio::spawn(serve_once(listener, Arc::new(config)));

                    if trusted {
                        let client = enroll_client(&AppContext::blank(), &url, true).unwrap();
                        assert_eq!(get(&client, port).await, Ok(reqwest::StatusCode::OK));
                    } else {
                        let err = enroll_at(
                            &AppContext::blank(),
                            &format!("{url}/enroll"),
                            &url,
                            "one-time",
                            true,
                        )
                        .await
                        .unwrap_err();
                        assert_eq!(err.code(), "ERR_CA_PIN_MISMATCH", "{entry}: {err}");
                        assert_eq!(keyring_store::get(KEYRING_CA), Some(ca.cert.pem()));
                    }
                }
            }
        }

        #[test]
        fn an_enrollment_beside_a_damaged_ca_entry_is_refused() {
            let _keyring = keyring_store::memory();
            let _standard = workspace::enter(standard());
            let (cert, key, _) = leaf();
            keyring_store::set(KEYRING_KEY, &key).unwrap();
            keyring_store::set(KEYRING_CERT, &cert).unwrap();
            keyring_store::set(KEYRING_CA, keyring_store::DAMAGED).unwrap();
            reload_identity();
            let err = enroll_client(&AppContext::blank(), "https://127.0.0.1", true).unwrap_err();
            assert!(matches!(err, AppError::KeyringDamaged(_)), "{err:?}");
        }

        // A cert that does NOT chain to the pinned CA (server reinstall / MITM)
        // must surface our explicit, danger-aware message — not the raw rustls
        // error — carrying the stable ERR_CA_PIN_MISMATCH code the login screen
        // keys its recovery action off.
        #[test]
        fn unpinned_ca_yields_danger_message() {
            let ca = make_ca();
            let foreign = make_ca();
            let (leaf_pem, _) = make_leaf(
                &foreign,
                "server",
                vec!["localhost".to_string()],
                ExtendedKeyUsagePurpose::ServerAuth,
            );

            let mut roots = RootCertStore::empty();
            roots.add(ca.cert.der().clone()).unwrap();
            let inner = WebPkiServerVerifier::builder_with_provider(
                Arc::new(roots),
                crate::tofu::ring_provider(),
            )
            .build()
            .unwrap();
            let verifier = CaPinVerifier { inner };

            let leaf_der = CertificateDer::pem_slice_iter(leaf_pem.as_bytes())
                .next()
                .unwrap()
                .unwrap();
            let name = ServerName::try_from("localhost").unwrap();
            let result = verifier.verify_server_cert(&leaf_der, &[], &name, &[], UnixTime::now());

            match result {
                Err(TlsError::General(msg)) => {
                    assert!(
                        msg.contains("ERR_CA_PIN_MISMATCH"),
                        "Meldung muss den stabilen Fehlercode fuer das Login-Recovery tragen, war: {msg}"
                    );
                }
                other => panic!("erwartet General-Gefahrenmeldung, war: {other:?}"),
            }
        }

        // The PKI through a root renewal (`rotate-root`, R-1021): the old root R,
        // the new root N, an access intermediate under each, and the cross
        // certificate X (subject and key of N, issued by R) that `switch` puts into
        // the gateway's chain. Built like `apps/ca-issuer/app/pki.py`.
        struct Renewal {
            old_root: Ca,
            new_root: Ca,
            old_access: Ca,
            new_access: Ca,
            cross: rcgen::Certificate,
        }

        fn ca_params(cn: &str, constraints: BasicConstraints) -> CertificateParams {
            let mut params = CertificateParams::new(vec![]).unwrap();
            params.is_ca = IsCa::Ca(constraints);
            params.distinguished_name.push(DnType::CommonName, cn);
            params
        }

        fn make_renewal() -> Renewal {
            let root = |cn: &str| {
                let key = KeyPair::generate_for(&PKCS_ECDSA_P256_SHA256).unwrap();
                let params = ca_params(cn, BasicConstraints::Unconstrained);
                let cert = params.self_signed(&key).unwrap();
                Ca { cert, params, key }
            };
            let intermediate = |cn: &str, root: &Ca| {
                let key = KeyPair::generate_for(&PKCS_ECDSA_P256_SHA256).unwrap();
                let params = ca_params(cn, BasicConstraints::Constrained(0));
                let cert = params
                    .signed_by(&key, &rcgen::Issuer::from_params(&root.params, &root.key))
                    .unwrap();
                Ca { cert, params, key }
            };
            let old_root = root("AdminHelper Root CA");
            let new_root = root("AdminHelper Root CA 2026-11-02");
            let cross = ca_params(
                "AdminHelper Root CA 2026-11-02",
                BasicConstraints::Constrained(1),
            )
            .signed_by(
                &new_root.key,
                &rcgen::Issuer::from_params(&old_root.params, &old_root.key),
            )
            .unwrap();
            let old_access = intermediate("AdminHelper Access Intermediate", &old_root);
            let new_access = intermediate("AdminHelper Access Intermediate 2026-11-02", &new_root);
            Renewal {
                old_root,
                new_root,
                old_access,
                new_access,
                cross,
            }
        }

        fn pems(certs: &[&rcgen::Certificate]) -> String {
            certs.iter().map(|cert| cert.pem()).collect()
        }

        /// (chain_pem, key_pem) of the gateway on :443: a server leaf under
        /// `access`, then `access`, then `rest`.
        fn gateway(access: &Ca, rest: &[&rcgen::Certificate]) -> (String, String) {
            let (leaf, key) = make_leaf(
                access,
                "gateway",
                vec!["localhost".to_string()],
                ExtendedKeyUsagePurpose::ServerAuth,
            );
            (format!("{leaf}{}{}", access.cert.pem(), pems(rest)), key)
        }

        /// Serve `gateway` once and connect with a desktop that holds `anchors` as
        /// its `enroll|ca`. The gateway's check of the desktop's leaf is not under
        /// test: it trusts the intermediate the leaf comes from.
        async fn connect(
            client_ca: &Ca,
            gateway: &(String, String),
            anchors: &str,
        ) -> Result<reqwest::Response, reqwest::Error> {
            let (cli_cert, cli_key) = make_leaf(
                client_ca,
                "user-01",
                vec![],
                ExtendedKeyUsagePurpose::ClientAuth,
            );
            let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
            let port = listener.local_addr().unwrap().port();
            tokio::spawn(serve_once(
                listener,
                server_config(client_ca, &gateway.0, &gateway.1),
            ));
            let client = build_mtls_client(&cli_key, &cli_cert, anchors).unwrap();
            tokio::time::timeout(
                std::time::Duration::from_secs(5),
                client.get(format!("https://127.0.0.1:{port}/")).send(),
            )
            .await
            .expect("the handshake did not finish within 5s")
        }

        // The pin the provisioning tab hands the agent as `--ca-fp` is the last PEM
        // of `enroll|ca`: the root :8444 presents in that phase, R while staged and
        // N from the switch on (spec: contract `chain`).
        #[test]
        fn the_pin_is_the_last_root_of_the_chain_in_every_phase() {
            let r = make_renewal();
            let fingerprint = |cert: &rcgen::Certificate| crate::tofu::fingerprint(cert.der());
            let staged = pems(&[&r.old_access.cert, &r.new_root.cert, &r.old_root.cert]);
            let switched = pems(&[&r.new_access.cert, &r.old_root.cert, &r.new_root.cert]);
            let finished = pems(&[&r.new_access.cert, &r.new_root.cert]);

            assert_eq!(
                root_fingerprint_of_chain(&staged),
                Some(fingerprint(&r.old_root.cert))
            );
            assert_eq!(
                root_fingerprint_of_chain(&switched),
                Some(fingerprint(&r.new_root.cert))
            );
            assert_eq!(
                root_fingerprint_of_chain(&finished),
                Some(fingerprint(&r.new_root.cert))
            );
        }

        // A desktop keeps its `enroll|ca` from its last enroll or renew until the
        // next one, so every phase's bundle must accept the gateway of the phase
        // after it: R alone the cross chain, a bundle with N the chain after finish.
        #[tokio::test(flavor = "multi_thread", worker_threads = 2)]
        async fn keeps_the_gateway_through_a_root_renewal() {
            let r = make_renewal();
            let before_stage = pems(&[&r.old_access.cert, &r.old_root.cert]);
            let staged = pems(&[&r.old_access.cert, &r.new_root.cert, &r.old_root.cert]);
            let switched = pems(&[&r.new_access.cert, &r.old_root.cert, &r.new_root.cert]);
            let compromised = pems(&[&r.new_access.cert, &r.new_root.cert]);
            let gateway_staged = gateway(&r.old_access, &[&r.old_root.cert]);
            let gateway_switched = gateway(&r.new_access, &[&r.cross, &r.old_root.cert]);
            let gateway_finished = gateway(&r.new_access, &[&r.new_root.cert]);

            let cases = [
                (
                    "staged bundle, gateway before the switch",
                    &staged,
                    &gateway_staged,
                ),
                (
                    "bundle from before the stage, switched gateway",
                    &before_stage,
                    &gateway_switched,
                ),
                (
                    "staged bundle, switched gateway",
                    &staged,
                    &gateway_switched,
                ),
                (
                    "staged bundle, finished gateway",
                    &staged,
                    &gateway_finished,
                ),
                (
                    "switched bundle, switched gateway",
                    &switched,
                    &gateway_switched,
                ),
                (
                    "switched bundle, finished gateway",
                    &switched,
                    &gateway_finished,
                ),
                (
                    "compromised bundle, switched gateway",
                    &compromised,
                    &gateway_switched,
                ),
            ];
            for (case, anchors, gateway) in cases {
                let response = connect(&r.old_access, gateway, anchors).await;
                assert_eq!(
                    response.map(|resp| resp.status()).ok(),
                    Some(reqwest::StatusCode::OK),
                    "{case}"
                );
            }
        }

        // The counter-case: a desktop that last renewed before the stage trusts R
        // only, and after finish the gateway no longer chains to R. It must fail on
        // the pin, the same gateway still serving a desktop that holds N.
        #[tokio::test(flavor = "multi_thread", worker_threads = 2)]
        async fn loses_the_gateway_after_finish_with_a_bundle_from_before_the_stage() {
            let r = make_renewal();
            let before_stage = pems(&[&r.old_access.cert, &r.old_root.cert]);
            let staged = pems(&[&r.old_access.cert, &r.new_root.cert, &r.old_root.cert]);
            let gateway_finished = gateway(&r.new_access, &[&r.new_root.cert]);

            let held_n = connect(&r.old_access, &gateway_finished, &staged).await;
            assert_eq!(
                held_n.map(|resp| resp.status()).ok(),
                Some(reqwest::StatusCode::OK)
            );

            let err = connect(&r.old_access, &gateway_finished, &before_stage)
                .await
                .expect_err("a bundle with R only reached the finished gateway");
            let mut causes = Vec::new();
            let mut cause: Option<&dyn std::error::Error> = Some(&err);
            while let Some(current) = cause {
                causes.push(current.to_string());
                cause = current.source();
            }
            assert!(
                causes.iter().any(|c| c.contains("ERR_CA_PIN_MISMATCH")),
                "expected the pin mismatch, got: {causes:?}"
            );
        }

        // A serverAuth leaf under the same root but of the tunnel intermediate (the
        // frps leaf) chains to the pin and, by IP, fails only on the name: it is
        // still not the gateway. No ERR_CA_PIN_MISMATCH, a reset would not help.
        #[tokio::test(flavor = "multi_thread", worker_threads = 2)]
        async fn refuses_a_server_leaf_of_another_intermediate_under_the_pinned_root() {
            let r = make_renewal();
            let key = KeyPair::generate_for(&PKCS_ECDSA_P256_SHA256).unwrap();
            let params = ca_params(
                "AdminHelper Tunnel Intermediate",
                BasicConstraints::Constrained(0),
            );
            let cert = params
                .signed_by(
                    &key,
                    &rcgen::Issuer::from_params(&r.old_root.params, &r.old_root.key),
                )
                .unwrap();
            let tunnel = Ca { cert, params, key };
            let anchors = pems(&[&r.old_access.cert, &r.old_root.cert]);
            let frps = gateway(&tunnel, &[&r.old_root.cert]);

            let err = connect(&r.old_access, &frps, &anchors)
                .await
                .expect_err("a leaf of the tunnel intermediate reached the desktop");
            let mut causes = Vec::new();
            let mut cause: Option<&dyn std::error::Error> = Some(&err);
            while let Some(current) = cause {
                causes.push(current.to_string());
                cause = current.source();
            }
            assert!(
                causes
                    .iter()
                    .any(|c| c.contains("not issued by the access intermediate")),
                "expected the issuer check, got: {causes:?}"
            );
            assert!(
                !causes.iter().any(|c| c.contains("ERR_CA_PIN_MISMATCH")),
                "the issuer check is no pin mismatch, got: {causes:?}"
            );

            let gateway = gateway(&r.old_access, &[&r.old_root.cert]);
            let response = connect(&r.old_access, &gateway, &anchors).await;
            assert_eq!(
                response.map(|resp| resp.status()).ok(),
                Some(reqwest::StatusCode::OK)
            );
        }

        // ── R-1054: the trust generation at /ca/trust, over mTLS ───────────

        /// A gateway that demands the client certificate, as on :443, and answers one request
        /// with `response`: the client presenting it, the gateway's URL, and the request head.
        async fn answers_once(
            response: String,
        ) -> (reqwest::Client, String, tokio::task::JoinHandle<String>) {
            use tokio::io::{AsyncReadExt, AsyncWriteExt};

            let ca = make_ca();
            let (srv_cert, srv_key) = make_leaf(
                &ca,
                "server",
                vec!["localhost".to_string()],
                ExtendedKeyUsagePurpose::ServerAuth,
            );
            let (cli_cert, cli_key) =
                make_leaf(&ca, "user-01", vec![], ExtendedKeyUsagePurpose::ClientAuth);
            let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
            let url = format!(
                "https://127.0.0.1:{}",
                listener.local_addr().unwrap().port()
            );
            let acceptor = tokio_rustls::TlsAcceptor::from(server_config(&ca, &srv_cert, &srv_key));
            let request = tokio::spawn(async move {
                let (tcp, _) = listener.accept().await.unwrap();
                let mut tls = acceptor.accept(tcp).await.unwrap();
                let mut head = Vec::new();
                let mut buf = [0u8; 1024];
                while !head.windows(4).any(|w| w == b"\r\n\r\n") {
                    match tls.read(&mut buf).await {
                        Ok(0) | Err(_) => break,
                        Ok(n) => head.extend_from_slice(&buf[..n]),
                    }
                }
                // The client stops reading an answer that is too long.
                let _ = tls.write_all(response.as_bytes()).await;
                let _ = tls.shutdown().await;
                String::from_utf8_lossy(&head).into_owned()
            });
            let client = build_mtls_client(&cli_key, &cli_cert, &ca.cert.pem()).unwrap();
            (client, url, request)
        }

        fn answer(status: &str, content_type: &str, body: &str) -> String {
            format!(
                "HTTP/1.1 {status}\r\ncontent-type: {content_type}\r\ncontent-length: {}\r\nconnection: close\r\n\r\n{body}",
                body.len()
            )
        }

        const NAMED: &str = "139a62a94601003257d9e50a799f24575ed90c88d9e7e3802f4fe8a7098da902";

        fn named(generation: &str) -> String {
            format!(r#"{{"generation":"{generation}"}}"#)
        }

        #[tokio::test(flavor = "multi_thread", worker_threads = 2)]
        async fn the_issuer_names_its_trust_generation_over_mtls() {
            let (client, url, request) =
                answers_once(answer("200 OK", "application/json", &named(NAMED))).await;

            let generation = trust_generation_at(&client, &format!("{url}/")).await;

            assert_eq!(generation.unwrap(), Some(NAMED.to_string()));
            let head = request.await.unwrap();
            assert!(head.starts_with("GET /ca/trust HTTP/1.1\r\n"), "{head}");
        }

        #[tokio::test(flavor = "multi_thread", worker_threads = 2)]
        async fn the_media_type_counts_not_its_case_or_parameters() {
            let (client, url, _) = answers_once(answer(
                "200 OK",
                "Application/JSON; charset=utf-8",
                &named(NAMED),
            ))
            .await;
            assert_eq!(
                trust_generation_at(&client, &url).await.unwrap(),
                Some(NAMED.to_string())
            );
        }

        #[tokio::test(flavor = "multi_thread", worker_threads = 2)]
        async fn a_server_without_the_route_names_no_trust_generation() {
            for response in [
                answer(
                    "404 Not Found",
                    "application/json",
                    r#"{"detail":"Not Found"}"#,
                ),
                // What the server answers behind a gateway without the location: the web UI.
                answer(
                    "200 OK",
                    "text/html; charset=utf-8",
                    "<!doctype html><title>AdminHelper</title>",
                ),
                answer("200 OK", "text/plain", &named(NAMED)),
            ] {
                let (client, url, _) = answers_once(response.clone()).await;
                assert_eq!(
                    trust_generation_at(&client, &url).await.unwrap(),
                    None,
                    "{response}"
                );
            }
        }

        #[tokio::test(flavor = "multi_thread", worker_threads = 2)]
        async fn every_other_answer_is_an_error() {
            let padded = format!(
                r#"{{"generation":"{NAMED}","padding":"{}"}}"#,
                "x".repeat(MAX_TRUST_ANSWER)
            );
            for (response, expected) in [
                (
                    answer("403 Forbidden", "application/json", r#"{"detail":"no"}"#),
                    "the issuer answered 403 Forbidden",
                ),
                (
                    answer("429 Too Many Requests", "text/html", "slow down"),
                    "the issuer answered 429 Too Many Requests",
                ),
                (
                    answer("502 Bad Gateway", "text/html", "<html>bad gateway</html>"),
                    "the issuer answered 502 Bad Gateway",
                ),
                (
                    answer("200 OK", "application/json", r#"{"generation":"#),
                    "parse the answer",
                ),
                (
                    answer("200 OK", "application/json", r#"{"other":"x"}"#),
                    "parse the answer",
                ),
                (
                    answer("200 OK", "application/json", &named(&NAMED.to_uppercase())),
                    "names no trust generation",
                ),
                (
                    answer("200 OK", "application/json", &named(&NAMED[1..])),
                    "names no trust generation",
                ),
                (
                    answer("200 OK", "application/json", &padded),
                    "the answer exceeds 4096 bytes",
                ),
                // It announces more than it sends: the read stops at the cap, before an end
                // that never comes.
                (
                    format!(
                        "HTTP/1.1 200 OK\r\ncontent-type: application/json\r\ncontent-length: 1000000\r\nconnection: close\r\n\r\n{padded}"
                    ),
                    "the answer exceeds 4096 bytes",
                ),
            ] {
                let (client, url, _) = answers_once(response).await;
                let error = trust_generation_at(&client, &url)
                    .await
                    .unwrap_err()
                    .to_string();
                assert!(error.contains(expected), "{expected:?} not in {error:?}");
            }
        }
    }

    // The steps of the enroll flows that touch only the keyring, against the
    // in-memory keyring (R-0294), in the migrated workspace: its entries carry no
    // prefix, so the constants are its keys.

    /// (cert_pem, key_pem, fingerprint) of a self-signed leaf.
    fn leaf() -> (String, String, String) {
        use rcgen::{CertificateParams, KeyPair, PKCS_ECDSA_P256_SHA256};
        let key = KeyPair::generate_for(&PKCS_ECDSA_P256_SHA256).unwrap();
        let cert = CertificateParams::new(vec![])
            .unwrap()
            .self_signed(&key)
            .unwrap();
        (
            cert.pem(),
            key.serialize_pem(),
            crate::tofu::fingerprint(cert.der()),
        )
    }

    #[test]
    fn a_device_enrollment_names_the_held_leaf_before_a_remembered_one() {
        let _keyring = keyring_store::memory();
        let _standard = workspace::enter(standard());
        let (cert, _, fingerprint) = leaf();
        keyring_store::set(KEYRING_CERT, &cert).unwrap();
        keyring_store::set(KEYRING_REPLACES, "remembered").unwrap();
        assert_eq!(
            pending_replaces(EnrollmentKind::Device).unwrap(),
            Some(fingerprint)
        );
    }

    #[test]
    fn a_device_enrollment_without_an_identity_names_the_remembered_leaf() {
        let _keyring = keyring_store::memory();
        let _standard = workspace::enter(standard());
        keyring_store::set(KEYRING_REPLACES, "remembered").unwrap();
        assert_eq!(
            pending_replaces(EnrollmentKind::Device).unwrap().as_deref(),
            Some("remembered")
        );
    }

    #[test]
    fn a_browser_export_names_nothing_from_the_keyring() {
        let _keyring = keyring_store::memory();
        let _standard = workspace::enter(standard());
        let (cert, _, _) = leaf();
        keyring_store::set(KEYRING_CERT, &cert).unwrap();
        keyring_store::set(KEYRING_REPLACES, "remembered").unwrap();
        assert_eq!(pending_replaces(EnrollmentKind::Browser).unwrap(), None);
    }

    #[test]
    fn only_a_stored_enrollment_drops_the_remembered_leaf() {
        let _keyring = keyring_store::memory();
        let _standard = workspace::enter(standard());
        keyring_store::set(KEYRING_REPLACES, "remembered").unwrap();
        settle_replaces(&Err(AppError::Keyring("write failed".to_string())));
        assert_eq!(
            keyring_store::get(KEYRING_REPLACES).as_deref(),
            Some("remembered")
        );
        settle_replaces(&Ok(()));
        assert_eq!(keyring_store::get(KEYRING_REPLACES), None);
    }

    #[tokio::test]
    async fn a_reset_with_the_server_out_of_reach_remembers_the_leaf_and_deletes_the_identity() {
        let _keyring = keyring_store::memory();
        let _standard = workspace::enter(standard());
        let (cert, key, fingerprint) = leaf();
        keyring_store::set(KEYRING_KEY, &key).unwrap();
        keyring_store::set(KEYRING_CERT, &cert).unwrap();
        keyring_store::set(KEYRING_CA, &cert).unwrap();
        // The identity is sound; what fails is reaching the server.
        assert!(enrolled_client().is_ok());
        // Held, not freed: nobody listens on the port, and no parallel test's
        // server can be handed it.
        let (_reserved, port) = crate::test_tls::refused_port();

        let outcome = reset_identity(&format!("https://127.0.0.1:{port}"))
            .await
            .unwrap();

        assert_eq!(outcome, ResetOutcome::LocalOnly);
        assert_eq!(keyring_store::get(KEYRING_REPLACES), Some(fingerprint));
        for entry in [KEYRING_KEY, KEYRING_CERT, KEYRING_CA] {
            assert_eq!(keyring_store::get(entry), None, "{entry}");
        }
    }

    #[tokio::test]
    async fn a_reset_while_the_keyring_cannot_be_read_keeps_the_identity() {
        let keyring = keyring_store::memory();
        let _standard = workspace::enter(standard());
        let (cert, key, _) = leaf();
        for (entry, value) in [(KEYRING_KEY, &key), (KEYRING_CERT, &cert)] {
            keyring_store::set(entry, value).unwrap();
        }
        keyring.lock();

        let err = reset_identity("https://192.0.2.1").await.unwrap_err();

        assert_eq!(err.code(), "ERR_KEYRING");
        assert_eq!(keyring_store::get(KEYRING_KEY), Some(key));
        assert_eq!(keyring_store::get(KEYRING_CERT), Some(cert));
    }

    #[tokio::test]
    async fn a_damaged_entry_does_not_keep_an_identity_from_being_reset() {
        let _keyring = keyring_store::memory();
        let _standard = workspace::enter(standard());
        let (cert, key, fingerprint) = leaf();
        let (_reserved, port) = crate::test_tls::refused_port();
        let server = format!("https://127.0.0.1:{port}");

        // The leaf can still be read: the next enrollment names it.
        keyring_store::set(KEYRING_KEY, keyring_store::DAMAGED).unwrap();
        keyring_store::set(KEYRING_CERT, &cert).unwrap();
        let outcome = reset_identity(&server).await.unwrap();
        assert_eq!(outcome, ResetOutcome::LocalOnly);
        assert_eq!(keyring_store::get(KEYRING_REPLACES), Some(fingerprint));
        assert_eq!(keyring_store::get(KEYRING_KEY), None);

        // It cannot: there is nothing left to name, and the outcome says so.
        let no_cert = "-----BEGIN CERTIFICATE-----\nZ2FyYmFnZQ==\n-----END CERTIFICATE-----\n";
        for unreadable in [keyring_store::DAMAGED, "no PEM", no_cert] {
            keyring_store::set(KEYRING_KEY, &key).unwrap();
            keyring_store::set(KEYRING_CERT, unreadable).unwrap();
            reload_identity();
            let outcome = reset_identity(&server).await.unwrap();
            assert_eq!(outcome, ResetOutcome::Unreadable, "{unreadable:?}");
            assert_eq!(keyring_store::get(KEYRING_CERT), None);
        }
        assert_eq!(
            reset_identity(&server).await.unwrap(),
            ResetOutcome::NotEnrolled
        );
    }

    #[tokio::test]
    async fn one_entry_that_cannot_be_read_stops_a_reset_and_an_enrollment() {
        let _keyring = keyring_store::memory();
        let _standard = workspace::enter(standard());
        let (cert, key, _) = leaf();
        for (key, cert) in [
            (key.as_str(), keyring_store::REFUSED),
            (keyring_store::REFUSED, cert.as_str()),
            (keyring_store::DAMAGED, keyring_store::REFUSED),
        ] {
            keyring_store::set(KEYRING_KEY, key).unwrap();
            keyring_store::set(KEYRING_CERT, cert).unwrap();
            reload_identity();
            let err = reset_identity("https://192.0.2.1").await.unwrap_err();
            assert_eq!(err.code(), "ERR_KEYRING");
            assert_eq!(keyring_store::get(KEYRING_KEY).as_deref(), Some(key));
            assert_eq!(keyring_store::get(KEYRING_CERT).as_deref(), Some(cert));
            assert!(pending_replaces(EnrollmentKind::Device).is_err());
        }
    }

    #[test]
    fn a_damaged_entry_does_not_keep_a_device_from_enrolling() {
        let _keyring = keyring_store::memory();
        let _standard = workspace::enter(standard());
        keyring_store::set(KEYRING_CERT, keyring_store::DAMAGED).unwrap();
        keyring_store::set(KEYRING_REPLACES, "remembered").unwrap();
        let device = || pending_replaces(EnrollmentKind::Device).unwrap();
        assert_eq!(device().as_deref(), Some("remembered"));
        keyring_store::set(KEYRING_REPLACES, keyring_store::DAMAGED).unwrap();
        assert_eq!(device(), None);
    }

    #[tokio::test]
    async fn an_enrollment_says_whether_it_took_the_place_of_an_unreadable_leaf() {
        const NO_CERT: &str =
            "-----BEGIN CERTIFICATE-----\nZ2FyYmFnZQ==\n-----END CERTIFICATE-----\n";
        const DAMAGED: &str = keyring_store::DAMAGED;
        let (readable, key, _) = leaf();
        for (cert, key, remembered, expected) in [
            (None, None, None, false),
            (Some(readable.as_str()), Some(key.as_str()), None, false),
            (Some(DAMAGED), Some(&key), None, true),
            (Some("no PEM"), Some(&key), None, true),
            (Some(NO_CERT), Some(&key), None, true),
            // The leaf is read, and named, beside a damaged key.
            (Some(&readable), Some(DAMAGED), None, false),
            // A leaf a reset remembered is named, whatever is left of the entry.
            (Some(DAMAGED), Some(&key), Some("remembered"), false),
            (None, None, Some(DAMAGED), true),
        ] {
            let _keyring = keyring_store::memory();
            let _standard = workspace::enter(standard());
            for (entry, value) in [
                (KEYRING_CERT, cert),
                (KEYRING_KEY, key),
                (KEYRING_CA, key.map(|_| readable.as_str())),
                (KEYRING_REPLACES, remembered),
            ] {
                if let Some(value) = value {
                    keyring_store::set(entry, value).unwrap();
                }
            }
            reload_identity();
            let (url, _request) = answer_once(json_response(
                "200 OK",
                r#"{"fullchain":"LEAF+ACCESS","chain":"ACCESS+ROOT"}"#,
            ))
            .await;

            let unreadable = enroll_at(
                &AppContext::blank(),
                &format!("{url}/enroll"),
                &url,
                "one-time",
                false,
            )
            .await
            .unwrap();

            assert_eq!(
                unreadable,
                expected,
                "{cert:?}, key damaged {}, {remembered:?}",
                key == Some(DAMAGED)
            );
        }
    }

    #[test]
    fn a_device_enrollment_does_not_call_an_unreadable_remembered_leaf_none() {
        let _keyring = keyring_store::memory();
        let _standard = workspace::enter(standard());
        keyring_store::set(KEYRING_REPLACES, keyring_store::REFUSED).unwrap();
        let err = pending_replaces(EnrollmentKind::Device).unwrap_err();
        assert_eq!(err.code(), "ERR_KEYRING");
    }

    // The identity line of the settings (R-0240), against the in-memory keyring.

    /// A fullchain as the issuer returns it: a leaf for `cn` (no CN at all for
    /// `None`) that expires on 2027-01-13, then the intermediate that signed it.
    fn fullchain(cn: Option<&str>) -> String {
        use rcgen::{
            date_time_ymd, BasicConstraints, CertificateParams, DistinguishedName, DnType, IsCa,
            KeyPair, PKCS_ECDSA_P256_SHA256,
        };
        let ca_key = KeyPair::generate_for(&PKCS_ECDSA_P256_SHA256).unwrap();
        let mut ca = CertificateParams::new(vec![]).unwrap();
        ca.is_ca = IsCa::Ca(BasicConstraints::Unconstrained);
        ca.distinguished_name.push(DnType::CommonName, "Access CA");
        let ca_cert = ca.self_signed(&ca_key).unwrap();
        let issuer = rcgen::Issuer::new(ca, ca_key);

        let key = KeyPair::generate_for(&PKCS_ECDSA_P256_SHA256).unwrap();
        let mut params = CertificateParams::new(vec![]).unwrap();
        params.distinguished_name = DistinguishedName::new();
        if let Some(cn) = cn {
            params.distinguished_name.push(DnType::CommonName, cn);
        }
        params.not_after = date_time_ymd(2027, 1, 13);
        let leaf = params.signed_by(&key, &issuer).unwrap();
        format!("{}{}", leaf.pem(), ca_cert.pem())
    }

    /// Store `cert` next to a key, as an enrollment does.
    fn enrolled_with(cert: &str) {
        let (_, key, _) = leaf();
        keyring_store::set(KEYRING_KEY, &key).unwrap();
        keyring_store::set(KEYRING_CERT, cert).unwrap();
    }

    #[test]
    fn a_held_leaf_counts_as_expired_from_its_not_after_on() {
        let _keyring = keyring_store::memory();
        let _standard = workspace::enter(standard());
        let not_after = chrono::DateTime::parse_from_rfc3339("2027-01-13T00:00:00Z")
            .unwrap()
            .timestamp();
        assert!(!held_leaf_expired_at(not_after), "not enrolled");

        enrolled_with(&fullchain(Some("admin")));
        reload_identity();

        assert!(!held_leaf_expired_at(not_after - 1));
        assert!(held_leaf_expired_at(not_after));
        assert!(held_leaf_expired_at(not_after + 86_400));
        assert!(!leaf_expired_at("not a certificate", not_after + 86_400));
    }

    #[test]
    fn the_identity_is_the_name_and_expiry_of_the_leaf_not_the_intermediate() {
        let _keyring = keyring_store::memory();
        let _standard = workspace::enter(standard());
        enrolled_with(&fullchain(Some("admin")));

        let identity = device_identity().unwrap().expect("enrolled");

        assert_eq!(identity.name, "admin");
        assert_eq!(identity.not_after, "2027-01-13T00:00:00+00:00");
    }

    #[test]
    fn a_leaf_without_a_common_name_is_an_error() {
        let _keyring = keyring_store::memory();
        let _standard = workspace::enter(standard());
        enrolled_with(&fullchain(None));
        assert!(matches!(device_identity(), Err(AppError::Validation(_))));
    }

    #[test]
    fn a_stored_cert_that_does_not_parse_is_an_error() {
        let _keyring = keyring_store::memory();
        let _standard = workspace::enter(standard());
        enrolled_with("-----BEGIN CERTIFICATE-----\nZ2FyYmFnZQ==\n-----END CERTIFICATE-----\n");
        assert!(matches!(device_identity(), Err(AppError::Validation(_))));
        enrolled_with("kein pem");
        assert!(matches!(device_identity(), Err(AppError::Validation(_))));
    }

    #[test]
    fn without_a_key_there_is_no_identity() {
        let _keyring = keyring_store::memory();
        let _standard = workspace::enter(standard());
        keyring_store::set(KEYRING_CERT, &fullchain(Some("admin"))).unwrap();
        assert!(matches!(device_identity(), Ok(None)));
    }

    #[test]
    fn without_a_cert_there_is_no_identity() {
        let _keyring = keyring_store::memory();
        let _standard = workspace::enter(standard());
        let (_, key, _) = leaf();
        keyring_store::set(KEYRING_KEY, &key).unwrap();
        assert!(matches!(device_identity(), Ok(None)));
    }

    // ── R-0431: one identity per workspace ─────────────────────────────────

    /// A migrated workspace: its keys carry no prefix, as before workspaces.
    fn standard() -> Workspace {
        Workspace {
            id: WorkspaceId::parse("standard").unwrap(),
            name: "Standard".to_string(),
            legacy_keys: true,
        }
    }

    /// A workspace created after the migration: its keys carry its id.
    fn created(id: &str) -> Workspace {
        Workspace {
            id: WorkspaceId::parse(id).unwrap(),
            name: id.to_string(),
            legacy_keys: false,
        }
    }

    const ENTRIES: [&str; 4] = [KEYRING_KEY, KEYRING_CERT, KEYRING_CA, KEYRING_REPLACES];

    /// The identity as an enrollment before workspaces left it: entries without a prefix.
    fn enrolled_before_workspaces() -> (String, String) {
        let (cert, key, _) = leaf();
        keyring_store::set(KEYRING_KEY, &key).unwrap();
        keyring_store::set(KEYRING_CERT, &cert).unwrap();
        keyring_store::set(KEYRING_CA, &cert).unwrap();
        (key, cert)
    }

    fn issued(cert: &str) -> IssuedIdentity {
        IssuedIdentity {
            fullchain: cert.to_string(),
            chain: cert.to_string(),
        }
    }

    // R-0644: the identity is read once, and again after enrolling, renewing and resetting.

    #[test]
    fn two_calls_share_the_held_identity_instead_of_copying_the_key() {
        let _keyring = keyring_store::memory();
        let _standard = workspace::enter(standard());
        enrolled_before_workspaces();
        let first = held_identity().unwrap().unwrap();
        let second = held_identity().unwrap().unwrap();
        assert!(Arc::ptr_eq(&first, &second));
    }

    #[test]
    fn the_identity_is_read_once_not_on_every_call() {
        let _keyring = keyring_store::memory();
        let _standard = workspace::enter(standard());
        let (key, cert) = enrolled_before_workspaces();
        assert!(is_enrolled().unwrap());
        let identity = device_identity().unwrap();
        // Gone from the keyring behind enrollment's back: the calls keep what they read.
        for entry in [KEYRING_KEY, KEYRING_CERT, KEYRING_CA] {
            keyring_store::delete(entry).unwrap();
        }
        assert!(is_enrolled().unwrap());
        assert_eq!(
            load_identity().unwrap(),
            Some((Zeroizing::new(key), cert.clone(), cert))
        );
        assert_eq!(
            device_identity().unwrap().map(|i| i.name),
            identity.map(|i| i.name)
        );
    }

    #[test]
    fn clearing_tries_every_entry_and_reports_the_first_failure() {
        let _keyring = keyring_store::memory();
        let _standard = workspace::enter(standard());
        enrolled_before_workspaces();
        let tried = std::cell::RefCell::new(Vec::new());

        let result = clear_identity_with(|key| {
            tried.borrow_mut().push(key.to_string());
            if key.ends_with(KEYRING_KEY) {
                Err(AppError::Keyring("locked".to_string()))
            } else {
                keyring_store::delete(key)
            }
        });

        assert_eq!(result.unwrap_err().to_string(), "locked");
        assert_eq!(tried.borrow().len(), 4);
    }

    #[test]
    fn the_leftover_probe_of_a_crashed_run_goes_with_the_identity() {
        let _keyring = keyring_store::memory();
        let _standard = workspace::enter(standard());
        for forget in [clear_identity, purge_identity] {
            enrolled_before_workspaces();
            keyring_store::set(KEYRING_PROBE, "p").unwrap();
            forget().unwrap();
            assert_eq!(keyring_store::get(KEYRING_PROBE), None);
        }
    }

    #[tokio::test]
    async fn a_failed_renewal_keeps_the_old_identity() {
        let _keyring = keyring_store::memory();
        let _standard = workspace::enter(standard());
        let (cert, key, _) = leaf();
        store_identity(&key, &issued(&cert)).unwrap();
        let before = load_identity().unwrap().unwrap();
        // Whole and valid but for its size: only the bound can refuse it.
        let oversized = format!(
            r#"{{"fullchain":"NEW","chain":"NEW","pad":"{}"}}"#,
            "x".repeat(crate::http_client::MAX_AUTH_ANSWER)
        );
        for (answer, expected) in [
            (json_response("200 OK", &oversized), "larger than 64 KiB"),
            (
                json_response("403 Forbidden", r#"{"detail":"revoked"}"#),
                "403",
            ),
            (
                json_response("200 OK", r#"{"fullchain":"NEW","chain":""}"#),
                "Unvollständige Renew-Antwort",
            ),
        ] {
            let (url, _request) = answer_once(answer).await;
            let client = crate::http_client::with_timeouts(reqwest::Client::builder())
                .build()
                .unwrap();
            let err = renew_with(client, &url).await.unwrap_err();
            assert!(err.to_string().contains(expected), "{expected}: {err}");
            // From the keyring, not from what the process holds.
            reload_identity();
            assert_eq!(
                load_identity().unwrap().as_ref(),
                Some(&before),
                "{expected}"
            );
        }
    }

    #[test]
    fn resetting_and_storing_read_the_identity_again() {
        let _keyring = keyring_store::memory();
        let _standard = workspace::enter(standard());
        enrolled_before_workspaces();
        assert!(is_enrolled().unwrap());

        clear_identity().unwrap();
        assert!(!is_enrolled().unwrap());

        let (cert, key, _) = leaf();
        store_identity(&key, &issued(&cert)).unwrap();
        assert_eq!(
            load_identity().unwrap(),
            Some((Zeroizing::new(key), cert.clone(), cert))
        );

        purge_identity().unwrap();
        assert!(load_identity().unwrap().is_none());
    }

    #[test]
    fn a_failed_read_is_not_held_and_the_next_call_reads_again() {
        let _keyring = keyring_store::memory();
        let _standard = workspace::enter(standard());
        enrolled_before_workspaces();
        let failing = |_: &str| Err(AppError::Keyring("locked".to_string()));
        let Err(err) = held_identity_with(failing) else {
            panic!("a failed keyring read is held as no identity");
        };
        let err = err.to_string();
        assert!(err.contains("keyring") && err.contains("locked"), "{err}");

        let reads = std::cell::Cell::new(0);
        let counting = |key: &str| {
            reads.set(reads.get() + 1);
            keyring_store::try_get(key)
        };
        assert!(held_identity_with(counting).unwrap().is_some());
        assert_eq!(reads.get(), 3, "the failed read was held");
        assert!(held_identity_with(counting).unwrap().is_some());
        assert_eq!(reads.get(), 3, "the second call read the keyring again");
    }

    #[tokio::test]
    async fn a_locked_keyring_is_reported_not_taken_for_a_missing_identity() {
        let keyring = keyring_store::memory();
        let _standard = workspace::enter(standard());
        enrolled_before_workspaces();
        keyring.lock();
        reload_identity();

        let client = enrolled_client().map(|_| ()).unwrap_err();
        let renewal = maybe_renew_with(
            "https://192.0.2.1",
            RENEW_BUDGET,
            |_| async { panic!("asked for the trust generation without an identity") },
            |_| async { panic!("renewed without an identity") },
        )
        .await
        .map(|_| ())
        .unwrap_err();

        for error in [client, renewal] {
            assert_eq!(error.code(), "ERR_KEYRING");
            assert!(error.to_string().contains("could not be read"), "{error}");
        }
    }

    #[test]
    fn a_ca_fingerprint_that_cannot_be_read_is_an_error() {
        let _keyring = keyring_store::memory();
        let _standard = workspace::enter(standard());
        enrolled_before_workspaces();
        let failing = |_: &str| Err(AppError::Keyring("locked".to_string()));
        let err = pinned_ca_fingerprint_with(failing).unwrap_err().to_string();
        assert!(err.contains("keyring") && err.contains("locked"), "{err}");
        // The keyring answers again: nothing of the failure is held.
        assert!(pinned_ca_fingerprint().unwrap().is_some());

        keyring_store::set(KEYRING_CA, "not a certificate").unwrap();
        reload_identity();
        assert!(pinned_ca_fingerprint().is_err());

        // An enrolled device whose chain is gone is not "not enrolled".
        keyring_store::delete(KEYRING_CA).unwrap();
        reload_identity();
        assert!(is_enrolled().unwrap());
        assert!(pinned_ca_fingerprint().is_err());
    }

    #[test]
    fn a_read_that_a_reload_overlaps_is_not_held() {
        let _keyring = keyring_store::memory();
        let _standard = workspace::enter(standard());
        enrolled_before_workspaces();
        let reads = std::cell::Cell::new(0);
        let reloading = |key: &str| {
            reads.set(reads.get() + 1);
            if reads.get() == 1 {
                reload_identity();
            }
            keyring_store::try_get(key)
        };
        assert!(held_identity_with(reloading).unwrap().is_some());
        let counting = |key: &str| {
            reads.set(reads.get() + 1);
            keyring_store::try_get(key)
        };
        assert!(held_identity_with(counting).unwrap().is_some());
        assert_eq!(reads.get(), 6, "the overlapped read was held");
    }

    #[test]
    fn workspace_keys_standard_reads_the_identity_from_before_workspaces() {
        let _keyring = keyring_store::memory();
        let (key, cert) = enrolled_before_workspaces();
        let _standard = workspace::enter(standard());

        assert!(is_enrolled().unwrap());
        assert_eq!(
            load_identity().unwrap(),
            Some((Zeroizing::new(key), cert.clone(), cert))
        );
        assert!(pinned_ca_fingerprint().unwrap().is_some());
    }

    #[test]
    fn workspace_keys_a_new_workspace_stores_its_identity_behind_its_prefix() {
        let _keyring = keyring_store::memory();
        let workspace = created("w-0a1b2c3d");
        let prefix = workspace.keyring_prefix();
        let _entered = workspace::enter(workspace);
        let (cert, key, _) = leaf();

        store_identity(&key, &issued(&cert)).unwrap();

        assert!(is_enrolled().unwrap());
        for entry in [KEYRING_KEY, KEYRING_CERT, KEYRING_CA] {
            assert!(
                keyring_store::get(&format!("{prefix}{entry}")).is_some(),
                "{entry}"
            );
            assert_eq!(keyring_store::get(entry), None, "{entry} without a prefix");
        }
    }

    #[test]
    fn workspace_keys_two_new_workspaces_never_see_each_others_identity() {
        let _keyring = keyring_store::memory();
        let (cert, key, _) = leaf();
        {
            let a = created("a");
            let replaces = format!("{}{KEYRING_REPLACES}", a.keyring_prefix());
            let _a = workspace::enter(a);
            store_identity(&key, &issued(&cert)).unwrap();
            keyring_store::set(&replaces, "remembered-a").unwrap();
            assert!(is_enrolled().unwrap());
        }

        let _b = workspace::enter(created("b"));
        assert!(!is_enrolled().unwrap());
        assert_eq!(load_identity().unwrap(), None);
        assert!(matches!(device_identity(), Ok(None)));
        assert_eq!(pinned_ca_fingerprint().unwrap(), None);
        assert_eq!(pending_replaces(EnrollmentKind::Device).unwrap(), None);
        assert!(enrolled_client().is_err());
        // Nor does the migrated workspace see it.
        let _standard = workspace::enter(standard());
        assert!(!is_enrolled().unwrap());
    }

    #[test]
    fn workspace_keys_a_new_workspace_never_reads_the_identity_from_before_workspaces() {
        let _keyring = keyring_store::memory();
        enrolled_before_workspaces();
        keyring_store::set(KEYRING_REPLACES, "remembered").unwrap();
        let _entered = workspace::enter(created("w-0a1b2c3d"));

        assert!(!is_enrolled().unwrap());
        assert_eq!(load_identity().unwrap(), None);
        assert!(matches!(device_identity(), Ok(None)));
        assert_eq!(pending_replaces(EnrollmentKind::Device).unwrap(), None);
    }

    #[test]
    fn login_binding_the_launcher_sees_whether_a_workspace_holds_an_identity() {
        let _keyring = keyring_store::memory();
        let a = created("w-0000000a").keyring_prefix();
        assert!(!holds_identity(&a).unwrap());

        // The leaf a reset remembers is no identity.
        keyring_store::set(&format!("{a}{KEYRING_REPLACES}"), "remembered").unwrap();
        assert!(!holds_identity(&a).unwrap());
        // Any entry of one is, even one a crash between the writes left alone.
        for entry in [KEYRING_KEY, KEYRING_CERT, KEYRING_CA] {
            let key = format!("{a}{entry}");
            keyring_store::set(&key, "pem").unwrap();
            assert!(holds_identity(&a).unwrap(), "{entry}");
            keyring_store::delete(&key).unwrap();
        }

        // Behind its own prefix only: the identity from before workspaces is the migrated ones'.
        enrolled_before_workspaces();
        assert!(!holds_identity(&a).unwrap());
        assert!(!holds_identity(&created("w-0000000b").keyring_prefix()).unwrap());
        assert!(holds_identity(&standard().keyring_prefix()).unwrap());
    }

    #[tokio::test]
    async fn login_binding_a_reset_asks_no_server_over_plain_http() {
        let _keyring = keyring_store::memory();
        let workspace = created("w-0000000a");
        let prefix = workspace.keyring_prefix();
        let _entered = workspace::enter(workspace);
        let (cert, key, fingerprint) = leaf();
        store_identity(&key, &issued(&cert)).unwrap();
        // On loopback too: any program of this machine may listen there and say "revoked".
        let (url, request) =
            answer_once("HTTP/1.1 204 No Content\r\nconnection: close\r\n\r\n".to_string()).await;

        let outcome = reset_identity(&url).await.unwrap();

        assert_eq!(outcome, ResetOutcome::LocalOnly);
        request.abort();
        assert!(
            request.await.is_err_and(|e| e.is_cancelled()),
            "the reset asked {url}"
        );
        // Gone here, and remembered for the next enrollment to name as replaced.
        for entry in [KEYRING_KEY, KEYRING_CERT, KEYRING_CA] {
            assert_eq!(keyring_store::get(&format!("{prefix}{entry}")), None);
        }
        assert_eq!(
            keyring_store::get(&format!("{prefix}{KEYRING_REPLACES}")),
            Some(fingerprint)
        );
    }

    #[tokio::test]
    async fn workspace_keys_a_reset_in_a_new_workspace_leaves_the_others_alone() {
        let _keyring = keyring_store::memory();
        let (key, cert) = enrolled_before_workspaces();
        let (_reserved, port) = crate::test_tls::refused_port();
        let workspace = created("a");
        let prefix = workspace.keyring_prefix();
        let _a = workspace::enter(workspace);
        store_identity(&key, &issued(&cert)).unwrap();

        let outcome = reset_identity(&format!("http://127.0.0.1:{port}"))
            .await
            .unwrap();

        assert_eq!(outcome, ResetOutcome::LocalOnly);
        for entry in [KEYRING_KEY, KEYRING_CERT, KEYRING_CA] {
            assert_eq!(keyring_store::get(&format!("{prefix}{entry}")), None);
        }
        assert!(keyring_store::get(&format!("{prefix}{KEYRING_REPLACES}")).is_some());
        // The identity from before workspaces belongs to the migrated workspace.
        assert_eq!(keyring_store::get(KEYRING_KEY), Some(key));
        assert_eq!(keyring_store::get(KEYRING_CERT), Some(cert));
        assert_eq!(keyring_store::get(KEYRING_REPLACES), None);
    }

    #[tokio::test]
    async fn workspace_keys_the_launcher_has_no_identity_and_stores_none() {
        let _keyring = keyring_store::memory();
        let (key, cert) = enrolled_before_workspaces();
        keyring_store::set(KEYRING_REPLACES, "remembered").unwrap();
        let before: Vec<_> = ENTRIES.map(keyring_store::get).into();

        assert!(!is_enrolled().unwrap());
        assert_eq!(load_identity().unwrap(), None);
        assert!(matches!(device_identity(), Ok(None)));
        assert_eq!(pinned_ca_fingerprint().unwrap(), None);
        assert_eq!(pending_replaces(EnrollmentKind::Device).unwrap(), None);
        assert!(enrolled_client().is_err());
        assert!(store_identity(&key, &issued(&cert)).is_err());
        settle_replaces(&Ok(()));
        clear_identity().unwrap();
        let (_reserved, port) = crate::test_tls::refused_port();
        let url = format!("http://127.0.0.1:{port}");
        assert_eq!(
            reset_identity(&url).await.unwrap(),
            ResetOutcome::NotEnrolled
        );
        // Refused before the token reaches a server: a one-time token stays unspent.
        let no_workspace = crate::workspace::current().unwrap_err().to_string();
        match enroll_with_token(&AppContext::blank(), &url, "one-time", false).await {
            Err(e) => assert_eq!(e.to_string(), no_workspace),
            Ok(_) => panic!("the launcher enrolled"),
        }

        // Nothing fell back to the entries without a prefix.
        assert_eq!(Vec::from(ENTRIES.map(keyring_store::get)), before);
    }

    #[test]
    fn the_identity_reaches_the_ui_in_camel_case() {
        let identity = DeviceIdentity {
            name: "admin".to_string(),
            not_after: "2027-01-13T00:00:00+00:00".to_string(),
        };
        assert_eq!(
            serde_json::to_value(identity).unwrap(),
            serde_json::json!({ "name": "admin", "notAfter": "2027-01-13T00:00:00+00:00" })
        );
    }

    // ── R-1054: the trust generation ───────────────────────────────────────

    /// The vector of apps/ca-issuer/tests/test_trust_generation.py, word for word: an
    /// intermediate, then the root that signed it, and their generation. A desktop that
    /// hashed differently from the issuer would renew at every check.
    const VECTOR_PEM: &str = "-----BEGIN CERTIFICATE-----
MIIBWzCCAQGgAwIBAgIBAjAKBggqhkjOPQQDAjAnMSUwIwYDVQQDDBxUcnVzdCBH
ZW5lcmF0aW9uIFZlY3RvciBSb290MB4XDTI2MDEwMTAwMDAwMFoXDTM2MDEwMTAw
MDAwMFowLzEtMCsGA1UEAwwkVHJ1c3QgR2VuZXJhdGlvbiBWZWN0b3IgSW50ZXJt
ZWRpYXRlMFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAENlpWuP/Az/ZpCk4QzhC/
oanl8a5JQqNqiu4RuDGYA7LvXSImYisiXPSf8ZrxCMhxi/IGSdKm0+MTpc3ayqcJ
waMWMBQwEgYDVR0TAQH/BAgwBgEB/wIBADAKBggqhkjOPQQDAgNIADBFAiEAukbS
+Wub4BgO39JMC2y9J2e+4NqLTmKUmIcjoJLOEmYCIB1ZoZXCZLjd9XLnClmiFqjU
3TN40JGcBWyry5BynfNd
-----END CERTIFICATE-----
-----BEGIN CERTIFICATE-----
MIIBUzCB+aADAgECAgEBMAoGCCqGSM49BAMCMCcxJTAjBgNVBAMMHFRydXN0IEdl
bmVyYXRpb24gVmVjdG9yIFJvb3QwHhcNMjYwMTAxMDAwMDAwWhcNMzYwMTAxMDAw
MDAwWjAnMSUwIwYDVQQDDBxUcnVzdCBHZW5lcmF0aW9uIFZlY3RvciBSb290MFkw
EwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAESKtAajl1thCHlE0v5zSOXeAdmO6VXsrV
8SbexteJY1W85otFaj/hQWZ38U8Joetfv3f8+rTjRtFZdgPblbFmCqMWMBQwEgYD
VR0TAQH/BAgwBgEB/wIBATAKBggqhkjOPQQDAgNJADBGAiEAh2XmSsMTWV+hnvvl
IIs7rSJKt2ktd5KRjwSgjuwT8JMCIQDeuD64qoEs0BA6QdgH2gzpsVZb6iZHVZAx
s1nQfUzhBA==
-----END CERTIFICATE-----
";

    const VECTOR_GENERATION: &str =
        "139a62a94601003257d9e50a799f24575ed90c88d9e7e3802f4fe8a7098da902";

    /// The two certificate blocks of the vector, each with its line end.
    fn vector_blocks() -> (&'static str, &'static str) {
        let end = "-----END CERTIFICATE-----\n";
        VECTOR_PEM.split_at(VECTOR_PEM.find(end).unwrap() + end.len())
    }

    const KEY_BLOCK: &str =
        "-----BEGIN EC PRIVATE KEY-----\nMHcCAQEEIA==\n-----END EC PRIVATE KEY-----\n";

    #[test]
    fn the_trust_generation_matches_the_issuer_vector() {
        assert_eq!(trust_generation(VECTOR_PEM).unwrap(), VECTOR_GENERATION);
    }

    /// Only the certificates count, as for the issuer: line ends, text around them and
    /// other PEM blocks leave the generation as it is.
    #[test]
    fn the_trust_generation_reads_only_the_certificates() {
        let (intermediate, root) = vector_blocks();
        for (name, bundle) in [
            ("CRLF line ends", VECTOR_PEM.replace('\n', "\r\n")),
            (
                "text and blank lines",
                format!("issued chain\n\n{intermediate}\n{root}\nend\n"),
            ),
            (
                "a key block between",
                format!("{intermediate}{KEY_BLOCK}{root}"),
            ),
            (
                "no line end at the end",
                VECTOR_PEM.trim_end_matches('\n').to_string(),
            ),
            (
                "a key block at the head",
                format!("{KEY_BLOCK}{VECTOR_PEM}"),
            ),
        ] {
            assert_eq!(
                trust_generation(&bundle).ok().as_deref(),
                Some(VECTOR_GENERATION),
                "{name}"
            );
        }
    }

    /// The order is part of the generation: the issuer hashes `chain` as it hands it out.
    #[test]
    fn the_trust_generation_keeps_the_order() {
        let (intermediate, root) = vector_blocks();
        let swapped = trust_generation(&format!("{root}{intermediate}")).unwrap();
        let only = trust_generation(intermediate).unwrap();
        assert_ne!(swapped, VECTOR_GENERATION);
        assert_ne!(only, VECTOR_GENERATION);
        assert_ne!(only, swapped);
    }

    #[test]
    fn a_bundle_without_certificates_has_no_trust_generation() {
        let (intermediate, _) = vector_blocks();
        let garbled =
            "-----BEGIN CERTIFICATE-----\nbm8gY2VydGlmaWNhdGU=\n-----END CERTIFICATE-----\n";
        // The intermediate's DER (351 bytes, so no padding) and three zero bytes after it.
        let trailing = intermediate.replace("BynfNd\n", "BynfNdAAAA\n");
        for (name, bundle) in [
            ("empty", String::new()),
            ("text", "not a bundle".to_string()),
            ("only a key", KEY_BLOCK.to_string()),
            ("a garbled block", garbled.to_string()),
            ("garbled after one", format!("{VECTOR_PEM}{garbled}")),
            ("trailing bytes in a block", trailing),
        ] {
            assert!(
                matches!(trust_generation(&bundle), Err(AppError::Validation(_))),
                "{name}: {:?}",
                trust_generation(&bundle)
            );
        }
    }

    /// The calls of the stand-ins for the trust query and the renewal.
    #[derive(Default)]
    struct Calls {
        queries: AtomicUsize,
        renewals: AtomicUsize,
    }

    impl Calls {
        fn seen(&self) -> (usize, usize) {
            (
                self.queries.load(Ordering::SeqCst),
                self.renewals.load(Ordering::SeqCst),
            )
        }
    }

    /// `maybe_renew_with` against an issuer that names `named` and whose renewal stores
    /// `renewed` under `key`.
    async fn check(
        named: Result<Option<String>, AppError>,
        key: &str,
        renewed: &IssuedIdentity,
        calls: &Calls,
    ) -> Result<Option<Renewal>, AppError> {
        maybe_renew_with(
            "https://gateway.test",
            RENEW_BUDGET,
            move |_| async move {
                calls.queries.fetch_add(1, Ordering::SeqCst);
                // Where a real query waits for the network, the other check may run.
                tokio::task::yield_now().await;
                named
            },
            move |_| async move {
                calls.renewals.fetch_add(1, Ordering::SeqCst);
                store_identity(key, renewed)
            },
        )
        .await
    }

    /// A leaf that is not yet due, pinned to `chain`: its key and fullchain.
    fn enrolled_under(chain: &str) -> (String, String) {
        let (cert, key, _) = leaf();
        store_identity(
            &key,
            &IssuedIdentity {
                fullchain: cert.clone(),
                chain: chain.to_string(),
            },
        )
        .unwrap();
        (key, cert)
    }

    /// The identity a renewal after a rotation stores: the same leaf, another chain.
    fn rotated(cert: &str) -> IssuedIdentity {
        let (chain, _, _) = leaf();
        IssuedIdentity {
            fullchain: cert.to_string(),
            chain,
        }
    }

    #[tokio::test]
    async fn the_same_trust_generation_renews_nothing() {
        let _keyring = keyring_store::memory();
        let _standard = workspace::enter(standard());
        let (key, cert) = enrolled_under(VECTOR_PEM);
        let calls = Calls::default();

        let named = Ok(Some(VECTOR_GENERATION.to_string()));
        let outcome = check(named, &key, &rotated(&cert), &calls).await;

        assert_eq!(outcome.unwrap(), None);
        assert_eq!(calls.seen(), (1, 0));
        assert_eq!(load_identity().unwrap().unwrap().2, VECTOR_PEM);
    }

    #[tokio::test]
    async fn a_new_trust_generation_renews_at_once() {
        let _keyring = keyring_store::memory();
        let _standard = workspace::enter(standard());
        let (key, cert) = enrolled_under(VECTOR_PEM);
        let renewed = rotated(&cert);
        let calls = Calls::default();

        let named = Ok(Some(trust_generation(&renewed.chain).unwrap()));
        let outcome = check(named, &key, &renewed, &calls).await;

        assert_eq!(outcome.unwrap(), Some(Renewal::NewTrust));
        assert_eq!(calls.seen(), (1, 1));
        assert_eq!(load_identity().unwrap().unwrap().2, renewed.chain);
    }

    #[tokio::test]
    async fn a_server_without_the_route_leaves_the_renewal_at_the_half() {
        let _keyring = keyring_store::memory();
        let _standard = workspace::enter(standard());
        let (key, cert) = enrolled_under(VECTOR_PEM);
        let calls = Calls::default();

        let outcome = check(Ok(None), &key, &rotated(&cert), &calls).await;

        assert_eq!(outcome.unwrap(), None);
        assert_eq!(calls.seen(), (1, 0));
    }

    #[tokio::test]
    async fn a_due_leaf_renews_without_asking_for_the_trust_generation() {
        let _keyring = keyring_store::memory();
        let _standard = workspace::enter(standard());
        let (_, key, _) = leaf();
        let due = IssuedIdentity {
            fullchain: fullchain(Some("admin")),
            chain: VECTOR_PEM.to_string(),
        };
        store_identity(&key, &due).unwrap();
        let calls = Calls::default();

        let named = Ok(Some(VECTOR_GENERATION.to_string()));
        let outcome = check(named, &key, &due, &calls).await;

        assert_eq!(outcome.unwrap(), Some(Renewal::HalfLife));
        assert_eq!(calls.seen(), (0, 1));
    }

    #[tokio::test]
    async fn without_an_identity_nothing_is_asked_or_renewed() {
        let _keyring = keyring_store::memory();
        let _standard = workspace::enter(standard());
        let (cert, key, _) = leaf();
        let calls = Calls::default();

        let named = Ok(Some(VECTOR_GENERATION.to_string()));
        let outcome = check(named, &key, &rotated(&cert), &calls).await;

        assert_eq!(outcome.unwrap(), None);
        assert_eq!(calls.seen(), (0, 0));
    }

    #[tokio::test]
    async fn a_failed_query_is_an_error_and_renews_nothing() {
        let _keyring = keyring_store::memory();
        let _standard = workspace::enter(standard());
        let (key, cert) = enrolled_under(VECTOR_PEM);
        let calls = Calls::default();

        let failed = Err(AppError::Validation(
            "the issuer answered 502 Bad Gateway: ".to_string(),
        ));
        let outcome = check(failed, &key, &rotated(&cert), &calls).await;

        match outcome {
            Err(AppError::Connection(msg)) => assert_eq!(
                msg,
                "trust generation: the issuer answered 502 Bad Gateway: "
            ),
            other => panic!("expected a connection error, got {other:?}"),
        }
        assert_eq!(calls.seen(), (1, 0));
    }

    #[tokio::test]
    async fn an_unreadable_pinned_chain_is_an_error_and_renews_nothing() {
        let _keyring = keyring_store::memory();
        let _standard = workspace::enter(standard());
        let (key, cert) = enrolled_under("not a bundle");
        let calls = Calls::default();

        let named = Ok(Some(VECTOR_GENERATION.to_string()));
        let outcome = check(named, &key, &rotated(&cert), &calls).await;

        assert!(
            matches!(outcome, Err(AppError::Validation(_))),
            "{outcome:?}"
        );
        assert_eq!(calls.seen(), (1, 0));
    }

    /// The sign-in and the hourly check may meet: both see the new generation, one renews.
    #[tokio::test]
    async fn two_checks_at_once_renew_once() {
        let _keyring = keyring_store::memory();
        let _standard = workspace::enter(standard());
        let (key, cert) = enrolled_under(VECTOR_PEM);
        let renewed = rotated(&cert);
        let generation = trust_generation(&renewed.chain).unwrap();
        let calls = Calls::default();

        let (first, second) = tokio::join!(
            check(Ok(Some(generation.clone())), &key, &renewed, &calls),
            check(Ok(Some(generation)), &key, &renewed, &calls),
        );

        let mut outcomes = [first.unwrap(), second.unwrap()];
        outcomes.sort_by_key(|outcome| outcome.is_some());
        assert_eq!(outcomes, [None, Some(Renewal::NewTrust)]);
        assert_eq!(calls.seen(), (2, 1));
    }

    /// A pinned server that never answers holds neither the sign-in nor the lock (R-1216).
    #[tokio::test]
    async fn a_query_without_an_answer_ends_at_the_budget_and_frees_the_lock() {
        let _keyring = keyring_store::memory();
        let _standard = workspace::enter(standard());
        let (key, cert) = enrolled_under(VECTOR_PEM);
        let calls = Calls::default();

        let outcome = maybe_renew_with(
            "https://gateway.test",
            std::time::Duration::from_millis(500),
            |_| async {
                calls.queries.fetch_add(1, Ordering::SeqCst);
                std::future::pending().await
            },
            |_| async {
                calls.renewals.fetch_add(1, Ordering::SeqCst);
                Ok(())
            },
        )
        .await;

        match outcome {
            Err(AppError::Connection(msg)) => {
                assert_eq!(msg, "certificate renewal: no result within 0.5 s")
            }
            other => panic!("expected a connection error, got {other:?}"),
        }
        assert_eq!(calls.seen(), (1, 0));
        // The next check takes the lock and runs.
        let named = Ok(Some(VECTOR_GENERATION.to_string()));
        assert_eq!(
            check(named, &key, &rotated(&cert), &calls).await.unwrap(),
            None
        );
        assert_eq!(calls.seen(), (2, 0));
    }

    /// The wait for a check that holds the lock counts against the budget too.
    #[tokio::test]
    async fn the_wait_for_the_lock_counts_against_the_budget() {
        let calls = Calls::default();

        let held = RENEWING.lock().await;
        let outcome = maybe_renew_with(
            "https://gateway.test",
            std::time::Duration::from_millis(100),
            |_| async {
                calls.queries.fetch_add(1, Ordering::SeqCst);
                Ok(None)
            },
            |_| async { Ok(()) },
        )
        .await;
        drop(held);

        assert!(
            matches!(outcome, Err(AppError::Connection(_))),
            "{outcome:?}"
        );
        assert_eq!(calls.seen(), (0, 0));
    }
}
