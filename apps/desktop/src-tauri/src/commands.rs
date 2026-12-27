// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

use std::future::Future;
use std::path::{Path, PathBuf};
use std::time::Duration;

use tauri::ipc::{Channel, InvokeResponseBody};
use tauri::{Emitter, Manager, State};
use tauri_plugin_dialog::DialogExt;

use crate::ansible;
use crate::auth;
use crate::connection;
use crate::context::AppContext;
use crate::enrollment;
use crate::error::AppError;
use crate::frpc;
use crate::launcher::{self, Spawner};
use crate::models::{
    AuthSession, ClientInfo, Connection, ConnectionKind, DeviceIdentity, PasswordState, RdpOptions,
    Settings, TerminalExit, TunnelRefresh, TunnelStatus, VisitorBinding, WorkspaceContext,
    WorkspaceDraft, WorkspaceList,
};
use crate::password;
use crate::port_registry::PortRegistry;
use crate::probe::{self, ProbeTarget};
use crate::proxy;
use crate::pty::{self, PtyRegistry};
use crate::session::SessionState;
use crate::sftp;
use crate::storage;
use crate::sync;
use crate::tofu;
use crate::tunnel;
use crate::validation::validate_connection_input;
use crate::workspace::{self, Meta, Side, WorkspaceId};

/// Resolve the "allow self-signed certs" flag: an explicit per-call override, else
/// the persisted setting (default false on a missing/corrupt settings.json). The
/// single source so the default semantics can't drift across the commands. Only for
/// the calls without a session (login, enrollment with a one-time token, sync from a
/// URL); every call through the session takes the choice its sign-in made.
async fn self_signed_setting(ctx: &AppContext, explicit: Option<bool>) -> bool {
    if let Some(explicit) = explicit {
        return explicit;
    }
    let ctx = ctx.clone();
    blocking(move || storage::load_settings(&ctx).map(|s| s.allow_self_signed_certs))
        .await
        .unwrap_or(false)
}

/// Build the RDP launch options from the persisted settings — the borrow of
/// custom_size ties the returned RdpOptions to `settings`.
fn rdp_options(settings: &Settings) -> RdpOptions<'_> {
    RdpOptions {
        scaling_mode: settings.rdp_scaling_mode,
        window_mode: settings.rdp_window_mode,
        custom_size: settings.rdp_custom_size.as_deref(),
        performance_profile: settings.rdp_performance_profile,
    }
}

/// Checks whether the server certificate is valid. Returns true only if the
/// server is reachable with a publicly-trusted cert; any error (self-signed/
/// invalid cert, but also DNS/timeout/connection failures) returns false.
/// Only the server of this workspace ([`sign_in_target`]).
#[tauri::command]
pub async fn check_server_cert(
    ctx: State<'_, AppContext>,
    server_url: String,
) -> Result<bool, AppError> {
    check_server_cert_in(ctx.inner(), &server_url).await
}

/// [`check_server_cert`] in `ctx`.
async fn check_server_cert_in(ctx: &AppContext, sent: &str) -> Result<bool, AppError> {
    proxy::check_server_cert(&sign_in_target(ctx, sent, None)?).await
}

/// Build a redacted diagnostics report (version, OS, recent log tail) for a bug
/// report and return the path of the written file.
#[tauri::command]
pub async fn generate_diagnostics(
    app: tauri::AppHandle,
    ctx: State<'_, AppContext>,
) -> Result<String, AppError> {
    let ctx = ctx.inner().clone();
    blocking(move || crate::diagnostics::generate(&app, &ctx)).await
}

/// Forget the pinned (TOFU) certificate for a server, so the next connection
/// re-pins on first use. For recovering from a legitimate certificate rotation
/// after the pin-mismatch error. The pins belong to the device, not to a
/// workspace: only the server or sync source of this workspace
/// ([`workspace::own_url`]), never that of another one.
#[tauri::command]
pub async fn reset_server_cert_pin(
    ctx: State<'_, AppContext>,
    server_url: String,
) -> Result<(), AppError> {
    let ctx = ctx.inner().clone();
    blocking(move || reset_server_cert_pin_in(&ctx, &server_url)).await
}

/// [`reset_server_cert_pin`] in `ctx`.
fn reset_server_cert_pin_in(ctx: &AppContext, sent: &str) -> Result<(), AppError> {
    let (_, meta) = own_meta(ctx)?;
    tofu::forget_pin(ctx, &workspace::own_url(&meta, sent)?)?;
    Ok(())
}

/// Pin the certificate the user confirmed in the trust dialog, its `fingerprint` from
/// `ERR_TLS_UNKNOWN_ISSUER` (R-2041), for the server or sync source of this workspace
/// ([`workspace::own_url`]): the retry on the self-signed path accepts that certificate only.
#[tauri::command]
pub async fn pin_server_cert(
    ctx: State<'_, AppContext>,
    server_url: String,
    fingerprint: String,
) -> Result<(), AppError> {
    let ctx = ctx.inner().clone();
    blocking(move || pin_server_cert_in(&ctx, &server_url, &fingerprint)).await
}

/// [`pin_server_cert`] in `ctx`.
fn pin_server_cert_in(ctx: &AppContext, sent: &str, fingerprint: &str) -> Result<(), AppError> {
    let (_, meta) = own_meta(ctx)?;
    tofu::confirm_pin(ctx, &workspace::own_url(&meta, sent)?, fingerprint)
}

/// SHA-256 fingerprint of the CA pinned at enrollment (the root of the internal CA).
/// The provisioning tab embeds it as the agent's `--ca-fp`, so the agent's first
/// contact is verified instead of TOFU. None until enrolled, an error when it cannot be read.
#[tauri::command]
pub async fn pinned_ca_fingerprint(ctx: State<'_, AppContext>) -> Result<Option<String>, AppError> {
    let ctx = ctx.inner().clone();
    blocking(move || enrollment::pinned_ca_fingerprint(&ctx)).await
}

/// Opens a page of the AdminHelper docs in the default browser; `path` names the page
/// below `docs/` (the provisioning window's link, R-1596).
#[tauri::command]
pub async fn open_doc(path: String) -> Result<(), AppError> {
    let url = crate::doc_link::doc_url(&path)?;
    blocking(move || Ok(open::that(&url)?)).await
}

/// Name (CN) and expiry of this device's enrolled certificate, for the identity
/// line in the settings. None until enrolled; an error when the stored
/// certificate is unreadable — the UI then shows a fixed text, never the error.
#[tauri::command]
pub async fn device_identity(
    ctx: State<'_, AppContext>,
) -> Result<Option<DeviceIdentity>, AppError> {
    let ctx = ctx.inner().clone();
    blocking(move || enrollment::device_identity(&ctx)).await
}

/// Whether this device currently holds an enrolled mTLS identity. Drives the
/// visibility of the "reset device identity" action in the settings UI.
#[tauri::command]
pub async fn is_device_enrolled(ctx: State<'_, AppContext>) -> Result<bool, AppError> {
    let ctx = ctx.inner().clone();
    blocking(move || enrollment::is_enrolled(&ctx)).await
}

/// Reset this device's enrolled mTLS identity AND forget the TOFU pin for the
/// given server — the recovery path after a server reinstall / PKI re-creation.
/// Both are stale at once: while enrolled, `build_client` always uses the mTLS
/// `enrolled_client` (CA-pin), so dropping the identity makes the next connection
/// fall back to the self-signed/TOFU (or public-CA) path; clearing the stale leaf
/// pin in the same step lets that fallback re-pin instead of being rejected by
/// the old pin. The user must log in / re-enroll afterwards. The identity is
/// revoked at the server first, where it can be (R-0224); the outcome tells the
/// UI whether that happened. Only at the server of this workspace
/// ([`sign_in_target`]), where its purge would revoke it too. An `Err` when the
/// identity could not be deleted on this device (the message names a revoke that
/// happened; the pin then stays) or the pin could not be forgotten. The reset can be
/// repeated (without an identity it ends as `NotEnrolled` and forgets the pin again).
#[tauri::command]
pub async fn reset_device_identity(
    ctx: State<'_, AppContext>,
    server_url: String,
) -> Result<enrollment::ResetOutcome, AppError> {
    let ctx = ctx.inner();
    reset_device_identity_in(ctx, &server_url, |url| {
        let ctx = ctx.clone();
        blocking(move || tofu::forget_pin(&ctx, &url))
    })
    .await
}

/// [`reset_device_identity`] in `ctx`, `forget` forgetting the pin of the
/// server it is given.
async fn reset_device_identity_in<F, Fut>(
    ctx: &AppContext,
    sent: &str,
    forget: F,
) -> Result<enrollment::ResetOutcome, AppError>
where
    F: FnOnce(String) -> Fut,
    Fut: Future<Output = Result<(), AppError>>,
{
    let server_url = sign_in_target(ctx, sent, None)?;
    let outcome = enrollment::reset_identity(ctx, &server_url).await?;
    forget(server_url).await.map_err(|err| {
        AppError::Keyring(match outcome {
            enrollment::ResetOutcome::LocalOnly | enrollment::ResetOutcome::Unreadable => format!(
                "resetting the device identity: it was deleted on this device only, the server \
                 could not be asked to revoke it; {err}"
            ),
            _ => format!("resetting the device identity: {err}"),
        })
    })?;
    Ok(outcome)
}

/// The workspace of this process and its `workspace.json`. The launcher has none.
fn own_meta(ctx: &AppContext) -> Result<(WorkspaceId, Meta), AppError> {
    let ws = ctx.workspace()?;
    let meta = workspace::load_meta(&ws.id, &ws.data_dir(ctx.base()))?;
    Ok((ws.id.clone(), meta))
}

/// The URL a sign-in, an enrollment or a reset of the device identity of the workspace of this
/// process goes to, `sent` being the one the webview names ([`workspace::sign_in_url`]); for a
/// sign-in as `username`, only while no other workspace signs in to that server as that user
/// ([`workspace::check_sign_in_once`]). The launcher signs in nowhere.
fn sign_in_target(
    ctx: &AppContext,
    sent: &str,
    username: Option<&str>,
) -> Result<String, AppError> {
    let (id, meta) = own_meta(ctx)?;
    let url = workspace::sign_in_url(&meta, sent)?;
    if let Some(username) = username {
        workspace::check_sign_in_once(&id, &url, username, &workspace::metas(ctx.base())?)?;
    }
    Ok(url)
}

/// Decoupled enrollment (ADR 0003): enroll using a one-time token an admin minted
/// out-of-band and handed over, WITHOUT a prior login. Lets a brand-new client
/// obtain its cert under enforced mTLS, where it cannot reach the login on :443.
/// Only at the server of this workspace ([`sign_in_target`]). True if the old certificate of
/// this device could not be read, so nothing replaced it at the server.
#[tauri::command]
pub async fn enroll_with_token(
    ctx: State<'_, AppContext>,
    server_url: String,
    token: String,
    allow_self_signed: Option<bool>,
) -> Result<bool, AppError> {
    let ctx = ctx.inner().clone();
    let self_signed = self_signed_setting(&ctx, allow_self_signed).await;
    enroll_with_token_in(
        &ctx,
        &server_url,
        |url| {
            let (ctx, token) = (&ctx, &token);
            async move { enrollment::enroll_with_token(ctx, &url, token, self_signed).await }
        },
        |url| {
            let ctx = &ctx;
            async move { enrollment::reset_identity(ctx, &url).await }
        },
    )
    .await
}

/// [`enroll_with_token`] in `ctx`, `enroll` registering this device at the URL
/// it gets: the server of this workspace ([`sign_in_target`]). A workspace without a URL takes
/// the one of a registration that succeeded at once ([`storage::keep_enrolled_url`]): the
/// identity is that server's, and the purge revokes it there. A workspace that does not keep it
/// (it took another server while the registration waited, or its file does not write) would
/// hold an identity its purge cannot revoke where it was issued: `reset` revokes it there at
/// once (`enrollment::reset_identity`), and the registration fails.
async fn enroll_with_token_in<E, EnrollFut, R, ResetFut>(
    ctx: &AppContext,
    sent: &str,
    enroll: E,
    reset: R,
) -> Result<bool, AppError>
where
    E: FnOnce(String) -> EnrollFut,
    EnrollFut: Future<Output = Result<bool, AppError>>,
    R: FnOnce(String) -> ResetFut,
    ResetFut: Future<Output = Result<enrollment::ResetOutcome, AppError>>,
{
    let server_url = sign_in_target(ctx, sent, None)?;
    let unreadable = enroll(server_url.clone()).await?;
    if let Err(e) = storage::keep_enrolled_url(ctx, &server_url) {
        // The registration fails with `e` either way; the message says whether the identity
        // went or stays for the user's own reset, and what the caller does not learn otherwise.
        let failed = match reset(server_url).await {
            Ok(_) => format!("{e}; the new device identity is reset, register again"),
            Err(not_reset) => format!(
                "{e}; resetting it failed, the device identity stays, reset it in the \
                 settings: {not_reset}"
            ),
        };
        return Err(AppError::Validation(if unreadable {
            format!("{failed}; {}", enrollment::OLD_LEAF_UNREADABLE)
        } else {
            failed
        }));
    }
    Ok(unreadable)
}

/// Enroll a long-lived browser cert (A5c) at the signed-in server, write it as a
/// password-protected PKCS12 (.p12) to where the user saves it in the save dialog, and return
/// that path for them to import into their browser's cert store; `None` once the dialog is
/// cancelled, before anything is enrolled. Does not affect the desktop's own enrolled identity.
#[tauri::command]
pub async fn export_browser_p12(
    window: tauri::Window,
    ctx: State<'_, AppContext>,
    session: State<'_, SessionState>,
    password: String,
) -> Result<Option<String>, AppError> {
    // The dialog opens here, not in the webview: the webview names no path to write to.
    let Some(dest) = save_dialog(
        window,
        "adminhelper-browser.p12".into(),
        "PKCS12",
        &["p12", "pfx"],
    )
    .await?
    else {
        return Ok(None);
    };
    let der = enrollment::export_browser_p12(ctx.inner(), session.inner(), &password).await?;
    blocking(move || storage::write_browser_p12(&dest, &der))
        .await
        .map(Some)
}

/// Saves a CSV export to where the user saves it in the save dialog, which suggests `name`;
/// `None` once the dialog is cancelled.
#[tauri::command]
pub async fn write_export_csv(
    window: tauri::Window,
    name: String,
    content: String,
) -> Result<Option<String>, AppError> {
    let Some(dest) = save_dialog(window, name, "CSV", &["csv"]).await? else {
        return Ok(None);
    };
    blocking(move || storage::write_export_csv(&dest, &content))
        .await
        .map(Some)
}

/// The path the user picks in a save dialog over `window` that suggests `name`; `None` once it
/// is cancelled.
async fn save_dialog(
    window: tauri::Window,
    name: String,
    filter: &'static str,
    extensions: &'static [&'static str],
) -> Result<Option<PathBuf>, AppError> {
    let chosen = blocking(move || {
        Ok(window
            .dialog()
            .file()
            .set_parent(&window)
            .set_file_name(name)
            .add_filter(filter, extensions)
            .blocking_save_file())
    })
    .await?;
    chosen
        .map(|path| {
            path.into_path()
                .map_err(|e| AppError::Validation(e.to_string()))
        })
        .transpose()
}

/// TCP reachability of the given targets: connect time in ms, or null.
#[tauri::command]
pub async fn probe_targets(targets: Vec<ProbeTarget>) -> Result<Vec<Option<u64>>, AppError> {
    probe::probe_all(targets).await
}

/// Generic API proxy: forwards requests to the signed-in server via reqwest.
/// Works around WebView TLS restrictions for self-signed certs.
#[tauri::command]
pub async fn api_proxy(
    ctx: State<'_, AppContext>,
    session: State<'_, SessionState>,
    method: String,
    path: String,
    body: Option<String>,
) -> Result<serde_json::Value, AppError> {
    proxy::forward(ctx.inner(), session.inner(), &method, &path, body).await
}

#[tauri::command]
pub async fn load_connections(ctx: State<'_, AppContext>) -> Result<Vec<Connection>, AppError> {
    let ctx = ctx.inner().clone();
    blocking(move || storage::load_connections(&ctx)).await
}

/// What the main window reads is the base against which `save_settings` tells what it changed.
#[tauri::command]
pub async fn load_settings(
    ctx: State<'_, AppContext>,
    window: tauri::Window,
) -> Result<Settings, AppError> {
    let ctx = ctx.inner().clone();
    let label = window.label().to_string();
    blocking(move || storage::load_settings_for_window(&ctx, &label)).await
}

