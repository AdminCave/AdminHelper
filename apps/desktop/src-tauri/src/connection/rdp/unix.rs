// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//! RDP through xfreerdp: its arguments, the checks before a start, and the watch over a running one.

use std::io::{Read, Write};
use std::net::{TcpStream, ToSocketAddrs};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::Arc;
use std::time::{Duration, Instant};

use tauri::Emitter;
use zeroize::Zeroize;

use crate::connection::rdp_logic::{
    auth_only_unsupported, buffer_has_connected, drain_into_tail, fit_window_size, hdpi_scale,
    interactive_exit_message, parse_custom_size, parse_freerdp_error, OutputTail,
};
use crate::connection::{Deadline, TIMEOUT_MESSAGE};
use crate::context::AppContext;
use crate::error::AppError;
use crate::models::{
    ClientInfo, Connection, RdpAudio, RdpConnectionOptions, RdpErrorPayload, RdpOptions,
    RdpPerformanceProfile, RdpScalingMode, RdpWindowMode,
};
use crate::terminal::which_in;
use crate::workspace::Workspace;

use super::emit_rdp_exit;

fn emit_rdp_error(app: &tauri::AppHandle, correlation_id: &str, message: impl Into<String>) {
    let _ = app.emit(
        "rdp-error",
        RdpErrorPayload {
            correlation_id: correlation_id.to_string(),
            message: message.into(),
        },
    );
}

// --- RDP connection-monitoring tuning ---
// The login-failure heuristic hangs on these: a connect that exits sooner than
// LOGIN_FAIL_THRESHOLD_MS *after* connecting is read as a server-side login abort.
// CONNECT_TIMEOUT must stay above a slow VPN's connect time, or a valid login is
// misreported as "Anmeldung fehlgeschlagen".
const CONNECT_TIMEOUT: Duration = Duration::from_secs(12);

pub(super) const LOGIN_FAIL_THRESHOLD_MS: u64 = 8000;

const OUTPUT_BUFFER_CAP: usize = 8192; // kept tail of each xfreerdp stream, both launch paths

const PREFLIGHT_TIMEOUT: Duration = Duration::from_secs(3); // TCP reachability probe

/// Starts xfreerdp for `host:port` after a probe of the address and, with a stored `password`, a
/// check of the credentials.
#[allow(clippy::too_many_arguments)]
pub(super) fn open_rdp_unix(
    ctx: &AppContext,
    app: &tauri::AppHandle,
    connection: &Connection,
    host: &str,
    port: u16,
    username: &str,
    domain: &str,
    rdp: RdpOptions,
    password: Option<&str>,
    client: Option<&ClientInfo>,
    ui_language: Option<&str>,
    correlation_id: &str,
    deadline: &Deadline,
) -> Result<(), AppError> {
    let own = connection.options.as_ref().and_then(|o| o.rdp.as_ref());
    let rdp_binary = detect_rdp_binary()?;
    // Behind an RD gateway the host is not reachable directly, so neither the TCP probe nor
    // the credential check (which connects without the gateway) can run. The check also
    // connects without the connection's /sec choice, so with NLA off it would test
    // something else than the launch.
    let via_gateway = own.is_some_and(|o| o.gateway.is_some());
    let direct_auth_check = !via_gateway && own.is_none_or(|o| o.nla != Some(false));
    if !via_gateway {
        preflight_rdp(host, port)?;
    }

    let freerdp3 = freerdp3_syntax(
        freerdp_major(&rdp_binary, query_time(deadline)),
        via_gateway,
    )?;
    let mut args = build_rdp_args(
        ctx.workspace().ok(),
        connection,
        host,
        port,
        client,
        rdp,
        ui_language,
        freerdp3,
    )?;
    if let Some(own) = own {
        args = with_connection_args(args, connection_args(own, freerdp3));
    }
    let mut args = fit_gfx(args, || {
        freerdp_build_config(&rdp_binary, query_time(deadline))
    });
    let password = password.filter(|value| !value.is_empty());

    if let Some(secret) = password {
        if username.is_empty() {
            return Err(AppError::Validation("Benutzer fehlt".to_string()));
        }
        if direct_auth_check {
            check_rdp_auth(
                &rdp_binary,
                host,
                port,
                username,
                domain,
                connection.trust_cert,
                secret,
                deadline.remaining(),
            )?;
        }
        args.push("/from-stdin:force".to_string());
        args.push("/log-level:INFO".to_string());
        deadline.start()?;
        spawn_rdp_with_password(&rdp_binary, args, secret, correlation_id, app)?;
    } else {
        args.push("/log-level:INFO".to_string());
        deadline.start()?;
        spawn_rdp_interactive(&rdp_binary, args, correlation_id, app)?;
    }
    Ok(())
}

