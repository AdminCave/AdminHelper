// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//! The frpc process of this workspace: start, stop, state, and its admin API.

use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use tauri::Emitter;
use tauri_plugin_shell::ShellExt;
use zeroize::Zeroizing;

use crate::context::AppContext;
use crate::error::AppError;
use crate::models::{TunnelLogin, TunnelStatus, VisitorBinding};
use crate::session::SignedIn;

use super::config::{admin_api, parse_error, visitor_names, LocalHead, ADMIN_API_USER};
use super::files::{empty_run_dir, write_visitor_config, VISITOR_CONFIG};

pub type FrpcState = Arc<Mutex<FrpcProcess>>;

pub fn new_frpc_state() -> FrpcState {
    Arc::new(Mutex::new(FrpcProcess::new()))
}

pub struct FrpcProcess {
    child: Option<tauri_plugin_shell::process::CommandChild>,
    pub(super) visitor_name: Option<String>,
    pub(super) connected_since: Option<String>,
    // Bumped on every spawn and every stop so a log task's Terminated handler only reconciles
    // state if it is still the current process (4.29, R-0389).
    pub(super) generation: u64,
    /// What the running frpc applied; `None` while none runs.
    pub(super) applied: Option<Applied>,
    /// The sign-in of the running frpc at frps, from its log; `None` while none runs.
    pub(super) login: Option<TunnelLogin>,
    /// Where the runtime files of the tunnel lie (`run/` of the workspace), from the first
    /// reconciliation of this process on; `None` before it, while nothing of ours lies there.
    pub(super) run_dir: Option<PathBuf>,
}

/// The config a running frpc applied: the server TOML with its visitors at their local ports,
/// parsed for the next comparison, where each visitor listens, the local head it runs with —
/// a reload keeps the head, frp reads `webServer` only at start — and the sign-in its bundle was
/// fetched for. A bundle of another sign-in never joins it by a reload (see [`reconcile`]).
pub(super) struct Applied {
    pub(super) server: toml::Value,
    pub(super) bindings: Vec<VisitorBinding>,
    pub(super) head: LocalHead,
    pub(super) who: SignedIn,
}

impl FrpcProcess {
    pub fn new() -> Self {
        Self {
            child: None,
            visitor_name: None,
            connected_since: None,
            generation: 0,
            applied: None,
            login: None,
            run_dir: None,
        }
    }

    /// Reconcile after a Terminated event: clear child/visitor so a later restart isn't blocked by a
    /// stale child ("frpc laeuft bereits") — but only if the event belongs to the CURRENT generation,
    /// so a late Terminated from a restarted-away process doesn't wipe the new child (4.29). A pure
    /// state transition, extracted so it is testable without a real sidecar (6.107).
    ///
    /// Returns whether the event belongs to the current generation, i.e. whether the UI should
    /// hear of it: a stale one would show the running tunnel as disconnected (R-0247).
    pub(super) fn reconcile_terminated(&mut self, event_generation: u64) -> bool {
        if !self.is_current(event_generation) {
            return false;
        }
        self.child = None;
        self.visitor_name = None;
        self.connected_since = None;
        self.applied = None;
        self.login = None;
        true
    }

    /// Take a log line of the process spawned as `event_generation` into the sign-in state;
    /// a line of a stopped or restarted-away process changes nothing.
    pub(super) fn observe_log(&mut self, event_generation: u64, line: &str) {
        if !self.is_current(event_generation) {
            return;
        }
        if let Some(login) = self.login {
            self.login = Some(login_after(login, line));
        }
    }

    /// Whether an event from the process spawned as `event_generation` belongs to the running
    /// process. Every event the UI hears of passes this check: a stale `frpc-error` from a
    /// stopped or restarted-away process would show the idle or running tunnel as disconnected
    /// (R-0390), just like a stale Terminated.
    pub(super) fn is_current(&self, event_generation: u64) -> bool {
        self.generation == event_generation
    }

    /// Retire the current process for a stop: clear the state and bump the generation, so the
    /// stopped process's late Terminated counts as stale and does not reach the UI — it would
    /// turn the idle indicator into "disconnected" (R-0389). Returns the child for the caller to
    /// kill.
    pub(super) fn retire(&mut self) -> Option<tauri_plugin_shell::process::CommandChild> {
        self.generation += 1;
        self.visitor_name = None;
        self.connected_since = None;
        self.applied = None;
        self.login = None;
        self.child.take()
    }

    /// Names of the visitors the running frpc applied.
    fn visitors(&self) -> Vec<String> {
        self.applied
            .as_ref()
            .map(|applied| visitor_names(&applied.server))
            .unwrap_or_default()
    }