#[tauri::command]
pub async fn save_settings(ctx: State<'_, AppContext>, settings: Settings) -> Result<(), AppError> {
    let ctx = ctx.inner().clone();
    blocking(move || storage::save_settings(&ctx, &settings)).await
}

/// Loads the connections of the sync workspace of this process from the source it keeps
/// ([`sync_source`]), never with the device identity, and keeps them as its own.
#[tauri::command]
pub async fn sync_connections(
    ctx: State<'_, AppContext>,
    url: String,
) -> Result<Vec<Connection>, AppError> {
    let source = sync_source(&ctx, &url)?;
    let allow_self_signed = self_signed_setting(&ctx, None).await;
    sync::sync_connections(&ctx, source, allow_self_signed).await
}

/// The source a sync of the workspace of this process loads, `sent` being the one the webview
/// names ([`workspace::sync_url`]). The launcher syncs nothing.
fn sync_source(ctx: &AppContext, sent: &str) -> Result<String, AppError> {
    let (_, meta) = own_meta(ctx)?;
    workspace::sync_url(&meta, sent)
}

#[tauri::command]
pub async fn save_connections(
    ctx: State<'_, AppContext>,
    connections: Vec<Connection>,
) -> Result<(), AppError> {
    let ctx = ctx.inner().clone();
    blocking(move || storage::save_connections(&ctx, &connections)).await
}

/// Deadline around the blocking connect work. open_connection runs the RDP auth check
/// (xfreerdp +auth-only) and preflight synchronously; a hung NLA handshake after TCP accept
/// could otherwise block the whole webview forever. spawn_blocking moves it off the async
/// thread so the UI stays responsive, and the timeout turns an eternal freeze into an error
/// the user can act on (4.3). tauri::async_runtime::spawn_blocking — the crate's tokio only
/// enables the "time" feature, not "rt", so tokio::task::spawn_blocking isn't available.
pub(crate) const OPEN_CONNECTION_TIMEOUT: Duration = Duration::from_secs(30);

/// Runs `work` with a [`connection::Deadline`] of `timeout`. Past it, the command gives up
/// only if the work has not started anything yet; a start that came first is waited for and
/// its outcome returned, so no window opens after the timeout message.
pub(crate) async fn run_with_deadline<T, F>(timeout: Duration, work: F) -> Result<T, AppError>
where
    T: Send + 'static,
    F: FnOnce(&connection::Deadline) -> Result<T, AppError> + Send + 'static,
{
    let deadline = std::sync::Arc::new(connection::Deadline::new(timeout));
    let theirs = std::sync::Arc::clone(&deadline);
    let mut handle = tauri::async_runtime::spawn_blocking(move || work(&theirs));
    let joined = match tokio::time::timeout(timeout, &mut handle).await {
        Ok(joined) => joined,
        Err(_) if deadline.expire() => {
            return Err(AppError::Connection(
                connection::TIMEOUT_MESSAGE.to_string(),
            ))
        }
        Err(_) => handle.await,
    };
    joined.map_err(|e| AppError::Connection(format!("Verbindungsaufbau abgebrochen: {e}")))?
}

/// Rejects `connection` if it goes to a loopback port of another workspace's tunnel
/// ([`tunnel::reject_foreign_port`]), by the port map of the device and the workspace of this
/// process; the launcher has none and opens nothing. The map's file lock may wait: on a blocking
/// thread only.
pub(crate) fn reject_foreign_port(
    ctx: &AppContext,
    connection: &Connection,
    bindings: &[VisitorBinding],
) -> Result<(), AppError> {
    let owner = ctx.workspace()?.id.to_string();
    let others = PortRegistry::new(ctx.base()).local_ports_of_others(&owner)?;
    tunnel::reject_foreign_port(connection, &others, bindings)
}

/// Opens nothing at a loopback port of another workspace's tunnel; one a visitor of the frpc that
/// runs for the current sign-in listens on is this workspace's own.
#[allow(clippy::too_many_arguments)]
#[tauri::command]
pub async fn open_connection(
    app: tauri::AppHandle,
    ctx: State<'_, AppContext>,
    state: State<'_, frpc::FrpcState>,
    session: State<'_, SessionState>,
    connection: Connection,
    password: Option<String>,
    client: Option<ClientInfo>,
    correlation_id: Option<String>,
) -> Result<(), AppError> {
    let bindings = match session.current().await {
        Some(now) => frpc::bindings_for(state.inner(), &now.signed_in()),
        None => Vec::new(),
    };
    let ctx = ctx.inner().clone();
    run_with_deadline(OPEN_CONNECTION_TIMEOUT, move |deadline| {
        reject_foreign_port(&ctx, &connection, &bindings)?;
        let settings = storage::load_settings(&ctx)?;
        let cid = correlation_id.unwrap_or_default();
        let rdp = rdp_options(&settings);
        connection::open_connection(
            &ctx,
            &connection,
            password.as_deref(),
            client.as_ref(),
            rdp,
            settings.language.as_deref(),
            &cid,
            &app,
            deadline,
        )
    })
    .await
}

/// The local session history (R-1068) of a local or sync workspace; a server workspace asks the
/// server. A connection id is what the webview sends, so it is bounded before it lands in a file.
fn session_connection_id(connection_id: &str) -> Result<&str, AppError> {
    if connection_id.is_empty() || connection_id.len() > 255 {
        return Err(AppError::Validation("Invalid connection id".to_string()));
    }
    Ok(connection_id)
}

fn sessions_path(ctx: &AppContext) -> Result<std::path::PathBuf, AppError> {
    Ok(ctx.workspace_dir()?.join("sessions.json"))
}

/// Begins a session of the connection in the local history, with this computer as its device.
#[tauri::command]
pub async fn start_session(
    ctx: State<'_, AppContext>,
    connection_id: String,
) -> Result<connection::sessions::SessionEntry, AppError> {
    let ctx = ctx.inner().clone();
    blocking(move || {
        let id = session_connection_id(&connection_id)?;
        connection::sessions::start_at(
            &sessions_path(&ctx)?,
            id,
            connection::sessions::device_name(),
            chrono::Utc::now(),
        )
    })
    .await
}

#[tauri::command]
pub async fn end_session(ctx: State<'_, AppContext>, session_id: String) -> Result<(), AppError> {
    let ctx = ctx.inner().clone();
    blocking(move || {
        connection::sessions::end_at(&sessions_path(&ctx)?, &session_id, chrono::Utc::now())
    })
    .await
}

/// The newest `limit` (1–50) sessions of the connection in the local history.
#[tauri::command]
pub async fn list_sessions(
    ctx: State<'_, AppContext>,
    connection_id: String,
    limit: usize,
) -> Result<Vec<connection::sessions::SessionEntry>, AppError> {
    let ctx = ctx.inner().clone();
    blocking(move || {
        let id = session_connection_id(&connection_id)?;
        connection::sessions::list_at(
            &sessions_path(&ctx)?,
            id,
            limit.clamp(1, 50),
            chrono::Utc::now(),
        )
    })
    .await
}

/// The name of this computer, the device a server session is recorded with.
#[tauri::command]
pub fn device_name() -> Option<String> {
    connection::sessions::device_name()
}

/// A stored password opens only the target Rust resolves the credential connection (without one,
/// the opened connection) to, with the tunnel mappings and server connections the session fetched
/// (not ones the webview sends) and the bindings of the frpc that runs for that sign-in, all read
/// at one moment as the connection opens. Without a session there are none of them. A target at
/// a loopback port of another workspace's tunnel is refused before the password loads.
#[allow(clippy::too_many_arguments)]
#[tauri::command]
pub async fn open_connection_stored(
    app: tauri::AppHandle,
    ctx: State<'_, AppContext>,
    state: State<'_, frpc::FrpcState>,
    session: State<'_, SessionState>,
    connection: Connection,
    credential_connection: Option<Connection>,
    client: Option<ClientInfo>,
    correlation_id: Option<String>,
) -> Result<(), AppError> {
    let (tunnels, connections, bindings) = match session.current().await {
        Some(now) => {
            let bindings = frpc::bindings_for(state.inner(), &now.signed_in());
            (now.tunnels, now.connections, bindings)
        }
        None => Default::default(),
    };
    let ctx = ctx.inner().clone();
    run_with_deadline(OPEN_CONNECTION_TIMEOUT, move |deadline| {
        reject_foreign_port(&ctx, &connection, &bindings)?;
        let settings = storage::load_settings(&ctx)?;
        let cid = correlation_id.unwrap_or_default();
        let rdp = rdp_options(&settings);
        let credential = connection::CredentialConnection {
            connection: credential_connection.as_ref(),
            tunnels: &tunnels,
            connections: &connections,
            bindings: &bindings,
        };
        connection::open_connection_stored(
            &ctx,
            &app,
            &connection,
            credential,
            client.as_ref(),
            rdp,
            settings.language.as_deref(),
            &cid,
            deadline,
        )
    })
    .await
}

#[tauri::command]
pub async fn password_state(
    ctx: State<'_, AppContext>,
    connection: Connection,
) -> Result<PasswordState, AppError> {
    let ctx = ctx.inner().clone();
    blocking(move || password::password_state(&ctx, &connection)).await
}

#[tauri::command]
pub async fn save_password(
    ctx: State<'_, AppContext>,
    connection: Connection,
    password: String,
) -> Result<(), AppError> {
    let ctx = ctx.inner().clone();
    blocking(move || password::save_password(&ctx, &connection, &password)).await
}

#[tauri::command]
pub async fn delete_password(
    ctx: State<'_, AppContext>,
    connection: Connection,
) -> Result<(), AppError> {
    let ctx = ctx.inner().clone();
    blocking(move || password::delete_password(&ctx, &connection)).await
}

/// Signs in at the server of this workspace, as a user no other workspace signs in to it as
/// ([`sign_in_target`]); both are checked before the password leaves.
#[tauri::command]
pub async fn login(
    app: tauri::AppHandle,
    ctx: State<'_, AppContext>,
    session: State<'_, SessionState>,
    server_url: String,
    username: String,
    password: String,
    allow_self_signed: Option<bool>,
) -> Result<AuthSession, AppError> {
    let server_url = sign_in_target(&ctx, &server_url, Some(&username))?;
    let self_signed = self_signed_setting(&ctx, allow_self_signed).await;
    let user = auth::login(
        ctx.inner(),
        session.inner(),
        &server_url,
        &username,
        &password,
        self_signed,
    )
    .await?;
    let renewal = app.state::<crate::renewal::RenewalState>().inner().clone();
    crate::renewal::start(app, renewal, session.inner()).await;
    Ok(user)
}

/// Changes the signed-in user's own password; the UI signs out afterwards, as the server ended
/// every session of the account.
#[tauri::command]
pub async fn change_password(
    ctx: State<'_, AppContext>,
    session: State<'_, SessionState>,
    current_password: String,
    new_password: String,
) -> Result<(), AppError> {
    auth::change_password(
        ctx.inner(),
        session.inner(),
        &current_password,
        &new_password,
    )
    .await
}

/// Signs out; no terminal session and no detached window outlives the sign-in.
#[tauri::command]
pub async fn logout(
    app: tauri::AppHandle,
    ctx: State<'_, AppContext>,
    session: State<'_, SessionState>,
) -> Result<(), AppError> {
    // destroy, not close: close raises CloseRequested, which main would take for the user
    // closing the window through its title bar.
    for (label, window) in app.webview_windows() {
        if detached_id(&label).is_some() {
            let _ = window.destroy();
        }
    }
    app.state::<PtyRegistry>().close_all();
    // The UI ends the RDP sessions before; one that died or never got there leaves them running.
    crate::rdp_embedded::window::close_all_of(
        &app,
        pty::MAIN,
        app.state::<crate::rdp_embedded::RdpSessions>().inner(),
    );
    crate::renewal::stop(app.state::<crate::renewal::RenewalState>().inner());
    auth::logout(ctx.inner(), session.inner()).await
}

#[tauri::command]
pub async fn fetch_connections_jwt(
    ctx: State<'_, AppContext>,
    session: State<'_, SessionState>,
) -> Result<Vec<Connection>, AppError> {
    sync::fetch_connections_jwt(&ctx, session.inner()).await
}

/// The reconciliation of `refresh_tunnel`, reporting only the status.
#[tauri::command]
pub async fn start_tunnel(
    app: tauri::AppHandle,
    ctx: State<'_, AppContext>,
    state: State<'_, frpc::FrpcState>,
    lock: State<'_, frpc::RefreshLock>,
    session: State<'_, SessionState>,
) -> Result<TunnelStatus, AppError> {
    let refresh = refresh_tunnel(app, ctx, state, lock, session).await?;
    Ok(refresh.status)
}

#[tauri::command]
pub async fn refresh_tunnel(
    app: tauri::AppHandle,
    ctx: State<'_, AppContext>,
    state: State<'_, frpc::FrpcState>,
    lock: State<'_, frpc::RefreshLock>,
    session: State<'_, SessionState>,
) -> Result<TunnelRefresh, AppError> {
    let frpc_state = state.inner().clone();
    frpc::refresh_tunnel(ctx.inner(), app, frpc_state, lock.inner(), session.inner()).await
}

#[tauri::command]
pub fn stop_tunnel(state: State<'_, frpc::FrpcState>) -> Result<(), AppError> {
    frpc::stop_frpc(state.inner())
}

#[tauri::command]
pub fn tunnel_status(state: State<'_, frpc::FrpcState>) -> TunnelStatus {
    frpc::tunnel_status(state.inner())
}

#[tauri::command]
pub async fn start_notification_stream(
    app: tauri::AppHandle,
    state: State<'_, crate::notifications::StreamState>,
    session: State<'_, SessionState>,
) -> Result<(), AppError> {
    let stream_state = state.inner().clone();
    crate::notifications::start(app, stream_state, session.inner()).await
}

#[tauri::command]
pub fn stop_notification_stream(state: State<'_, crate::notifications::StreamState>) {
    crate::notifications::stop(state.inner());
}

#[tauri::command]
pub async fn fetch_tunnels(
    ctx: State<'_, AppContext>,
    session: State<'_, SessionState>,
) -> Result<Vec<tunnel::TunnelMapping>, AppError> {
    tunnel::fetch_tunnels(ctx.inner(), session.inner()).await
}

/// Resolves against where the visitors of the frpc that runs for the current sign-in listen;
/// while none runs for it, and without a session, a tunnel target stays as it is. A target that
/// ends at a loopback port of another workspace's tunnel is an error.
#[tauri::command]
pub async fn resolve_connection(
    ctx: State<'_, AppContext>,
    state: State<'_, frpc::FrpcState>,
    session: State<'_, SessionState>,
    connection: Connection,
    tunnels: Vec<tunnel::TunnelMapping>,
) -> Result<tunnel::ResolvedConnection, AppError> {
    let bindings = match session.current().await {
        Some(now) => frpc::bindings_for(state.inner(), &now.signed_in()),
        None => Vec::new(),
    };
    let resolved = tunnel::resolve_connection(&connection, &tunnels, &bindings);
    let target = resolved.connection.clone();
    let ctx = ctx.inner().clone();
    // Nothing opens here, so nothing claims the deadline's start.
    run_with_deadline(OPEN_CONNECTION_TIMEOUT, move |_| {
        reject_foreign_port(&ctx, &target, &bindings)
    })
    .await?;
    Ok(resolved)
}

// ── Embedded terminal (R-1069): ssh in a pseudo console of this process ──

/// What the embedded terminal starts for `connection`: the `ssh` found in `PATH`, taken only as
/// an absolute path so no working directory decides which program runs, with the argv the OS
/// terminal gets and no shell in between, in `home`.
fn ssh_spawn(
    connection: &Connection,
    ssh: Option<PathBuf>,
    home: Option<PathBuf>,
) -> Result<pty::Spawn, AppError> {
    validate_connection_input(connection)?;
    if connection.kind != ConnectionKind::Ssh {
        return Err(AppError::Validation(
            "the embedded terminal opens SSH connections only".to_string(),
        ));
    }
    let program = ssh
        .filter(|path| path.is_absolute())
        .ok_or_else(|| AppError::Connection("ssh was not found in PATH".to_string()))?;
    Ok(pty::Spawn {
        program,
        args: connection::ssh::build_ssh_args(connection)?,
        env: vec![("TERM".to_string(), "xterm-256color".to_string())],
        cwd: home,
        cleanup: None,
        broadcast: true,
        control_path: None,
        sftp: None,
    })
}