/// The FreeRDP client as found in an absolute entry of PATH, started by that path: a relative
/// entry, which `which` skips, cannot supply the program that runs.
fn detect_rdp_binary() -> Result<PathBuf, AppError> {
    detect_rdp_binary_in(&std::env::var_os("PATH").unwrap_or_default())
}

pub(super) fn detect_rdp_binary_in(path_var: &std::ffi::OsStr) -> Result<PathBuf, AppError> {
    which_in("xfreerdp3", path_var)
        .or_else(|| which_in("xfreerdp", path_var))
        .ok_or_else(|| AppError::Connection("xfreerdp ist nicht installiert".to_string()))
}

#[allow(clippy::too_many_arguments)]
pub(super) fn build_rdp_args(
    workspace: Option<&Workspace>,
    connection: &Connection,
    host: &str,
    port: u16,
    client: Option<&ClientInfo>,
    rdp: RdpOptions,
    ui_language: Option<&str>,
    freerdp3: bool,
) -> Result<Vec<String>, AppError> {
    let mut args = vec![format!("/v:{host}:{port}")];
    let username = connection
        .username
        .as_ref()
        .map(|value| value.trim())
        .unwrap_or("");
    let domain = connection
        .domain
        .as_ref()
        .map(|value| value.trim())
        .unwrap_or("");

    // Window size + dynamic-resolution depending on the mode
    match rdp.window_mode {
        RdpWindowMode::Fit => {
            let (w, h) = fit_window_size(client);
            args.push(format!("/size:{w}x{h}"));
            args.push("/dynamic-resolution".to_string());
        }
        RdpWindowMode::Fullscreen => {
            args.push("/f".to_string());
        }
        RdpWindowMode::Multimon => {
            args.push("/multimon".to_string());
        }
        RdpWindowMode::Custom => {
            let (w, h) = parse_custom_size(rdp.custom_size)?;
            args.push(format!("/size:{w}x{h}"));
            args.push("/dynamic-resolution".to_string());
        }
    }

    // "Trust certificate" pins the first certificate (FreeRDP's known hosts) and refuses a
    // changed one, instead of skipping the check (R-2048); `/cert:tofu` in FreeRDP 2 and 3.
    if connection.trust_cert {
        args.push("/cert:tofu".to_string());
    }
    if !username.is_empty() {
        args.push(format!("/u:{username}"));
    }
    if !domain.is_empty() {
        args.push(format!("/d:{domain}"));
    }
    match rdp.scaling_mode {
        RdpScalingMode::Auto => {
            if let Some(scale) = hdpi_scale(client) {
                args.push(format!("/scale:{scale}"));
            }
        }
        RdpScalingMode::Normal => {}
        RdpScalingMode::Hdpi => {
            let scale = hdpi_scale(client).unwrap_or(180);
            args.push(format!("/scale:{scale}"));
        }
    }
    #[cfg(target_os = "linux")]
    args.extend(linux_keyboard_layout_args(ui_language, freerdp3));

    args.push("+clipboard".to_string());
    let title = window_title(workspace, &connection.name);
    if !title.is_empty() {
        args.push(format!("/title:{title}"));
    }

    args.extend(performance_args(rdp.performance_profile));

    Ok(args)
}

