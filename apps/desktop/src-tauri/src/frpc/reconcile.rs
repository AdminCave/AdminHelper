// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//! Bringing the running frpc in line with what the server sends.

use std::path::Path;

use crate::context::AppContext;
use crate::error::AppError;
use crate::models::{RefreshOutcome, TunnelRefresh, VisitorBinding};
use crate::port_registry::PortRegistry;
use crate::session::{SessionState, SignedIn};

use super::config::{
    common_part, fetch_visitor_bundle, named_server_toml, remap_visitors, validate_named_toml,
    visitor_ports, LocalHead, Remapped,
};
use super::files::{
    empty_run_dir, remove_legacy_runtime_files, remove_roaming_run_dir, runtime_dir,
};
use super::process::{
    head_left_behind, request_reload, same_sign_in, stop_frpc, stop_left_behind, tunnel_status,
    AppSidecar, Applied, FrpcState, Sidecar,
};

/// Serializes the reconciliations: two at once would both compare against the same running
/// config and both start or reload.
#[derive(Default)]
pub struct RefreshLock(tauri::async_runtime::Mutex<()>);

/// What a reconciliation does with the server TOML it fetched.
#[derive(Debug, PartialEq, Eq)]
pub(super) enum RefreshPlan {
    /// No frpc runs: start one.
    Start,
    /// The common part changed (`serverAddr`, `serverPort`, `user`, `auth`, `transport`): frp
    /// reads it only at start, so stop and start again.
    Restart,
    /// Only the visitors changed: frpc reloads them, unchanged visitors keep their connections.
    Reload,
    /// Nothing changed.
    Unchanged,
}

/// Decide what to do with the server TOML `next`. `running` is the server TOML the running frpc
/// applied, `None` when no frpc runs. Both are compared parsed, so a reformatted TOML is
/// unchanged.
pub(super) fn plan_refresh(running: Option<&toml::Value>, next: &toml::Value) -> RefreshPlan {
    let Some(running) = running else {
        return RefreshPlan::Start;
    };
    if common_part(running) != common_part(next) {
        RefreshPlan::Restart
    } else if running.get("visitors") != next.get("visitors") {
        RefreshPlan::Reload
    } else {
        RefreshPlan::Unchanged
    }
}

/// Give every visitor of `config` its local port from the port map and rewrite it to listen there
/// (see [`remap_visitors`]). The port map's file lock and bind tests run on a blocking thread;
/// `recheck` as [`PortRegistry::assign`] takes it.
async fn assign_ports(
    ctx: &AppContext,
    config: &mut toml::Value,
    recheck: bool,
) -> Result<Vec<VisitorBinding>, AppError> {
    let wanted = visitor_ports(config);
    // The ports belong to the workspace of this process; the launcher has none and gets none.
    let workspace_id = ctx.workspace()?.id.to_string();
    let registry = PortRegistry::new(ctx.base());
    let assigned = tauri::async_runtime::spawn_blocking(move || {
        registry.assign(&workspace_id, &wanted, recheck)
    })
    .await
    .map_err(|e| AppError::Io(std::io::Error::other(format!("port map: {e}"))))??;
    // assign answers for every visitor visitor_ports lists, and remap_visitors asks for exactly
    // those, so the server port below never stands in for a local one.
    Ok(remap_visitors(config, &|name, server_port| {
        assigned
            .iter()
            .find(|(assigned, _)| assigned == name)
            .map_or(server_port, |&(_, local_port)| local_port)
    }))
}

/// Bring frpc in line with `server_toml`, the user's visitor TOML as fetched and named
/// ([`named_server_toml`]); `None` means no
/// tunnels and stops frpc. `since` is the generation before the fetch: a stop since then wins and
/// nothing starts. A TOML the allow-list rejects leaves the running frpc alone. frpc gets the
/// visitors at their local ports from the port map, and the comparison with the running frpc is on
/// that rewritten TOML. `who` is the sign-in the TOML was fetched for: a frpc that runs for
/// another one restarts, whatever the TOML. The runtime files in the sidecar's run dir lie only
/// while a frpc runs (see [`Sidecar::run_dir`]).
pub(super) async fn reconcile(
    ctx: &AppContext,
    state: &FrpcState,
    sidecar: &impl Sidecar,
    server_toml: Option<&str>,
    who: SignedIn,
    since: u64,
) -> Result<RefreshOutcome, AppError> {
    // The start of the process cleaned up already (`clean_at_start`); this is for one where that
    // failed.
    clean_left_behind(state, sidecar.run_dir(), sidecar.data_dir()).await?;
    let outcome = bring_in_line(ctx, state, sidecar, server_toml, who, since).await;
    // A stop meanwhile, a failed write or spawn: the files of a frpc that does not run go. Not
    // while one runs: a reload has it read its config again.
    let guard = state.lock().unwrap_or_else(|e| e.into_inner()); // recover poison (2.84)
    let emptied = match (&guard.applied, &guard.run_dir) {
        (None, Some(run_dir)) => empty_run_dir(run_dir),
        _ => Ok(()),
    };
    let outcome = outcome?;
    emptied?;
    Ok(outcome)
}

