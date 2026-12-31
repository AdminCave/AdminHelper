// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//! Renewing the identity before it ends or when the server has a new trust chain.

use rustls::pki_types::pem::PemObject;
use rustls::pki_types::CertificateDer;
use serde::{Deserialize, Serialize};

use crate::context::AppContext;
use crate::error::AppError;

use super::client::enrolled_client;
use super::csr::{csr_for_existing_key, renew_proof};
use super::identity::{load_identity, parse_leaf, store_identity, Leaf};
use super::reset::on_blocking_thread;
use super::IssuedIdentity;

/// Body for `/ca/renew` (CSR only; the issuer derives the identity from the
/// presented client cert, verified by the gateway — not from the CSR).
#[derive(Debug, Serialize)]
struct RenewRequest<'a> {
    pub(super) csr: &'a str,
    proof: String,
}

/// Renew once the leaf is half through its lifetime (ADR 0001 §3.3) — overlap so
/// a briefly unreachable issuer never locks the user out.
const RENEWAL_FRACTION: f64 = 0.5;

// ── Renewal ────────────────────────────────────────────────────────────────

/// Whether the leaf in `cert_pem` is past `fraction` of its lifetime at
/// `now_unix` (seconds since the epoch). `now` is a parameter so the decision is
/// deterministically testable.
pub(super) fn needs_renewal(
    cert_pem: &str,
    fraction: f64,
    now_unix: i64,
) -> Result<bool, AppError> {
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
pub(super) async fn renew(ctx: &AppContext, server_url: &str) -> Result<(), AppError> {
    renew_with(ctx, enrolled_client(ctx)?, server_url).await
}

/// [`renew`] over `client`, which a test points at its own listener.
pub(super) async fn renew_with(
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
pub(super) static RENEWING: tokio::sync::Mutex<()> = tokio::sync::Mutex::const_new(());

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
pub(super) const RENEW_BUDGET: std::time::Duration = std::time::Duration::from_secs(30);

/// [`maybe_renew`] with the budget, the trust query and the renewal as parameters, for the
/// tests.
pub(super) async fn maybe_renew_with<'a, Q, QFut, R, RFut>(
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
pub(super) const MAX_TRUST_ANSWER: usize = 4 << 10;

/// The trust generation of a PEM bundle: SHA-256 over the DER bytes of its certificates in
/// their order, as lowercase hex. Other PEM sections and text around them do not count. The
/// ca-issuer computes the same over the `chain` it hands out, which the desktop pins as
/// `enroll|ca`.
pub(super) fn trust_generation(bundle: &str) -> Result<String, AppError> {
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
pub(super) async fn trust_generation_at(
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
