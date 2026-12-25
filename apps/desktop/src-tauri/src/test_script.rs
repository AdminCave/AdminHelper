// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//! Stub programs the tests write and then run.

use std::path::Path;

/// Write `text` as an executable to `path`. Through a shell, not from this process: a test that
/// starts a program at that moment hands its child a copy of every open file until the child's
/// exec, and a program still open for writing does not start (ETXTBSY). In the embedded terminal
/// that shows as exit code 1 only, as portable-pty closes the pipe that would report it (R-2534).
pub(crate) fn write_script(path: &Path, text: &str) {
    let status = std::process::Command::new("/bin/sh")
        .args(["-c", r#"printf %s "$2" > "$1" && chmod 755 "$1""#, "sh"])
        .arg(path)
        .arg(text)
        .status()
        .unwrap();
    assert!(status.success(), "{}: {status}", path.display());
}
