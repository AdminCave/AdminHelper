// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

use super::{migrate_between, read_json_or_default};
use crate::models::SyncMode;

fn scratch(tag: &str) -> std::path::PathBuf {
    let dir = std::env::temp_dir().join(format!("ah-{tag}-{}", std::process::id()));
    std::fs::create_dir_all(&dir).unwrap();
    dir
}

#[test]
fn migration_never_overwrites_an_existing_local_store() {
    let dir = scratch("mig-overwrite");
    let (legacy, local) = (
        dir.join("connections.json"),
        dir.join("connections.local.json"),
    );
    std::fs::write(&legacy, "[]").unwrap();
    std::fs::write(&local, r#"[{"id":"keep"}]"#).unwrap();

    migrate_between(&legacy, &local, &SyncMode::Local).unwrap();

    // The existing local store must be untouched — the guard exists to prevent data loss.
    assert_eq!(
        std::fs::read_to_string(&local).unwrap(),
        r#"[{"id":"keep"}]"#
    );
    std::fs::remove_dir_all(&dir).ok();
}

#[test]
fn migration_copies_legacy_when_local_absent() {
    let dir = scratch("mig-copy");
    let (legacy, local) = (
        dir.join("connections.json"),
        dir.join("connections.local.json"),
    );
    std::fs::write(&legacy, r#"[{"id":"old"}]"#).unwrap();

    migrate_between(&legacy, &local, &SyncMode::Local).unwrap();

    assert_eq!(
        std::fs::read_to_string(&local).unwrap(),
        r#"[{"id":"old"}]"#
    );
    std::fs::remove_dir_all(&dir).ok();
}

#[test]
fn migration_skipped_when_not_local_mode() {
    let dir = scratch("mig-mode");
    let (legacy, local) = (
        dir.join("connections.json"),
        dir.join("connections.local.json"),
    );
    std::fs::write(&legacy, "[]").unwrap();

    migrate_between(&legacy, &local, &SyncMode::Server).unwrap();

    assert!(!local.exists(), "non-Local mode must not migrate");
    std::fs::remove_dir_all(&dir).ok();
}

#[test]
fn migration_skipped_without_legacy_source() {
    let dir = scratch("mig-nolegacy");
    let (legacy, local) = (
        dir.join("connections.json"),
        dir.join("connections.local.json"),
    );

    migrate_between(&legacy, &local, &SyncMode::Local).unwrap();

    assert!(!local.exists(), "no legacy source -> nothing to migrate");
    std::fs::remove_dir_all(&dir).ok();
}

#[test]
fn read_json_or_default_handles_missing_valid_and_corrupt() {
    let dir = scratch("readjson");

    // Missing -> default.
    let missing: Vec<i32> = read_json_or_default(&dir.join("missing.json")).unwrap();
    assert_eq!(missing, Vec::<i32>::new());

    // Valid -> parsed.
    let valid_path = dir.join("valid.json");
    std::fs::write(&valid_path, "[1,2,3]").unwrap();
    let valid: Vec<i32> = read_json_or_default(&valid_path).unwrap();
    assert_eq!(valid, vec![1, 2, 3]);

    // Corrupt -> Err, so the caller surfaces the error instead of a silent default.
    let corrupt_path = dir.join("corrupt.json");
    std::fs::write(&corrupt_path, "{not json").unwrap();
    let corrupt: Result<Vec<i32>, _> = read_json_or_default(&corrupt_path);
    assert!(corrupt.is_err(), "corrupt JSON must be an error");

    std::fs::remove_dir_all(&dir).ok();
}
