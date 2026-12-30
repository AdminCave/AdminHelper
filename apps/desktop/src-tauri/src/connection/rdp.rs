// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

use tauri::Emitter;

use crate::connection::{address_host, Deadline};
use crate::context::AppContext;
use crate::error::AppError;
use crate::models::{ClientInfo, Connection, RdpOptions};

#[cfg(any(target_os = "windows", test))]
mod file;
#[cfg(unix)]
mod unix;
#[cfg(target_os = "windows")]
mod windows;

#[cfg(unix)]
use unix::open_rdp_unix;
#[cfg(target_os = "windows")]
use windows::open_rdp_windows;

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
    let _ = app.emit(
        "rdp-exit",
        RdpExitPayload {
            correlation_id: correlation_id.to_string(),
        },
    );
}

/// The host and the port of `connection`. Every use of them is an address with the port, so the
/// host has the form for one: xfreerdp's `/v:`, the probe, the `.rdp` file and its `TERMSRV/…`
/// names (R-2051).
fn rdp_address(connection: &Connection) -> Result<(String, u16), AppError> {
    let host = connection
        .host
        .as_ref()
        .ok_or_else(|| AppError::Validation("Host fehlt".to_string()))?;
    Ok((address_host(host), connection.port.unwrap_or(3389)))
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
    deadline: &Deadline,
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
        open_rdp_unix(
            ctx,
            app,
            connection,
            host,
            port,
            username,
            domain,
            rdp,
            password,
            client,
            ui_language,
            correlation_id,
            deadline,
        )
    }

    #[cfg(not(any(target_os = "windows", unix)))]
    {
        let _ = rdp;
        Err(AppError::Connection(
            "RDP wird auf diesem Betriebssystem nicht unterstuetzt".to_string(),
        ))
    }
}

#[cfg(all(test, unix))]
mod tests;

// Security invariants of the xfreerdp arg builder: /cert:tofu only with trust_cert, the window
// title is sanitized, and the password never reaches argv (fed via stdin instead) (6.31).
#[cfg(all(test, unix))]
mod args_tests;

// The .rdp file (host + username) and its stale-leftover sweep are Windows-only.
#[cfg(all(test, windows))]
mod rdp_file_tests;
