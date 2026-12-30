// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

use super::{connections_file_name, read_json_or_default, write_json_pretty};
use crate::models::SyncMode;

#[test]
fn write_json_pretty_round_trips_without_orphan_temp() {
    // 4.30: the write must round-trip, leave no .tmp orphan behind, and (Unix) land a 0600
    // target — the atomic temp+rename path.
    // Per-process dir so two concurrent `cargo test` runs don't share it and the teardown
    // can't delete the other run's data.
    let dir =
        std::env::temp_dir().join(format!("ah-write-json-pretty-test-{}", std::process::id()));
    std::fs::create_dir_all(&dir).unwrap();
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
    std::fs::remove_dir_all(&dir).ok();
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