/// The connection's own arguments after the general ones. Its `-clipboard` takes the place of
/// the `+clipboard` every session starts with, so the command line holds no contradiction.
pub(super) fn with_connection_args(mut args: Vec<String>, own: Vec<String>) -> Vec<String> {
    if own.iter().any(|arg| arg == "-clipboard") {
        args.retain(|arg| arg != "+clipboard");
    }
    args.extend(own);
    args
}

/// xfreerdp arguments for the connection's own redirections, security and gateway (R-1066).
/// A field left out adds nothing, so FreeRDP's default holds. `freerdp3` picks the gateway
/// syntax: FreeRDP 3 builds the old `/g:` only with WITH_FREERDP_DEPRECATED_COMMANDLINE.
pub(super) fn connection_args(own: &RdpConnectionOptions, freerdp3: bool) -> Vec<String> {
    let mut args = Vec::new();
    if own.drives == Some(true) {
        args.push("+drives".to_string());
    }
    match own.audio {
        Some(RdpAudio::Local) => args.push("/sound".to_string()),
        Some(RdpAudio::Remote) => args.push("/audio-mode:1".to_string()),
        Some(RdpAudio::Off) => args.push("/audio-mode:2".to_string()),
        None => {}
    }
    if own.printers == Some(true) {
        args.push("/printer".to_string());
    }
    if own.clipboard == Some(false) {
        args.push("-clipboard".to_string());
    }
    // `/sec:nla:off` exists only in FreeRDP 3; forcing TLS means "no NLA" in 2 and 3.
    match own.nla {
        Some(true) => args.push("/sec:nla".to_string()),
        Some(false) => args.push("/sec:tls".to_string()),
        None => {}
    }
    if let Some(gateway) = own.gateway.as_deref() {
        args.push(if freerdp3 {
            format!("/gateway:g:{gateway}")
        } else {
            format!("/g:{gateway}")
        });
    }
    args
}

/// The major version of `binary`; `xfreerdp3` is FreeRDP 3 by name, a plain `xfreerdp` may be
/// either (distributions ship 3 under both names).
pub(super) fn freerdp_major(binary: &Path, timeout: Duration) -> Result<u32, AppError> {
    if binary.file_name().is_some_and(|name| name == "xfreerdp3") {
        return Ok(3);
    }
    parse_freerdp_major(&freerdp_says(binary, "--version", timeout)?).ok_or_else(|| {
        AppError::Connection(
            "Could not read the FreeRDP version, which the RD gateway option needs".to_string(),
        )
    })
}

/// What `/buildconfig` of `binary` prints; empty if it does not run or answer in time.
pub(super) fn freerdp_build_config(binary: &Path, timeout: Duration) -> String {
    freerdp_says(binary, "/buildconfig", timeout).unwrap_or_default()
}

/// How long a question to the client may take: it prints a few lines without a connection, so
/// a client that takes longer hangs. Never past the deadline of the start.
pub(super) const QUERY_TIMEOUT: Duration = Duration::from_secs(5);

pub(super) fn query_time(deadline: &Deadline) -> Duration {
    deadline.remaining().min(QUERY_TIMEOUT)
}

/// What `binary` prints to stdout for `arg`; past `timeout` it is ended and the call fails.
fn freerdp_says(binary: &Path, arg: &str, timeout: Duration) -> Result<String, AppError> {
    let until = std::time::Instant::now() + timeout;
    let mut child = Command::new(binary)
        .arg(arg)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()?;
    // Read on a thread, waited for with a time of its own: a process the client left behind can
    // hold the pipe open past its end.
    let (sent, output) = std::sync::mpsc::channel();
    if let Some(mut stdout) = child.stdout.take() {
        std::thread::spawn(move || {
            let mut buf = Vec::new();
            let _ = std::io::Read::read_to_end(&mut stdout, &mut buf);
            let _ = sent.send(buf);
        });
    }
    let left = || until.saturating_duration_since(std::time::Instant::now());
    let output = output.recv_timeout(left());
    while output.is_ok() && !left().is_zero() && child.try_wait()?.is_none() {
        std::thread::sleep(Duration::from_millis(10));
    }
    // One that already ended is only reaped.
    let _ = child.kill();
    let _ = child.wait();
    let output = output.map_err(|_| {
        AppError::Connection(format!("The RDP client did not answer {arg} in time."))
    })?;
    Ok(String::from_utf8_lossy(&output).into_owned())
}

