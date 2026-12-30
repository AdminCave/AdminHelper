// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//! The identity in the keyring: storing, reading and judging it.

use std::sync::Arc;

use rustls::pki_types::pem::PemObject;
use rustls::pki_types::CertificateDer;
use zeroize::Zeroizing;

use crate::context::AppContext;
use crate::error::AppError;
use crate::keyring_store::{self, SecretStore};
use crate::models::DeviceIdentity;

use super::IssuedIdentity;

// Three entries — the key is the only secret; cert/ca are public but kept in the same secure
// store so `build_client` can load the identity without an AppHandle. The chains exceed one
// Windows Credential Manager entry; `keyring_store` stores them in parts there (R-1948). Each
// workspace has its own identity: the entries lie behind its keyring prefix (`keyring_key`).
pub(super) const KEYRING_KEY: &str = "enroll|key"; // the EC private key (PKCS#8 PEM)

pub(super) const KEYRING_CERT: &str = "enroll|cert"; // fullchain: leaf + access intermediate

pub(super) const KEYRING_CA: &str = "enroll|ca"; // chain: access intermediate + root

/// The fingerprint of a leaf this device reset while the server could not revoke
/// it (R-0224): the next enrollment names it as replaced, so its line goes then.
pub(super) const KEYRING_REPLACES: &str = "enroll|replaces";

// ── Identity storage (keyring) ────────────────────────────────────────────

/// The keyring prefix of the workspace of this process (R-0431). The launcher
/// has no workspace and so no identity: an error, never a key without a prefix.
pub(super) fn keyring_prefix(ctx: &AppContext) -> Result<String, AppError> {
    Ok(ctx.workspace()?.keyring_prefix())
}

/// The keyring key of the identity entry `entry` in the workspace of this process.
pub(super) fn keyring_key(ctx: &AppContext, entry: &str) -> Result<String, AppError> {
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
pub(super) struct HeldIdentity {
    pub(super) key: Option<Zeroizing<String>>,
    pub(super) cert: Option<String>,
    pub(super) ca: Option<String>,
}

/// The identity a context holds ([`AppContext::identity`]).
#[derive(Default)]
pub struct IdentityCell(std::sync::Mutex<IdentitySlot>);

/// The held identity with the generation it was read in; a reload bumps the generation,
/// so a read that a reload overlapped does not keep its result.
#[derive(Default)]
struct IdentitySlot {
    pub(super) generation: u64,
    pub(super) held: Option<Arc<HeldIdentity>>,
}

impl IdentityCell {
    fn slot(&self) -> std::sync::MutexGuard<'_, IdentitySlot> {
        self.0.lock().unwrap_or_else(|e| e.into_inner())
    }
}

/// The identity of the workspace of this process, read once; none in the launcher. A keyring
/// read that fails is an error (not held, read again next time): a caller that wants the
/// identity must not go on as if the device had none (R-2163).
pub(super) fn held_identity(ctx: &AppContext) -> Result<Option<Arc<HeldIdentity>>, AppError> {
    held_identity_with(ctx, |key| keyring_read(ctx, key))
}

pub(super) fn keyring_read(ctx: &AppContext, key: &str) -> Result<Option<String>, AppError> {
    keyring_store::blocking(|| ctx.secrets().try_get(key))
}

