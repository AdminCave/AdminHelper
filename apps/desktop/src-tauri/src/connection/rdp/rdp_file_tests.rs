// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

use super::windows::*;
use crate::models::{RdpPerformanceProfile, RdpWindowMode};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

// A fresh, isolated temp subdir so the sweep never touches real .rdp files; gone with the guard.
struct ScratchDir(std::path::PathBuf);

impl std::ops::Deref for ScratchDir {
    type Target = std::path::Path;
    fn deref(&self) -> &Self::Target {
        &self.0
    }
}

impl Drop for ScratchDir {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}

fn scratch_dir() -> ScratchDir {
    let nanos = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap()
        .as_nanos();
    let dir = std::env::temp_dir().join(format!("ah-rdp-sweep-{nanos}"));
    std::fs::create_dir_all(&dir).unwrap();
    ScratchDir(dir)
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
}

#[test]
fn write_rdp_file_reaps_prior_leftovers() {
    // A leaked, backdated file must be gone after the next write into its directory (which
    // sweeps first). Not the real temp dir: the sweep would reap the user's own leftovers.
    let dir = scratch_dir();
    let leftover = dir.join("adminhelper-000-stale-test.rdp");
    std::fs::write(&leftover, "full address:s:h:3389").unwrap();
    let old = SystemTime::now() - (RDP_FILE_CLEANUP_DELAY + Duration::from_secs(5));
    std::fs::File::options()
        .write(true)
        .open(&leftover)
        .unwrap()
        .set_modified(old)
        .unwrap();

    let written = write_rdp_file_in(
        &dir,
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
        "write_rdp_file_in must reap prior stale leftovers"
    );
    assert!(written.exists(), "the freshly written .rdp must exist");
    assert_eq!(&std::fs::read(&written).unwrap()[..2], &[0xFF, 0xFE]);
    let _ = std::fs::remove_file(&written);
}