/// `args` with RemoteFX in place of the AVC modes, if the client is built without H.264 (the
/// packages of Ubuntu 24.04): it refuses those while it reads its options and never connects.
/// `build_config` is only asked when the profile brought an AVC mode.
pub(super) fn fit_gfx(mut args: Vec<String>, build_config: impl FnOnce() -> String) -> Vec<String> {
    let Some(gfx) = args.iter_mut().find(|arg| arg.starts_with("/gfx:avc")) else {
        return args;
    };
    if build_config()
        .split_whitespace()
        .any(|flag| flag == "WITH_GFX_H264=OFF")
    {
        *gfx = "/gfx:rfx".to_string();
    }
    args
}

/// Whether the client takes FreeRDP 3's option syntax. A version that cannot be read counts as
/// 3, except behind an RD gateway: with the wrong form of that option the client would connect
/// without the gateway or not at all.
pub(super) fn freerdp3_syntax(
    major: Result<u32, AppError>,
    via_gateway: bool,
) -> Result<bool, AppError> {
    match major {
        Ok(major) => Ok(major >= 3),
        Err(error) if via_gateway => Err(error),
        Err(_) => Ok(true),
    }
}

/// Reads `This is FreeRDP version 2.11.7 (…)`, or with the binary named first as FreeRDP 3's
/// `freerdp_client_print_version_ex` prints it: `This is FreeRDP version [xfreerdp] 3.10.3 (…)`.
pub(super) fn parse_freerdp_major(version_output: &str) -> Option<u32> {
    let rest = version_output
        .lines()
        .find_map(|line| line.trim().strip_prefix("This is FreeRDP version "))?;
    let rest = match rest.strip_prefix('[') {
        Some(named) => named.split_once("] ")?.1,
        None => rest,
    };
    rest.split('.').next()?.parse().ok()
}

/// The connection's name, in the process of `workspace` after `[<workspace name>] `, so the
/// windows of one host in two workspaces tell apart. Each name is sanitized on its own and the
/// brackets come after: the sanitizer drops `[` and `]`, so neither name can forge another
/// workspace's prefix. A workspace name of which the sanitizer leaves nothing (only emoji or
/// symbols) gives way to the workspace id, which is safe as it is. Without a workspace (the
/// launcher) the name stands alone.
fn window_title(workspace: Option<&Workspace>, connection_name: &str) -> String {
    let name = crate::validation::sanitize_window_title(connection_name);
    let workspace = workspace
        .map(|workspace| {
            let name = crate::validation::sanitize_window_title(&workspace.name);
            if name.is_empty() {
                workspace.id.to_string()
            } else {
                name
            }
        })
        .unwrap_or_default();
    if workspace.is_empty() {
        name
    } else {
        format!("[{workspace}] {name}").trim_end().to_string()
    }
}

pub(super) fn performance_args(profile: RdpPerformanceProfile) -> Vec<String> {
    match profile {
        RdpPerformanceProfile::Auto => {
            vec!["/network:auto".to_string(), "+compression".to_string()]
        }
        RdpPerformanceProfile::Lan => vec![
            "/network:lan".to_string(),
            "+compression".to_string(),
            "/gfx:avc444".to_string(),
        ],
        RdpPerformanceProfile::Broadband => vec![
            "/network:wan".to_string(),
            "+compression".to_string(),
            "/gfx:avc420".to_string(),
        ],
        RdpPerformanceProfile::Low => vec![
            "/network:broadband-low".to_string(),
            "+compression".to_string(),
            "-wallpaper".to_string(),
            "-aero".to_string(),
            "-window-drag".to_string(),
            "-menu-anims".to_string(),
            "-themes".to_string(),
            "-fonts".to_string(),
            "/bpp:16".to_string(),
        ],
    }
}

