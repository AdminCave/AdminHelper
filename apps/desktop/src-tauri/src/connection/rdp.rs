// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

use crate::context::AppContext;
use crate::error::AppError;
use crate::models::{ClientInfo, Connection, RdpOptions};
#[cfg(any(unix, target_os = "windows"))]
use crate::models::{RdpAudio, RdpConnectionOptions, RdpPerformanceProfile, RdpWindowMode};
#[cfg(unix)]
use crate::models::{RdpErrorPayload, RdpScalingMode};
#[cfg(unix)]
use crate::workspace::Workspace;

#[cfg(any(unix, target_os = "windows"))]
use super::rdp_logic::parse_custom_size;
#[cfg(unix)]
use super::rdp_logic::{
    auth_only_unsupported, buffer_has_connected, drain_into_tail, fit_window_size, hdpi_scale,
    interactive_exit_message, parse_freerdp_error, OutputTail,
};

/// The end of an RDP client process: the webview ends the session it began for this connect
/// (R-1068).
#[cfg(any(unix, target_os = "windows"))]
#[derive(Clone, serde::Serialize)]
#[serde(rename_all = "camelCase")]
struct RdpExitPayload {
    correlation_id: String,
}

#[cfg(any(unix, target_os = "windows"))]
fn emit_rdp_exit(app: &tauri::AppHandle, correlation_id: &str) {
    use tauri::Emitter;
    let _ = app.emit(
        "rdp-exit",
        RdpExitPayload {
            correlation_id: correlation_id.to_string(),
        },
    );
}

#[cfg(unix)]
fn emit_rdp_error(app: &tauri::AppHandle, correlation_id: &str, message: impl Into<String>) {
    let _ = app.emit(
        "rdp-error",
        RdpErrorPayload {
            correlation_id: correlation_id.to_string(),
            message: message.into(),
        },
    );
}

#[cfg(unix)]
use std::io::{Read, Write};
#[cfg(unix)]
use std::net::{TcpStream, ToSocketAddrs};
#[cfg(unix)]
use std::process::{Command, Stdio};
#[cfg(unix)]
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
#[cfg(unix)]
use std::sync::Arc;
#[cfg(unix)]
use std::time::{Duration, Instant};
#[cfg(unix)]
use tauri::Emitter;
#[cfg(unix)]
use zeroize::Zeroize;

#[cfg(unix)]
use crate::terminal::which_in;
#[cfg(unix)]
use std::path::{Path, PathBuf};

// --- RDP connection-monitoring tuning ---
// The login-failure heuristic hangs on these: a connect that exits sooner than
// LOGIN_FAIL_THRESHOLD_MS *after* connecting is read as a server-side login abort.
// CONNECT_TIMEOUT must stay above a slow VPN's connect time, or a valid login is
// misreported as "Anmeldung fehlgeschlagen".
#[cfg(unix)]
const CONNECT_TIMEOUT: Duration = Duration::from_secs(12);
#[cfg(unix)]
const LOGIN_FAIL_THRESHOLD_MS: u64 = 8000;
#[cfg(unix)]
const OUTPUT_BUFFER_CAP: usize = 8192; // kept tail of each xfreerdp stream, both launch paths
#[cfg(unix)]
const PREFLIGHT_TIMEOUT: Duration = Duration::from_secs(3); // TCP reachability probe

/// The .rdp launch file lingers this long after spawn so mstsc can read it, then
/// is deleted — long enough for a slow mstsc start, short enough not to leak.
#[cfg(target_os = "windows")]
const RDP_FILE_CLEANUP_DELAY: std::time::Duration = std::time::Duration::from_secs(30);

/// The host and the port of `connection`. Every use of them is an address with the port, so the
/// host has the form for one: xfreerdp's `/v:`, the probe, the `.rdp` file and its `TERMSRV/…`
/// names (R-2051).
fn rdp_address(connection: &Connection) -> Result<(String, u16), AppError> {
    let host = connection
        .host
        .as_ref()
        .ok_or_else(|| AppError::Validation("Host fehlt".to_string()))?;
    Ok((super::address_host(host), connection.port.unwrap_or(3389)))
}