    /// Where the visitors of the running frpc listen.
    pub(super) fn bindings(&self) -> Vec<VisitorBinding> {
        self.applied
            .as_ref()
            .map(|applied| applied.bindings.clone())
            .unwrap_or_default()
    }
}

/// How long frpc may take to answer a reload before the reconciliation restarts it instead.
const RELOAD_TIMEOUT: Duration = Duration::from_secs(5);

/// How long a frpc an aborted run left behind may take to answer its stop, and then to close its
/// admin port.
const STOP_TIMEOUT: Duration = Duration::from_secs(2);

/// What a reconciliation does to the disk and the sidecar, kept apart from its course so the
/// course is testable without either.
pub(super) trait Sidecar {
    /// The dir [`Sidecar::write`] writes into. Its files lie only while a frpc runs: the first
    /// reconciliation of a process empties it before anything is written, every one that leaves
    /// no frpc running empties it after, and so does every stop ([`stop_frpc`]).
    fn run_dir(&self) -> &Path;
    /// The app data dir: versions before workspaces kept the runtime files there, and the first
    /// reconciliation of a process removes them ([`remove_legacy_runtime_files`]).
    fn data_dir(&self) -> &Path;
    /// Write the config frpc reads: `server_toml`, the server TOML with its visitors at their local
    /// ports as the serializer writes it, behind `head`.
    fn write(&self, server_toml: &str, head: &LocalHead) -> Result<(), AppError>;
    /// Spawn frpc on the written config into `process`, which is `state` locked by the caller.
    fn spawn(
        &self,
        state: &FrpcState,
        process: &mut FrpcProcess,
        applied: Applied,
    ) -> Result<(), AppError>;
}

/// The real one: `visitor.toml` in `run/` of the workspace, frpc through the shell plugin.
pub(super) struct AppSidecar<'a> {
    pub(super) ctx: &'a AppContext,
    pub(super) app: &'a tauri::AppHandle,
    pub(super) run_dir: PathBuf,
}

impl Sidecar for AppSidecar<'_> {
    fn run_dir(&self) -> &Path {
        &self.run_dir
    }

    fn data_dir(&self) -> &Path {
        self.ctx.base()
    }

    fn write(&self, server_toml: &str, head: &LocalHead) -> Result<(), AppError> {
        write_visitor_config(self.ctx, &self.run_dir, server_toml, head)
    }

    fn spawn(
        &self,
        state: &FrpcState,
        process: &mut FrpcProcess,
        applied: Applied,
    ) -> Result<(), AppError> {
        let config_path = self.run_dir.join(VISITOR_CONFIG);
        start_frpc(self.app, &config_path, state, process, applied)
    }
}