#[cfg(target_os = "linux")]
fn linux_keyboard_layout_args(ui_language: Option<&str>, freerdp3: bool) -> Vec<String> {
    let language = ui_language.unwrap_or("en").trim().to_ascii_lowercase();
    let lang_id: u32 = if language.starts_with("de") {
        0x0407
    } else {
        0x0409
    };
    if freerdp3 {
        vec![format!("/kbd:layout:0x{lang_id:08X},lang:0x{lang_id:04X}")]
    } else {
        vec![
            format!("/kbd:0x{lang_id:08X}"),
            format!("/kbd-lang:0x{lang_id:04X}"),
        ]
    }
}

/// What the monitors of a password-fed xfreerdp report: its end, and at most one error.
#[derive(Debug, Clone, PartialEq, Eq)]
pub(super) enum RdpReport {
    Exit,
    Error(String),
}

pub(super) const RDP_LOGIN_FAILED: &str =
    "RDP Anmeldung fehlgeschlagen. Bitte Benutzer, Passwort und Domaene pruefen.";

pub(super) const RDP_CONNECT_FAILED: &str =
    "RDP Verbindung fehlgeschlagen. Bitte Host, Port und Netzwerk pruefen.";

/// The context every RDP output/exit monitor shares (audit 2.13): bundling the
/// hand-threaded fields keeps a new one from having to be added to three
/// signatures at once. Cheap to clone — Arcs and an Instant. `report` goes to the
/// webview in the app ([`spawn_rdp_with_password`]) and to a list in the tests.
#[derive(Clone)]
pub(super) struct RdpWatch {
    pub(super) emitted: Arc<AtomicBool>,
    pub(super) connected: Arc<AtomicBool>,
    pub(super) connected_at_ms: Arc<AtomicU64>,
    pub(super) started_at: Instant,
    pub(super) connect_timeout: Duration,
    pub(super) report: Arc<dyn Fn(RdpReport) + Send + Sync>,
}

impl RdpWatch {
    /// Report `message` unless another monitor of this attempt already reported an error:
    /// one error per attempt (R-1707).
    fn report_error_once(&self, message: &str) {
        if !self.emitted.swap(true, Ordering::SeqCst) {
            (self.report)(RdpReport::Error(message.to_string()));
        }
    }
}

pub(super) fn spawn_output_monitor(
    mut reader: impl Read + Send + 'static,
    watch: RdpWatch,
) -> std::thread::JoinHandle<()> {
    std::thread::spawn(move || {
        let mut buffer: Vec<u8> = Vec::new();
        let mut chunk = [0u8; 1024];
        loop {
            let read = match reader.read(&mut chunk) {
                Ok(0) => break,
                Ok(count) => count,
                Err(_) => break,
            };
            buffer.extend_from_slice(&chunk[..read]);
            if buffer.len() > OUTPUT_BUFFER_CAP {
                buffer.drain(0..buffer.len().saturating_sub(OUTPUT_BUFFER_CAP));
            }
            if !watch.connected.load(Ordering::SeqCst) && buffer_has_connected(&buffer) {
                let elapsed_ms = watch.started_at.elapsed().as_millis() as u64;
                // Timestamp first, then the flag: a reader that sees
                // `connected == true` must observe the final timestamp.
                watch.connected_at_ms.store(elapsed_ms, Ordering::SeqCst);
                watch.connected.store(true, Ordering::SeqCst);
            }
            // Once connected, the session's later output is no verdict on the attempt: its end
            // decides (`monitor_rdp_exit`). The reader goes on draining the pipe.
            if watch.connected.load(Ordering::SeqCst) {
                continue;
            }
            if let Some(message) = parse_freerdp_error(&buffer) {
                watch.report_error_once(&message);
                break;
            }
        }
    })
}