/// Clean up, once per process, what an earlier process of this workspace that ended without a
/// stop (a crash, a kill) left in `run_dir`, and the runtime files of versions before workspaces
/// in the app data dir `data_dir`. Its frpc goes first, should it still run: frpc does not end with
/// the process that started it, and it keeps the tunnels of its sign-in open and the visitors'
/// ports taken. The head in its visitor.toml reaches exactly that frpc, the password is its own.
/// The caller holds the [`RefreshLock`]: no reconciliation writes meanwhile.
pub(super) async fn clean_left_behind(
    state: &FrpcState,
    run_dir: &Path,
    data_dir: &Path,
) -> Result<(), AppError> {
    // No guard across the await.
    let left_behind = {
        let guard = state.lock().unwrap_or_else(|e| e.into_inner()); // recover poison (2.84)
        if guard.run_dir.is_none() {
            head_left_behind(run_dir)
        } else {
            None
        }
    };
    if let Some(head) = left_behind {
        stop_left_behind(&head).await;
    }
    let mut guard = state.lock().unwrap_or_else(|e| e.into_inner()); // recover poison (2.84)
    if guard.run_dir.is_none() {
        // No frpc of this process ran yet, so what lies there is left from one that ended
        // without a stop.
        empty_run_dir(run_dir)?;
        remove_legacy_runtime_files(data_dir);
        guard.run_dir = Some(run_dir.to_path_buf());
    }
    Ok(())
}

/// Clean up at the start of a workspace process, before any sign-in: what an earlier process of
/// the workspace left behind ([`clean_left_behind`]) would otherwise lie until the first
/// reconciliation, and its frpc would keep the tunnels open until then.
pub async fn clean_at_start(
    ctx: &AppContext,
    state: &FrpcState,
    lock: &RefreshLock,
) -> Result<(), AppError> {
    let _serial = lock.0.lock().await;
    let run_dir = runtime_dir(ctx)?;
    remove_roaming_run_dir(ctx, &run_dir).await;
    clean_left_behind(state, &run_dir, ctx.base()).await
}

/// Stop frpc and end the app in order on SIGTERM, SIGINT or SIGHUP, as on a close of its window:
/// otherwise the signal ends the process and frpc runs on with the runtime files in place.
#[cfg(unix)]
pub async fn stop_on_signal(app: tauri::AppHandle, state: FrpcState) {
    use tokio::signal::unix::{signal, SignalKind};
    let streams = [
        SignalKind::terminate(),
        SignalKind::interrupt(),
        SignalKind::hangup(),
    ]
    .map(signal);
    let [Ok(mut term), Ok(mut int), Ok(mut hup)] = streams else {
        log::warn!("[frpc] no handler for SIGTERM, SIGINT and SIGHUP: frpc outlives such a signal");
        return;
    };
    tokio::select! {
        _ = term.recv() => {}
        _ = int.recv() => {}
        _ = hup.recv() => {}
    }
    log::info!("[frpc] signal received: stopping frpc and ending the app");
    let _ = stop_frpc(&state);
    app.exit(0);
    // The handlers stay installed: a second signal has to end a process whose exit hangs.
    tokio::select! {
        _ = term.recv() => {}
        _ = int.recv() => {}
        _ = hup.recv() => {}
    }
    std::process::exit(1);
}

