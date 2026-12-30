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

use serde::{Deserialize, Serialize};
use url::Url;

use crate::context::AppContext;
use crate::error::AppError;
use crate::session::{SessionState, SignedIn};

mod client;
mod csr;
mod export;
mod identity;
mod renew;
mod reset;

pub use client::enrolled_client;
pub use export::export_browser_p12;
pub use identity::{
    device_identity, holds_identity, is_enrolled, pinned_ca_fingerprint, IdentityCell,
    OLD_LEAF_UNREADABLE,
};
pub(crate) use identity::{held_leaf_expired_at, load_identity, reload_identity};
pub use renew::maybe_renew;
pub use reset::{purge_identity, reset_identity};

use client::enroll_client;
use csr::generate_key_and_csr;
use identity::{
    keyring_prefix, pending_replaces, probe_keyring, replace_identity, replaces_unreadable,
    settle_replaces, EnrollmentKind,
};
use reset::on_blocking_thread;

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

#[cfg(test)]
mod tests;
