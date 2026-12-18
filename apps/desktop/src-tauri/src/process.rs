// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//! Signals to child processes that the modules which forbid `unsafe` cannot send themselves.

/// Kills process `pid` with SIGKILL. A process that is gone already is no error to the caller.
#[cfg(unix)]
pub fn kill_hard(pid: u32) {
    let Ok(pid) = libc::pid_t::try_from(pid) else {
        return;
    };
    // SAFETY: kill(2) takes plain integers and touches no memory of ours.
    let _ = unsafe { libc::kill(pid, libc::SIGKILL) };
}