/// Start frpc as a sidecar process with the given config path. `guard` is `state`, locked by the
/// caller across the spawn.
fn start_frpc(
    app: &tauri::AppHandle,
    config_path: &std::path::Path,
    state: &FrpcState,
    guard: &mut FrpcProcess,
    applied: Applied,
) -> Result<(), AppError> {
    if guard.child.is_some() {
        return Err(AppError::Validation("frpc laeuft bereits".to_string()));
    }

    let config_str = config_path
        .to_str()
        .ok_or_else(|| AppError::Validation("Ungültiger Konfigurationspfad".to_string()))?;

    let shell = app.shell();
    let command = shell
        .sidecar("frpc")
        .map_err(|e| AppError::Connection(format!("frpc-Sidecar nicht gefunden: {e}")))?;

    let (mut rx, child) = command
        .args(["-c", config_str])
        .spawn()
        .map_err(|e| AppError::Connection(format!("frpc konnte nicht gestartet werden: {e}")))?;

    // `child` holds the process handle of frpc, so its pid names this frpc even if it already
    // ended.
    #[cfg(windows)]
    end_with_this_process(child.pid());

    // Tag this spawn with a generation. A stop→start restart kills the old process and spawns a
    // new one, but the killed process's Terminated event arrives asynchronously — often AFTER
    // the new spawn. Without this check its log task would wipe the NEW tunnel's child (the
    // handle is dropped so the process keeps running un-killable, status shows "disconnected",
    // and a re-start fails on the taken visitor port) (4.29).
    guard.generation += 1;
    let my_gen = guard.generation;

    // Log frpc output in background
    let app_handle = app.clone();
    let state_for_task = state.clone();
    tauri::async_runtime::spawn(async move {
        use tauri_plugin_shell::process::CommandEvent;
        while let Some(event) = rx.recv().await {
            match event {
                CommandEvent::Stdout(line) => {
                    let line = String::from_utf8_lossy(&line);
                    log::info!("[frpc stdout] {line}");
                    if let Ok(mut guard) = state_for_task.lock() {
                        guard.observe_log(my_gen, &line);
                    }
                }
                CommandEvent::Stderr(line) => {
                    let line = String::from_utf8_lossy(&line);
                    log::warn!("[frpc stderr] {line}");
                    if let Ok(mut guard) = state_for_task.lock() {
                        guard.observe_log(my_gen, &line);
                    }
                }
                CommandEvent::Terminated(payload) => {
                    log::warn!("[frpc] Prozess beendet: {:?}", payload);
                    // Reconcile the shared state so a stale `child` doesn't block a
                    // later restart with "frpc laeuft bereits". The lock waits for
                    // start_frpc to finish its own guard first (same mutex).
                    // Only reconcile and announce if this is still the current process — a
                    // stale Terminated event from a restarted-away process must neither wipe
                    // the new child (4.29) nor mark the running tunnel disconnected (R-0247).
                    // A poisoned lock leaves the generation unknown, so it announces as before.
                    let current = match state_for_task.lock() {
                        Ok(mut guard) => guard.reconcile_terminated(my_gen),
                        Err(_) => true,
                    };
                    if current {
                        let _ = app_handle.emit("frpc-terminated", payload.code);
                    }
                }
                CommandEvent::Error(err) => {
                    log::error!("[frpc error] {}", err);
                    // Same rule as Terminated: only the current process may announce, and a
                    // poisoned lock leaves the generation unknown, so it announces as before.
                    let current = match state_for_task.lock() {
                        Ok(guard) => guard.is_current(my_gen),
                        Err(_) => true,
                    };
                    if current {
                        let _ = app_handle.emit("frpc-error", err);
                    }
                }
                _ => {}
            }
        }
    });

    guard.child = Some(child);
    guard.visitor_name = Some(applied.who.username.clone());
    guard.connected_since = Some(chrono::Utc::now().to_rfc3339());
    guard.applied = Some(applied);
    guard.login = Some(TunnelLogin::Connecting);

    Ok(())
}

/// The sign-in after `line` of frpc's log, from `now`. The lines are those of frp v0.72.0's
/// login loop (`client/service.go`, `loopLoginUntilSuccess`), no documented contract, so a
/// test pins them. frpc writes "try to connect" before every attempt: after a failed one the
/// state stays "no contact" until an attempt succeeds, and only a lost sign-in goes back to
/// "connecting".
pub(super) fn login_after(now: TunnelLogin, line: &str) -> TunnelLogin {
    if line.contains("login to server success") {
        TunnelLogin::LoggedIn
    } else if line.contains("connect to server error") {
        TunnelLogin::NoContact
    } else if line.contains("try to connect to server") && now == TunnelLogin::LoggedIn {
        TunnelLogin::Connecting
    } else {
        now
    }
}

/// Puts frpc (`pid`) into the job object of this process, so Windows ends frpc when this process
/// ends, on any path ("End task" and crashes too): frpc does not end with the process that started
/// it, and Windows has no SIGPIPE to end it at its next log line. If that fails, frpc runs on as
/// before and the first reconciliation of the next start stops it.
#[cfg(windows)]
fn end_with_this_process(pid: u32) {
    // A static is never dropped: the handle stays open while this process lives, only this
    // process holds it, and Windows closes it when the process ends.
    static JOB: std::sync::OnceLock<std::io::Result<std::os::windows::io::OwnedHandle>> =
        std::sync::OnceLock::new();
    let assigned = match JOB.get_or_init(kill_on_close_job) {
        Ok(job) => assign_to_job(job, pid).map_err(|e| format!("not assigned to the job: {e}")),
        Err(e) => Err(format!("no job object: {e}")),
    };
    if let Err(e) = assigned {
        log::warn!("[frpc] frpc (pid {pid}) does not end with this process, {e}");
    }
}