#[allow(clippy::too_many_arguments)]
pub fn open_rdp(
    ctx: &AppContext,
    connection: &Connection,
    password: Option<&str>,
    client: Option<&ClientInfo>,
    rdp: RdpOptions,
    ui_language: Option<&str>,
    correlation_id: &str,
    app: &tauri::AppHandle,
    deadline: &super::Deadline,
) -> Result<(), AppError> {
    let (host, port) = rdp_address(connection)?;
    let host = host.as_str();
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
    let own = connection.options.as_ref().and_then(|o| o.rdp.as_ref());
    let rdp = rdp.with_overrides(own);

    #[cfg(not(any(unix, target_os = "windows")))]
    let _ = password;
    #[cfg(not(any(unix, target_os = "windows")))]
    let _ = (ctx, app);
    #[cfg(not(unix))]
    let _ = client;
    #[cfg(not(unix))]
    let _ = ui_language;
    #[cfg(not(unix))]
    let _ = rdp.scaling_mode;
    #[cfg(not(unix))]
    let _ = correlation_id;

    #[cfg(target_os = "windows")]
    {
        open_rdp_windows(
            ctx,
            app,
            connection,
            host,
            port,
            username,
            domain,
            rdp,
            password,
            correlation_id,
            deadline,
        )
    }

    #[cfg(unix)]
    {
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

    #[cfg(not(any(target_os = "windows", unix)))]
    {
        let _ = rdp;
        Err(AppError::Connection(
            "RDP wird auf diesem Betriebssystem nicht unterstuetzt".to_string(),
        ))
    }
}

/// Starts mstsc with a `.rdp` file for `host:port`; a stored `password` holds a `TERMSRV/…`
/// entry for that address only for the start (`password::start_mstsc`, R-0431). The app data dir
/// keeps the holds of all workspaces on such entries.
#[cfg(target_os = "windows")]
#[allow(clippy::too_many_arguments)]
fn open_rdp_windows(
    ctx: &AppContext,
    app: &tauri::AppHandle,
    connection: &Connection,
    host: &str,
    port: u16,
    username: &str,
    domain: &str,
    rdp: RdpOptions,
    password: Option<&str>,
    correlation_id: &str,
    deadline: &super::Deadline,
) -> Result<(), AppError> {
    use std::process::Command;

    // The `TERMSRV/…` names of the start are those of the address in the file, so both take
    // the same host, without spaces around it.
    let host = host.trim();
    let rdp_path = write_rdp_file(
        host,
        port,
        username,
        domain,
        connection.trust_cert,
        rdp.window_mode,
        rdp.custom_size,
        rdp.performance_profile,
        connection.options.as_ref().and_then(|o| o.rdp.as_ref()),
    )?;
    let mut started = None;
    crate::password::start_mstsc(ctx, host, port, connection, password, || {
        // A start past the deadline does not run, and run_termsrv_plan takes back the
        // entry and hold it made for it.
        deadline.start()?;
        let mstsc = crate::terminal::which("mstsc").ok_or_else(|| {
            std::io::Error::new(std::io::ErrorKind::NotFound, "mstsc not found in PATH")
        })?;
        started = Some(Command::new(mstsc).arg(&rdp_path).spawn()?);
        Ok(())
    })?;
    if let Some(mut child) = started {
        let app = app.clone();
        let correlation_id = correlation_id.to_string();
        std::thread::spawn(move || {
            if child.wait().is_ok() {
                emit_rdp_exit(&app, &correlation_id);
            }
        });
    }
    Ok(())
}

/// The FreeRDP client as found in an absolute entry of PATH, started by that path: a relative
/// entry, which `which` skips, cannot supply the program that runs.
#[cfg(unix)]
fn detect_rdp_binary() -> Result<PathBuf, AppError> {
    detect_rdp_binary_in(&std::env::var_os("PATH").unwrap_or_default())
}

#[cfg(unix)]
fn detect_rdp_binary_in(path_var: &std::ffi::OsStr) -> Result<PathBuf, AppError> {
    which_in("xfreerdp3", path_var)
        .or_else(|| which_in("xfreerdp", path_var))
        .ok_or_else(|| AppError::Connection("xfreerdp ist nicht installiert".to_string()))
}

#[cfg(unix)]
#[allow(clippy::too_many_arguments)]
fn build_rdp_args(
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
#[cfg(unix)]
fn with_connection_args(mut args: Vec<String>, own: Vec<String>) -> Vec<String> {
    if own.iter().any(|arg| arg == "-clipboard") {
        args.retain(|arg| arg != "+clipboard");
    }
    args.extend(own);
    args
}

/// xfreerdp arguments for the connection's own redirections, security and gateway (R-1066).
/// A field left out adds nothing, so FreeRDP's default holds. `freerdp3` picks the gateway
/// syntax: FreeRDP 3 builds the old `/g:` only with WITH_FREERDP_DEPRECATED_COMMANDLINE.
#[cfg(unix)]
fn connection_args(own: &RdpConnectionOptions, freerdp3: bool) -> Vec<String> {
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
#[cfg(unix)]
fn freerdp_major(binary: &Path, timeout: Duration) -> Result<u32, AppError> {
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
#[cfg(unix)]
fn freerdp_build_config(binary: &Path, timeout: Duration) -> String {
    freerdp_says(binary, "/buildconfig", timeout).unwrap_or_default()
}

/// How long a question to the client may take: it prints a few lines without a connection, so
/// a client that takes longer hangs. Never past the deadline of the start.
#[cfg(unix)]
const QUERY_TIMEOUT: Duration = Duration::from_secs(5);

#[cfg(unix)]
fn query_time(deadline: &super::Deadline) -> Duration {
    deadline.remaining().min(QUERY_TIMEOUT)
}

/// What `binary` prints to stdout for `arg`; past `timeout` it is ended and the call fails.
#[cfg(unix)]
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
#[cfg(unix)]
fn fit_gfx(mut args: Vec<String>, build_config: impl FnOnce() -> String) -> Vec<String> {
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
#[cfg(unix)]
fn freerdp3_syntax(major: Result<u32, AppError>, via_gateway: bool) -> Result<bool, AppError> {
    match major {
        Ok(major) => Ok(major >= 3),
        Err(error) if via_gateway => Err(error),
        Err(_) => Ok(true),
    }
}

/// Reads `This is FreeRDP version 2.11.7 (…)`, or with the binary named first as FreeRDP 3's
/// `freerdp_client_print_version_ex` prints it: `This is FreeRDP version [xfreerdp] 3.10.3 (…)`.
#[cfg(unix)]
fn parse_freerdp_major(version_output: &str) -> Option<u32> {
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
#[cfg(unix)]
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

#[cfg(unix)]
fn performance_args(profile: RdpPerformanceProfile) -> Vec<String> {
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
#[cfg(unix)]
#[derive(Debug, Clone, PartialEq, Eq)]
enum RdpReport {
    Exit,
    Error(String),
}

#[cfg(unix)]
const RDP_LOGIN_FAILED: &str =
    "RDP Anmeldung fehlgeschlagen. Bitte Benutzer, Passwort und Domaene pruefen.";
#[cfg(unix)]
const RDP_CONNECT_FAILED: &str =
    "RDP Verbindung fehlgeschlagen. Bitte Host, Port und Netzwerk pruefen.";

/// The context every RDP output/exit monitor shares (audit 2.13): bundling the
/// hand-threaded fields keeps a new one from having to be added to three
/// signatures at once. Cheap to clone — Arcs and an Instant. `report` goes to the
/// webview in the app ([`spawn_rdp_with_password`]) and to a list in the tests.
#[cfg(unix)]
#[derive(Clone)]
struct RdpWatch {
    emitted: Arc<AtomicBool>,
    connected: Arc<AtomicBool>,
    connected_at_ms: Arc<AtomicU64>,
    started_at: Instant,
    connect_timeout: Duration,
    report: Arc<dyn Fn(RdpReport) + Send + Sync>,
}

#[cfg(unix)]
impl RdpWatch {
    /// Report `message` unless another monitor of this attempt already reported an error:
    /// one error per attempt (R-1707).
    fn report_error_once(&self, message: &str) {
        if !self.emitted.swap(true, Ordering::SeqCst) {
            (self.report)(RdpReport::Error(message.to_string()));
        }
    }
}

#[cfg(unix)]
fn spawn_output_monitor(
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
#[cfg(unix)]
fn exit_error(connected: bool, connected_for_ms: u64) -> Option<&'static str> {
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
#[cfg(unix)]
fn monitor_rdp_exit(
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
#[cfg(unix)]
fn feed_password_stdin(child: &mut std::process::Child, password: &str) -> Result<(), AppError> {
    if let Some(mut stdin) = child.stdin.take() {
        // Sized up front: a `format!` that grows its buffer frees the old one with the
        // password still in it, out of reach of the zeroize below.
        let mut payload = String::with_capacity(password.len() + 1);
        payload.push_str(password);
        payload.push('\n');
        let write_result = stdin.write_all(payload.as_bytes());
        // Zero the copy regardless of the write outcome, as the Windows credential path
        // in password.rs does with its own.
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

#[cfg(unix)]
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
#[cfg(unix)]
fn interactive_command(binary: &Path, args: &[String]) -> Command {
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
#[cfg(unix)]
fn asks_for_domain(args: &[String]) -> bool {
    args.iter()
        .any(|arg| arg.starts_with("/u:") && !arg.contains('\\'))
        && !args.iter().any(|arg| arg.starts_with("/d:"))
}

#[cfg(unix)]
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
#[cfg(unix)]
fn wait_interactive(mut child: std::process::Child) -> Option<String> {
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

#[cfg(unix)]
fn drain_on_thread(
    pipe: Option<impl Read + Send + 'static>,
) -> Option<std::thread::JoinHandle<OutputTail>> {
    pipe.map(|pipe| std::thread::spawn(move || drain_into_tail(pipe, OUTPUT_BUFFER_CAP)))
}

#[cfg(unix)]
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
#[cfg(unix)]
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
        return Err(AppError::Connection(super::TIMEOUT_MESSAGE.to_string()));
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

#[cfg(target_os = "windows")]
fn performance_rdp_lines(profile: RdpPerformanceProfile) -> Vec<String> {
    match profile {
        RdpPerformanceProfile::Auto => vec![
            "networkautodetect:i:1".to_string(),
            "bandwidthautodetect:i:1".to_string(),
            "connection type:i:7".to_string(),
        ],
        RdpPerformanceProfile::Lan => vec![
            "networkautodetect:i:0".to_string(),
            "bandwidthautodetect:i:0".to_string(),
            "connection type:i:6".to_string(),
            "allow desktop composition:i:1".to_string(),
            "allow font smoothing:i:1".to_string(),
        ],
        RdpPerformanceProfile::Broadband => vec![
            "networkautodetect:i:0".to_string(),
            "bandwidthautodetect:i:0".to_string(),
            "connection type:i:4".to_string(),
        ],
        RdpPerformanceProfile::Low => vec![
            "networkautodetect:i:0".to_string(),
            "bandwidthautodetect:i:0".to_string(),
            "connection type:i:2".to_string(),
            "disable wallpaper:i:1".to_string(),
            "disable full window drag:i:1".to_string(),
            "disable menu anims:i:1".to_string(),
            "disable themes:i:1".to_string(),
            "disable cursor setting:i:1".to_string(),
        ],
    }
}

/// Reap `.rdp` files a previously killed session leaked. The per-launch cleanup
/// thread below is best-effort: it dies with the app, so a `.rdp` file (which
/// carries the host + username) survives on disk if the app is closed within
/// RDP_FILE_CLEANUP_DELAY. Sweeping leftovers on the next launch bounds the
/// exposure to a single session instead of leaving the file forever (4.93). Only
/// files older than the cleanup delay are removed, so a sibling `.rdp` that a
/// concurrent launch may still be opening is never deleted out from under it.
#[cfg(target_os = "windows")]
fn sweep_stale_rdp_files(dir: &std::path::Path) {
    use std::time::SystemTime;
    let Ok(entries) = std::fs::read_dir(dir) else {
        return;
    };
    let now = SystemTime::now();
    for entry in entries.flatten() {
        let name = entry.file_name();
        let name = name.to_string_lossy();
        if !(name.starts_with("adminhelper-") && name.ends_with(".rdp")) {
            continue;
        }
        let stale = entry
            .metadata()
            .and_then(|meta| meta.modified())
            .ok()
            .and_then(|mtime| now.duration_since(mtime).ok())
            .map(|age| age >= RDP_FILE_CLEANUP_DELAY)
            .unwrap_or(true); // unreadable/future mtime → treat as stale (best-effort)
        if stale {
            let _ = std::fs::remove_file(entry.path());
        }
    }
}

/// The bytes of an `.rdp` file: UTF-16LE with a byte order mark, the form mstsc writes itself.
/// Without the mark mstsc reads the file in the ANSI code page, and an umlaut in the user or
/// domain arrives garbled.
#[cfg_attr(not(target_os = "windows"), allow(dead_code))]
fn rdp_file_bytes(contents: &str) -> Vec<u8> {
    let mut bytes = vec![0xFF, 0xFE];
    for unit in contents.encode_utf16() {
        bytes.extend_from_slice(&unit.to_le_bytes());
    }
    bytes
}

/// Creates `adminhelper-<random>.rdp` in `dir` with `bytes`. The name is not foreseeable and the
/// file is new (`create_new`): a file or link already under that name is never written through.
/// The prefix and suffix stay those [`sweep_stale_rdp_files`] reaps.
#[cfg_attr(not(target_os = "windows"), allow(dead_code))]
fn create_rdp_file(dir: &std::path::Path, bytes: &[u8]) -> Result<std::path::PathBuf, AppError> {
    use std::io::Write as _;
    for _ in 0..8 {
        let mut random = [0u8; 16];
        crate::tofu::ring_provider()
            .secure_random
            .fill(&mut random)
            .map_err(|_| {
                AppError::Connection("no randomness for the .rdp file name".to_string())
            })?;
        let suffix: String = random.iter().map(|b| format!("{b:02x}")).collect();
        let path = dir.join(format!("adminhelper-{suffix}.rdp"));
        match std::fs::OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(&path)
        {
            Ok(mut file) => {
                file.write_all(bytes)?;
                return Ok(path);
            }
            Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => continue,
            Err(e) => return Err(e.into()),
        }
    }
    Err(AppError::Connection(
        "no free name for the .rdp file".to_string(),
    ))
}

/// The clipboard line of the `.rdp` file, written either way: on unless the connection turns it
/// off (R-2184).
#[cfg(any(target_os = "windows", test))]
fn clipboard_rdp_line(own: Option<&RdpConnectionOptions>) -> String {
    let on = own.is_none_or(|own| own.clipboard != Some(false));
    format!("redirectclipboard:i:{}", u8::from(on))
}

/// `.rdp` lines for the connection's own redirections, security and gateway (R-1066), as
/// "Supported RDP properties" and `IRemoteDesktopClientSettings::SetRdpProperty` (MS Learn)
/// name them. A field left out adds nothing, so mstsc's default holds.
#[cfg(any(target_os = "windows", test))]
fn connection_rdp_lines(own: &RdpConnectionOptions) -> Vec<String> {
    let mut lines = Vec::new();
    match own.drives {
        Some(true) => lines.push("drivestoredirect:s:*".to_string()),
        Some(false) => lines.push("drivestoredirect:s:".to_string()),
        None => {}
    }
    match own.audio {
        Some(RdpAudio::Local) => lines.push("audiomode:i:0".to_string()),
        Some(RdpAudio::Remote) => lines.push("audiomode:i:1".to_string()),
        Some(RdpAudio::Off) => lines.push("audiomode:i:2".to_string()),
        None => {}
    }
    if let Some(printers) = own.printers {
        lines.push(format!("redirectprinters:i:{}", u8::from(printers)));
    }
    if let Some(nla) = own.nla {
        lines.push(format!("enablecredsspsupport:i:{}", u8::from(nla)));
    }
    if let Some(gateway) = own.gateway.as_deref() {
        lines.push(format!("gatewayhostname:s:{gateway}"));
        lines.push("gatewayusagemethod:i:1".to_string());
        lines.push("gatewayprofileusagemethod:i:1".to_string());
    }
    lines
}

#[cfg(target_os = "windows")]
#[allow(clippy::too_many_arguments)]
pub fn write_rdp_file(
    host: &str,
    port: u16,
    username: &str,
    domain: &str,
    trust_cert: bool,
    rdp_window_mode: RdpWindowMode,
    rdp_custom_size: Option<&str>,
    rdp_performance_profile: RdpPerformanceProfile,
    own: Option<&RdpConnectionOptions>,
) -> Result<std::path::PathBuf, AppError> {
    let dir = std::env::temp_dir();
    // Reap any .rdp a previously killed session leaked before its cleanup ran (4.93).
    sweep_stale_rdp_files(&dir);

    let mut lines = Vec::new();
    lines.push(format!("full address:s:{host}:{port}"));
    if !username.is_empty() {
        lines.push(format!("username:s:{username}"));
    }
    if !domain.is_empty() {
        lines.push(format!("domain:s:{domain}"));
    }
    if trust_cert {
        lines.push("authentication level:i:0".to_string());
    }

    // Window size
    match rdp_window_mode {
        RdpWindowMode::Fit => {
            lines.push("screen mode id:i:1".to_string());
            lines.push("smart sizing:i:1".to_string());
        }
        RdpWindowMode::Fullscreen => {
            lines.push("screen mode id:i:2".to_string());
        }
        RdpWindowMode::Multimon => {
            lines.push("screen mode id:i:2".to_string());
            lines.push("use multimon:i:1".to_string());
        }
        RdpWindowMode::Custom => {
            let (w, h) = parse_custom_size(rdp_custom_size)?;
            lines.push("screen mode id:i:1".to_string());
            lines.push(format!("desktopwidth:i:{w}"));
            lines.push(format!("desktopheight:i:{h}"));
        }
    }

    lines.push(clipboard_rdp_line(own));

    // Performance
    lines.extend(performance_rdp_lines(rdp_performance_profile));
    if let Some(own) = own {
        lines.extend(connection_rdp_lines(own));
    }

    let contents = lines.join("\r\n");
    let path = create_rdp_file(&dir, &rdp_file_bytes(&contents))?;

    let cleanup_path = path.clone();
    std::thread::spawn(move || {
        std::thread::sleep(RDP_FILE_CLEANUP_DELAY);
        let _ = std::fs::remove_file(&cleanup_path);
    });

    Ok(path)
}

#[cfg(all(test, unix))]
mod tests {
    use super::*;

    // R-2049: the file was UTF-8 without a mark, which mstsc reads in the ANSI code page.
    #[test]
    fn the_rdp_file_is_utf16le_with_a_byte_order_mark() {
        let bytes = rdp_file_bytes("username:s:J\u{fc}rgen\r\ndomain:s:M\u{fc}nchen");
        assert_eq!(&bytes[..2], &[0xFF, 0xFE]);
        let units: Vec<u16> = bytes[2..]
            .as_chunks::<2>()
            .0
            .iter()
            .map(|pair| u16::from_le_bytes(*pair))
            .collect();
        assert_eq!(
            String::from_utf16(&units).unwrap(),
            "username:s:J\u{fc}rgen\r\ndomain:s:M\u{fc}nchen"
        );
    }

    // R-2049: the name came from the clock alone and `fs::write` wrote through whatever lay there.
    #[test]
    fn each_rdp_file_gets_a_new_random_name() {
        let dir = std::env::temp_dir().join(format!("ah-rdp-create-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let first = create_rdp_file(&dir, b"one").unwrap();
        let second = create_rdp_file(&dir, b"two").unwrap();
        assert_ne!(first, second);
        for path in [&first, &second] {
            let name = path.file_name().unwrap().to_string_lossy().into_owned();
            let suffix = name
                .strip_prefix("adminhelper-")
                .and_then(|rest| rest.strip_suffix(".rdp"))
                .unwrap();
            assert_eq!(suffix.len(), 32, "{name}");
            assert!(suffix.chars().all(|c| c.is_ascii_hexdigit()), "{name}");
        }
        assert_eq!(std::fs::read(&first).unwrap(), b"one");
        assert_eq!(std::fs::read(&second).unwrap(), b"two");
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn feed_password_stdin_writes_and_returns_ok() {
        // `cat` echoes the piped stdin: the password and a newline arrive, and the helper
        // returns Ok. Whether it zeroes its own copy is not observable from here.
        let mut child = Command::new("cat")
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .spawn()
            .expect("cat available");
        assert!(feed_password_stdin(&mut child, "s3cret-passphrase").is_ok());
        // stdin was consumed by the helper, so cat sees EOF and exits.
        let output = child.wait_with_output().expect("cat exits");
        assert_eq!(output.stdout, b"s3cret-passphrase\n");
    }

    // R-2175: after a failed write the child was killed but never waited for, a zombie.
    #[cfg(target_os = "linux")]
    #[test]
    fn feed_password_stdin_reaps_the_child_after_a_failed_write() {
        use std::io::BufRead as _;
        // The child closes its stdin and says so; the write after that hits a closed pipe.
        let mut child = Command::new("sh")
            .arg("-c")
            .arg("exec 0<&-; echo ready; exec sleep 30")
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .spawn()
            .expect("sh available");
        let mut ready = String::new();
        std::io::BufReader::new(child.stdout.take().unwrap())
            .read_line(&mut ready)
            .unwrap();
        assert_eq!(ready, "ready\n");
        let proc_entry = format!("/proc/{}", child.id());
        assert!(feed_password_stdin(&mut child, "s3cret-passphrase").is_err());
        // A killed child that nobody waited for keeps its /proc entry as a zombie.
        assert!(
            !std::path::Path::new(&proc_entry).exists(),
            "the child must be reaped, not left as a zombie"
        );
    }

    /// Runs `script` as a stand-in for xfreerdp through `wait_interactive`; a
    /// hang fails the test after `limit` instead of blocking the suite.
    fn wait_interactive_on(script: &str, limit: Duration) -> Option<String> {
        let child = Command::new("sh")
            .arg("-c")
            .arg(script)
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .expect("sh available");
        let (done, result) = std::sync::mpsc::channel();
        std::thread::spawn(move || {
            let _ = done.send(wait_interactive(child));
        });
        result
            .recv_timeout(limit)
            .expect("wait_interactive returns in time")
    }

    // Both pipes fill at once and the marker comes last: a reader that took one pipe after
    // the other would leave the stub blocked on the second and never return.
    #[test]
    fn wait_interactive_drains_both_pipes_of_a_loud_session() {
        let script = "line='[INFO][com.freerdp.gdi] - frame update'; \
                      yes \"$line\" | head -c 2097152 & \
                      yes \"$line\" | head -c 2097152 >&2 & \
                      wait; \
                      echo '[INFO][com.freerdp.client.x11] - Connected to 192.0.2.10:3389'";
        assert_eq!(wait_interactive_on(script, Duration::from_secs(10)), None);
    }

    #[test]
    fn wait_interactive_reports_the_error_line_of_a_failed_run() {
        let script = "echo '[ERROR][com.freerdp.core] - freerdp_set_last_error_ex \
                      ERRCONNECT_LOGON_FAILURE [0x00020014]' >&2; exit 1";
        assert_eq!(
            wait_interactive_on(script, Duration::from_secs(10)).as_deref(),
            Some("RDP Anmeldung fehlgeschlagen. Bitte Benutzer, Passwort und Domaene pruefen.")
        );
    }

    #[test]
    fn an_interactive_start_names_an_empty_domain_for_a_user_without_one() {
        let started = |args: &[&str]| -> Vec<String> {
            let args: Vec<String> = args.iter().map(|arg| arg.to_string()).collect();
            interactive_command(Path::new("xfreerdp"), &args)
                .get_args()
                .map(|arg| arg.to_string_lossy().into_owned())
                .collect()
        };
        assert_eq!(started(&["/v:h", "/u:user"]), ["/v:h", "/u:user", "/d:"]);
        for complete in [
            &["/v:h", "/u:user", "/d:dom"][..],
            &["/v:h", "/u:dom\\user"],
            &["/v:h"],
        ] {
            assert_eq!(started(complete), complete);
        }
    }

    // The test runs itself again with a stdin that stays open, as in a terminal: under a test
    // runner stdin is often empty already, which would prove nothing.
    #[test]
    fn an_interactive_start_does_not_wait_for_an_answer_on_stdin() {
        const INNER: &str = "AH_TEST_OPEN_STDIN";
        if std::env::var_os(INNER).is_some() {
            let script = "read -r answer || echo 'Certificate for 192.0.2.10:3389 has changed'";
            let args = ["-c".to_string(), script.to_string()];
            let child = interactive_command(Path::new("/bin/sh"), &args)
                .spawn()
                .unwrap();
            let (done, result) = std::sync::mpsc::channel();
            std::thread::spawn(move || {
                let _ = done.send(wait_interactive(child));
            });
            let message = result
                .recv_timeout(Duration::from_secs(30))
                .expect("xfreerdp waits for an answer on stdin");
            assert!(message.unwrap().contains("192.0.2.10:3389"));
            return;
        }
        let mut inner = Command::new(std::env::current_exe().unwrap())
            .args(["--exact", "--nocapture"])
            .arg(std::thread::current().name().unwrap())
            .env(INNER, "1")
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .unwrap();
        // Held until the end; `wait_with_output` would close it first.
        let _open = inner.stdin.take();
        let output = inner.wait_with_output().unwrap();
        let said = String::from_utf8_lossy(&output.stdout);
        assert!(output.status.success(), "{said}");
        assert!(said.contains("1 passed"), "{said}");
    }

    /// A connect timeout no test waits for: only the end decides.
    const NO_TIMEOUT: Duration = Duration::from_secs(3600);

    /// Runs `script` as a stand-in for a password-fed xfreerdp through the monitors of
    /// [`spawn_rdp_with_password`], with `timeout` as its connect timeout, and returns what
    /// they reported once the end is decided and, with `wait_for_timeout`, the timeout too.
    /// Joined, not slept: the threads end on their own (`sh` exits, the timeout passes).
    #[cfg(unix)]
    fn reports_of(script: &str, timeout: Duration, wait_for_timeout: bool) -> Vec<RdpReport> {
        let mut child = Command::new("sh")
            .arg("-c")
            .arg(script)
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .expect("sh available");
        let reports = Arc::new(std::sync::Mutex::new(Vec::new()));
        let sink = reports.clone();
        let watch = RdpWatch {
            emitted: Arc::new(AtomicBool::new(false)),
            connected: Arc::new(AtomicBool::new(false)),
            connected_at_ms: Arc::new(AtomicU64::new(0)),
            started_at: Instant::now(),
            connect_timeout: timeout,
            report: Arc::new(move |r| sink.lock().unwrap().push(r)),
        };
        let readers = vec![
            spawn_output_monitor(child.stdout.take().unwrap(), watch.clone()),
            spawn_output_monitor(child.stderr.take().unwrap(), watch.clone()),
        ];
        let (timer, end) = monitor_rdp_exit(child, readers, watch);
        end.join().unwrap();
        if wait_for_timeout {
            timer.join().unwrap();
        }
        let reports = reports.lock().unwrap().clone();
        reports
    }

    fn errors(reports: &[RdpReport]) -> Vec<&RdpReport> {
        reports
            .iter()
            .filter(|r| matches!(r, RdpReport::Error(_)))
            .collect()
    }

    // R-1707: an xfreerdp that ends before the timeout without an error line got the
    // connect failure from the end and the login failure from the timeout. Which of the two
    // comes first depends on how fast `sh` ends; either way there is one error.
    #[test]
    fn an_attempt_that_ends_unconnected_reports_one_error_also_past_its_timeout() {
        let reports = reports_of("exit 1", Duration::from_millis(300), true);
        assert_eq!(errors(&reports).len(), 1, "{reports:?}");
        assert!(reports.contains(&RdpReport::Exit), "{reports:?}");
    }

    #[test]
    fn an_attempt_that_ends_unconnected_is_a_failed_connect() {
        let reports = reports_of("exit 1", NO_TIMEOUT, false);
        assert_eq!(
            reports,
            vec![
                RdpReport::Exit,
                RdpReport::Error(RDP_CONNECT_FAILED.to_string())
            ]
        );
    }

    #[test]
    fn an_error_line_is_the_one_error_of_its_attempt() {
        let script = "echo '[ERROR][com.freerdp.core] - freerdp_set_last_error_ex \\
                      ERRCONNECT_LOGON_FAILURE [0x00020014]' >&2; exit 1";
        let reports = reports_of(script, NO_TIMEOUT, false);
        assert_eq!(
            reports,
            vec![
                RdpReport::Error(RDP_LOGIN_FAILED.to_string()),
                RdpReport::Exit
            ],
            "the line read before the end decides"
        );
    }

    #[test]
    fn an_attempt_past_its_timeout_reports_the_failed_login_once() {
        // The timeout passes long before `sh` ends.
        let reports = reports_of("sleep 2", Duration::from_millis(100), true);
        assert_eq!(
            reports,
            vec![
                RdpReport::Error(RDP_LOGIN_FAILED.to_string()),
                RdpReport::Exit
            ]
        );
    }

    // R-1970: a failure line after the connect reported an error for a running session.
    #[cfg(unix)]
    #[test]
    fn the_output_after_the_connect_reports_no_error() {
        let reports = Arc::new(std::sync::Mutex::new(Vec::new()));
        let sink = reports.clone();
        let watch = RdpWatch {
            emitted: Arc::new(AtomicBool::new(false)),
            connected: Arc::new(AtomicBool::new(false)),
            connected_at_ms: Arc::new(AtomicU64::new(0)),
            started_at: Instant::now(),
            connect_timeout: NO_TIMEOUT,
            report: Arc::new(move |r| sink.lock().unwrap().push(r)),
        };
        let output = b"[INFO][com.freerdp.client.x11] - Connected to 192.0.2.10:3389\n\
            [ERROR][com.freerdp.core] - [freerdp_set_last_error_ex]: \
            ERRCONNECT_CONNECT_FAILED [0x00020006]\n"
            .to_vec();
        spawn_output_monitor(std::io::Cursor::new(output), watch.clone())
            .join()
            .unwrap();
        assert!(watch.connected.load(Ordering::SeqCst));
        assert!(
            reports.lock().unwrap().is_empty(),
            "{:?}",
            reports.lock().unwrap()
        );
    }

    #[test]
    fn an_end_soon_after_the_connect_is_one_refused_login() {
        let script = "echo '[INFO][com.freerdp.client.x11] - Connected to 192.0.2.10:3389'; exit 0";
        let reports = reports_of(script, NO_TIMEOUT, false);
        assert_eq!(
            reports,
            vec![
                RdpReport::Exit,
                RdpReport::Error(RDP_LOGIN_FAILED.to_string())
            ]
        );
        assert_eq!(exit_error(true, LOGIN_FAIL_THRESHOLD_MS), None);
        assert_eq!(
            exit_error(true, LOGIN_FAIL_THRESHOLD_MS - 1),
            Some(RDP_LOGIN_FAILED)
        );
        assert_eq!(exit_error(false, u64::MAX), Some(RDP_CONNECT_FAILED));
    }

    /// A stub `rdp_binary` in a directory of its own: `body` is its shell script.
    pub(super) fn stub_rdp_binary(case: &str, body: &str) -> std::path::PathBuf {
        let dir = std::env::temp_dir().join(format!(
            "adminhelper-rdp-stub-{}-{case}",
            std::process::id()
        ));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        let path = dir.join("xfreerdp");
        crate::test_script::write_script(&path, &format!("#!/bin/sh\n{body}\n"));
        path
    }

    #[test]
    fn a_client_that_does_not_answer_is_ended_and_counts_as_unreadable() {
        // The second holds stdout open in a process of its own while the client has ended.
        for (case, hang) in [
            ("query-hangs", "exec sleep 60"),
            ("query-left-behind", "sleep 60 & exit 0"),
        ] {
            let body = format!("echo $$ > \"$(dirname \"$0\")/pid\"; {hang}");
            let stub = stub_rdp_binary(case, &body);
            // The limit under test: it has to run out, but not before the shell wrote its pid.
            let limit = Duration::from_secs(2);
            let start = std::time::Instant::now();
            let major = freerdp_major(&stub, limit);
            let config = freerdp_build_config(&stub, limit);
            assert!(start.elapsed() < Duration::from_secs(30), "{case}");
            assert_eq!(config, "", "{case}");
            assert!(major.is_err(), "{case}: {major:?}");
            assert!(freerdp3_syntax(major, false).unwrap(), "{case}");

            let dir = stub.parent().unwrap();
            let pid = std::fs::read_to_string(dir.join("pid")).unwrap();
            let alive = std::process::Command::new("kill")
                .args(["-0", pid.trim()])
                .status()
                .unwrap()
                .success();
            assert!(!alive, "{case}: {pid} still runs");
            std::fs::remove_dir_all(dir).unwrap();
        }
    }

    #[test]
    fn a_client_that_answers_is_read_to_the_end() {
        let stub = stub_rdp_binary(
            "query-answers",
            "case \"$1\" in --version) echo 'This is FreeRDP version 2.11.7 (2.11.7)';; \
             /buildconfig) echo 'Build configuration: WITH_GFX_H264=OFF';; esac; exit 1",
        );
        assert_eq!(freerdp_major(&stub, NO_TIMEOUT).unwrap(), 2);
        assert!(freerdp_build_config(&stub, NO_TIMEOUT).contains("WITH_GFX_H264=OFF"));
        std::fs::remove_dir_all(stub.parent().unwrap()).unwrap();
    }

    #[test]
    fn a_question_to_the_client_never_outlasts_the_start() {
        let short = super::super::Deadline::new(Duration::from_secs(2));
        assert!(query_time(&short) <= Duration::from_secs(2));
        let long = super::super::Deadline::new(Duration::from_secs(600));
        assert_eq!(query_time(&long), QUERY_TIMEOUT);
    }

    #[test]
    fn check_rdp_auth_gives_up_at_its_deadline_and_reaps_the_child() {
        let stub = stub_rdp_binary(
            "hangs",
            "echo $$ > \"$(dirname \"$0\")/pid\"; exec sleep 30",
        );
        let start = std::time::Instant::now();
        let result = check_rdp_auth(
            &stub,
            "192.0.2.10",
            3389,
            "u",
            "",
            false,
            "pw",
            std::time::Duration::from_millis(300),
        );
        assert!(result.is_err(), "{result:?}");
        assert!(start.elapsed() < std::time::Duration::from_secs(5));
        let dir = stub.parent().unwrap();
        let pid = std::fs::read_to_string(dir.join("pid")).unwrap();
        let alive = std::process::Command::new("kill")
            .args(["-0", pid.trim()])
            .status()
            .unwrap()
            .success();
        assert!(!alive, "xfreerdp {pid} still runs after the deadline");
        let _ = std::fs::remove_dir_all(dir);
    }

    #[test]
    fn check_rdp_auth_starts_no_xfreerdp_once_the_deadline_is_past() {
        let stub = stub_rdp_binary("past", "touch \"$(dirname \"$0\")/ran\"; exit 0");
        let result = check_rdp_auth(
            &stub,
            "192.0.2.10",
            3389,
            "u",
            "",
            false,
            "pw",
            std::time::Duration::ZERO,
        );
        assert!(
            matches!(&result, Err(AppError::Connection(m)) if m == super::super::TIMEOUT_MESSAGE),
            "{result:?}"
        );
        let dir = stub.parent().unwrap();
        assert!(!dir.join("ran").exists(), "xfreerdp ran after the deadline");
        let _ = std::fs::remove_dir_all(dir);
    }

    #[test]
    fn check_rdp_auth_passes_an_xfreerdp_that_ends_in_time() {
        let stub = stub_rdp_binary("ends", "cat > /dev/null; exit 0");
        let result = check_rdp_auth(
            &stub,
            "192.0.2.10",
            3389,
            "u",
            "",
            false,
            "pw",
            std::time::Duration::from_secs(10),
        );
        assert!(result.is_ok(), "{result:?}");
        let _ = std::fs::remove_dir_all(stub.parent().unwrap());
    }

    #[test]
    fn check_rdp_auth_pins_too_and_names_a_changed_certificate() {
        // Writes its arguments, then fails as FreeRDP 2 and 3 do on a changed host key.
        let stub = stub_rdp_binary(
            "tofu",
            "cat > /dev/null; printf '%s\\n' \"$@\" > \"$(dirname \"$0\")/args\"; \
             echo '[ERROR][com.freerdp.crypto] - The host key for 192.0.2.10:3389 has changed' >&2; \
             echo '[ERROR][com.freerdp.core] - freerdp_set_last_error_ex \
             ERRCONNECT_TLS_CONNECT_FAILED [0x00020008]' >&2; exit 1",
        );
        let result = check_rdp_auth(
            &stub,
            "192.0.2.10",
            3389,
            "u",
            "",
            true,
            "pw",
            std::time::Duration::from_secs(30),
        );
        let err = result.unwrap_err().to_string();
        assert!(err.contains("different certificate"), "{err}");
        let dir = stub.parent().unwrap();
        let args = std::fs::read_to_string(dir.join("args")).unwrap();
        assert!(args.lines().any(|a| a == "/cert:tofu"), "{args}");
        assert!(!args.contains("/cert:ignore"), "{args}");
        let _ = std::fs::remove_dir_all(dir);
    }
}

// Security invariants of the xfreerdp arg builder: /cert:tofu only with trust_cert, the window
// title is sanitized, and the password never reaches argv (fed via stdin instead) (6.31).
#[cfg(all(test, unix))]
mod args_tests {
    use super::*;
    use crate::models::{ConnectionKind, RdpPerformanceProfile, RdpScalingMode, RdpWindowMode};

    fn conn(name: &str, trust_cert: bool) -> Connection {
        Connection {
            id: "id".into(),
            name: name.into(),
            kind: ConnectionKind::Rdp,
            host: Some("h".into()),
            port: Some(3389),
            username: Some("user".into()),
            domain: Some("dom".into()),
            key_path: None,
            url: None,
            notes: None,
            tags: vec![],
            trust_cert,
            last_used: None,
            server_id: None,
            options: None,
        }
    }

    #[test]
    fn the_address_of_a_connection_brackets_an_ipv6_host() {
        for (host, port, address) in [
            ("2001:db8::1", None, ("[2001:db8::1]", 3389)),
            (" rdp.example.com ", Some(3390), ("rdp.example.com", 3390)),
        ] {
            let connection = Connection {
                host: Some(host.to_string()),
                port,
                ..conn("c", true)
            };
            let (host, port) = rdp_address(&connection).unwrap();
            assert_eq!((host.as_str(), port), address);
        }
        let without = Connection {
            host: None,
            ..conn("c", true)
        };
        assert!(rdp_address(&without).is_err());
    }

    fn opts() -> RdpOptions<'static> {
        RdpOptions {
            scaling_mode: RdpScalingMode::Normal,
            window_mode: RdpWindowMode::Fit,
            custom_size: None,
            performance_profile: RdpPerformanceProfile::Auto,
        }
    }

    fn own(json: serde_json::Value) -> RdpConnectionOptions {
        serde_json::from_value(json).unwrap()
    }

    #[test]
    fn the_connections_rdp_values_override_the_global_ones_field_by_field() {
        let own = own(serde_json::json!({"windowMode": "custom", "customSize": "1280x720"}));
        let merged = opts().with_overrides(Some(&own));
        assert_eq!(merged.window_mode, RdpWindowMode::Custom);
        assert_eq!(merged.custom_size, Some("1280x720"));
        // Left out: the global value stays.
        assert_eq!(merged.scaling_mode, RdpScalingMode::Normal);
        assert_eq!(merged.performance_profile, RdpPerformanceProfile::Auto);

        let args =
            build_rdp_args(None, &conn("n", false), "h", 3389, None, merged, None, true).unwrap();
        assert!(args.iter().any(|a| a == "/size:1280x720"), "{args:?}");

        let all = own_all();
        let merged = opts().with_overrides(Some(&all));
        assert_eq!(merged.scaling_mode, RdpScalingMode::Hdpi);
        assert_eq!(merged.performance_profile, RdpPerformanceProfile::Lan);
        let untouched = opts().with_overrides(None);
        assert_eq!(untouched.window_mode, RdpWindowMode::Fit);
        assert_eq!(untouched.custom_size, None);
    }

    fn own_all() -> RdpConnectionOptions {
        own(serde_json::json!({
            "scalingMode": "hdpi", "windowMode": "fit", "performanceProfile": "lan",
            "drives": true, "audio": "remote", "printers": true,
            "gateway": "rdgw.example.org:443", "nla": true
        }))
    }

    #[test]
    fn connection_args_map_every_option_for_freerdp_3_and_2() {
        assert_eq!(
            connection_args(&own_all(), true),
            vec![
                "+drives",
                "/audio-mode:1",
                "/printer",
                "/sec:nla",
                "/gateway:g:rdgw.example.org:443"
            ]
        );
        assert_eq!(
            connection_args(&own_all(), false)
                .last()
                .map(String::as_str),
            Some("/g:rdgw.example.org:443")
        );
    }

    #[test]
    fn a_connection_turns_the_clipboard_off_in_freerdp() {
        let off = connection_args(&own(serde_json::json!({"clipboard": false})), true);
        assert_eq!(off, vec!["-clipboard"]);
        // On is what every session starts with: nothing to pass.
        assert!(connection_args(&own(serde_json::json!({"clipboard": true})), true).is_empty());

        let general =
            build_rdp_args(None, &conn("n", false), "h", 3389, None, opts(), None, true).unwrap();
        assert!(general.iter().any(|a| a == "+clipboard"), "{general:?}");
        let args = with_connection_args(general.clone(), off);
        assert!(!args.iter().any(|a| a == "+clipboard"), "{args:?}");
        assert_eq!(args.last().map(String::as_str), Some("-clipboard"));
        let kept = with_connection_args(general.clone(), vec!["/sound".to_string()]);
        assert!(kept.iter().any(|a| a == "+clipboard"), "{kept:?}");
        assert_eq!(kept.len(), general.len() + 1);
    }

    #[test]
    fn a_connection_turns_the_clipboard_off_for_mstsc() {
        assert_eq!(clipboard_rdp_line(None), "redirectclipboard:i:1");
        for (json, line) in [
            (serde_json::json!({}), "redirectclipboard:i:1"),
            (
                serde_json::json!({"clipboard": true}),
                "redirectclipboard:i:1",
            ),
            (
                serde_json::json!({"clipboard": false}),
                "redirectclipboard:i:0",
            ),
        ] {
            assert_eq!(clipboard_rdp_line(Some(&own(json.clone()))), line, "{json}");
        }
        // The line of the connection's own options stays the only clipboard line.
        assert!(
            !connection_rdp_lines(&own(serde_json::json!({"clipboard": false})))
                .iter()
                .any(|l| l.starts_with("redirectclipboard"))
        );
    }

    #[test]
    fn connection_args_map_audio_nla_off_and_leave_unset_fields_out() {
        assert!(connection_args(&own(serde_json::json!({})), true).is_empty());
        // "Off" for drives and printers is FreeRDP's default: nothing to pass.
        assert!(connection_args(
            &own(serde_json::json!({"drives": false, "printers": false})),
            true
        )
        .is_empty());
        assert_eq!(
            connection_args(
                &own(serde_json::json!({"audio": "local", "nla": false})),
                true
            ),
            vec!["/sound", "/sec:tls"]
        );
        assert_eq!(
            connection_args(&own(serde_json::json!({"audio": "off"})), true),
            vec!["/audio-mode:2"]
        );
    }

    #[test]
    fn the_rdp_client_comes_from_an_absolute_path_entry_by_its_path() {
        let case = format!("kd-rdp-path-{}", std::process::id());
        let absolute = std::env::temp_dir().join(&case);
        let relative = Path::new("target").join(&case);
        for (dir, name) in [(&absolute, "xfreerdp"), (&relative, "xfreerdp3")] {
            std::fs::create_dir_all(dir).unwrap();
            std::fs::write(dir.join(name), "").unwrap();
        }
        let path_var = std::env::join_paths([&relative, &absolute]).unwrap();

        let found = detect_rdp_binary_in(&path_var);

        std::fs::remove_dir_all(&absolute).unwrap();
        std::fs::remove_dir_all(&relative).unwrap();
        assert_eq!(found.unwrap(), absolute.join("xfreerdp"));
    }

    #[test]
    fn freerdp_major_knows_version_3_by_the_name_of_a_path() {
        assert_eq!(
            freerdp_major(Path::new("/opt/freerdp/bin/xfreerdp3"), Duration::ZERO).unwrap(),
            3
        );
    }

    #[test]
    fn parse_freerdp_major_reads_both_version_lines() {
        assert_eq!(
            parse_freerdp_major("This is FreeRDP version 2.11.7 (2.11.7)\n"),
            Some(2)
        );
        assert_eq!(
            parse_freerdp_major("This is FreeRDP version [/usr/bin/xfreerdp] 3.10.3 (abc)\n"),
            Some(3)
        );
        assert_eq!(
            parse_freerdp_major("noise\nThis is FreeRDP version 3.5.1 (x)\nBuild config: y\n"),
            Some(3)
        );
        assert_eq!(parse_freerdp_major(""), None);
        assert_eq!(parse_freerdp_major("xfreerdp: unknown option"), None);
        assert_eq!(
            parse_freerdp_major("This is FreeRDP version [x 3.1.0"),
            None
        );
    }

    #[test]
    fn connection_rdp_lines_map_every_option_for_mstsc() {
        assert_eq!(
            connection_rdp_lines(&own_all()),
            vec![
                "drivestoredirect:s:*",
                "audiomode:i:1",
                "redirectprinters:i:1",
                "enablecredsspsupport:i:1",
                "gatewayhostname:s:rdgw.example.org:443",
                "gatewayusagemethod:i:1",
                "gatewayprofileusagemethod:i:1",
            ]
        );
        assert_eq!(
            connection_rdp_lines(&own(serde_json::json!({
                "drives": false, "audio": "local", "printers": false, "nla": false
            }))),
            vec![
                "drivestoredirect:s:",
                "audiomode:i:0",
                "redirectprinters:i:0",
                "enablecredsspsupport:i:0",
            ]
        );
        assert_eq!(
            connection_rdp_lines(&own(serde_json::json!({"audio": "off"}))),
            vec!["audiomode:i:2"]
        );
        assert!(connection_rdp_lines(&own(serde_json::json!({}))).is_empty());
    }

    #[test]
    fn trust_cert_pins_the_first_certificate_and_never_ignores_it() {
        let without =
            build_rdp_args(None, &conn("n", false), "h", 3389, None, opts(), None, true).unwrap();
        assert!(
            !without.iter().any(|a| a.starts_with("/cert")),
            "no trust_cert keeps the full TLS check: {without:?}"
        );
        let with =
            build_rdp_args(None, &conn("n", true), "h", 3389, None, opts(), None, true).unwrap();
        let cert: Vec<_> = with.iter().filter(|a| a.starts_with("/cert")).collect();
        assert_eq!(
            cert,
            ["/cert:tofu"],
            "trust_cert -> /cert:tofu only: {with:?}"
        );
    }

    #[test]
    fn window_title_is_sanitized() {
        let args = build_rdp_args(
            None,
            &conn("evil; rm -rf $HOME", false),
            "h",
            3389,
            None,
            opts(),
            None,
            true,
        )
        .unwrap();
        let title = args
            .iter()
            .find(|a| a.starts_with("/title:"))
            .expect("has a /title: arg");
        assert!(
            !title.contains(';') && !title.contains('$'),
            "title metacharacters not sanitized: {title}"
        );
    }

    /// The title of the window of the connection `name` in the process of `workspace`.
    fn title_in(workspace: Option<&Workspace>, name: &str) -> Option<String> {
        build_rdp_args(
            workspace,
            &conn(name, false),
            "h",
            3389,
            None,
            opts(),
            None,
            true,
        )
        .unwrap()
        .into_iter()
        .find_map(|a| a.strip_prefix("/title:").map(str::to_string))
    }

    fn workspace(name: &str) -> Workspace {
        Workspace {
            name: name.to_string(),
            ..Workspace::for_test("kunde-a")
        }
    }

    #[test]
    fn per_process_rdp_title_without_a_workspace_is_the_connection_name() {
        assert_eq!(title_in(None, "Web 01").as_deref(), Some("Web 01"));
        assert_eq!(
            title_in(None, ";$").as_deref(),
            None,
            "nothing left, no title"
        );
    }

    #[test]
    fn per_process_rdp_title_starts_with_the_workspace_name() {
        let ws = Some(&workspace("Kunde A"));
        assert_eq!(title_in(ws, "Web 01").as_deref(), Some("[Kunde A] Web 01"));
        assert_eq!(
            title_in(ws, ";$").as_deref(),
            Some("[Kunde A]"),
            "the workspace alone still names the window"
        );
    }

    #[test]
    fn per_process_rdp_title_sanitizes_the_workspace_name_before_the_brackets() {
        // A bracket in either name would let it forge the prefix of another workspace.
        let ws = Some(&workspace("Kunde] [B; $x"));
        assert_eq!(
            title_in(ws, "[Kunde C] Web").as_deref(),
            Some("[Kunde B x] Kunde C Web")
        );
    }

    // A name of only emoji or symbols leaves nothing after sanitizing; the windows of two such
    // workspaces still tell apart by the id.
    #[test]
    fn per_process_rdp_title_without_a_sanitized_workspace_name_takes_the_workspace_id() {
        let ws = Some(&workspace("🚀 ;$"));
        assert_eq!(title_in(ws, "Web 01").as_deref(), Some("[kunde-a] Web 01"));
        assert_eq!(title_in(ws, ";$").as_deref(), Some("[kunde-a]"));
    }

    #[test]
    fn password_never_in_argv() {
        // build_rdp_args takes no password; the secret is fed via stdin (feed_password_stdin).
        // The whole list is pinned, so an argument that carried a secret (under any switch, not
        // only `/p:`) would show as a difference here.
        let fullscreen = RdpOptions {
            window_mode: RdpWindowMode::Fullscreen,
            ..opts()
        };
        let args = build_rdp_args(
            None,
            &conn("n", false),
            "h",
            3389,
            None,
            fullscreen,
            Some("de"),
            true,
        )
        .unwrap();
        let mut expected = vec!["/v:h:3389", "/f", "/u:user", "/d:dom"];
        #[cfg(target_os = "linux")]
        expected.push("/kbd:layout:0x00000407,lang:0x0407");
        expected.extend(["+clipboard", "/title:n", "/network:auto", "+compression"]);
        assert_eq!(args, expected);
    }

    #[cfg(target_os = "linux")]
    #[test]
    fn the_keyboard_layout_takes_the_form_of_the_major_version() {
        let kbd = |freerdp3| -> Vec<String> {
            build_rdp_args(
                None,
                &conn("n", false),
                "h",
                3389,
                None,
                opts(),
                Some("de"),
                freerdp3,
            )
            .unwrap()
            .into_iter()
            .filter(|arg| arg.starts_with("/kbd"))
            .collect()
        };
        assert_eq!(kbd(true), ["/kbd:layout:0x00000407,lang:0x0407"]);
        // FreeRDP 2 reads /kbd as one number or name and ends at the form of version 3.
        assert_eq!(kbd(false), ["/kbd:0x00000407", "/kbd-lang:0x0407"]);
    }

    #[test]
    fn lan_and_broadband_take_remotefx_from_a_client_built_without_h264() {
        // From `xfreerdp /buildconfig` of Ubuntu 24.04 (2.11.5) and Debian 12 (2.11.7).
        let off = || "WITH_FFMPEG=OFF WITH_GFX_H264=OFF WITH_GSM=OFF".to_string();
        let on = || "WITH_FFMPEG=TRUE WITH_GFX_H264=ON WITH_GSM=OFF".to_string();
        for (profile, avc) in [
            (RdpPerformanceProfile::Lan, "/gfx:avc444"),
            (RdpPerformanceProfile::Broadband, "/gfx:avc420"),
        ] {
            let gfx = |args: Vec<String>| -> Vec<String> {
                args.into_iter().filter(|a| a.starts_with("/gfx")).collect()
            };
            assert_eq!(gfx(fit_gfx(performance_args(profile), off)), ["/gfx:rfx"]);
            assert_eq!(gfx(fit_gfx(performance_args(profile), on)), [avc]);
            // A client that says nothing about it keeps AVC.
            assert_eq!(gfx(fit_gfx(performance_args(profile), String::new)), [avc]);
        }
    }

    #[test]
    fn a_profile_without_h264_does_not_ask_the_client_for_its_build() {
        for profile in [RdpPerformanceProfile::Auto, RdpPerformanceProfile::Low] {
            let args = performance_args(profile);
            assert_eq!(fit_gfx(args.clone(), || panic!("asked")), args);
        }
    }

    #[test]
    fn an_unreadable_version_counts_as_3_except_behind_a_gateway() {
        let unreadable = || Err(AppError::Connection("no version".to_string()));
        assert!(!freerdp3_syntax(Ok(2), false).unwrap());
        assert!(!freerdp3_syntax(Ok(2), true).unwrap());
        assert!(freerdp3_syntax(Ok(3), true).unwrap());
        assert!(freerdp3_syntax(unreadable(), false).unwrap());
        assert!(freerdp3_syntax(unreadable(), true).is_err());
    }

    #[test]
    fn trust_cert_adds_exactly_the_pin_and_nothing_else() {
        let fullscreen = RdpOptions {
            window_mode: RdpWindowMode::Fullscreen,
            ..opts()
        };
        let plain = build_rdp_args(
            None,
            &conn("n", false),
            "h",
            3389,
            None,
            fullscreen,
            None,
            true,
        )
        .unwrap();
        let pinned = build_rdp_args(
            None,
            &conn("n", true),
            "h",
            3389,
            None,
            fullscreen,
            None,
            true,
        )
        .unwrap();
        let mut rest = pinned.clone();
        rest.retain(|a| a != "/cert:tofu");
        assert_eq!(rest, plain, "{pinned:?}");
        assert_eq!(pinned.len(), plain.len() + 1);
    }

    #[test]
    fn a_blank_username_and_domain_add_no_switch() {
        let mut connection = conn("n", false);
        connection.username = Some("  ".into());
        connection.domain = None;
        let args = build_rdp_args(None, &connection, "h", 3389, None, opts(), None, true).unwrap();
        assert!(
            !args
                .iter()
                .any(|a| a.starts_with("/u:") || a.starts_with("/d:")),
            "{args:?}"
        );
    }

    /// Runs `check_rdp_auth` against a stub that records its argv and stdin; returns both.
    fn run_auth_probe(trust_cert: bool, username: &str, domain: &str) -> (String, String) {
        let stub = super::tests::stub_rdp_binary(
            &format!("probe-{trust_cert}-{}", username.len() + domain.len()),
            "d=\"$(dirname \"$0\")\"; printf '%s\\n' \"$@\" > \"$d/args\"; cat > \"$d/stdin\"; exit 0",
        );
        check_rdp_auth(
            &stub,
            "192.0.2.10",
            3390,
            username,
            domain,
            trust_cert,
            "s3cret pw",
            Duration::from_secs(30),
        )
        .unwrap();
        let dir = stub.parent().unwrap().to_path_buf();
        let args = std::fs::read_to_string(dir.join("args")).unwrap();
        let stdin = std::fs::read_to_string(dir.join("stdin")).unwrap();
        let _ = std::fs::remove_dir_all(dir);
        (args, stdin)
    }

    #[test]
    fn check_rdp_auth_hands_over_its_switches_and_the_password_only_on_stdin() {
        let (args, stdin) = run_auth_probe(true, "user", "dom");
        assert_eq!(
            args.lines().collect::<Vec<_>>(),
            [
                "/v:192.0.2.10:3390",
                "+auth-only",
                "/from-stdin:force",
                "/log-level:ERROR",
                "/cert:tofu",
                "/u:user",
                "/d:dom"
            ]
        );
        assert_eq!(stdin, "s3cret pw\n");
        assert!(!args.contains("s3cret"), "{args}");
    }

    #[test]
    fn check_rdp_auth_without_trust_username_or_domain_adds_none_of_their_switches() {
        let (args, stdin) = run_auth_probe(false, "", "");
        assert_eq!(
            args.lines().collect::<Vec<_>>(),
            [
                "/v:192.0.2.10:3390",
                "+auth-only",
                "/from-stdin:force",
                "/log-level:ERROR"
            ]
        );
        assert_eq!(stdin, "s3cret pw\n");
    }
}

// The .rdp file (host + username) and its stale-leftover sweep are Windows-only.
#[cfg(all(test, windows))]
mod rdp_file_tests {
    use super::*;
    use std::time::{Duration, SystemTime, UNIX_EPOCH};

    // A fresh, isolated temp subdir so the sweep never touches real .rdp files.
    fn scratch_dir() -> std::path::PathBuf {
        let nanos = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        let dir = std::env::temp_dir().join(format!("ah-rdp-sweep-{nanos}"));
        std::fs::create_dir_all(&dir).unwrap();
        dir
    }

    #[test]
    fn sweep_reaps_only_stale_adminhelper_rdp_files() {
        let dir = scratch_dir();
        let stale = dir.join("adminhelper-111.rdp"); // leaked by a killed session
        let fresh = dir.join("adminhelper-222.rdp"); // maybe still being read by mstsc
        let other = dir.join("keep-me.rdp"); // wrong prefix — not ours
        for p in [&stale, &fresh, &other] {
            std::fs::write(p, "full address:s:h:3389").unwrap();
        }
        // Backdate the stale file's mtime past the cleanup delay so the sweep reaps it,
        // while the freshly written one stays inside the window and must be kept.
        let old = SystemTime::now() - (RDP_FILE_CLEANUP_DELAY + Duration::from_secs(5));
        std::fs::File::options()
            .write(true)
            .open(&stale)
            .unwrap()
            .set_modified(old)
            .unwrap();

        sweep_stale_rdp_files(&dir);

        assert!(!stale.exists(), "a stale adminhelper .rdp must be reaped");
        assert!(
            fresh.exists(),
            "a fresh adminhelper .rdp (maybe in use) must be kept"
        );
        assert!(other.exists(), "a non-adminhelper file must be left alone");

        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn write_rdp_file_reaps_prior_leftovers() {
        // A leaked, backdated file in the real temp dir must be gone after the next
        // write_rdp_file call (which sweeps first). Use a distinctive backdated file.
        let leftover = std::env::temp_dir().join("adminhelper-000-stale-test.rdp");
        std::fs::write(&leftover, "full address:s:h:3389").unwrap();
        let old = SystemTime::now() - (RDP_FILE_CLEANUP_DELAY + Duration::from_secs(5));
        std::fs::File::options()
            .write(true)
            .open(&leftover)
            .unwrap()
            .set_modified(old)
            .unwrap();

        let written = write_rdp_file(
            "host",
            3389,
            "user",
            "",
            false,
            RdpWindowMode::Fit,
            None,
            RdpPerformanceProfile::Auto,
            None,
        )
        .unwrap();

        assert!(
            !leftover.exists(),
            "write_rdp_file must reap prior stale leftovers"
        );
        assert!(written.exists(), "the freshly written .rdp must exist");
        assert_eq!(&std::fs::read(&written).unwrap()[..2], &[0xFF, 0xFE]);
        let _ = std::fs::remove_file(&written);
    }
}