/// The error the end of a password-fed xfreerdp means, from what its output showed: no
/// connect, or an end within [`LOGIN_FAIL_THRESHOLD_MS`] of it (a refused login); none after
/// a session.
pub(super) fn exit_error(connected: bool, connected_for_ms: u64) -> Option<&'static str> {
    if !connected {
        Some(RDP_CONNECT_FAILED)
    } else if connected_for_ms < LOGIN_FAIL_THRESHOLD_MS {
        Some(RDP_LOGIN_FAILED)
    } else {
        None
    }
}

/// Watches the attempt: an attempt still unconnected at its timeout is a failed login; at the
/// end of the process, once both readers are done with its output, the end decides. Of the
/// readers' error line, the timeout and the end only the first reports an error. Returns the
/// threads of the timeout and of the end.
pub(super) fn monitor_rdp_exit(
    mut child: std::process::Child,
    readers: Vec<std::thread::JoinHandle<()>>,
    watch: RdpWatch,
) -> (std::thread::JoinHandle<()>, std::thread::JoinHandle<()>) {
    let timeout = {
        let watch = watch.clone();
        std::thread::spawn(move || {
            std::thread::sleep(watch.connect_timeout);
            if !watch.connected.load(Ordering::SeqCst) {
                watch.report_error_once(RDP_LOGIN_FAILED);
            }
        })
    };

    let end = std::thread::spawn(move || {
        let exited = child.wait().is_ok();
        // The readers end with the pipes: their error line or their connect counts first.
        for reader in readers {
            let _ = reader.join();
        }
        if !exited {
            return;
        }
        (watch.report)(RdpReport::Exit);
        let connected = watch.connected.load(Ordering::SeqCst);
        let elapsed_ms = watch.started_at.elapsed().as_millis() as u64;
        let connected_for_ms =
            elapsed_ms.saturating_sub(watch.connected_at_ms.load(Ordering::SeqCst));
        if let Some(message) = exit_error(connected, connected_for_ms) {
            watch.report_error_once(message);
        }
    });
    (timeout, end)
}

/// Feed a password to a spawned child's stdin, then zero the copy this function made
/// for it. Shared by the RDP launch and the auth probe, so both handle the secret and
/// a failed write the same way. Only that one copy is zeroed: the string from the IPC,
/// the `password` argument, the strings from the keyring and the session's tokens stay
/// in memory as they are.
pub(super) fn feed_password_stdin(
    child: &mut std::process::Child,
    password: &str,
) -> Result<(), AppError> {
    if let Some(mut stdin) = child.stdin.take() {
        // Sized up front: a `format!` that grows its buffer frees the old one with the
        // password still in it, out of reach of the zeroize below.
        let mut payload = String::with_capacity(password.len() + 1);
        payload.push_str(password);
        payload.push('\n');
        let write_result = stdin.write_all(payload.as_bytes());
        // Zero the copy regardless of the write outcome, as the Windows credential path
        // in credman.rs does with its own.
        payload.zeroize();
        if let Err(e) = write_result {
            // A BrokenPipe (child already exited / refused stdin) would otherwise
            // leave the spawned process around: kill it, then wait so it does not stay
            // behind as a zombie (R-2175).
            let _ = child.kill();
            let _ = child.wait();
            return Err(e.into());
        }
    }
    Ok(())
}