/// [`reconcile`] without the runtime files.
async fn bring_in_line(
    ctx: &AppContext,
    state: &FrpcState,
    sidecar: &impl Sidecar,
    server_toml: Option<&str>,
    who: SignedIn,
    since: u64,
) -> Result<RefreshOutcome, AppError> {
    let Some(server_toml) = server_toml else {
        stop_frpc(state)?;
        return Ok(RefreshOutcome::Stopped);
    };
    let mut server = validate_named_toml(server_toml)?;

    let frpc_runs = {
        let guard = state.lock().unwrap_or_else(|e| e.into_inner()); // recover poison (2.84)
        if guard.generation != since {
            return Ok(RefreshOutcome::Stopped);
        }
        guard.applied.is_some()
    };
    // While no frpc of ours runs, nothing of ours holds the visitors' ports: one that does not
    // bind now went to someone else and moves.
    let bindings = assign_ports(ctx, &mut server, !frpc_runs).await?;
    let config = toml::to_string(&server)
        .map_err(|e| AppError::Validation(format!("visitor.toml does not serialize: {e}")))?;
    let next = Remapped { server, bindings };

    let (plan, head) = {
        let mut guard = state.lock().unwrap_or_else(|e| e.into_inner()); // recover poison (2.84)
        if guard.generation != since {
            return Ok(RefreshOutcome::Stopped);
        }
        let plan = match guard.applied.as_ref() {
            // A frpc of another sign-in neither reloads nor stays as it is: `Applied` would then
            // hold the visitors of `who` under that other sign-in.
            Some(applied) if !same_sign_in(&applied.who, &who) => RefreshPlan::Restart,
            applied => plan_refresh(applied.map(|applied| &applied.server), &next.server),
        };
        if let (RefreshPlan::Unchanged, Some(applied)) = (&plan, guard.applied.as_mut()) {
            // frpc keeps its ports; a server port may have moved behind one.
            applied.bindings = next.bindings;
            return Ok(RefreshOutcome::Unchanged);
        }
        (
            plan,
            guard.applied.as_ref().map(|applied| applied.head.clone()),
        )
    };

    match (plan, head) {
        (RefreshPlan::Unchanged, _) => Ok(RefreshOutcome::Unchanged),
        (RefreshPlan::Reload, Some(head)) => {
            reload(state, sidecar, &config, next, who, head, since).await
        }
        (RefreshPlan::Start, _) => start_fresh(
            state,
            sidecar,
            &config,
            next,
            who,
            since,
            RefreshOutcome::Started,
        ),
        (RefreshPlan::Restart | RefreshPlan::Reload, _) => start_fresh(
            state,
            sidecar,
            &config,
            next,
            who,
            since,
            RefreshOutcome::Restarted,
        ),
    }
}

/// Write `config`, the rewritten server TOML, behind the running frpc's own head and have it
/// reload; it takes the visitors from the file. A failed reload restarts frpc with a new head.
/// The running frpc runs for `who` already ([`reconcile`]).
pub(super) async fn reload(
    state: &FrpcState,
    sidecar: &impl Sidecar,
    config: &str,
    next: Remapped,
    who: SignedIn,
    head: LocalHead,
    since: u64,
) -> Result<RefreshOutcome, AppError> {
    sidecar.write(config, &head)?;
    if let Err(e) = request_reload(&head).await {
        log::warn!("[frpc] reload failed, restarting: {e}");
        return start_fresh(
            state,
            sidecar,
            config,
            next,
            who,
            since,
            RefreshOutcome::Restarted,
        );
    }

    let mut guard = state.lock().unwrap_or_else(|e| e.into_inner()); // recover poison (2.84)
    if guard.generation != since {
        return Ok(RefreshOutcome::Stopped);
    }
    if let Some(applied) = guard.applied.as_mut() {
        applied.server = next.server;
        applied.bindings = next.bindings;
    }
    Ok(RefreshOutcome::Reloaded)
}

/// Stop whatever frpc runs and start one for `who` on `config`, the rewritten server TOML, with a
/// new head, reporting `outcome` — unless a stop came in since `since`, then nothing starts.
fn start_fresh(
    state: &FrpcState,
    sidecar: &impl Sidecar,
    config: &str,
    next: Remapped,
    who: SignedIn,
    since: u64,
    outcome: RefreshOutcome,
) -> Result<RefreshOutcome, AppError> {
    let head = LocalHead::fresh()?;
    sidecar.write(config, &head)?;

    let mut guard = state.lock().unwrap_or_else(|e| e.into_inner()); // recover poison (2.84)
    if guard.generation != since {
        return Ok(RefreshOutcome::Stopped);
    }
    if let Some(child) = guard.retire() {
        let _ = child.kill();
    }
    let applied = Applied {
        server: next.server,
        bindings: next.bindings,
        head,
        who,
    };
    sidecar.spawn(state, &mut guard, applied)?;
    Ok(outcome)
}

/// One reconciliation: fetch the visitor bundle and bring frpc in line with it — start, restart,
/// reload or leave it; no tunnels (404, or 403: access refused, then named in `refused`) stop
/// it. A failure before that (network, 5xx, a 401 the refresh could not cure, a session that
/// changed meanwhile) leaves the running frpc alone. The fetch goes to the signed-in server
/// with the session's current access token (see [`auth::authenticated_get`]).
pub async fn refresh_tunnel(
    ctx: &AppContext,
    app: tauri::AppHandle,
    state: FrpcState,
    lock: &RefreshLock,
    session: &SessionState,
) -> Result<TunnelRefresh, AppError> {
    let _serial = lock.0.lock().await;
    let since = state.lock().unwrap_or_else(|e| e.into_inner()).generation;
    let run_dir = runtime_dir(ctx)?;
    let (reply, who) = fetch_visitor_bundle(ctx, session).await?;
    let sidecar = AppSidecar {
        ctx,
        app: &app,
        run_dir,
    };
    let server_toml = reply.bundle.as_ref().map(named_server_toml).transpose()?;
    let outcome = reconcile(ctx, &state, &sidecar, server_toml.as_deref(), who, since).await?;
    Ok(TunnelRefresh {
        status: tunnel_status(&state),
        outcome,
        refused: reply.refused,
    })
}