/// What the embedded terminal starts to store the monitoring credential `credential_ref` on the
/// host of `connection` (R-1225): `ssh_spawn` with the argv of the fixed remote action. The
/// secret goes from the keyboard to the host only: no broadcast of the snippet panel reaches
/// the session, where it would land in the prompt, and no SFTP channel comes with it.
fn ssh_credential_spawn(
    connection: &Connection,
    credential_ref: &str,
    ssh: Option<PathBuf>,
    home: Option<PathBuf>,
) -> Result<pty::Spawn, AppError> {
    let spawn = ssh_spawn(connection, ssh, home)?;
    Ok(pty::Spawn {
        args: connection::ssh::build_credential_args(connection, credential_ref)?,
        broadcast: false,
        ..spawn
    })
}

/// What the embedded terminal starts to show the journal of the service `unit` on the host of
/// `connection` (R-1226): `ssh_spawn` with the argv of the fixed remote action. A broadcast of
/// the snippet panel has no prompt to land in, and no SFTP channel comes with it.
fn ssh_journal_spawn(
    connection: &Connection,
    unit: &str,
    platform: connection::ssh::JournalPlatform,
    ssh: Option<PathBuf>,
    home: Option<PathBuf>,
) -> Result<pty::Spawn, AppError> {
    let spawn = ssh_spawn(connection, ssh, home)?;
    Ok(pty::Spawn {
        args: connection::ssh::build_journal_args(connection, unit, platform)?,
        broadcast: false,
        ..spawn
    })
}

/// `spawn` holding its connection for the SFTP channel of the session (R-1072): the socket in
/// `dir`, which goes with the end of the session.
fn with_control_master(mut spawn: pty::Spawn, dir: PathBuf) -> pty::Spawn {
    let path = dir.join(connection::ssh::CONTROL_SOCKET);
    let mut args = connection::ssh::control_args(&path, true);
    args.append(&mut spawn.args);
    spawn.args = args;
    spawn.cleanup = Some(dir);
    spawn.control_path = Some(path);
    spawn
}

/// `spawn` with the argv of its SFTP channel (R-1072), over its ControlMaster socket when it
/// holds one.
fn with_sftp(mut spawn: pty::Spawn, connection: &Connection) -> Result<pty::Spawn, AppError> {
    spawn.sftp = Some(connection::ssh::build_sftp_args(
        connection,
        spawn.control_path.as_deref(),
    )?);
    Ok(spawn)
}

/// A fresh 0700 directory for the ControlMaster socket of a session; none on Windows, whose
/// OpenSSH has no ControlMaster.
fn control_dir() -> Result<Option<PathBuf>, AppError> {
    if cfg!(windows) {
        return Ok(None);
    }
    let base = connection::ssh::control_dir_base(&std::env::temp_dir());
    Ok(Some(ansible::create_private_dir(
        &base,
        connection::ssh::CONTROL_DIR_PREFIX,
    )?))
}

/// Opens `connection`, resolved as for `open_connection`, in the embedded terminal: `ssh` in a
/// pseudo console of `cols`×`rows`, whose session id it returns. `output` gets the output as
/// `Raw` blocks, then one `TerminalExit` as `Json`. Like `open_connection` it opens nothing at
/// a loopback port of another workspace's tunnel, and the launcher opens nothing.
#[allow(clippy::too_many_arguments)]
#[tauri::command]
pub async fn terminal_open_ssh(
    window: tauri::Window,
    ctx: State<'_, AppContext>,
    state: State<'_, frpc::FrpcState>,
    session: State<'_, SessionState>,
    connection: Connection,
    cols: u16,
    rows: u16,
    output: Channel<InvokeResponseBody>,
) -> Result<u64, AppError> {
    may_open_terminal(window.label())?;
    let app = window.app_handle().clone();
    let bindings = match session.current().await {
        Some(now) => frpc::bindings_for(state.inner(), &now.signed_in()),
        None => Vec::new(),
    };
    let spawn = ssh_spawn(
        &connection,
        crate::terminal::which("ssh"),
        app.path().home_dir().ok(),
    )?;
    let owner = window.label().to_string();
    let ctx = ctx.inner().clone();
    blocking(move || {
        reject_foreign_port(&ctx, &connection, &bindings)?;
        let spawn = match control_dir()? {
            Some(dir) => with_control_master(spawn, dir),
            None => spawn,
        };
        // A start that fails leaves the directory to us.
        let dir = spawn.cleanup.clone();
        with_sftp(spawn, &connection)
            .and_then(|spawn| {
                app.state::<PtyRegistry>()
                    .open(spawn, cols, rows, &owner, channel_sink(output))
            })
            .inspect_err(|_| {
                if let Some(dir) = &dir {
                    let _ = std::fs::remove_dir_all(dir);
                }
            })
    })
    .await
}

/// Opens the embedded terminal on the host of `connection`, resolved as for `terminal_open_ssh`,
/// with one fixed action: the agent stores the monitoring credential `credential_ref`, which the
/// admin types there (R-1225). The UI hands over the ref only, never a command; the session
/// ends with the action. Main only, as the capability of a detached window lacks it.
#[allow(clippy::too_many_arguments)]
#[tauri::command]
pub async fn terminal_open_ssh_credential(
    window: tauri::Window,
    ctx: State<'_, AppContext>,
    state: State<'_, frpc::FrpcState>,
    session: State<'_, SessionState>,
    connection: Connection,
    credential_ref: String,
    cols: u16,
    rows: u16,
    output: Channel<InvokeResponseBody>,
) -> Result<u64, AppError> {
    if window.label() != pty::MAIN {
        return Err(AppError::Validation(
            "only the main window stores a credential".into(),
        ));
    }
    let app = window.app_handle().clone();
    let bindings = match session.current().await {
        Some(now) => frpc::bindings_for(state.inner(), &now.signed_in()),
        None => Vec::new(),
    };
    let spawn = ssh_credential_spawn(
        &connection,
        &credential_ref,
        crate::terminal::which("ssh"),
        app.path().home_dir().ok(),
    )?;
    let owner = window.label().to_string();
    let ctx = ctx.inner().clone();
    blocking(move || {
        reject_foreign_port(&ctx, &connection, &bindings)?;
        app.state::<PtyRegistry>()
            .open(spawn, cols, rows, &owner, channel_sink(output))
    })
    .await
}

/// Opens the embedded terminal on the host of `connection`, resolved as for `terminal_open_ssh`,
/// with one fixed action: the last log lines of the service `unit` on the host's `platform`
/// (journal, event log or syslog), read with the rights of the admin's login, stored nowhere
/// (R-1226, R-1391, "Mehr Log"). The UI hands over the service name and the platform only, never
/// a command; the session ends with the action. Main only, as the capability of a
/// detached window lacks it.
#[allow(clippy::too_many_arguments)]
#[tauri::command]
pub async fn terminal_open_ssh_journal(
    window: tauri::Window,
    ctx: State<'_, AppContext>,
    state: State<'_, frpc::FrpcState>,
    session: State<'_, SessionState>,
    connection: Connection,
    unit: String,
    platform: connection::ssh::JournalPlatform,
    cols: u16,
    rows: u16,
    output: Channel<InvokeResponseBody>,
) -> Result<u64, AppError> {
    if window.label() != pty::MAIN {
        return Err(AppError::Validation(
            "only the main window shows a journal".into(),
        ));
    }
    let app = window.app_handle().clone();
    let bindings = match session.current().await {
        Some(now) => frpc::bindings_for(state.inner(), &now.signed_in()),
        None => Vec::new(),
    };
    let spawn = ssh_journal_spawn(
        &connection,
        &unit,
        platform,
        crate::terminal::which("ssh"),
        app.path().home_dir().ok(),
    )?;
    let owner = window.label().to_string();
    let ctx = ctx.inner().clone();
    blocking(move || {
        reject_foreign_port(&ctx, &connection, &bindings)?;
        app.state::<PtyRegistry>()
            .open(spawn, cols, rows, &owner, channel_sink(output))
    })
    .await
}