fn spawn_rdp_with_password(
    binary: &Path,
    args: Vec<String>,
    password: &str,
    correlation_id: &str,
    app: &tauri::AppHandle,
) -> Result<(), AppError> {
    let started_at = Instant::now();
    let mut command = Command::new(binary);
    command
        .args(&args)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .env("WLOG_APPENDER", "console");
    let mut child = command.spawn()?;

    feed_password_stdin(&mut child, password)?;

    // Separate "connected" flag instead of `connected_at_ms == 0`: a
    // sub-millisecond connect would also store 0 and look like "never
    // connected", producing a false connection-failed toast.
    let (app, correlation_id) = (app.clone(), correlation_id.to_string());
    let watch = RdpWatch {
        emitted: Arc::new(AtomicBool::new(false)),
        connected: Arc::new(AtomicBool::new(false)),
        connected_at_ms: Arc::new(AtomicU64::new(0)),
        started_at,
        connect_timeout: CONNECT_TIMEOUT,
        report: Arc::new(move |report| match report {
            RdpReport::Exit => emit_rdp_exit(&app, &correlation_id),
            RdpReport::Error(message) => emit_rdp_error(&app, &correlation_id, message),
        }),
    };

    let readers = [
        child
            .stdout
            .take()
            .map(|out| spawn_output_monitor(out, watch.clone())),
        child
            .stderr
            .take()
            .map(|err| spawn_output_monitor(err, watch.clone())),
    ];
    let _ = monitor_rdp_exit(child, readers.into_iter().flatten().collect(), watch);
    Ok(())
}

/// The start of an xfreerdp without a password from here. Its stdin is empty: started from a
/// terminal, xfreerdp would put its question about an unknown or changed certificate into the
/// pipe below, where nobody sees it, and wait for the answer; at the end of its input it
/// refuses. The prompt for a password reads the terminal itself, not stdin (FreeRDP's
/// `freerdp_passphrase_read`), but before it FreeRDP 3 asks for a domain it was not given, and
/// that on stdin: an empty one keeps the question away.
pub(super) fn interactive_command(binary: &Path, args: &[String]) -> Command {
    let mut command = Command::new(binary);
    command
        .args(args)
        .args(asks_for_domain(args).then_some("/d:"))
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .env("WLOG_APPENDER", "console");
    command
}

/// Whether FreeRDP 3 would ask for the domain: a user without one. `DOMAIN\user` carries it, and
/// FreeRDP splits that only without a `/d:`.
fn asks_for_domain(args: &[String]) -> bool {
    args.iter()
        .any(|arg| arg.starts_with("/u:") && !arg.contains('\\'))
        && !args.iter().any(|arg| arg.starts_with("/d:"))
}

fn spawn_rdp_interactive(
    binary: &Path,
    args: Vec<String>,
    correlation_id: &str,
    app: &tauri::AppHandle,
) -> Result<(), AppError> {
    let child = interactive_command(binary, &args).spawn()?;

    let app_handle = app.clone();
    let cid = correlation_id.to_string();
    std::thread::spawn(move || {
        let message = wait_interactive(child);
        emit_rdp_exit(&app_handle, &cid);
        if let Some(message) = message {
            emit_rdp_error(&app_handle, &cid, message);
        }
    });
    Ok(())
}

/// Waits for an interactive xfreerdp and returns the message for its end, if
/// any. A session can run for hours at `/log-level:INFO`, so each pipe is
/// drained on a thread of its own into a bounded tail (R-0646); xfreerdp
/// would block on whichever pipe nobody reads.
pub(super) fn wait_interactive(mut child: std::process::Child) -> Option<String> {
    let stderr = drain_on_thread(child.stderr.take());
    let stdout = drain_on_thread(child.stdout.take());
    let exited = child.wait();
    let collect = |reader: Option<std::thread::JoinHandle<OutputTail>>| {
        reader
            .and_then(|handle| handle.join().ok())
            .unwrap_or_else(|| OutputTail::new(OUTPUT_BUFFER_CAP))
    };
    let (stderr, stdout) = (collect(stderr), collect(stdout));
    exited.ok()?;
    interactive_exit_message(&stderr, &stdout)
}

fn drain_on_thread(
    pipe: Option<impl Read + Send + 'static>,
) -> Option<std::thread::JoinHandle<OutputTail>> {
    pipe.map(|pipe| std::thread::spawn(move || drain_into_tail(pipe, OUTPUT_BUFFER_CAP)))
}

