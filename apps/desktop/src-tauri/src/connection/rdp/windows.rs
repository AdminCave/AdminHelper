// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//! RDP through mstsc: the `.rdp` file of a start and its cleanup.

use crate::connection::rdp_logic::parse_custom_size;
use crate::connection::Deadline;
use crate::context::AppContext;
use crate::error::AppError;
use crate::models::{
    Connection, RdpConnectionOptions, RdpOptions, RdpPerformanceProfile, RdpWindowMode,
};

use super::emit_rdp_exit;
use super::file::{clipboard_rdp_line, connection_rdp_lines, create_rdp_file, rdp_file_bytes};

/// The .rdp launch file lingers this long after spawn so mstsc can read it, then
/// is deleted — long enough for a slow mstsc start, short enough not to leak.
pub(super) const RDP_FILE_CLEANUP_DELAY: std::time::Duration = std::time::Duration::from_secs(30);

/// Starts mstsc with a `.rdp` file for `host:port`; a stored `password` holds a `TERMSRV/…`
/// entry for that address only for the start (`password::start_mstsc`, R-0431). The app data dir
/// keeps the holds of all workspaces on such entries.
#[allow(clippy::too_many_arguments)]
pub(super) fn open_rdp_windows(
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
    deadline: &Deadline,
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
pub(super) fn sweep_stale_rdp_files(dir: &std::path::Path) {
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
    write_rdp_file_in(
        &std::env::temp_dir(),
        host,
        port,
        username,
        domain,
        trust_cert,
        rdp_window_mode,
        rdp_custom_size,
        rdp_performance_profile,
        own,
    )
}

/// [`write_rdp_file`] into `dir`, so that its test sweeps a directory of its own.
#[allow(clippy::too_many_arguments)]
pub(super) fn write_rdp_file_in(
    dir: &std::path::Path,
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
    // Reap any .rdp a previously killed session leaked before its cleanup ran (4.93).
    sweep_stale_rdp_files(dir);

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
    let path = create_rdp_file(dir, &rdp_file_bytes(&contents))?;

    let cleanup_path = path.clone();
    std::thread::spawn(move || {
        std::thread::sleep(RDP_FILE_CLEANUP_DELAY);
        let _ = std::fs::remove_file(&cleanup_path);
    });

    Ok(path)
}
