// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

use super::{connections_file_name, read_json_or_default, write_json_pretty};
use crate::models::SyncMode;

/// A directory of one test under the system temp dir, gone with the guard.
pub(super) struct TempDir(std::path::PathBuf);

impl TempDir {
    pub(super) fn new(name: &str) -> Self {
        let dir = Self::absent(name);
        std::fs::create_dir_all(&dir.0).unwrap();
        dir
    }

    /// A directory the test expects the code to create, or to leave absent.
    pub(super) fn absent(name: &str) -> Self {
        Self(std::env::temp_dir().join(format!("ah-{name}-{}", std::process::id())))
    }
}

impl std::ops::Deref for TempDir {
    type Target = std::path::Path;
    fn deref(&self) -> &Self::Target {
        &self.0
    }
}

impl AsRef<std::path::Path> for TempDir {
    fn as_ref(&self) -> &std::path::Path {
        &self.0
    }
}

impl Drop for TempDir {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}

#[test]
fn write_json_pretty_round_trips_without_orphan_temp() {
    // 4.30: the write must round-trip, leave no .tmp orphan behind, and (Unix) land a 0600
    // target — the atomic temp+rename path.
    // Per-process dir so two concurrent `cargo test` runs don't share it and the teardown
    // can't delete the other run's data.
    let dir = TempDir::new("write-json-pretty-test");
    let path = dir.join("settings.json");
    let names = || -> Vec<String> {
        std::fs::read_dir(&dir)
            .unwrap()
            .map(|entry| entry.unwrap().file_name().into_string().unwrap())
            .collect()
    };
    write_json_pretty(&path, &serde_json::json!({"a": 1})).unwrap();

    assert!(path.exists());
    assert_eq!(names(), ["settings.json"], "no temp file left behind");
    let v: serde_json::Value = read_json_or_default(&path).unwrap();
    assert_eq!(v["a"], 1);
    // Overwrite an existing file — still round-trips, still no orphan.
    write_json_pretty(&path, &serde_json::json!({"a": 2})).unwrap();
    let v: serde_json::Value = read_json_or_default(&path).unwrap();
    assert_eq!(v["a"], 2);
    assert_eq!(names(), ["settings.json"]);
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        let mode = std::fs::metadata(&path).unwrap().permissions().mode() & 0o777;
        assert_eq!(mode, 0o600, "target hardened to 0600");
    }
}

#[test]
fn local_mode_has_its_own_connections_file() {
    let local = connections_file_name(&SyncMode::Local);
    // The split's invariant: local mode must NOT share a file with the
    // server/sync cache, or a fetch/sync would overwrite the local store.
    assert_eq!(local, "connections.local.json");
    assert_eq!(connections_file_name(&SyncMode::Server), "connections.json");
    assert_eq!(connections_file_name(&SyncMode::Sync), "connections.json");
    assert_ne!(local, connections_file_name(&SyncMode::Server));
    assert_ne!(local, connections_file_name(&SyncMode::Sync));
}