pub fn preflight_rdp(host: &str, port: u16) -> Result<(), AppError> {
    let addr = format!("{host}:{port}");
    let addrs = addr.to_socket_addrs().map_err(|_| {
        AppError::Connection(format!("Host konnte nicht aufgeloest werden: {host}"))
    })?;
    let timeout = PREFLIGHT_TIMEOUT;
    for socket in addrs {
        if TcpStream::connect_timeout(&socket, timeout).is_ok() {
            return Ok(());
        }
    }
    Err(AppError::Connection(
        "RDP Verbindung fehlgeschlagen. Bitte Host, Port und Netzwerk pruefen.".to_string(),
    ))
}

/// Runs xfreerdp's `+auth-only` check. It ends within `timeout`: an xfreerdp that hangs
/// (a host that never answers the handshake) is killed and reaped, so nothing waits on it
/// once the command gave up. With no time left it starts no xfreerdp at all: the command has
/// given up already, and the password must not reach a process nobody waits for.
#[allow(clippy::too_many_arguments)]
pub fn check_rdp_auth(
    rdp_binary: &Path,
    host: &str,
    port: u16,
    username: &str,
    domain: &str,
    trust_cert: bool,
    password: &str,
    timeout: std::time::Duration,
) -> Result<(), AppError> {
    if timeout.is_zero() {
        return Err(AppError::Connection(TIMEOUT_MESSAGE.to_string()));
    }
    let mut args = vec![
        format!("/v:{host}:{port}"),
        "+auth-only".to_string(),
        "/from-stdin:force".to_string(),
        "/log-level:ERROR".to_string(),
    ];
    if trust_cert {
        args.push("/cert:tofu".to_string());
    }
    if !username.is_empty() {
        args.push(format!("/u:{username}"));
    }
    if !domain.is_empty() {
        args.push(format!("/d:{domain}"));
    }

    let mut command = Command::new(rdp_binary);
    command
        .args(args)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .env("WLOG_APPENDER", "console");
    let mut child = command.spawn()?;

    feed_password_stdin(&mut child, password)?;

    // Read both pipes on threads of their own, so a full pipe cannot stall the child, and
    // poll for its end up to the deadline instead of waiting without one.
    let reader = |pipe: Option<Box<dyn std::io::Read + Send>>| {
        std::thread::spawn(move || {
            let mut buf = Vec::new();
            if let Some(mut pipe) = pipe {
                let _ = pipe.read_to_end(&mut buf);
            }
            buf
        })
    };
    let stdout = reader(
        child
            .stdout
            .take()
            .map(|p| Box::new(p) as Box<dyn std::io::Read + Send>),
    );
    let stderr = reader(
        child
            .stderr
            .take()
            .map(|p| Box::new(p) as Box<dyn std::io::Read + Send>),
    );
    let deadline = std::time::Instant::now() + timeout;
    let status = loop {
        if let Some(status) = child.try_wait()? {
            break status;
        }
        if std::time::Instant::now() >= deadline {
            let _ = child.kill();
            let _ = child.wait();
            // The reader threads end with the pipes; nothing waits for them here.
            return Err(AppError::Connection(
                "The RDP credential check did not finish in time.".to_string(),
            ));
        }
        std::thread::sleep(std::time::Duration::from_millis(50));
    };
    let mut combined = stderr.join().unwrap_or_default();
    combined.extend_from_slice(&stdout.join().unwrap_or_default());
    let output_text = String::from_utf8_lossy(&combined);
    let output_lower = output_text.to_lowercase();

    // An xfreerdp too old for +auth-only rejects the probe flag; skip the check and
    // let the real launch surface any auth failure.
    if auth_only_unsupported(&output_lower) {
        return Ok(());
    }

    if status.success() {
        return Ok(());
    }

    if let Some(message) = parse_freerdp_error(combined.as_slice()) {
        return Err(AppError::Connection(message));
    }

    Err(AppError::Connection(
        "RDP Anmeldung fehlgeschlagen. Bitte Benutzer, Passwort und Domaene pruefen.".to_string(),
    ))
}
