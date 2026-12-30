// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//! Giving up the identity: the revocation on the server and the deletion here.

use crate::context::AppContext;
use crate::error::AppError;

use super::client::enrolled_client;
use super::identity::{
    keyring_key, leaf_fingerprint, leaf_unreadable, reload_identity, KEYRING_CA, KEYRING_CERT,
    KEYRING_KEY, KEYRING_PROBE, KEYRING_REPLACES,
};
use super::ResetOutcome;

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
pub(super) async fn on_blocking_thread<T, W>(ctx: &AppContext, work: W) -> Result<T, AppError>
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
pub(super) async fn reset_with<F, Fut, C, CFut, M, MFut>(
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
pub(super) fn revoked_by(status: u16, body: &str) -> bool {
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
pub(super) fn clear_identity_with(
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
