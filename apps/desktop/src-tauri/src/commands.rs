// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

use std::future::Future;
use std::path::{Path, PathBuf};
use std::time::Duration;

use tauri::http::HeaderMap;
use tauri::ipc::{Channel, InvokeBody, InvokeResponseBody, Request};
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
/// process; the launcher has none and opens nothing. While the map does not parse, no connection
/// to this machine passes ([`tunnel::reject_this_machine`]). The map's file lock may wait: on a
/// blocking thread only.
pub(crate) fn reject_foreign_port(
    ctx: &AppContext,
    connection: &Connection,
    bindings: &[VisitorBinding],
) -> Result<(), AppError> {
    let owner = ctx.workspace()?.id.to_string();
    match PortRegistry::new(ctx.base()).local_ports_of_others(&owner)? {
        Some(others) => tunnel::reject_foreign_port(connection, &others, bindings),
        None => tunnel::reject_this_machine(connection, bindings),
    }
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

/// The session id and the typed bytes of a `terminal_write` call: the id in the header
/// `terminal-id`, the bytes as the raw body. The `postMessage` fallback of the IPC carries the
/// same call as JSON, the bytes as an array of numbers.
fn typed_input(headers: &HeaderMap, body: &InvokeBody) -> Result<(u64, Vec<u8>), AppError> {
    let id = headers
        .get("terminal-id")
        .and_then(|value| value.to_str().ok())
        .and_then(|value| value.parse().ok())
        .ok_or_else(|| AppError::Validation("no terminal session id".into()))?;
    let data = match body {
        InvokeBody::Raw(bytes) => bytes.clone(),
        InvokeBody::Json(value) => serde_json::from_value(value.clone())
            .map_err(|_| AppError::Validation("terminal input is not bytes".into()))?,
    };
    Ok((id, data))
}

/// Typed input for a session, bytes as they are. On a blocking thread: the write waits
/// while the program does not read.
#[tauri::command]
pub async fn terminal_write(window: tauri::Window, request: Request<'_>) -> Result<(), AppError> {
    let (id, data) = typed_input(request.headers(), request.body())?;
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
mod tests;