/// A new job object whose processes Windows ends when its last handle closes. The handle is not
/// inheritable: a child of this process holding it would keep the job, and frpc, alive.
#[cfg(windows)]
pub(super) fn kill_on_close_job() -> std::io::Result<std::os::windows::io::OwnedHandle> {
    use std::os::windows::io::{AsRawHandle, FromRawHandle, OwnedHandle};
    use windows::core::PCWSTR;
    use windows::Win32::Foundation::HANDLE;
    use windows::Win32::System::JobObjects::{
        CreateJobObjectW, JobObjectExtendedLimitInformation, SetInformationJobObject,
        JOBOBJECT_EXTENDED_LIMIT_INFORMATION, JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
    };

    // SAFETY: no security attributes (the handle is not inheritable) and no name; the call reads
    // nothing else.
    let job = unsafe { CreateJobObjectW(None, PCWSTR::null()) }?;
    // SAFETY: CreateJobObjectW succeeded, so the handle is open, and nothing else owns it.
    let job = unsafe { OwnedHandle::from_raw_handle(job.0) };
    let mut limits = JOBOBJECT_EXTENDED_LIMIT_INFORMATION::default();
    limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
    // SAFETY: `job` is open, `limits` is the struct the class names, lives across the call, and
    // the length is its size.
    unsafe {
        SetInformationJobObject(
            HANDLE(job.as_raw_handle()),
            JobObjectExtendedLimitInformation,
            std::ptr::from_ref(&limits).cast(),
            std::mem::size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>() as u32,
        )
    }?;
    Ok(job)
}

/// Puts the process `pid` into `job`.
#[cfg(windows)]
pub(super) fn assign_to_job(
    job: &std::os::windows::io::OwnedHandle,
    pid: u32,
) -> std::io::Result<()> {
    use std::os::windows::io::{AsRawHandle, FromRawHandle, OwnedHandle};
    use windows::Win32::Foundation::HANDLE;
    use windows::Win32::System::JobObjects::AssignProcessToJobObject;
    use windows::Win32::System::Threading::{OpenProcess, PROCESS_SET_QUOTA, PROCESS_TERMINATE};

    // SAFETY: the call takes plain values and returns a new handle or an error.
    let process = unsafe { OpenProcess(PROCESS_SET_QUOTA | PROCESS_TERMINATE, false, pid) }?;
    // SAFETY: OpenProcess succeeded, so the handle is open, and nothing else owns it; dropping it
    // closes it.
    let process = unsafe { OwnedHandle::from_raw_handle(process.0) };
    // SAFETY: both handles are open across the call.
    unsafe {
        AssignProcessToJobObject(HANDLE(job.as_raw_handle()), HANDLE(process.as_raw_handle()))
    }?;
    Ok(())
}

/// Stop the running frpc process and remove its runtime files: they lie only while it runs. The
/// process stops even if they cannot go; the error then says so, and the log too, as the stops on
/// a sign-in change and at exit drop the error.
pub fn stop_frpc(state: &FrpcState) -> Result<(), AppError> {
    let mut guard = state.lock().unwrap_or_else(|e| e.into_inner()); // recover poison (2.84)
    if let Some(child) = guard.retire() {
        let _ = child.kill();
    }
    match &guard.run_dir {
        Some(run_dir) => empty_run_dir(run_dir).inspect_err(|e| log::warn!("[frpc] {e}")),
        None => Ok(()),
    }
}

/// Get current tunnel status.
pub fn tunnel_status(state: &FrpcState) -> TunnelStatus {
    let guard = state.lock().unwrap_or_else(|e| e.into_inner());
    TunnelStatus {
        running: guard.child.is_some(),
        visitor_name: guard.visitor_name.clone(),
        connected_since: guard.connected_since.clone(),
        visitors: guard.visitors(),
        bindings: guard.bindings(),
        login: guard.login,
    }
}

/// Where the visitors of the running frpc listen, if it runs for `who`: the bindings a stored
/// password and the tunnel resolution may use. Empty while none runs and while it runs for
/// another sign-in.
pub fn bindings_for(state: &FrpcState, who: &SignedIn) -> Vec<VisitorBinding> {
    let guard = state.lock().unwrap_or_else(|e| e.into_inner()); // recover poison (2.84)
    guard
        .applied
        .as_ref()
        .filter(|applied| same_sign_in(&applied.who, who))
        .map(|applied| applied.bindings.clone())
        .unwrap_or_default()
}

/// Whether `a` and `b` are the same user on the same server, as
/// [`SessionState::ensure_signed_in`] compares them.
pub(super) fn same_sign_in(a: &SignedIn, b: &SignedIn) -> bool {
    a.server_url == b.server_url && a.username == b.username
}

/// A client for frpc's admin API on loopback. An own one: no proxy may see the password, it
/// follows no redirect, and a call that hangs past `timeout` counts as failed.
fn admin_api_client(timeout: Duration) -> Result<reqwest::Client, AppError> {
    let client = crate::http_client::with_timeouts(reqwest::Client::builder())
        .no_proxy()
        .redirect(reqwest::redirect::Policy::none())
        .timeout(timeout)
        .build()?;
    Ok(client)
}