pub(super) fn held_identity_with(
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
pub(super) fn forget(ctx: &AppContext, entry: &str) {
    if let Ok(key) = keyring_key(ctx, entry) {
        let _ = ctx.secrets().delete(&key);
    }
}

/// Persist a renewed identity: key + fullchain + pinned CA chain. On renew the
/// key is unchanged (the cert is re-issued for the same key, see `renew`), so a
/// partial write can never produce a key/cert mismatch — the keyring's lack of
/// an atomic multi-entry swap is thereby moot. A new enrollment brings a new key
/// and goes through `replace_identity` instead.
pub(super) fn store_identity(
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
pub(super) fn replace_identity(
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

pub(super) fn pinned_ca_fingerprint_with(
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
pub(super) fn root_fingerprint_of_chain(chain_pem: &str) -> Option<String> {
    let cert = CertificateDer::pem_slice_iter(chain_pem.as_bytes())
        .last()?
        .ok()?;
    Some(crate::tofu::fingerprint(cert.as_ref()))
}

/// The fingerprint of the first PEM certificate in `chain_pem`. Split out so it
/// is unit-testable without a keyring.
pub(super) fn ca_fingerprint_of_chain(chain_pem: &str) -> Option<String> {
    let cert = CertificateDer::pem_slice_iter(chain_pem.as_bytes())
        .next()?
        .ok()?;
    Some(crate::tofu::fingerprint(cert.as_ref()))
}

/// SHA-256 (lowercase hex) of the stored leaf: the fullchain begins with it. An error when
/// the keyring read fails, so no caller takes it for "no leaf"; an entry that is damaged for
/// good is lost, and a leaf beside it still counts.
pub(super) fn leaf_fingerprint(ctx: &AppContext) -> Result<Option<String>, AppError> {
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
pub(super) fn leaf_unreadable(ctx: &AppContext) -> Result<bool, AppError> {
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
pub(super) fn identity_unusable(ctx: &AppContext) -> Result<bool, AppError> {
    match held_identity(ctx) {
        Err(AppError::KeyringDamaged(_)) => Ok(true),
        held => Ok(held?
            .and_then(|held| held.cert.as_deref().map(|cert| parse_leaf(cert).is_err()))
            .unwrap_or(false)),
    }
}

/// Whether an enrollment that names no old leaf (`replaces`) takes the place of one nobody could
/// read: it stays valid at the server, and only an administrator can revoke it.
pub(super) fn replaces_unreadable(
    ctx: &AppContext,
    replaces: Option<&str>,
) -> Result<bool, AppError> {
    if replaces.is_some() {
        return Ok(false);
    }
    let remembered = keyring_read(ctx, &keyring_key(ctx, KEYRING_REPLACES)?);
    Ok(matches!(remembered, Err(AppError::KeyringDamaged(_))) || leaf_unreadable(ctx)?)
}

/// What the settings and the renewal read from a leaf: its common name, if it
/// carries a readable one, and its validity in seconds since the epoch.
pub(super) struct Leaf {
    pub(super) common_name: Option<String>,
    pub(super) not_before: i64,
    pub(super) not_after: i64,
}

/// Parse the leaf, the first certificate of `cert_pem` (a fullchain begins with it).
pub(super) fn parse_leaf(cert_pem: &str) -> Result<Leaf, AppError> {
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
pub(super) fn leaf_expired_at(cert_pem: &str, now: i64) -> bool {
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
pub(super) enum EnrollmentKind {
    Device,
    Browser,
}

/// What an enrollment names as replaced (R-0224). The device's own enrollment
/// replaces the leaf it holds, else one it reset while the server was out of reach.
/// A browser certificate is a device of its own and replaces nothing — naming the
/// desktop's leaf there would revoke the desktop.
pub(super) fn replaces_for(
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
pub(super) fn pending_replaces(
    ctx: &AppContext,
    kind: EnrollmentKind,
) -> Result<Option<String>, AppError> {
    let Ok(key) = keyring_key(ctx, KEYRING_REPLACES) else {
        return Ok(None);
    };
    let leaf = leaf_fingerprint(ctx)?;
    let remembered = unless_damaged(keyring_read(ctx, &key))?;
    Ok(replaces_for(kind, leaf, remembered))
}

/// Once the new identity is stored, the remembered leaf has been named and is done
/// with; after a failed store it stays for the next enrollment.
pub(super) fn settle_replaces(ctx: &AppContext, stored: &Result<(), AppError>) {
    if stored.is_ok() {
        forget(ctx, KEYRING_REPLACES);
    }
}

/// The probe entry of [`probe_keyring`], beside the identity entries.
pub(super) const KEYRING_PROBE: &str = "enroll|probe";

/// Longer than the longest chain the identity stores (`KEYRING_CERT`, three certificates
/// with an RSA root), so a store that refuses the chains refuses the probe too.
const PROBE_LEN: usize = 8 * 1024;

/// Write an entry of chain length under `prefix` to `secrets`, read it back and delete it: a
/// keyring that cannot hold the identity fails here, before a one-time token is spent (R-2039).
pub(super) fn probe_keyring(secrets: &dyn SecretStore, prefix: &str) -> Result<(), AppError> {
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
