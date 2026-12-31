// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//! What goes into a `.rdp` file and how it is made. Only Windows starts one (`windows`); elsewhere
//! this is compiled for the tests alone (`tests`, `args_tests`, both Unix).

use crate::error::AppError;
use crate::models::{RdpAudio, RdpConnectionOptions};

/// The bytes of an `.rdp` file: UTF-16LE with a byte order mark, the form mstsc writes itself.
/// Without the mark mstsc reads the file in the ANSI code page, and an umlaut in the user or
/// domain arrives garbled.
pub(super) fn rdp_file_bytes(contents: &str) -> Vec<u8> {
    let mut bytes = vec![0xFF, 0xFE];
    for unit in contents.encode_utf16() {
        bytes.extend_from_slice(&unit.to_le_bytes());
    }
    bytes
}

/// Creates `adminhelper-<random>.rdp` in `dir` with `bytes`. The name is not foreseeable and the
/// file is new (`create_new`): a file or link already under that name is never written through.
/// The prefix and suffix stay those `windows::sweep_stale_rdp_files` reaps.
pub(super) fn create_rdp_file(
    dir: &std::path::Path,
    bytes: &[u8],
) -> Result<std::path::PathBuf, AppError> {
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
pub(super) fn clipboard_rdp_line(own: Option<&RdpConnectionOptions>) -> String {
    let on = own.is_none_or(|own| own.clipboard != Some(false));
    format!("redirectclipboard:i:{}", u8::from(on))
}

/// `.rdp` lines for the connection's own redirections, security and gateway (R-1066), as
/// "Supported RDP properties" and `IRemoteDesktopClientSettings::SetRdpProperty` (MS Learn)
/// name them. A field left out adds nothing, so mstsc's default holds.
pub(super) fn connection_rdp_lines(own: &RdpConnectionOptions) -> Vec<String> {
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