/// The sink of a session's channel: output as `Raw` blocks, the end as one `TerminalExit`, and
/// after the replay of `terminal_attach` `{"replayed": true}` as `Json`.
fn channel_sink(output: Channel<InvokeResponseBody>) -> impl FnMut(pty::Output) -> bool + Send {
    move |out| match out {
        pty::Output::Data(bytes) => output.send(InvokeResponseBody::Raw(bytes)).is_ok(),
        pty::Output::Replayed => output
            .send(InvokeResponseBody::Json(r#"{"replayed":true}"#.to_string()))
            .is_ok(),
        pty::Output::Exit(exit_code) => serde_json::to_string(&TerminalExit { exit_code })
            .is_ok_and(|json| output.send(InvokeResponseBody::Json(json)).is_ok()),
    }
}

/// Moves session `id` to `output` and the calling window: the kept output first, then
/// `{"replayed": true}`, then what follows, as `terminal_open_ssh` sends it. The terminal must
/// not answer the queries in the replay. The channel before gets nothing more.
#[tauri::command]
pub fn terminal_attach(
    window: tauri::Window,
    registry: State<'_, PtyRegistry>,
    id: u64,
    output: Channel<InvokeResponseBody>,
) -> Result<(), AppError> {
    may_reach(window.label(), id)?;
    registry.attach(id, window.label(), channel_sink(output))
}

/// The label of the window session `id` is detached into.
pub fn detached_label(id: u64) -> String {
    format!("terminal-{id}")
}

/// The session a detached window's `label` shows; `None` for any other window.
pub fn detached_id(label: &str) -> Option<u64> {
    let id = label.strip_prefix("terminal-")?;
    // `u64::from_str` would also take "+5", a label no detached window has.
    if id.is_empty() || !id.bytes().all(|b| b.is_ascii_digit()) {
        return None;
    }
    id.parse().ok()
}

/// Main reaches every session, a detached window its own one only, any other window none.
/// The capability of `terminal-*` windows limits the commands; this limits the sessions.
fn may_reach(label: &str, id: u64) -> Result<(), AppError> {
    if label == pty::MAIN || detached_id(label) == Some(id) {
        Ok(())
    } else {
        Err(AppError::Validation(format!(
            "this window cannot reach terminal session {id}"
        )))
    }
}

/// Only main opens sessions: the capability of a detached window does not grant
/// `terminal_open_ssh`, and its `SshTerminal` reconnects nothing.
fn may_open_terminal(label: &str) -> Result<(), AppError> {
    if label == pty::MAIN {
        Ok(())
    } else {
        Err(AppError::Validation(
            "this window cannot open a terminal session".into(),
        ))
    }
}

#[derive(Clone, serde::Serialize)]
struct TerminalWindow {
    id: u64,
}

/// Opens session `id` in a window of its own, `terminal-<id>`, at the UI route
/// `#/detached/<id>`; that window attaches itself. An open one comes to the front. Async: on
/// Windows a window built from a sync command waits on the event loop it runs in.
#[tauri::command]
pub async fn terminal_detach(
    window: tauri::Window,
    id: u64,
    title: String,
) -> Result<(), AppError> {
    if window.label() != pty::MAIN {
        return Err(AppError::Validation(
            "only the main window detaches a session".into(),
        ));
    }
    let app = window.app_handle();
    if !app.state::<PtyRegistry>().has(id) {
        return Err(AppError::Validation(format!("no terminal session {id}")));
    }
    let label = detached_label(id);
    if let Some(open) = app.get_webview_window(&label) {
        return open.set_focus().map_err(window_error);
    }
    let url = tauri::WebviewUrl::App(format!("index.html#/detached/{id}").into());
    tauri::WebviewWindowBuilder::new(app, label, url)
        .on_navigation(crate::stay_on_app)
        .title(title)
        .inner_size(900.0, 560.0)
        .resizable(true)
        .build()
        .map(|_| ())
        .map_err(window_error)
}

/// Closes the detached window of session `id` and tells main, which attaches it as a tab.
#[tauri::command]
pub fn terminal_dock(window: tauri::Window, id: u64) -> Result<(), AppError> {
    may_reach(window.label(), id)?;
    let app = window.app_handle();
    let label = detached_label(id);
    if let Some(detached) = app.get_webview_window(&label) {
        // destroy raises no window event (unlike close, whose CloseRequested main takes for the
        // title bar), so the session goes back to main here.
        detached.destroy().map_err(window_error)?;
        app.state::<PtyRegistry>().hand_back(&label);
    }
    app.emit_to(pty::MAIN, "terminal-docked", TerminalWindow { id })
        .map_err(window_error)
}

/// The window events of a detached window: closing it through its title bar is reported to
/// main (`terminal-window-closed`); once it is gone, main holds its session, without a sink.
pub fn on_detached_window_event(window: &tauri::Window, event: &tauri::WindowEvent) {
    let Some(id) = detached_id(window.label()) else {
        return;
    };
    match event {
        tauri::WindowEvent::CloseRequested { .. } => {
            let _ = window.emit_to(pty::MAIN, "terminal-window-closed", TerminalWindow { id });
        }
        tauri::WindowEvent::Destroyed => {
            window.state::<PtyRegistry>().hand_back(window.label());
        }
        _ => {}
    }
}

fn window_error(error: tauri::Error) -> AppError {
    AppError::Io(std::io::Error::other(error.to_string()))
}

/// Typed input for session `id`, bytes as they are. On a blocking thread: the write waits
/// while the program does not read.
#[tauri::command]
pub async fn terminal_write(window: tauri::Window, id: u64, data: Vec<u8>) -> Result<(), AppError> {
    may_reach(window.label(), id)?;
    let app = window.app_handle().clone();
    blocking(move || app.state::<PtyRegistry>().write(id, &data)).await
}

/// Acknowledges `bytes` of output of session `id` that its terminal has parsed: past
/// [`pty`]'s window of unacknowledged output its program waits (R-1971).
#[tauri::command]
pub fn terminal_ack(
    window: tauri::Window,
    registry: State<'_, PtyRegistry>,
    id: u64,
    bytes: usize,
) -> Result<(), AppError> {
    may_reach(window.label(), id)?;
    registry.ack(id, bytes);
    Ok(())
}

/// Writes `data` to every running SSH session of this workspace, whichever window shows it,
/// and returns how many it reached: the snippet panel with broadcast on (R-1071). Main only,
/// as a detached window reaches its own session alone.
#[tauri::command]
pub async fn terminal_broadcast(window: tauri::Window, data: Vec<u8>) -> Result<u32, AppError> {
    if window.label() != pty::MAIN {
        return Err(AppError::Validation(
            "only the main window broadcasts".into(),
        ));
    }
    let app = window.app_handle().clone();
    blocking(move || Ok(app.state::<PtyRegistry>().broadcast(&data))).await
}

/// Switches the broadcast of the snippet panel (R-1071) and tells every window with
/// `terminal-broadcast` (the new state), the detached ones among them: each shows the warning
/// while it is on. Main only, as the broadcast.
#[tauri::command]
pub fn terminal_set_broadcast(
    window: tauri::Window,
    registry: State<'_, PtyRegistry>,
    on: bool,
) -> Result<(), AppError> {
    if window.label() != pty::MAIN {
        return Err(AppError::Validation(
            "only the main window switches the broadcast".into(),
        ));
    }
    registry.set_broadcasting(on);
    window
        .app_handle()
        .emit("terminal-broadcast", on)
        .map_err(window_error)
}

/// Whether the broadcast is on: a window asks once it listens to `terminal-broadcast`.
#[tauri::command]
pub fn terminal_broadcast_state(registry: State<'_, PtyRegistry>) -> bool {
    registry.broadcasting()
}

// ── SFTP of a terminal session (R-1072): main only, as the file panel sits in main ──

/// The SFTP channel of `session` once it has signed in ([`sftp::wait_for_sign_in`], R-1174).
async fn sftp_channel(
    window: &tauri::Window,
    session: u64,
) -> Result<(PathBuf, Vec<String>), AppError> {
    sftp::wait_for_sign_in(
        || window.state::<PtyRegistry>().sftp(session),
        sftp::SIGN_IN_WAIT,
        sftp::SIGN_IN_POLL,
    )
    .await
}

/// The entries of `path` on the host of `session`; `.` is the login directory.
#[tauri::command]
pub async fn sftp_list(
    window: tauri::Window,
    session: u64,
    path: String,
) -> Result<sftp::SftpListing, AppError> {
    if window.label() != pty::MAIN {
        return Err(AppError::Validation(
            "only the main window reaches the files of a session".into(),
        ));
    }
    let (program, args) = sftp_channel(&window, session).await?;
    sftp::list(program.as_os_str(), &args, &path).await
}

#[tauri::command]
pub async fn sftp_mkdir(window: tauri::Window, session: u64, path: String) -> Result<(), AppError> {
    if window.label() != pty::MAIN {
        return Err(AppError::Validation(
            "only the main window reaches the files of a session".into(),
        ));
    }
    let (program, args) = sftp_channel(&window, session).await?;
    sftp::mkdir(program.as_os_str(), &args, &path).await
}

/// Uploads the files the user picks in the file dialog into `dir` on the host of `session`,
/// `progress` hearing each step; `None` once the dialog is cancelled. A file that exists there
/// stays and is named in `existing`: `sftp_upload_dropped` with the returned `drop` and
/// `overwrite` replaces it.
#[tauri::command]
pub async fn sftp_upload(
    window: tauri::Window,
    session: u64,
    dir: String,
    progress: Channel<sftp::SftpTransfer>,
) -> Result<Option<sftp::SftpUploaded>, AppError> {
    if window.label() != pty::MAIN {
        return Err(AppError::Validation(
            "only the main window reaches the files of a session".into(),
        ));
    }
    let (program, args) = sftp_channel(&window, session).await?;
    let parent = window.clone();
    // The dialog waits for the user, and must not on the main thread.
    let picked = blocking(move || {
        Ok(parent
            .dialog()
            .file()
            .set_parent(&parent)
            .blocking_pick_files())
    })
    .await?;
    let Some(picked) = picked else {
        return Ok(None);
    };
    let paths = picked
        .into_iter()
        .map(|path| {
            path.into_path()
                .map_err(|e| AppError::Validation(e.to_string()))
        })
        .collect::<Result<Vec<_>, _>>()?;
    let drop = window.state::<sftp::Picks>().put(pty::MAIN, paths).drop;
    let cancel = window.state::<sftp::Transfers>().begin(session);
    upload_picked(
        &window, &program, &args, &dir, drop, false, &cancel, &progress,
    )
    .await
    .map(Some)
}

/// Uploads the files of `drop` that are not there yet into `dir` on the host of `session`:
/// the last files dropped on main (`sftp-drop`) or picked by `sftp_upload`, an older number is
/// refused, and so is a drop with a folder in it.
#[tauri::command]
pub async fn sftp_upload_dropped(
    window: tauri::Window,
    session: u64,
    dir: String,
    drop: u64,
    overwrite: bool,
    progress: Channel<sftp::SftpTransfer>,
) -> Result<sftp::SftpUploaded, AppError> {
    if window.label() != pty::MAIN {
        return Err(AppError::Validation(
            "only the main window reaches the files of a session".into(),
        ));
    }
    let (program, args) = sftp_channel(&window, session).await?;
    let cancel = window.state::<sftp::Transfers>().begin(session);
    upload_picked(
        &window, &program, &args, &dir, drop, overwrite, &cancel, &progress,
    )
    .await
}

/// Uploads what is left of `drop`, one file after the other; each one done leaves the drop, so
/// a second call with `overwrite` replaces only those that existed. A cancel ends the file in
/// work and leaves the rest.
#[allow(clippy::too_many_arguments)]
async fn upload_picked(
    window: &tauri::Window,
    program: &Path,
    args: &[String],
    dir: &str,
    drop: u64,
    overwrite: bool,
    cancel: &sftp::Cancel,
    progress: &Channel<sftp::SftpTransfer>,
) -> Result<sftp::SftpUploaded, AppError> {
    let picks = window.state::<sftp::Picks>();
    let mut result = sftp::SftpUploaded {
        drop,
        uploaded: 0,
        existing: Vec::new(),
    };
    for file in picks.files(pty::MAIN, drop)? {
        let name = sftp::name_of(&file);
        let mut report = |done, total| {
            let _ = progress.send(sftp::SftpTransfer {
                name: name.clone(),
                done,
                total,
            });
        };
        match sftp::upload(
            program.as_os_str(),
            args,
            &file,
            dir,
            overwrite,
            cancel,
            &mut report,
        )
        .await
        {
            Ok(()) => {
                picks.done(pty::MAIN, drop, &file);
                result.uploaded += 1;
            }
            Err(AppError::SftpExists(name)) => result.existing.push(name),
            Err(e) => return Err(e),
        }
    }
    Ok(result)
}

/// Downloads the file `path` from the host of `session` to where the user saves it,
/// `progress` hearing each step; `false` once the dialog is cancelled.
#[tauri::command]
pub async fn sftp_download(
    window: tauri::Window,
    session: u64,
    path: String,
    progress: Channel<sftp::SftpTransfer>,
) -> Result<bool, AppError> {
    if window.label() != pty::MAIN {
        return Err(AppError::Validation(
            "only the main window reaches the files of a session".into(),
        ));
    }
    let (program, args) = sftp_channel(&window, session).await?;
    let name = sftp::suggested_name(&path);
    let parent = window.clone();
    let suggested = name.clone();
    let chosen = blocking(move || {
        Ok(parent
            .dialog()
            .file()
            .set_parent(&parent)
            .set_file_name(suggested)
            .blocking_save_file())
    })
    .await?;
    let Some(chosen) = chosen else {
        return Ok(false);
    };
    let local = chosen
        .into_path()
        .map_err(|e| AppError::Validation(e.to_string()))?;
    let mut report = |done, total| {
        let _ = progress.send(sftp::SftpTransfer {
            name: name.clone(),
            done,
            total,
        });
    };
    let cancel = window.state::<sftp::Transfers>().begin(session);
    sftp::download(
        program.as_os_str(),
        &args,
        &path,
        &local,
        &cancel,
        &mut report,
    )
    .await?;
    Ok(true)
}

/// Stops the transfers running for `session`: the file in work stays as it was, and an upload
/// of several files ends with it.
#[tauri::command]
pub fn sftp_cancel(window: tauri::Window, session: u64) -> Result<(), AppError> {
    if window.label() != pty::MAIN {
        return Err(AppError::Validation(
            "only the main window reaches the files of a session".into(),
        ));
    }
    window.state::<sftp::Transfers>().cancel(session);
    Ok(())
}

/// Files dropped on main (R-1072) stay here, under a new number; main hears the number and their
/// names as `sftp-drop`, and uploads them with `sftp_upload_dropped`. The webview never names a
/// local path itself.
pub fn on_main_window_event(window: &tauri::Window, event: &tauri::WindowEvent) {
    if window.label() != pty::MAIN {
        return;
    }
    if let tauri::WindowEvent::DragDrop(tauri::DragDropEvent::Drop { paths, .. }) = event {
        if paths.is_empty() {
            return;
        }
        let picked = window.state::<sftp::Picks>().put(pty::MAIN, paths.clone());
        let _ = window.emit_to(pty::MAIN, "sftp-drop", picked);
    }
}

#[tauri::command]
pub fn terminal_resize(
    window: tauri::Window,
    registry: State<'_, PtyRegistry>,
    id: u64,
    cols: u16,
    rows: u16,
) -> Result<(), AppError> {
    may_reach(window.label(), id)?;
    registry.resize(id, cols, rows)
}

/// Ends the program of session `id`; its `TerminalExit` follows on the session's channel.
#[tauri::command]
pub fn terminal_close(
    window: tauri::Window,
    registry: State<'_, PtyRegistry>,
    id: u64,
) -> Result<(), AppError> {
    may_reach(window.label(), id)?;
    registry.close(id);
    Ok(())
}

/// Ends the sessions of the calling window: the UI calls it as it starts and before it
/// reloads, since the channels of a webview that reloaded lead nowhere and their programs
/// would wait for input forever. Sessions of other windows run on. From main it ends the RDP
/// sessions too, those in detached windows among them (`rdp_embedded::window::close_all_of`).
#[tauri::command]
pub fn terminal_close_all(
    window: tauri::Window,
    registry: State<'_, PtyRegistry>,
    rdp: State<'_, crate::rdp_embedded::RdpSessions>,
) {
    registry.close_all_of(window.label());
    crate::rdp_embedded::window::close_all_of(window.app_handle(), window.label(), &rdp);
}

// ── Workspaces (R-0431): the launcher manages them, a workspace brings the launcher up ──

/// Fails unless this process is the one `side` names ([`workspace::check_side`]).
fn only(ctx: &AppContext, side: Side) -> Result<(), AppError> {
    workspace::check_side(side, ctx.workspace().ok())
}

/// Runs `work`, which may wait (for the lock of a workspace, the registry, a process it
/// started), on a blocking thread: neither the main thread, where a command without `async`
/// runs, nor an async worker waits with it.
async fn blocking<T, F>(work: F) -> Result<T, AppError>
where
    T: Send + 'static,
    F: FnOnce() -> Result<T, AppError> + Send + 'static,
{
    tauri::async_runtime::spawn_blocking(work)
        .await
        .map_err(|e| {
            AppError::Io(std::io::Error::other(format!(
                "the command did not finish: {e}"
            )))
        })?
}

/// Which process the webview talks to: the launcher, or the workspace this process serves.
#[tauri::command]
pub async fn workspace_context(ctx: State<'_, AppContext>) -> Result<WorkspaceContext, AppError> {
    let ctx = ctx.inner().clone();
    blocking(move || workspace::context(&ctx)).await
}

fn list_workspaces_in(ctx: &AppContext) -> Result<WorkspaceList, AppError> {
    only(ctx, Side::Launcher)?;
    launcher::list(ctx.base())
}

/// Launcher only: the workspaces the picker lists ([`launcher::list`]).
#[tauri::command]
pub async fn list_workspaces(ctx: State<'_, AppContext>) -> Result<WorkspaceList, AppError> {
    let ctx = ctx.inner().clone();
    blocking(move || list_workspaces_in(&ctx)).await
}

fn save_workspace_in(ctx: &AppContext, draft: &WorkspaceDraft) -> Result<WorkspaceId, AppError> {
    only(ctx, Side::Launcher)?;
    launcher::save(ctx, draft)
}

/// Launcher only: makes the workspace `draft` describes, or edits the closed one it names, and
/// gives its id ([`launcher::save`]; an edit waits up to 2 s for the lock of the workspace).
#[tauri::command]
pub async fn save_workspace(
    ctx: State<'_, AppContext>,
    draft: WorkspaceDraft,
) -> Result<WorkspaceId, AppError> {
    let ctx = ctx.inner().clone();
    blocking(move || save_workspace_in(&ctx, &draft)).await
}

fn delete_workspace_in<S>(
    ctx: &AppContext,
    id: &str,
    spawner: &S,
) -> Result<enrollment::ResetOutcome, AppError>
where
    S: Spawner,
    S::Child: Send + 'static,
{
    only(ctx, Side::Launcher)?;
    launcher::delete(ctx.base(), &WorkspaceId::parse(id)?, spawner)
}

/// Launcher only: deletes the closed workspace `id` through its purge and gives how its device
/// identity went ([`launcher::delete`]; waits up to 120 s for the purge).
#[tauri::command]
pub async fn delete_workspace(
    ctx: State<'_, AppContext>,
    id: String,
) -> Result<enrollment::ResetOutcome, AppError> {
    let ctx = ctx.inner().clone();
    blocking(move || delete_workspace_in(&ctx, &id, &launcher::AppSpawner::new()?)).await
}

fn open_workspace_in(ctx: &AppContext, id: &str, spawner: &impl Spawner) -> Result<(), AppError> {
    only(ctx, Side::Launcher)?;
    launcher::open(ctx.base(), &WorkspaceId::parse(id)?, spawner)
}

/// Launcher only: opens the workspace `id` in a process of its own and waits up to 10 s until
/// that process holds it ([`launcher::open`]); then the launcher ends.
#[tauri::command]
pub async fn open_workspace(
    app: tauri::AppHandle,
    ctx: State<'_, AppContext>,
    id: String,
) -> Result<(), AppError> {
    let ctx = ctx.inner().clone();
    blocking(move || open_workspace_in(&ctx, &id, &launcher::AppSpawner::new()?)).await?;
    app.exit(0);
    Ok(())
}

fn open_launcher_with(ctx: &AppContext, spawner: &impl Spawner) -> Result<(), AppError> {
    only(ctx, Side::Workspace)?;
    launcher::open_launcher(spawner)
}

/// Workspace only: "Workspaces…" starts the launcher, or brings up the one that runs
/// ([`launcher::open_launcher`]).
#[tauri::command]
pub async fn open_launcher(ctx: State<'_, AppContext>) -> Result<(), AppError> {
    let ctx = ctx.inner().clone();
    blocking(move || open_launcher_with(&ctx, &launcher::AppSpawner::new()?)).await
}

/// Workspace only: runs the playbook `playbook_id` of the signed-in server on `targets` in a
/// terminal, with `check` as a dry run (`--check`); `ask_become_pass` and `ask_vault_pass` have
/// Ansible ask for those passwords in the terminal (R-2178). File name and content come from the
/// server, not from the webview ([`ansible::fetch_playbook`], [`ansible_run_with`]).
#[allow(clippy::too_many_arguments)]
#[tauri::command]
pub async fn ansible_run(
    ctx: State<'_, AppContext>,
    state: State<'_, frpc::FrpcState>,
    session: State<'_, SessionState>,
    playbook_id: String,
    targets: Vec<ansible::AnsibleTarget>,
    check: bool,
    ask_become_pass: bool,
    ask_vault_pass: bool,
) -> Result<(), AppError> {
    let switches = ansible::RunSwitches {
        check,
        ask_pass: ansible::asks_password(&targets),
        ask_become_pass,
        ask_vault_pass,
    };
    let agent = ansible::run_agent(&targets);
    let guard = foreign_port_guard(&ctx, state.inner(), session.inner()).await;
    let (ctx, session) = (ctx.inner(), session.inner());
    ansible_run_with(
        ctx,
        &playbook_id,
        targets,
        guard,
        |id| async move { ansible::fetch_playbook(ctx, session, &id).await },
        move |inventory, playbook| ansible::launch_ansible(inventory, playbook, switches, agent),
    )
    .await
}

/// [`ansible_run`] in the embedded terminal, main window only: `ansible-playbook` in a session
/// of `cols`×`rows`, whose id it returns; `output` gets what `terminal_open_ssh` sends. The
/// session removes the run directory once the run has ended.
#[allow(clippy::too_many_arguments)]
#[tauri::command]
pub async fn terminal_open_ansible(
    window: tauri::Window,
    ctx: State<'_, AppContext>,
    state: State<'_, frpc::FrpcState>,
    session: State<'_, SessionState>,
    playbook_id: String,
    targets: Vec<ansible::AnsibleTarget>,
    check: bool,
    ask_become_pass: bool,
    ask_vault_pass: bool,
    cols: u16,
    rows: u16,
    output: Channel<InvokeResponseBody>,
) -> Result<u64, AppError> {
    if window.label() != pty::MAIN {
        return Err(AppError::Validation(
            "only the main window starts a playbook".into(),
        ));
    }
    let switches = ansible::RunSwitches {
        check,
        ask_pass: ansible::asks_password(&targets),
        ask_become_pass,
        ask_vault_pass,
    };
    let agent = ansible::run_agent(&targets);
    let app = window.app_handle().clone();
    let guard = foreign_port_guard(&ctx, state.inner(), session.inner()).await;
    let (ctx, session) = (ctx.inner(), session.inner());
    ansible_run_with(
        ctx,
        &playbook_id,
        targets,
        guard,
        |id| async move { ansible::fetch_playbook(ctx, session, &id).await },
        move |inventory, playbook| {
            ansible::launch_ansible_in_pty(inventory, playbook, switches, agent, |spawn| {
                app.state::<PtyRegistry>()
                    .open(spawn, cols, rows, pty::MAIN, channel_sink(output))
            })
        },
    )
    .await
}

/// The check of [`ansible_run_with`] that no target's connection goes to a loopback port of
/// another workspace's tunnel ([`reject_foreign_port`]), as `open_connection` checks it for
/// Verbinden: by the visitors of the frpc of the current sign-in.
async fn foreign_port_guard(
    ctx: &AppContext,
    state: &frpc::FrpcState,
    session: &SessionState,
) -> impl FnOnce(&[ansible::AnsibleTarget]) -> Result<(), AppError> + Send + 'static {
    let bindings = match session.current().await {
        Some(now) => frpc::bindings_for(state, &now.signed_in()),
        None => Vec::new(),
    };
    let ctx = ctx.clone();
    move |targets| reject_foreign_targets(&ctx, targets, &bindings)
}

/// Fails if the connection of one of `targets` goes to a loopback port of another workspace's
/// tunnel ([`reject_foreign_port`]); on a blocking thread only.
fn reject_foreign_targets(
    ctx: &AppContext,
    targets: &[ansible::AnsibleTarget],
    bindings: &[VisitorBinding],
) -> Result<(), AppError> {
    targets
        .iter()
        .filter_map(|target| target.connection.as_ref())
        .try_for_each(|connection| reject_foreign_port(ctx, connection, bindings))
}

/// [`ansible_run`] with the check of the targets' ports (`guard`, [`foreign_port_guard`]), the
/// fetch of the playbook and the launch passed in. Id and targets are checked before anything
/// goes to the server ([`ansible::check_playbook_id`], [`ansible::check_targets`], then `guard`
/// on a blocking thread); the files are written and launched on a blocking thread, and a step
/// that fails takes the files written so far with it ([`ansible::run`]).
async fn ansible_run_with<T, G, F, Fut, L>(
    ctx: &AppContext,
    playbook_id: &str,
    targets: Vec<ansible::AnsibleTarget>,
    guard: G,
    fetch: F,
    launch: L,
) -> Result<T, AppError>
where
    T: Send + 'static,
    G: FnOnce(&[ansible::AnsibleTarget]) -> Result<(), AppError> + Send + 'static,
    F: FnOnce(String) -> Fut,
    Fut: Future<Output = Result<ansible::Playbook, AppError>>,
    L: FnOnce(&str, &str) -> Result<T, AppError> + Send + 'static,
{
    only(ctx, Side::Workspace)?;
    ansible::check_playbook_id(playbook_id)?;
    ansible::check_targets(&targets)?;
    let targets = blocking(move || guard(&targets).map(|()| targets)).await?;
    let playbook = fetch(playbook_id.to_string()).await?;
    blocking(move || ansible::run(&targets, &playbook, launch)).await
}

#[cfg(test)]
mod tests {
    use super::{
        ansible_run_with, blocking, check_server_cert_in, control_dir, delete_workspace_in,
        detached_id, detached_label, enroll_with_token_in, list_workspaces_in, may_open_terminal,
        may_reach, open_launcher_with, open_workspace_in, pin_server_cert_in, reject_foreign_port,
        reject_foreign_targets, reset_device_identity_in, reset_server_cert_pin_in,
        run_with_deadline, save_workspace_in, sign_in_target, ssh_credential_spawn,
        ssh_journal_spawn, ssh_spawn, sync_source, with_control_master, with_sftp,
    };

    const LINUX: crate::connection::ssh::JournalPlatform =
        crate::connection::ssh::JournalPlatform::Linux;
    use crate::ansible::{AnsibleTarget, Playbook};
    use crate::context::AppContext;
    use crate::enrollment::{self, ResetOutcome};
    use crate::error::AppError;
    use crate::keyring_store::{MemoryKeyring, SecretStore};
    use crate::launcher::{Spawned, Spawner};
    use crate::models::{Connection, ConnectionKind, Settings, SyncMode, WorkspaceDraft};
    use crate::port_registry::PortRegistry;
    use crate::storage;
    use crate::workspace::{self, Meta, Registry, RegistryEntry, PALETTE};
    use std::cell::{Cell, RefCell};
    use std::path::{Path, PathBuf};
    use std::process::ExitStatus;
    use std::sync::{Arc, Mutex};
    use std::time::Duration;
    use std::{fs, io};

    #[tokio::test]
    async fn run_with_deadline_returns_ok_for_fast_work() {
        assert!(run_with_deadline(Duration::from_secs(5), |_| Ok(()))
            .await
            .is_ok());
    }

    #[tokio::test]
    async fn run_with_deadline_maps_a_hung_task_to_a_timeout_error() {
        // 4.3: a blocking task that overruns the deadline surfaces a Connection error (the
        // user gets a message, not a frozen webview) instead of hanging.
        let r = run_with_deadline(Duration::from_millis(50), |_| {
            std::thread::sleep(Duration::from_millis(500));
            Ok(())
        })
        .await;
        assert!(matches!(r, Err(AppError::Connection(_))));
    }

    #[tokio::test]
    async fn run_with_deadline_starts_nothing_after_the_timeout() {
        // The work reaches its start only past the deadline: it must not start, and the
        // command has already answered with the timeout.
        let started = Arc::new(Mutex::new(None));
        let seen = Arc::clone(&started);
        let r = run_with_deadline(Duration::from_millis(50), move |deadline| {
            std::thread::sleep(Duration::from_millis(200));
            *seen.lock().unwrap() = Some(deadline.start().is_ok());
            Ok(())
        })
        .await;
        assert!(matches!(r, Err(AppError::Connection(_))));
        std::thread::sleep(Duration::from_millis(400));
        assert_eq!(*started.lock().unwrap(), Some(false), "the late start ran");
    }

    #[tokio::test]
    async fn run_with_deadline_waits_for_work_that_started_in_time() {
        // Started before the deadline, finished after it: its outcome counts, not a timeout.
        // A second leaves a loaded runner time to start the blocking thread before it.
        let r: Result<(), AppError> = run_with_deadline(Duration::from_secs(1), |deadline| {
            deadline.start()?;
            std::thread::sleep(Duration::from_millis(1500));
            Err(AppError::Connection("the started work's own error".into()))
        })
        .await;
        match r {
            Err(AppError::Connection(message)) => {
                assert_eq!(message, "the started work's own error")
            }
            other => panic!("{other:?}"),
        }
    }

    #[tokio::test]
    async fn run_with_deadline_passes_through_work_errors() {
        let r: Result<(), AppError> = run_with_deadline(Duration::from_secs(5), |_| {
            Err(AppError::Connection("boom".into()))
        })
        .await;
        assert!(matches!(r, Err(AppError::Connection(_))));
    }

    /// `127.0.0.1`:`port` over SSH.
    fn loopback(port: u16) -> Connection {
        Connection {
            id: "c1".to_string(),
            name: "Test".to_string(),
            kind: ConnectionKind::Ssh,
            host: Some("127.0.0.1".to_string()),
            port: Some(port),
            username: None,
            domain: None,
            key_path: None,
            url: None,
            notes: None,
            tags: Vec::new(),
            trust_cert: false,
            last_used: None,
            server_id: None,
            options: None,
        }
    }

    /// The launcher in `base`.
    fn launcher(base: &Path) -> AppContext {
        AppContext::for_test(base, None)
    }

    /// The process of the workspace `id` in `base` with the keyring `keyring`.
    fn opened(base: &Path, id: &str, keyring: &MemoryKeyring) -> AppContext {
        let workspace = workspace::Workspace::for_test(id);
        AppContext::with_secrets(base, Some(workspace), keyring.clone())
    }

    /// The process of a workspace, for commands that touch none of its files.
    fn standard() -> AppContext {
        AppContext::of(Path::new(""), "standard")
    }

    #[test]
    fn foreign_port_check_reads_the_port_map_as_the_workspace_of_this_process() {
        let dir =
            std::env::temp_dir().join(format!("ah-commands-foreign-port-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        PortRegistry::new(&dir).seed("w-0000000b", &[("db-visitor", 6000, 23005)]);

        // The launcher has no workspace and so opens nothing.
        let no_workspace = launcher(&dir).workspace().unwrap_err().to_string();
        let refused = reject_foreign_port(&launcher(&dir), &loopback(23005), &[]);
        assert_eq!(refused.unwrap_err().to_string(), no_workspace);
        {
            let ctx = &AppContext::of(&dir, "w-0000000a");
            let refused = reject_foreign_port(ctx, &loopback(23005), &[]).unwrap_err();
            assert!(
                refused
                    .to_string()
                    .starts_with("port 23005 on this machine"),
                "{refused}"
            );
            assert!(reject_foreign_port(ctx, &loopback(23006), &[]).is_ok());
        }
        {
            let ctx = &AppContext::of(&dir, "w-0000000b");
            assert!(reject_foreign_port(ctx, &loopback(23005), &[]).is_ok());
        }
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn ansible_targets_to_a_foreign_tunnel_port_are_refused() {
        let dir =
            std::env::temp_dir().join(format!("ah-commands-ansible-port-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        PortRegistry::new(&dir).seed("w-0000000b", &[("db-visitor", 6000, 23005)]);
        let target = |connection: Option<Connection>| AnsibleTarget {
            hostname: "db01".to_string(),
            groups: Vec::new(),
            connection,
        };
        {
            let ctx = &AppContext::of(&dir, "w-0000000a");
            let refused = reject_foreign_targets(
                ctx,
                &[target(Some(loopback(23006))), target(Some(loopback(23005)))],
                &[],
            )
            .unwrap_err();
            assert!(
                refused
                    .to_string()
                    .starts_with("port 23005 on this machine"),
                "{refused}"
            );
            assert!(reject_foreign_targets(ctx, &[target(Some(loopback(23006)))], &[]).is_ok());
            assert!(reject_foreign_targets(ctx, &[target(None)], &[]).is_ok());
        }
        let _ = std::fs::remove_dir_all(&dir);
    }

    // ── Workspaces: which process a command runs in ──

    /// A directory of its own for one test case under the system temp dir, gone with the guard.
    struct Scratch(PathBuf);

    impl Scratch {
        fn new(case: &str) -> Self {
            let dir =
                std::env::temp_dir().join(format!("ah-commands-{case}-{}", std::process::id()));
            let _ = fs::remove_dir_all(&dir);
            fs::create_dir_all(&dir).unwrap();
            Self(dir)
        }
    }

    impl Drop for Scratch {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.0);
        }
    }

    /// A program that runs on and holds no lock.
    struct Running;

    impl Spawned for Running {
        fn try_wait(&mut self) -> io::Result<Option<ExitStatus>> {
            Ok(None)
        }
    }

    /// Notes the arguments of every start.
    #[derive(Default)]
    struct Starts(RefCell<Vec<Vec<String>>>);

    impl Spawner for Starts {
        type Child = Running;

        fn spawn(&self, args: &[&str]) -> io::Result<Running> {
            self.0
                .borrow_mut()
                .push(args.iter().map(|arg| arg.to_string()).collect());
            Ok(Running)
        }
    }

    /// Lays out `base` with the closed server workspace `w-0a1b2c3d`, as the launcher lists it.
    fn one_workspace(base: &Path) {
        Meta {
            kind: SyncMode::Server,
            name: "Kunde A".to_string(),
            color: PALETTE[0].to_string(),
            url: Some("https://ah.example.com".to_string()),
            interval_minutes: 1,
            allow_self_signed_certs: false,
            last_username: None,
            legacy_keys: false,
            favorite_connections: Vec::new(),
            open_sessions: Vec::new(),
            snippets: None,
            probe_reachability: true,
        }
        .store(&base.join("workspaces").join("w-0a1b2c3d"))
        .unwrap();
        Registry {
            workspaces: vec![RegistryEntry {
                id: workspace::WorkspaceId::parse("w-0a1b2c3d").unwrap(),
            }],
            last_used: None,
            migrated_notice: false,
            unreadable_settings: None,
        }
        .store(base)
        .unwrap();
    }

    fn new_draft() -> WorkspaceDraft {
        WorkspaceDraft {
            id: None,
            kind: SyncMode::Local,
            name: "Lokal".to_string(),
            color: PALETTE[1].to_string(),
            url: None,
        }
    }

    /// The names in `base/workspaces`, sorted.
    fn workspace_dirs(base: &Path) -> Vec<String> {
        let mut names: Vec<String> = fs::read_dir(base.join("workspaces"))
            .unwrap()
            .map(|entry| entry.unwrap().file_name().to_string_lossy().into_owned())
            .collect();
        names.sort();
        names
    }

    fn assert_refused<T: std::fmt::Debug>(result: Result<T, AppError>, says: &str, case: &str) {
        assert!(
            matches!(&result, Err(AppError::Validation(msg)) if msg.contains(says)),
            "{case}: {result:?}"
        );
    }

    #[test]
    fn the_commands_of_the_launcher_refuse_to_run_in_a_workspace() {
        let scratch = Scratch::new("launcher-only");
        let base = &scratch.0;
        one_workspace(base);
        let registry = fs::read(base.join("workspaces.json")).unwrap();
        let starts = Starts::default();
        {
            let ctx = &AppContext::of(base, "standard");
            let only = "only the launcher";
            assert_refused(list_workspaces_in(ctx), only, "list");
            assert_refused(save_workspace_in(ctx, &new_draft()), only, "save");
            assert_refused(
                delete_workspace_in(ctx, "w-0a1b2c3d", &starts),
                only,
                "delete",
            );
            assert_refused(open_workspace_in(ctx, "w-0a1b2c3d", &starts), only, "open");
        }
        assert_eq!(
            starts.0.borrow().len(),
            0,
            "a refused command started a process"
        );
        assert_eq!(fs::read(base.join("workspaces.json")).unwrap(), registry);
        assert_eq!(workspace_dirs(base), ["w-0a1b2c3d"]);

        // The same commands in the launcher.
        let list = list_workspaces_in(&launcher(base)).unwrap();
        assert_eq!(list.workspaces.len(), 1);
        assert_eq!(list.workspaces[0].id.to_string(), "w-0a1b2c3d");
        let made = save_workspace_in(&launcher(base), &new_draft())
            .unwrap()
            .to_string();
        let mut dirs = vec![made, "w-0a1b2c3d".to_string()];
        dirs.sort();
        assert_eq!(workspace_dirs(base), dirs);
    }

    #[test]
    fn open_launcher_refuses_to_run_in_the_launcher() {
        let starts = Starts::default();
        assert_refused(
            open_launcher_with(&launcher(Path::new("")), &starts),
            "only the process of a workspace",
            "open_launcher",
        );
        assert_eq!(
            starts.0.borrow().len(),
            0,
            "the launcher started a launcher"
        );
        open_launcher_with(&standard(), &starts).unwrap();
        assert_eq!(*starts.0.borrow(), [Vec::<String>::new()]);
    }

    /// The files of the ansible run directories (`adminhelper_ansible_…` in the temp dir) whose
    /// name or content holds `marker`; each directory with such a file is removed by its full
    /// path. Other tests write run directories at the same time; the marker tells this test's
    /// apart.
    fn remove_ansible_files_with(marker: &str) -> Vec<PathBuf> {
        let mut found = Vec::new();
        for entry in fs::read_dir(std::env::temp_dir()).unwrap().flatten() {
            let name = entry.file_name().to_string_lossy().into_owned();
            if !name.starts_with("adminhelper_ansible_") {
                continue;
            }
            let dir = entry.path();
            let Ok(files) = fs::read_dir(&dir) else {
                continue;
            };
            let marked: Vec<PathBuf> = files
                .flatten()
                .filter(|file| {
                    file.file_name().to_string_lossy().contains(marker)
                        || fs::read_to_string(file.path()).is_ok_and(|text| text.contains(marker))
                })
                .map(|file| file.path())
                .collect();
            if !marked.is_empty() {
                let _ = fs::remove_dir_all(&dir);
                found.extend(marked);
            }
        }
        found
    }

    const PLAYBOOK_ID: &str = "0b6f2c1e-8a4d-4c3b-9e7f-1a2b3c4d5e6f";

    /// The target `<marker>.example` in the group `web`: the inventory of a run holds `marker`.
    fn marked_targets(marker: &str) -> Vec<AnsibleTarget> {
        vec![AnsibleTarget {
            hostname: format!("{marker}.example"),
            groups: vec!["web".to_string()],
            connection: None,
        }]
    }

    /// A playbook `site.yml` whose content holds `marker`.
    fn marked_playbook(marker: &str) -> Playbook {
        Playbook {
            filename: "site.yml".to_string(),
            content: format!("# {marker}\n- hosts: all\n"),
        }
    }

    /// What every launch got: inventory path and content, playbook path and content.
    type Launches = Arc<Mutex<Vec<[String; 4]>>>;

    /// A launch that notes what it gets (see [`Launches`]), then answers `answer`.
    fn noting_launch(
        answer: Result<(), AppError>,
    ) -> (
        Launches,
        impl FnOnce(&str, &str) -> Result<(), AppError> + Send + 'static,
    ) {
        let launches = Launches::default();
        let noted = Arc::clone(&launches);
        let launch = move |inventory: &str, playbook: &str| {
            let read = |path: &str| fs::read_to_string(path).unwrap_or_default();
            noted.lock().unwrap().push([
                inventory.to_string(),
                read(inventory),
                playbook.to_string(),
                read(playbook),
            ]);
            answer
        };
        (launches, launch)
    }

    #[tokio::test]
    async fn ansible_run_launches_the_fetched_playbook_on_the_targets() {
        let marker = format!("run-fetched-{}", std::process::id());
        let ctx = &standard();
        let (launches, launch) = noting_launch(Ok(()));
        let asked = RefCell::new(Vec::new());

        let result = ansible_run_with(
            ctx,
            PLAYBOOK_ID,
            marked_targets(&marker),
            |_| Ok(()),
            |id| {
                asked.borrow_mut().push(id);
                async { Ok(marked_playbook(&marker)) }
            },
            launch,
        )
        .await;
        let mut written = remove_ansible_files_with(&marker);
        written.sort();

        assert!(result.is_ok(), "{result:?}");
        assert_eq!(*asked.borrow(), [PLAYBOOK_ID]);
        let launches = launches.lock().unwrap().clone();
        assert_eq!(launches.len(), 1, "{launches:?}");
        let [inventory, inventory_text, playbook, playbook_text] = &launches[0];
        assert_eq!(playbook_text, &marked_playbook(&marker).content);
        assert!(playbook.ends_with("_site.yml"), "{playbook}");
        let inventory_json: serde_json::Value = serde_json::from_str(inventory_text).unwrap();
        let host = format!("{marker}.example");
        assert!(
            inventory_json["all"]["hosts"].get(&host).is_some()
                && inventory_json["all"]["children"]["web"]["hosts"]
                    .get(&host)
                    .is_some(),
            "{inventory_text}"
        );
        // A launch that succeeded leaves both files to the run.
        let mut handed = vec![PathBuf::from(inventory), PathBuf::from(playbook)];
        handed.sort();
        assert_eq!(written, handed);
    }

    #[tokio::test]
    async fn ansible_run_writes_no_file_when_the_fetch_fails() {
        let marker = format!("run-fetch-fails-{}", std::process::id());
        let ctx = &standard();
        let (launches, launch) = noting_launch(Ok(()));

        let result = ansible_run_with(
            ctx,
            PLAYBOOK_ID,
            marked_targets(&marker),
            |_| Ok(()),
            |_| async {
                Err::<Playbook, _>(AppError::Validation(
                    "the playbook could not be loaded (404 Not Found)".to_string(),
                ))
            },
            launch,
        )
        .await;
        let written = remove_ansible_files_with(&marker);

        assert_refused(result, "could not be loaded", "fetch");
        assert_eq!(
            written,
            Vec::<PathBuf>::new(),
            "a failed fetch wrote a file"
        );
        assert_eq!(
            launches.lock().unwrap().len(),
            0,
            "launched without a playbook"
        );
    }

    #[tokio::test]
    async fn ansible_run_asks_the_server_nothing_when_a_target_port_is_refused() {
        let marker = format!("run-port-refused-{}", std::process::id());
        let ctx = &standard();
        let (launches, launch) = noting_launch(Ok(()));
        let asked = RefCell::new(Vec::new());

        let result = ansible_run_with(
            ctx,
            PLAYBOOK_ID,
            marked_targets(&marker),
            |_| {
                Err(AppError::Connection(
                    "port 23005 on this machine belongs to the tunnel of another workspace"
                        .to_string(),
                ))
            },
            |id| {
                asked.borrow_mut().push(id);
                async { Ok(marked_playbook(&marker)) }
            },
            launch,
        )
        .await;
        let written = remove_ansible_files_with(&marker);

        assert!(
            matches!(&result, Err(AppError::Connection(msg)) if msg.contains("port 23005")),
            "{result:?}"
        );
        assert!(asked.borrow().is_empty(), "fetched despite the refusal");
        assert_eq!(written, Vec::<PathBuf>::new());
        assert_eq!(launches.lock().unwrap().len(), 0);
    }

    #[tokio::test]
    async fn ansible_run_removes_both_files_when_the_launch_fails() {
        let marker = format!("run-launch-fails-{}", std::process::id());
        let ctx = &standard();
        let (launches, launch) =
            noting_launch(Err(AppError::Connection("no terminal found".to_string())));

        let result = ansible_run_with(
            ctx,
            PLAYBOOK_ID,
            marked_targets(&marker),
            |_| Ok(()),
            |_| async { Ok(marked_playbook(&marker)) },
            launch,
        )
        .await;
        let written = remove_ansible_files_with(&marker);

        assert!(matches!(result, Err(AppError::Connection(_))), "{result:?}");
        let launches = launches.lock().unwrap().clone();
        assert_eq!(launches.len(), 1, "{launches:?}");
        let [inventory, _, playbook, playbook_text] = &launches[0];
        assert_eq!(playbook_text, &marked_playbook(&marker).content);
        assert_eq!(
            written,
            Vec::<PathBuf>::new(),
            "files left after a failed launch"
        );
        assert!(!Path::new(inventory).exists() && !Path::new(playbook).exists());
    }

    #[tokio::test]
    async fn ansible_run_removes_the_inventory_when_the_playbook_cannot_be_written() {
        let marker = format!("run-write-fails-{}", std::process::id());
        let ctx = &standard();
        let (launches, launch) = noting_launch(Ok(()));

        // No file system takes a name of 300 bytes (ENAMETOOLONG).
        let result = ansible_run_with(
            ctx,
            PLAYBOOK_ID,
            marked_targets(&marker),
            |_| Ok(()),
            |_| async {
                Ok(Playbook {
                    filename: "a".repeat(300),
                    ..marked_playbook(&marker)
                })
            },
            launch,
        )
        .await;
        let written = remove_ansible_files_with(&marker);

        assert!(result.is_err(), "{result:?}");
        assert_eq!(written, Vec::<PathBuf>::new(), "the inventory was left");
        assert_eq!(
            launches.lock().unwrap().len(),
            0,
            "launched without a playbook"
        );
    }

    #[tokio::test]
    async fn ansible_run_never_fetches_for_an_id_that_is_no_uuid() {
        let marker = format!("run-bad-id-{}", std::process::id());
        let ctx = &standard();
        let fetches = Cell::new(0);
        let path_behind = format!("{PLAYBOOK_ID}/content");
        let traversal = format!("../{PLAYBOOK_ID}");

        for id in [
            "",
            "pb1",
            &PLAYBOOK_ID[..35],
            &path_behind,
            &traversal,
            "0b6f2c1e-8a4d-4c3b-9e7f-1a2b3c4d5e6g",
        ] {
            let (launches, launch) = noting_launch(Ok(()));
            let result = ansible_run_with(
                ctx,
                id,
                marked_targets(&marker),
                |_| Ok(()),
                |_| {
                    fetches.set(fetches.get() + 1);
                    async { Ok(marked_playbook(&marker)) }
                },
                launch,
            )
            .await;
            assert_refused(result, "invalid playbook id", id);
            assert_eq!(launches.lock().unwrap().len(), 0, "{id}");
        }

        assert_eq!(fetches.get(), 0, "fetched for an id that is no UUID");
        assert_eq!(remove_ansible_files_with(&marker), Vec::<PathBuf>::new());
    }

    #[tokio::test]
    async fn ansible_run_runs_only_in_a_workspace() {
        let marker = format!("run-only-in-a-workspace-{}", std::process::id());
        let fetches = Cell::new(0);
        let (launches, launch) = noting_launch(Ok(()));

        // The launcher has no workspace.
        let result = ansible_run_with(
            &launcher(Path::new("")),
            PLAYBOOK_ID,
            marked_targets(&marker),
            |_| Ok(()),
            |_| {
                fetches.set(fetches.get() + 1);
                async { Ok(marked_playbook(&marker)) }
            },
            launch,
        )
        .await;
        let written = remove_ansible_files_with(&marker);

        assert_refused(result, "only the process of a workspace", "ansible_run");
        assert_eq!(fetches.get(), 0, "the launcher fetched a playbook");
        assert_eq!(launches.lock().unwrap().len(), 0, "the launcher launched");
        assert_eq!(written, Vec::<PathBuf>::new(), "the launcher wrote a file");
    }

    #[test]
    fn the_commands_of_the_launcher_refuse_a_bad_workspace_id_and_start_nothing() {
        let scratch = Scratch::new("bad-id");
        let base = &scratch.0;
        one_workspace(base);
        let registry = fs::read(base.join("workspaces.json")).unwrap();
        let starts = Starts::default();
        for id in ["", "../w-0a1b2c3d", "W-0A1B2C3D", "w-0a1b2c3d/..", "äöü"] {
            assert_refused(
                delete_workspace_in(&launcher(base), id, &starts),
                "invalid workspace id",
                id,
            );
            assert_refused(
                open_workspace_in(&launcher(base), id, &starts),
                "invalid workspace id",
                id,
            );
        }
        assert_eq!(starts.0.borrow().len(), 0);
        assert_eq!(fs::read(base.join("workspaces.json")).unwrap(), registry);
        assert_eq!(workspace_dirs(base), ["w-0a1b2c3d"]);
    }

    #[test]
    fn a_workspace_draft_crosses_the_bridge_under_its_wire_names_and_with_a_valid_id_only() {
        let draft: WorkspaceDraft = serde_json::from_value(serde_json::json!({
            "kind": "server",
            "name": "Kunde A",
            "color": PALETTE[2],
            "url": "https://ah.example.com",
        }))
        .unwrap();
        assert!(draft.id.is_none());
        assert_eq!(draft.kind, SyncMode::Server);
        assert_eq!(draft.url.as_deref(), Some("https://ah.example.com"));

        let edit: WorkspaceDraft = serde_json::from_value(serde_json::json!({
            "id": "w-0a1b2c3d",
            "kind": "local",
            "name": "Lokal",
            "color": PALETTE[2],
            "url": null,
        }))
        .unwrap();
        assert_eq!(
            edit.id.map(|id| id.to_string()).as_deref(),
            Some("w-0a1b2c3d")
        );

        let bad = serde_json::from_value::<WorkspaceDraft>(serde_json::json!({
            "id": "../standard",
            "kind": "local",
            "name": "Lokal",
            "color": PALETTE[2],
        }));
        assert!(bad.is_err(), "{bad:?}");
    }

    // ── Where the workspace of this process signs in ──

    /// Lays out `base` with the server workspaces `workspaces`: id, name, URL and the user it
    /// last signed in as.
    fn server_workspaces(base: &Path, workspaces: &[(&str, &str, Option<&str>, Option<&str>)]) {
        for (id, name, url, user) in workspaces {
            Meta {
                kind: SyncMode::Server,
                name: name.to_string(),
                color: PALETTE[0].to_string(),
                url: url.map(String::from),
                interval_minutes: 1,
                allow_self_signed_certs: false,
                last_username: user.map(String::from),
                legacy_keys: false,
                favorite_connections: Vec::new(),
                open_sessions: Vec::new(),
                snippets: None,
                probe_reachability: true,
            }
            .store(&base.join("workspaces").join(id))
            .unwrap();
        }
        Registry {
            workspaces: workspaces
                .iter()
                .map(|(id, ..)| RegistryEntry {
                    id: workspace::WorkspaceId::parse(id).unwrap(),
                })
                .collect(),
            last_used: None,
            migrated_notice: false,
            unreadable_settings: None,
        }
        .store(base)
        .unwrap();
    }

    #[test]
    fn login_binding_signs_in_at_the_server_of_the_workspace_once_per_user() {
        let scratch = Scratch::new("sign-in");
        let base = &scratch.0;
        server_workspaces(
            base,
            &[
                (
                    "w-0000000a",
                    "Kunde A",
                    Some("https://ah.example.com"),
                    Some("admin"),
                ),
                (
                    "w-0000000b",
                    "Kunde B",
                    Some("https://ah.example.com/"),
                    None,
                ),
                ("w-0000000c", "Neu", None, None),
            ],
        );

        // The launcher signs in nowhere.
        let no_workspace = launcher(base).workspace().unwrap_err().to_string();
        for username in [Some("ops"), None] {
            let refused =
                sign_in_target(&launcher(base), "https://ah.example.com", username).unwrap_err();
            assert_eq!(refused.to_string(), no_workspace);
        }
        {
            let ctx = &AppContext::of(base, "w-0000000b");
            // Its own server, at the URL it keeps.
            for username in [Some("ops"), None] {
                assert_eq!(
                    sign_in_target(ctx, "https://AH.example.com:443", username).unwrap(),
                    "https://ah.example.com/"
                );
            }
            // Another server, for a sign-in and an enrollment alike.
            for username in [Some("ops"), None] {
                assert_refused(
                    sign_in_target(ctx, "https://other.example.com", username),
                    "this workspace belongs to the server https://ah.example.com;",
                    &format!("{username:?}"),
                );
            }
            // The user another workspace signs in to that server as: refused for a sign-in.
            assert_refused(
                sign_in_target(ctx, "https://ah.example.com", Some("Admin")),
                "the workspace \"Kunde A\" signs in to this server as this user",
                "same user",
            );
        }
        {
            let ctx = &AppContext::of(base, "w-0000000a");
            assert_eq!(
                sign_in_target(ctx, "https://ah.example.com", Some("admin")).unwrap(),
                "https://ah.example.com"
            );
        }
        {
            // Without a URL of its own, the one sent; but not as that user at that server.
            let ctx = &AppContext::of(base, "w-0000000c");
            assert_eq!(
                sign_in_target(ctx, " https://other.example.com ", Some("admin")).unwrap(),
                "https://other.example.com"
            );
            assert_refused(
                sign_in_target(ctx, "https://ah.example.com:443/", Some("admin")),
                "\"Kunde A\"",
                "first URL",
            );
        }
    }

    /// The URL in the `workspace.json` of `id` in `base`.
    fn url_of(base: &Path, id: &str) -> Option<String> {
        Meta::load(&base.join("workspaces").join(id)).unwrap().url
    }

    /// The reset of a registration the workspace does not keep: none comes in these cases.
    fn no_reset(url: String) -> std::future::Ready<Result<ResetOutcome, AppError>> {
        panic!("the registration at {url} was reset")
    }

    #[tokio::test]
    async fn login_binding_a_registration_gives_a_workspace_without_a_url_the_one_it_went_to() {
        let scratch = Scratch::new("enroll-url");
        let base = &scratch.0;
        server_workspaces(
            base,
            &[
                (
                    "w-0000000a",
                    "Kunde A",
                    Some("https://ah.example.com"),
                    None,
                ),
                ("w-0000000c", "Neu", None, None),
                ("w-0000000d", "Neu 2", None, None),
            ],
        );
        let asked = RefCell::new(Vec::new());
        let succeeds = |url: String| {
            asked.borrow_mut().push(url);
            async { Ok::<bool, AppError>(true) }
        };

        // The launcher registers nowhere.
        let no_workspace = launcher(base).workspace().unwrap_err().to_string();
        let refused = enroll_with_token_in(
            &launcher(base),
            "https://ah.example.com",
            succeeds,
            no_reset,
        )
        .await
        .unwrap_err();
        assert_eq!(refused.to_string(), no_workspace);
        {
            // Without a URL: registered at the one sent, which the workspace keeps from then on.
            let ctx = &AppContext::of(base, "w-0000000c");
            let unreadable =
                enroll_with_token_in(ctx, " https://other.example.com/ ", succeeds, no_reset)
                    .await
                    .unwrap();
            assert!(unreadable, "what the enrollment says is passed on");
            assert_eq!(
                url_of(base, "w-0000000c").as_deref(),
                Some("https://other.example.com/")
            );
        }
        {
            // A registration that fails gives no URL.
            let ctx = &AppContext::of(base, "w-0000000d");
            let failed = enroll_with_token_in(
                ctx,
                "https://other.example.com",
                |url| {
                    asked.borrow_mut().push(url);
                    async { Err(AppError::Connection("unreachable".to_string())) }
                },
                no_reset,
            )
            .await;
            assert!(matches!(failed, Err(AppError::Connection(_))), "{failed:?}");
            assert_eq!(url_of(base, "w-0000000d"), None);
        }
        {
            // With a URL: registered there, and the URL stays as it is; another server is refused
            // before the token leaves.
            let ctx = &AppContext::of(base, "w-0000000a");
            enroll_with_token_in(ctx, "https://AH.example.com:443/", succeeds, no_reset)
                .await
                .unwrap();
            assert_refused(
                enroll_with_token_in(ctx, "https://other.example.com", succeeds, no_reset).await,
                "this workspace belongs to the server https://ah.example.com;",
                "other server",
            );
            assert_eq!(
                url_of(base, "w-0000000a").as_deref(),
                Some("https://ah.example.com")
            );
        }
        assert_eq!(
            *asked.borrow(),
            [
                "https://other.example.com/",
                "https://other.example.com",
                "https://ah.example.com"
            ]
        );
    }

    #[tokio::test]
    async fn login_binding_a_registration_the_workspace_does_not_keep_is_revoked_at_once() {
        let keyring = MemoryKeyring::default();
        let scratch = Scratch::new("enroll-taken");
        let base = &scratch.0;
        server_workspaces(base, &[("w-0000000c", "Neu", None, None)]);
        // Held, not freed: nobody answers at the server the device registers at.
        let (_reserved, port) = crate::test_tls::refused_port();
        let registered_at = format!("https://127.0.0.1:{port}");
        let other = "https://other.example.com";
        let ctx = &opened(base, "w-0000000c", &keyring);
        let prefix = ctx.workspace().unwrap().keyring_prefix();
        let reset_at = RefCell::new(Vec::new());

        let result = enroll_with_token_in(
            ctx,
            &registered_at,
            |_| async {
                // While the registration waits for its server, a save of the settings gives the
                // workspace another first URL; then the identity arrives.
                let settings = Settings {
                    server_url: Some(other.to_string()),
                    ..Settings::default()
                };
                storage::save_settings_unseen(ctx, &settings)?;
                enrolled(&keyring, &prefix);
                Ok(false)
            },
            |url| {
                reset_at.borrow_mut().push(url.clone());
                async move { enrollment::reset_identity(ctx, &url).await }
            },
        )
        .await;

        let Err(AppError::Validation(msg)) = result else {
            panic!("taken: {result:?}");
        };
        for says in [
            "this workspace took the URL of another server while this device registered",
            "the new device identity is reset, register again",
        ] {
            assert!(msg.contains(says), "{says:?} missing in {msg:?}");
        }
        // Revoked where it was issued, and gone here; the workspace keeps the URL it took.
        assert_eq!(*reset_at.borrow(), [registered_at]);
        assert!(!enrollment::is_enrolled(ctx).unwrap());
        assert!(!enrollment::holds_identity(&keyring, &prefix).unwrap());
        assert_eq!(url_of(base, "w-0000000c").as_deref(), Some(other));
    }

    #[tokio::test]
    async fn enroll_not_kept_whose_reset_fails_says_the_identity_stays() {
        let scratch = Scratch::new("enroll-taken-reset-fails");
        let base = &scratch.0;
        server_workspaces(base, &[("w-0000000d", "Neu", None, None)]);
        let ctx = &AppContext::of(base, "w-0000000d");

        let result = enroll_with_token_in(
            ctx,
            "https://ah.example.com",
            |_| async {
                let settings = Settings {
                    server_url: Some("https://other.example.com".to_string()),
                    ..Settings::default()
                };
                storage::save_settings_unseen(ctx, &settings)?;
                Ok(true)
            },
            |_| async { Err(AppError::Keyring("the keyring is locked".to_string())) },
        )
        .await;

        let Err(AppError::Validation(msg)) = result else {
            panic!("not refused as it should be: {result:?}");
        };
        for says in [
            "this workspace took the URL of another server while this device registered",
            "the device identity stays, reset it in the settings",
            "the keyring is locked",
            enrollment::OLD_LEAF_UNREADABLE,
        ] {
            assert!(msg.contains(says), "{says:?} missing in {msg:?}");
        }
        assert!(!msg.contains("is reset"), "{msg:?}");
    }

    // ── Reset, pins and the cert check at the server of the workspace ──

    /// An identity in `keyring` behind the prefix `prefix`, as an enrollment leaves it.
    fn enrolled(keyring: &MemoryKeyring, prefix: &str) {
        use rcgen::{CertificateParams, KeyPair, PKCS_ECDSA_P256_SHA256};
        let key = KeyPair::generate_for(&PKCS_ECDSA_P256_SHA256).unwrap();
        let cert = CertificateParams::new(vec![])
            .unwrap()
            .self_signed(&key)
            .unwrap()
            .pem();
        for (entry, pem) in [
            ("enroll|key", key.serialize_pem()),
            ("enroll|cert", cert.clone()),
            ("enroll|ca", cert),
        ] {
            keyring.set(&format!("{prefix}{entry}"), &pem).unwrap();
        }
    }

    /// The keyring key of the pin of `host_port` (`tofu|cert|<host:port>`, one for the device).
    fn pin(host_port: &str) -> String {
        format!("tofu|cert|{host_port}")
    }

    #[tokio::test]
    async fn login_binding_a_reset_of_the_identity_goes_to_the_server_of_the_workspace() {
        let keyring = MemoryKeyring::default();
        let scratch = Scratch::new("reset-identity");
        let base = &scratch.0;
        // Held, not freed: nobody answers at the server of the workspace.
        let (_reserved, port) = crate::test_tls::refused_port();
        let kept = format!("https://127.0.0.1:{port}");
        server_workspaces(
            base,
            &[("w-0000000a", "Kunde A", Some(kept.as_str()), None)],
        );
        let own_pin = pin(&format!("127.0.0.1:{port}"));
        let other_pin = pin("other.example.com:443");
        for key in [&own_pin, &other_pin] {
            keyring.set(key, "pinned").unwrap();
        }

        // As the command forgets a pin.
        let forget_in = |ctx: &AppContext| {
            let ctx = ctx.clone();
            move |url: String| blocking(move || crate::tofu::forget_pin(&ctx, &url))
        };

        // The launcher has no identity to reset.
        let launcher = &AppContext::with_secrets(base, None, keyring.clone());
        let no_workspace = launcher.workspace().unwrap_err().to_string();
        let refused = reset_device_identity_in(launcher, &kept, forget_in(launcher))
            .await
            .unwrap_err();
        assert_eq!(refused.to_string(), no_workspace);

        let ctx = &opened(base, "w-0000000a", &keyring);
        enrolled(&keyring, &ctx.workspace().unwrap().keyring_prefix());
        // Another server: refused before a thing is revoked, deleted or forgotten.
        for other in [
            "https://other.example.com".to_string(),
            format!("http://127.0.0.1:{port}"),
        ] {
            assert_refused(
                reset_device_identity_in(ctx, &other, forget_in(ctx)).await,
                &format!("this workspace belongs to the server {kept};"),
                &other,
            );
            assert!(enrollment::is_enrolled(ctx).unwrap(), "{other}");
            for key in [&own_pin, &other_pin] {
                assert!(keyring.get(key).is_some(), "{other}: {key}");
            }
        }
        // Its own server, however the webview spells it.
        let outcome =
            reset_device_identity_in(ctx, &format!("https://127.0.0.1:{port}/x"), forget_in(ctx))
                .await
                .unwrap();
        assert_eq!(outcome, ResetOutcome::LocalOnly);
        assert!(!enrollment::is_enrolled(ctx).unwrap());
        assert_eq!(keyring.get(&own_pin), None);
        assert!(keyring.get(&other_pin).is_some());
    }

    #[tokio::test]
    async fn a_reset_revoked_here_only_whose_pin_stays_names_both() {
        let keyring = MemoryKeyring::default();
        let scratch = Scratch::new("reset-identity-both");
        let base = &scratch.0;
        let (_reserved, port) = crate::test_tls::refused_port();
        let kept = format!("https://127.0.0.1:{port}");
        server_workspaces(
            base,
            &[("w-0000000a", "Kunde A", Some(kept.as_str()), None)],
        );
        let ctx = &opened(base, "w-0000000a", &keyring);
        enrolled(&keyring, &ctx.workspace().unwrap().keyring_prefix());

        let failed = reset_device_identity_in(ctx, &kept, |_| async {
            Err(AppError::Keyring("the pin stayed".to_string()))
        })
        .await
        .unwrap_err()
        .to_string();
        assert!(failed.contains("deleted on this device only"), "{failed}");
        assert!(failed.contains("the pin stayed"), "{failed}");
        assert!(!enrollment::is_enrolled(ctx).unwrap());
    }

    #[tokio::test]
    async fn login_binding_the_pin_reset_and_the_cert_check_name_the_server_of_the_workspace() {
        let keyring = MemoryKeyring::default();
        let scratch = Scratch::new("reset-pin");
        let base = &scratch.0;
        server_workspaces(
            base,
            &[
                (
                    "w-0000000a",
                    "Kunde A",
                    Some("https://ah.example.com"),
                    None,
                ),
                ("w-0000000c", "Neu", None, None),
            ],
        );
        Meta {
            kind: SyncMode::Sync,
            name: "Sync".to_string(),
            color: PALETTE[0].to_string(),
            url: Some("https://sync.example.com/connections.json".to_string()),
            interval_minutes: 1,
            allow_self_signed_certs: false,
            last_username: None,
            legacy_keys: false,
            favorite_connections: Vec::new(),
            open_sessions: Vec::new(),
            snippets: None,
            probe_reachability: true,
        }
        .store(&base.join("workspaces").join("w-0000000d"))
        .unwrap();
        let [own, sync, other] = [
            "ah.example.com:443",
            "sync.example.com:443",
            "other.example.com:443",
        ]
        .map(pin);
        for key in [&own, &sync, &other] {
            keyring.set(key, "pinned").unwrap();
        }
        let pinned = || [&own, &sync, &other].map(|key| keyring.get(key).is_some());

        // The launcher forgets no pin and checks no server.
        let launcher = &AppContext::with_secrets(base, None, keyring.clone());
        let no_workspace = launcher.workspace().unwrap_err().to_string();
        let refused = reset_server_cert_pin_in(launcher, "https://ah.example.com").unwrap_err();
        assert_eq!(refused.to_string(), no_workspace);
        let refused = check_server_cert_in(launcher, "https://ah.example.com")
            .await
            .unwrap_err();
        assert_eq!(refused.to_string(), no_workspace);
        assert_eq!(pinned(), [true, true, true]);
        {
            let ctx = &opened(base, "w-0000000a", &keyring);
            let says = "this workspace belongs to the server https://ah.example.com;";
            assert_refused(
                reset_server_cert_pin_in(ctx, "https://other.example.com"),
                says,
                "pin",
            );
            assert_refused(
                check_server_cert_in(ctx, "https://other.example.com").await,
                says,
                "cert check",
            );
            assert_eq!(pinned(), [true, true, true]);
            reset_server_cert_pin_in(ctx, "https://AH.example.com/").unwrap();
            assert_eq!(pinned(), [false, true, true]);
        }
        {
            // A sync workspace: the server of its source.
            let ctx = &opened(base, "w-0000000d", &keyring);
            assert_refused(
                reset_server_cert_pin_in(ctx, "https://other.example.com"),
                "this workspace belongs to the server https://sync.example.com;",
                "sync",
            );
            reset_server_cert_pin_in(ctx, "https://sync.example.com").unwrap();
            assert_eq!(pinned(), [false, false, true]);
        }
        {
            // Without a URL of its own, the one sent: the login screen before the first sign-in.
            let ctx = &opened(base, "w-0000000c", &keyring);
            reset_server_cert_pin_in(ctx, "https://other.example.com").unwrap();
            assert_eq!(pinned(), [false, false, false]);
        }
    }

    // R-0710: workspace and keyring as a command finds them, on the blocking pool of a runtime
    // with several workers. While both hung on the thread of the test, this ran as the launcher.
    #[tokio::test(flavor = "multi_thread", worker_threads = 2)]
    async fn the_pin_commands_reach_workspace_and_keyring_on_the_blocking_pool() {
        let keyring = MemoryKeyring::default();
        let scratch = Scratch::new("pin-blocking");
        let url = "https://ah.example.com";
        server_workspaces(&scratch.0, &[("w-0000000a", "Kunde A", Some(url), None)]);
        let ctx = opened(&scratch.0, "w-0000000a", &keyring);
        let pinned = pin("ah.example.com:443");
        let fingerprint = "ab".repeat(32);

        let (pinning, sent) = (ctx.clone(), fingerprint.clone());
        blocking(move || pin_server_cert_in(&pinning, url, &sent))
            .await
            .unwrap();
        assert_eq!(keyring.get(&pinned), Some(fingerprint));

        blocking(move || reset_server_cert_pin_in(&ctx, url))
            .await
            .unwrap();
        assert_eq!(keyring.get(&pinned), None);
    }

    #[tokio::test]
    async fn login_binding_a_pin_goes_to_the_server_of_the_workspace() {
        let keyring = MemoryKeyring::default();
        let scratch = Scratch::new("pin-cert");
        let base = &scratch.0;
        server_workspaces(
            base,
            &[
                (
                    "w-0000000a",
                    "Kunde A",
                    Some("https://ah.example.com"),
                    None,
                ),
                ("w-0000000c", "Neu", None, None),
            ],
        );
        let fingerprint = "ab".repeat(32);
        let pinned = || {
            ["ah.example.com:443", "other.example.com:443"]
                .map(|host_port| keyring.get(&pin(host_port)))
        };

        // The launcher pins nothing.
        let launcher = &AppContext::with_secrets(base, None, keyring.clone());
        let no_workspace = launcher.workspace().unwrap_err().to_string();
        let refused =
            pin_server_cert_in(launcher, "https://ah.example.com", &fingerprint).unwrap_err();
        assert_eq!(refused.to_string(), no_workspace);
        assert_eq!(pinned(), [None, None]);
        {
            let ctx = &opened(base, "w-0000000a", &keyring);
            assert_refused(
                pin_server_cert_in(ctx, "https://other.example.com", &fingerprint),
                "this workspace belongs to the server https://ah.example.com;",
                "foreign server",
            );
            assert_eq!(pinned(), [None, None]);
            pin_server_cert_in(ctx, "https://AH.example.com/", &fingerprint).unwrap();
            assert_eq!(pinned(), [Some(fingerprint.clone()), None]);
        }
        {
            // Without a URL of its own, the one sent: the login screen before the first sign-in.
            let ctx = &opened(base, "w-0000000c", &keyring);
            pin_server_cert_in(ctx, "https://other.example.com", &fingerprint).unwrap();
            assert_eq!(
                pinned(),
                [Some(fingerprint.clone()), Some(fingerprint.clone())]
            );
        }
    }

    // ── Where the sync of the workspace of this process loads from ──

    /// The source of the sync workspace below; its query carries a key.
    const SYNC_SOURCE: &str = "https://sync.example/c.json?api_key=k1";

    /// Lays out `base` with a workspace of each kind: `w-0000000a` at the server
    /// `https://ah.example`, `w-0000000b` syncing from [`SYNC_SOURCE`], `w-0000000c` syncing
    /// without a source yet, `w-0000000e` local.
    fn sync_workspaces(base: &Path) {
        for (id, kind, url) in [
            ("w-0000000a", SyncMode::Server, Some("https://ah.example")),
            ("w-0000000b", SyncMode::Sync, Some(SYNC_SOURCE)),
            ("w-0000000c", SyncMode::Sync, None),
            ("w-0000000e", SyncMode::Local, None),
        ] {
            Meta {
                kind,
                name: id.to_string(),
                color: PALETTE[0].to_string(),
                url: url.map(String::from),
                interval_minutes: 1,
                allow_self_signed_certs: false,
                last_username: None,
                legacy_keys: false,
                favorite_connections: Vec::new(),
                open_sessions: Vec::new(),
                snippets: None,
                probe_reachability: true,
            }
            .store(&base.join("workspaces").join(id))
            .unwrap();
        }
    }

    #[test]
    fn sync_binding_loads_the_source_the_sync_workspace_keeps() {
        let scratch = Scratch::new("sync-source");
        let base = &scratch.0;
        sync_workspaces(base);
        let ctx = &AppContext::of(base, "w-0000000b");
        for sent in [SYNC_SOURCE, "  https://sync.example/c.json?api_key=k1 \n"] {
            assert_eq!(sync_source(ctx, sent).unwrap(), SYNC_SOURCE, "{sent:?}");
        }
    }

    #[test]
    fn sync_binding_refuses_another_source_of_the_same_server_and_names_none() {
        let scratch = Scratch::new("sync-other-source");
        let base = &scratch.0;
        sync_workspaces(base);
        let ctx = &AppContext::of(base, "w-0000000b");
        for other in [
            "https://sync.example/d.json?api_key=k1",
            "https://sync.example/c.json?api_key=k2",
            "https://sync.example/c.json",
            "https://sync.example/c.json?api_key=k1&page=2",
        ] {
            let refused = sync_source(ctx, other).unwrap_err();
            assert!(
                matches!(&refused, AppError::Validation(_)),
                "{other}: {refused:?}"
            );
            let says = refused.to_string();
            assert!(
                says.contains("syncs only from the sync URL it keeps"),
                "{other}: {says}"
            );
            for secret in ["api_key", "k1", "c.json"] {
                assert!(!says.contains(secret), "{other}: {says}");
            }
        }
    }

    #[test]
    fn sync_binding_syncs_only_in_a_sync_workspace_with_a_source() {
        let scratch = Scratch::new("sync-where");
        let base = &scratch.0;
        sync_workspaces(base);

        // The launcher syncs nothing.
        let no_workspace = launcher(base).workspace().unwrap_err().to_string();
        let refused = sync_source(&launcher(base), SYNC_SOURCE).unwrap_err();
        assert_eq!(refused.to_string(), no_workspace);
        {
            // A server workspace, not even from the URL of its own server.
            let ctx = &AppContext::of(base, "w-0000000a");
            for sent in ["https://ah.example", SYNC_SOURCE] {
                assert_refused(sync_source(ctx, sent), "only a sync workspace syncs", sent);
            }
        }
        {
            let ctx = &AppContext::of(base, "w-0000000e");
            assert_refused(
                sync_source(ctx, SYNC_SOURCE),
                "only a sync workspace syncs",
                "local",
            );
        }
        {
            let ctx = &AppContext::of(base, "w-0000000c");
            assert_refused(
                sync_source(ctx, SYNC_SOURCE),
                "this sync workspace has no sync URL yet",
                "no source",
            );
        }
    }

    /// The embedded terminal runs the `ssh` from `PATH` itself, with the argv the OS terminal
    /// gets: no shell, so nothing in the connection is read as a command.
    #[test]
    fn the_embedded_terminal_runs_ssh_with_the_argv_of_the_os_terminal() {
        let ssh = std::env::temp_dir().join("ssh");
        let home = std::env::temp_dir().join("home");
        let mut connection = loopback(2222);
        connection.username = Some("admin".to_string());
        let spawn = ssh_spawn(&connection, Some(ssh.clone()), Some(home.clone()))
            .expect("an SSH connection opens");
        assert_eq!(spawn.program, ssh);
        assert_eq!(spawn.args, ["-p", "2222", "--", "admin@127.0.0.1"]);
        assert_eq!(
            spawn.args,
            crate::connection::ssh::build_ssh_args(&connection).unwrap()
        );
        assert_eq!(
            spawn.env,
            [("TERM".to_string(), "xterm-256color".to_string())]
        );
        assert_eq!(spawn.cwd, Some(home));
        assert!(spawn.broadcast, "an SSH session takes a broadcast");
        let without_home = ssh_spawn(&connection, Some(ssh), None).expect("it opens");
        assert_eq!(without_home.cwd, None);
    }

    #[test]
    fn a_terminal_session_holds_its_connection_for_the_sftp_channel() {
        let ssh = Some(std::env::temp_dir().join("ssh"));
        let dir = std::env::temp_dir().join("ah-ssh-probe");
        let spawn = ssh_spawn(&loopback(2222), ssh, None).expect("it opens");
        assert_eq!(spawn.control_path, None);
        let spawn = with_control_master(spawn, dir.clone());
        let path = dir.join("c");
        let control = format!("ControlPath={}", path.display());
        assert_eq!(
            spawn.args,
            [
                "-o",
                "ControlMaster=yes",
                "-o",
                control.as_str(),
                "-o",
                "ControlPersist=no",
                "-p",
                "2222",
                "--",
                "127.0.0.1",
            ]
        );
        assert_eq!(
            spawn.cleanup,
            Some(dir),
            "the directory goes with the session"
        );
        assert_eq!(spawn.control_path, Some(path.clone()));

        // The SFTP channel goes over that socket, with the switches of the connection.
        let spawn = with_sftp(spawn, &loopback(2222)).expect("it opens");
        let sftp = spawn.sftp.expect("an SSH session has an SFTP channel");
        assert_eq!(
            sftp,
            crate::connection::ssh::build_sftp_args(&loopback(2222), Some(&path)).unwrap()
        );
        assert!(sftp.contains(&control), "{sftp:?}");
        assert!(sftp.ends_with(&["-s", "--", "127.0.0.1", "sftp"].map(String::from)));

        // Without a ControlMaster (Windows) it opens a connection of its own.
        let plain = ssh_spawn(
            &loopback(2222),
            Some(std::env::temp_dir().join("ssh")),
            None,
        )
        .and_then(|spawn| with_sftp(spawn, &loopback(2222)))
        .expect("it opens");
        assert_eq!(
            plain.sftp,
            Some(crate::connection::ssh::build_sftp_args(&loopback(2222), None).unwrap())
        );
    }

    #[cfg(unix)]
    #[test]
    fn the_control_master_directory_is_private_and_its_socket_path_short() {
        use std::os::unix::fs::PermissionsExt;
        let dir = control_dir().unwrap().expect("Unix holds a ControlMaster");
        let other = control_dir().unwrap().expect("a second one");
        let mode = std::fs::metadata(&dir).unwrap().permissions().mode();
        let socket = dir.join(crate::connection::ssh::CONTROL_SOCKET);
        std::fs::remove_dir(&dir).unwrap();
        std::fs::remove_dir(&other).unwrap();
        assert_eq!(mode & 0o777, 0o700);
        assert_ne!(dir, other, "each session has its own");
        let name = dir.file_name().unwrap().to_string_lossy().into_owned();
        assert!(name.starts_with("ah-ssh-"), "{name}");
        assert!(socket.as_os_str().len() <= 80, "{socket:?}");
    }

    #[cfg(windows)]
    #[test]
    fn windows_holds_no_control_master() {
        assert_eq!(control_dir().unwrap(), None);
    }

    #[test]
    fn the_embedded_terminal_opens_ssh_connections_only() {
        let ssh = Some(std::env::temp_dir().join("ssh"));
        for kind in [ConnectionKind::Rdp, ConnectionKind::Web] {
            let mut connection = loopback(3389);
            connection.kind = kind;
            assert_refused(
                ssh_spawn(&connection, ssh.clone(), None).map(|_| ()),
                "SSH connections only",
                "not ssh",
            );
        }
    }

    /// A relative path would be looked up in the working directory of the app.
    #[test]
    fn the_embedded_terminal_needs_ssh_at_an_absolute_path() {
        for ssh in [None, Some(PathBuf::from("ssh"))] {
            let refused = ssh_spawn(&loopback(22), ssh.clone(), None).map(|_| ());
            assert!(
                matches!(&refused, Err(AppError::Connection(msg)) if msg == "ssh was not found in PATH"),
                "{ssh:?}: {refused:?}"
            );
        }
    }

    #[test]
    fn the_embedded_terminal_validates_the_connection_first() {
        let ssh = Some(std::env::temp_dir().join("ssh"));
        let mut connection = loopback(22);
        connection.username = Some("admin\n-oProxyCommand=x".to_string());
        assert!(matches!(
            ssh_spawn(&connection, ssh.clone(), None),
            Err(AppError::Validation(_))
        ));
        let mut connection = loopback(22);
        connection.host = Some("-oProxyCommand=x".to_string());
        assert!(matches!(
            ssh_spawn(&connection, ssh, None),
            Err(AppError::Validation(_))
        ));
    }

    /// The credential terminal (R-1225) runs the fixed action of its ref only, and nothing but
    /// the keyboard reaches the prompt: no broadcast, no SFTP channel.
    #[test]
    fn the_credential_terminal_runs_the_fixed_action_without_broadcast_or_sftp() {
        let ssh = std::env::temp_dir().join("ssh");
        let home = std::env::temp_dir().join("home");
        let mut connection = loopback(2222);
        connection.username = Some("admin".to_string());
        let spawn = ssh_credential_spawn(
            &connection,
            "mysql/root",
            Some(ssh.clone()),
            Some(home.clone()),
        )
        .expect("an SSH connection opens");
        assert_eq!(spawn.program, ssh);
        assert_eq!(
            spawn.args,
            [
                "-p",
                "2222",
                "-t",
                "--",
                "admin@127.0.0.1",
                "sudo",
                "adminhelper-agent",
                "monitor",
                "credential",
                "set",
                "mysql/root",
            ]
        );
        assert_eq!(
            spawn.env,
            [("TERM".to_string(), "xterm-256color".to_string())]
        );
        assert_eq!(spawn.cwd, Some(home));
        assert!(!spawn.broadcast, "a broadcast would land in the prompt");
        assert_eq!(spawn.sftp, None);
        assert_eq!(spawn.control_path, None);
        assert_eq!(spawn.cleanup, None);
    }

    #[test]
    fn the_credential_terminal_checks_the_connection_and_the_ref_first() {
        let ssh = Some(std::env::temp_dir().join("ssh"));
        for kind in [ConnectionKind::Rdp, ConnectionKind::Web] {
            let mut connection = loopback(3389);
            connection.kind = kind;
            assert_refused(
                ssh_credential_spawn(&connection, "db", ssh.clone(), None).map(|_| ()),
                "SSH connections only",
                "not ssh",
            );
        }
        let mut connection = loopback(22);
        connection.host = Some("-oProxyCommand=x".to_string());
        assert!(matches!(
            ssh_credential_spawn(&connection, "db", ssh.clone(), None),
            Err(AppError::Validation(_))
        ));
        for bad in ["db;id", "$(id)", "-db", "db root", ""] {
            assert_refused(
                ssh_credential_spawn(&loopback(22), bad, ssh.clone(), None).map(|_| ()),
                "invalid credential ref",
                bad,
            );
        }
        let refused = ssh_credential_spawn(&loopback(22), "db", None, None).map(|_| ());
        assert!(
            matches!(&refused, Err(AppError::Connection(msg)) if msg == "ssh was not found in PATH"),
            "{refused:?}"
        );
    }

    /// The journal terminal (R-1226) runs the fixed action of its unit only, with no broadcast
    /// and no SFTP channel.
    #[test]
    fn the_journal_terminal_runs_the_fixed_action_without_broadcast_or_sftp() {
        let ssh = std::env::temp_dir().join("ssh");
        let home = std::env::temp_dir().join("home");
        let mut connection = loopback(2222);
        connection.username = Some("admin".to_string());
        let spawn = ssh_journal_spawn(
            &connection,
            "nginx.service",
            LINUX,
            Some(ssh.clone()),
            Some(home.clone()),
        )
        .expect("an SSH connection opens");
        assert_eq!(spawn.program, ssh);
        assert_eq!(
            spawn.args,
            [
                "-p",
                "2222",
                "-t",
                "--",
                "admin@127.0.0.1",
                "journalctl",
                "--no-pager",
                "--unit='nginx.service'",
                "--lines=200",
            ]
        );
        assert_eq!(
            spawn.env,
            [("TERM".to_string(), "xterm-256color".to_string())]
        );
        assert_eq!(spawn.cwd, Some(home));
        assert!(!spawn.broadcast, "the snippet panel reaches no journal");
        assert_eq!(spawn.sftp, None);
        assert_eq!(spawn.control_path, None);
        assert_eq!(spawn.cleanup, None);
    }

    #[test]
    fn the_journal_terminal_checks_the_connection_and_the_unit_first() {
        let ssh = Some(std::env::temp_dir().join("ssh"));
        for kind in [ConnectionKind::Rdp, ConnectionKind::Web] {
            let mut connection = loopback(3389);
            connection.kind = kind;
            assert_refused(
                ssh_journal_spawn(&connection, "nginx.service", LINUX, ssh.clone(), None)
                    .map(|_| ()),
                "SSH connections only",
                "not ssh",
            );
        }
        let mut connection = loopback(22);
        connection.host = Some("-oProxyCommand=x".to_string());
        assert!(matches!(
            ssh_journal_spawn(&connection, "nginx.service", LINUX, ssh.clone(), None),
            Err(AppError::Validation(_))
        ));
        for bad in ["a;id", "$(id)", "a'x", "-x", "a b", ""] {
            assert_refused(
                ssh_journal_spawn(&loopback(22), bad, LINUX, ssh.clone(), None).map(|_| ()),
                "invalid unit name",
                bad,
            );
        }
        let refused =
            ssh_journal_spawn(&loopback(22), "nginx.service", LINUX, None, None).map(|_| ());
        assert!(
            matches!(&refused, Err(AppError::Connection(msg)) if msg == "ssh was not found in PATH"),
            "{refused:?}"
        );
    }

    /// A synchronous command runs on the main thread: the window stands still while the
    /// keyring or the settings lock keeps it waiting. These wait on either, so each is async
    /// and does its work through `blocking`.
    #[test]
    fn commands_that_wait_run_on_a_blocking_thread() {
        // A Windows checkout carries CRLF line ends.
        let source = include_str!("commands.rs").replace("\r\n", "\n");
        for name in [
            "reset_server_cert_pin",
            "reset_device_identity",
            "pinned_ca_fingerprint",
            "open_doc",
            "device_identity",
            "is_device_enrolled",
            "load_settings",
            "save_settings",
            "password_state",
            "save_password",
            "delete_password",
            "terminal_open_ssh",
            "terminal_open_ssh_credential",
            "terminal_open_ssh_journal",
            "terminal_write",
            "terminal_broadcast",
            "sftp_upload",
            "sftp_download",
            // Files on disk: a slow or network disk stalls the window as a lock does.
            "load_connections",
            "save_connections",
            "generate_diagnostics",
            "workspace_context",
            "open_launcher",
        ] {
            let head = format!("#[tauri::command]\npub async fn {name}(");
            let start = source
                .find(&head)
                .unwrap_or_else(|| panic!("{name} is not an async command"));
            let body = &source[start..];
            let body = &body[..body.find("\n}\n").expect("end of the command")];
            assert!(body.contains("blocking("), "{name} does not use blocking");
        }
    }

    /// The label check is the half of the window boundary the capability files do not carry;
    /// a command that drops it would let a detached window reach any session.
    #[test]
    fn terminal_commands_check_the_window_that_calls_them() {
        let source = include_str!("commands.rs").replace("\r\n", "\n");
        let body = |name: &str| -> String {
            let start = [
                format!("#[tauri::command]\npub fn {name}("),
                format!("#[tauri::command]\npub async fn {name}("),
            ]
            .iter()
            .find_map(|head| source.find(head.as_str()))
            .unwrap_or_else(|| panic!("{name} is not a command"));
            let body = &source[start..];
            body[..body.find("\n}\n").expect("end of the command")].to_string()
        };
        for name in [
            "terminal_attach",
            "terminal_write",
            "terminal_resize",
            "terminal_close",
            "terminal_dock",
        ] {
            assert!(
                body(name).contains("may_reach(window.label(), id)?;"),
                "{name} does not check the calling window"
            );
        }
        for name in [
            "terminal_open_ssh_credential",
            "terminal_open_ssh_journal",
            "terminal_detach",
            "terminal_broadcast",
            "terminal_set_broadcast",
            "sftp_list",
            "sftp_mkdir",
            "sftp_upload",
            "sftp_upload_dropped",
            "sftp_download",
            "sftp_cancel",
        ] {
            assert!(
                body(name).contains("if window.label() != pty::MAIN {"),
                "{name} does not check for main"
            );
        }
        assert!(
            body("terminal_open_ssh").contains("may_open_terminal(window.label())?;"),
            "terminal_open_ssh does not check the calling window"
        );
        // close would report every dock and every sign-out as a close through the title bar.
        for name in ["terminal_dock", "logout"] {
            let body = body(name);
            assert!(
                body.contains(".destroy()"),
                "{name} does not destroy the window"
            );
            assert!(!body.contains(".close()"), "{name} closes the window");
        }
    }

    /// A terminal command checks the port of its connection as `open_connection` does: a
    /// loopback port of another workspace's tunnel would reach a host of that workspace.
    #[test]
    fn terminal_commands_that_open_a_connection_check_its_port() {
        let source = include_str!("commands.rs").replace("\r\n", "\n");
        for name in [
            "terminal_open_ssh",
            "terminal_open_ssh_credential",
            "terminal_open_ssh_journal",
        ] {
            let head = format!("#[tauri::command]\npub async fn {name}(");
            let start = source
                .find(&head)
                .unwrap_or_else(|| panic!("{name} is not an async command"));
            let body = &source[start..];
            let body = &body[..body.find("\n}\n").expect("end of the command")];
            assert!(
                body.contains("reject_foreign_port(&ctx, &connection, &bindings)?;"),
                "{name} does not check the port"
            );
        }
    }

    #[test]
    fn a_detached_window_reaches_its_own_session_only() {
        assert_eq!(detached_label(7), "terminal-7");
        assert_eq!(detached_id("terminal-7"), Some(7));
        for label in [
            "main",
            "terminal-",
            "terminal-+7",
            "terminal-7x",
            "terminalx-7",
            "launcher",
        ] {
            assert_eq!(detached_id(label), None, "{label}");
        }
        assert!(may_reach("main", 7).is_ok());
        assert!(may_reach("main", 8).is_ok());
        assert!(may_reach("terminal-7", 7).is_ok());
        assert!(may_reach("terminal-7", 8).is_err());
        assert!(may_reach("terminal-+7", 7).is_err());
        assert!(may_reach("launcher", 7).is_err());
        assert!(may_open_terminal("main").is_ok());
        for label in [
            "terminal-7",
            "launcher",
            "rdp-7",
            "terminal-",
            "terminal-+7",
            "settings",
        ] {
            assert!(may_open_terminal(label).is_err(), "{label}");
        }
    }
}