/// Ask the running frpc to reload its config file through its admin API on loopback.
pub(super) async fn request_reload(head: &LocalHead) -> Result<(), AppError> {
    let response = admin_api_client(RELOAD_TIMEOUT)?
        .get(format!("http://127.0.0.1:{}/api/reload", head.port))
        .basic_auth(ADMIN_API_USER, Some(head.password.as_str()))
        .send()
        .await?;
    if !response.status().is_success() {
        return Err(AppError::Connection(format!(
            "frpc reload answered {}",
            response.status()
        )));
    }
    Ok(())
}

/// Ask the frpc behind `head` to stop through its admin API on loopback.
async fn request_stop(head: &LocalHead) -> Result<(), AppError> {
    let response = admin_api_client(STOP_TIMEOUT)?
        .post(format!("http://127.0.0.1:{}/api/stop", head.port))
        .basic_auth(ADMIN_API_USER, Some(head.password.as_str()))
        .send()
        .await?;
    if !response.status().is_success() {
        return Err(AppError::Connection(format!(
            "frpc stop answered {}",
            response.status()
        )));
    }
    Ok(())
}

/// The local head in `config`, the text of a frpc config: `webServer` exactly as
/// [`with_local_head`] writes it, on 127.0.0.1 for [`ADMIN_API_USER`] with a port from 1 to 65535
/// and a hex password, and nothing else in it. The error never holds the password.
fn local_head_in(config: &str) -> Result<LocalHead, AppError> {
    let parsed: toml::Value =
        toml::from_str(config).map_err(|e| parse_error("frpc config", config, &e))?;
    let web_server = parsed.get("webServer").and_then(toml::Value::as_table);
    let port = web_server
        .and_then(|table| table.get("port"))
        .and_then(toml::Value::as_integer)
        .and_then(|port| u16::try_from(port).ok())
        .filter(|&port| port != 0);
    let password = web_server
        .and_then(|table| table.get("password"))
        .and_then(toml::Value::as_str)
        .filter(|password| !password.is_empty() && password.bytes().all(|b| b.is_ascii_hexdigit()));
    match (web_server, port, password) {
        (Some(web_server), Some(port), Some(password))
            if *web_server == admin_api(port, password) =>
        {
            Ok(LocalHead {
                port,
                password: Zeroizing::new(password.to_string()),
            })
        }
        _ => Err(AppError::Validation(
            "frpc config: webServer is not the desktop's local head".to_string(),
        )),
    }
}

/// The local head in the `visitor.toml` an earlier process of this workspace left in `run_dir`;
/// `None`, logged without the password, if there is none or it is not the desktop's.
pub(super) fn head_left_behind(run_dir: &Path) -> Option<LocalHead> {
    // Like `empty_run_dir`, before anything is read: a symlink or a junction is no run dir of ours.
    if let Ok(meta) = std::fs::symlink_metadata(run_dir) {
        if !meta.is_dir() {
            log::warn!(
                "[frpc] {} is a symlink, a junction or a file, not a run dir: no frpc left behind to stop",
                run_dir.display()
            );
            return None;
        }
    }
    let path = run_dir.join(VISITOR_CONFIG);
    let head = match std::fs::read_to_string(&path) {
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => {
            log::info!("[frpc] no frpc config left behind in {}", run_dir.display());
            return None;
        }
        read => read
            .map_err(AppError::from)
            .and_then(|config| local_head_in(&config)),
    };
    head.inspect_err(|e| {
        log::warn!(
            "[frpc] {} names no frpc left behind to stop: {e}",
            path.display()
        )
    })
    .ok()
}

/// Stop the frpc an aborted earlier process of this workspace left running behind `head`, and
/// wait up to [`STOP_TIMEOUT`] for its admin port to close: then it has ended and let go of the
/// visitors' ports too. A failure is logged only; there is no frpc any more, or the one there is
/// not ours.
pub(super) async fn stop_left_behind(head: &LocalHead) {
    if let Err(e) = request_stop(head).await {
        log::warn!(
            "[frpc] the frpc left behind on admin port {} was not stopped: {e}",
            head.port
        );
        return;
    }
    let closed = async {
        let admin_port = (std::net::Ipv4Addr::LOCALHOST, head.port);
        while tokio::net::TcpStream::connect(admin_port).await.is_ok() {
            tokio::time::sleep(Duration::from_millis(50)).await;
        }
    };
    match tokio::time::timeout(STOP_TIMEOUT, closed).await {
        Ok(()) => log::info!(
            "[frpc] stopped the frpc left behind on admin port {}",
            head.port
        ),
        Err(_) => log::warn!(
            "[frpc] the admin port {} of the stopped frpc left behind did not close within {}s",
            head.port,
            STOP_TIMEOUT.as_secs()
        ),
    }
}
