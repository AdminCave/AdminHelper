// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

use std::collections::BTreeMap;
use std::fs::{self, File};
use std::path::{Path, PathBuf};
use std::sync::{Arc, Barrier};
use std::thread;
use std::time::Duration;

use serde_json::json;

use super::{migrate, migrate_with, LOCK_FILE};
use crate::error::AppError;
use crate::models::SyncMode;
use crate::port_registry::DEFAULT_OWNER;
use crate::workspace::{Meta, Registry, RegistryEntry, WorkspaceId, PALETTE, REGISTRY_FILE};

/// A directory of its own for one test case under the system temp dir, gone with the guard.
/// Not created: the migration makes the app data dir it is given.
struct Scratch(PathBuf);

impl Scratch {
    fn new(case: &str) -> Self {
        let dir = std::env::temp_dir().join(format!("ah-migration-{case}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        Self(dir)
    }
}

impl Drop for Scratch {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

/// The files of the layout before workspaces, as older versions named them.
const SETTINGS: &str = "settings.json";
const CACHE_FILE: &str = "connections.json";
const LOCAL_FILE: &str = "connections.local.json";
const LEGACY: [&str; 3] = [SETTINGS, CACHE_FILE, LOCAL_FILE];
const PORT_MAP: &str = "port-registry.json";

const CACHE: &str = r#"[{"id":"from-the-server"}]"#;
const LOCAL: &str = r#"[{"id":"mine"}]"#;

/// What a version before workspaces wrote in server mode, with a sync URL beside the
/// server URL and every global setting off its default.
const SERVER_SETTINGS: &str = r#"{
        "mode": "server",
        "url": "https://sync.example.com/connections.json",
        "intervalMinutes": 7,
        "language": "en",
        "storePasswords": true,
        "rdpScalingMode": "hdpi",
        "rdpWindowMode": "custom",
        "rdpCustomSize": "1600x900",
        "rdpPerformanceProfile": "lan",
        "allowSelfSignedCerts": true,
        "serverUrl": "https://ah.example.com",
        "lastUsername": "admin",
        "osNotifications": true
    }"#;
const SERVER_URL: &str = "https://ah.example.com";
const SYNC_URL: &str = "https://sync.example.com/connections.json";

/// [`SERVER_SETTINGS`] with the fields of `changes` in place of its own.
fn settings(changes: serde_json::Value) -> String {
    let mut settings: serde_json::Value = serde_json::from_str(SERVER_SETTINGS).unwrap();
    for (key, value) in changes.as_object().unwrap() {
        settings[key] = value.clone();
    }
    settings.to_string()
}

/// Lays out the app data dir `base` as a version before workspaces left it.
fn legacy(base: &Path, files: &[(&str, &str)]) {
    fs::create_dir_all(base).unwrap();
    for (name, content) in files {
        fs::write(base.join(name), content).unwrap();
    }
}

/// The bytes of each file of the old layout, `None` where there is none.
fn legacy_bytes(base: &Path) -> Vec<Option<Vec<u8>>> {
    LEGACY
        .iter()
        .map(|name| fs::read(base.join(name)).ok())
        .collect()
}

/// Make the port map in `base` hold exactly `entries`, each (owner, visitor, server port,
/// local port).
fn write_ports(base: &Path, entries: &[(&str, &str, u16, u16)]) {
    let entries: Vec<serde_json::Value> = entries
        .iter()
        .map(|&(owner, visitor, server_port, local_port)| {
            json!({
                "owner": owner,
                "visitor": visitor,
                "serverPort": server_port,
                "localPort": local_port,
            })
        })
        .collect();
    fs::create_dir_all(base).unwrap();
    fs::write(
        base.join(PORT_MAP),
        serde_json::to_vec(&json!({ "entries": entries })).unwrap(),
    )
    .unwrap();
}

/// The entries of the port map in `base`, each (owner, visitor, local port), sorted.
fn ports_in(base: &Path) -> Vec<(String, String, u16)> {
    let map: serde_json::Value =
        serde_json::from_slice(&fs::read(base.join(PORT_MAP)).unwrap()).unwrap();
    let mut entries: Vec<(String, String, u16)> = map["entries"]
        .as_array()
        .unwrap()
        .iter()
        .map(|entry| {
            (
                entry["owner"].as_str().unwrap().to_string(),
                entry["visitor"].as_str().unwrap().to_string(),
                u16::try_from(entry["localPort"].as_u64().unwrap()).unwrap(),
            )
        })
        .collect();
    entries.sort();
    entries
}

fn port(owner: &str, visitor: &str, local_port: u16) -> (String, String, u16) {
    (owner.to_string(), visitor.to_string(), local_port)
}

/// A server install with data for every extra workspace: local connections, a sync URL,
/// and ports of its own and of another owner in the port map.
fn server_install(base: &Path) {
    legacy(
        base,
        &[
            (SETTINGS, SERVER_SETTINGS),
            (CACHE_FILE, CACHE),
            (LOCAL_FILE, LOCAL),
        ],
    );
    write_ports(
        base,
        &[
            (DEFAULT_OWNER, "ssh", 6000, 6000),
            (DEFAULT_OWNER, "rdp", 6001, 23000),
            ("other", "ssh", 6000, 23001),
        ],
    );
}

/// The UTC time of a run in the tests, and the name it sets `settings.json` aside under.
const NOW: &str = "20261021T080000Z";
const SET_ASIDE: &str = "settings.json.unreadable-20261021T080000Z";

/// A run at [`NOW`] without an abort.
fn migrate_now(base: &Path) -> Result<(), AppError> {
    migrate_with(base, NOW, &mut |_| Ok(()))
}

/// [`server_install`] with `settings` in its `settings.json`.
fn install_with_settings(base: &Path, settings: &str) {
    server_install(base);
    fs::write(base.join(SETTINGS), settings).unwrap();
}

/// The registry of a run that set the settings aside under `name`: "Standard" alone.
fn registry_set_aside(name: &str) -> Registry {
    Registry {
        unreadable_settings: Some(name.to_string()),
        ..registry(&["standard"])
    }
}

/// Every directory (with a trailing `/`) and file under `dir`, files with their bytes. Lock
/// files hold nothing and stay out: on Windows the lock of a closed handle can linger, and
/// a read then fails.
fn snapshot(dir: &Path) -> BTreeMap<String, Option<Vec<u8>>> {
    fn walk(dir: &Path, prefix: &str, out: &mut BTreeMap<String, Option<Vec<u8>>>) {
        for entry in fs::read_dir(dir).unwrap() {
            let entry = entry.unwrap();
            let name = format!("{prefix}{}", entry.file_name().to_string_lossy());
            if entry.file_type().unwrap().is_dir() {
                let name = format!("{name}/");
                walk(&entry.path(), &name, out);
                out.insert(name, None);
            } else if !name.ends_with(".lock") {
                out.insert(name, Some(fs::read(entry.path()).unwrap()));
            }
        }
    }
    let mut out = BTreeMap::new();
    walk(dir, "", &mut out);
    out
}

/// The data dir of the workspace `id` in `base`.
fn dir_of(base: &Path, id: &str) -> PathBuf {
    base.join("workspaces").join(id)
}

/// The names in `dir`, sorted.
fn names_in(dir: &Path) -> Vec<String> {
    let mut names: Vec<String> = fs::read_dir(dir)
        .unwrap()
        .map(|entry| entry.unwrap().file_name().to_string_lossy().into_owned())
        .collect();
    names.sort();
    names
}

fn read(path: PathBuf) -> String {
    fs::read_to_string(path).unwrap()
}

fn registry(ids: &[&str]) -> Registry {
    Registry {
        workspaces: ids
            .iter()
            .map(|id| RegistryEntry {
                id: WorkspaceId::parse(id).unwrap(),
            })
            .collect(),
        last_used: Some(WorkspaceId::parse("standard").unwrap()),
        migrated_notice: true,
        unreadable_settings: None,
    }
}

/// The meta of a migrated workspace of [`SERVER_SETTINGS`].
fn meta(
    kind: SyncMode,
    name: &str,
    color: &str,
    url: Option<&str>,
    last_username: Option<&str>,
) -> Meta {
    Meta {
        kind,
        name: name.to_string(),
        color: color.to_string(),
        url: url.map(String::from),
        interval_minutes: 7,
        allow_self_signed_certs: true,
        last_username: last_username.map(String::from),
        legacy_keys: true,
        favorite_connections: Vec::new(),
        open_sessions: Vec::new(),
        snippets: None,
        probe_reachability: true,
    }
}

fn prefs_in(base: &Path) -> serde_json::Value {
    serde_json::from_slice(&fs::read(base.join("prefs.json")).unwrap()).unwrap()
}

/// A run that stops with an error at its step `abort_at` (counted from 0), as a crash there
/// would; it runs through if it has no such step.
fn run_aborting_at(base: &Path, abort_at: usize) -> Result<(), AppError> {
    let mut steps = 0;
    migrate_with(base, NOW, &mut |_| {
        steps += 1;
        if steps > abort_at {
            Err(AppError::Validation("aborted".to_string()))
        } else {
            Ok(())
        }
    })
}

#[test]
fn a_server_install_becomes_standard_and_its_other_data_lokal_and_sync() {
    let scratch = Scratch::new("server");
    let base = &scratch.0;
    server_install(base);
    let before = legacy_bytes(base);

    migrate(base).unwrap();

    assert_eq!(
        Registry::load(base).unwrap(),
        Some(registry(&["standard", "lokal", "sync"]))
    );
    assert_eq!(
        names_in(&base.join("workspaces")),
        ["lokal", "standard", "sync"]
    );
    let standard = dir_of(base, "standard");
    assert_eq!(
        Meta::load(&standard).unwrap(),
        meta(
            SyncMode::Server,
            "Standard",
            PALETTE[0],
            Some(SERVER_URL),
            Some("admin")
        )
    );
    assert_eq!(names_in(&standard), [CACHE_FILE, "workspace.json"]);
    assert_eq!(read(standard.join(CACHE_FILE)), CACHE);
    let lokal = dir_of(base, "lokal");
    assert_eq!(
        Meta::load(&lokal).unwrap(),
        meta(SyncMode::Local, "Lokal", PALETTE[1], None, None)
    );
    assert_eq!(names_in(&lokal), [LOCAL_FILE, "workspace.json"]);
    assert_eq!(read(lokal.join(LOCAL_FILE)), LOCAL);
    let sync = dir_of(base, "sync");
    assert_eq!(
        Meta::load(&sync).unwrap(),
        meta(SyncMode::Sync, "Sync", PALETTE[2], Some(SYNC_URL), None)
    );
    // The cache file is the server's: the sync workspace fetches its own.
    assert_eq!(names_in(&sync), ["workspace.json"]);
    assert_eq!(
        prefs_in(base),
        json!({
            "schemaVersion": crate::storage::SCHEMA_VERSION,
            "language": "en",
            "storePasswords": true,
            "rdpScalingMode": "hdpi",
            "rdpWindowMode": "custom",
            "rdpCustomSize": "1600x900",
            "rdpPerformanceProfile": "lan",
            "osNotifications": true,
            // A settings.json before 0.47 has no console, no terminal options and no restore switch.
            "sshConsole": "embedded",
            "ansibleConsole": null,
            "rdpClient": "os",
            "rdpH264": true,
            "restoreSessions": false,
            "terminal": {
                "fontSize": 13,
                "theme": "cave",
                "cursor": "block",
                "scrollback": 10000,
                "copyOnSelect": true,
                "rightClickPaste": true,
                "confirmClose": true,
                "confirmMultilinePaste": false,
            },
        })
    );
    // The visitors keep their local ports, now under the server workspace.
    assert_eq!(
        ports_in(base),
        [
            port("other", "ssh", 23001),
            port("standard", "rdp", 23000),
            port("standard", "ssh", 6000),
        ]
    );
    assert_eq!(legacy_bytes(base), before);
}

#[test]
fn a_sync_install_with_a_server_url_becomes_standard_and_server() {
    let scratch = Scratch::new("sync");
    let base = &scratch.0;
    legacy(
        base,
        &[
            (SETTINGS, &settings(json!({"mode": "sync"}))),
            (CACHE_FILE, CACHE),
            // An empty local store makes no workspace.
            (LOCAL_FILE, "[]"),
        ],
    );
    write_ports(base, &[(DEFAULT_OWNER, "ssh", 6000, 6000)]);
    let before = legacy_bytes(base);

    migrate(base).unwrap();

    assert_eq!(
        Registry::load(base).unwrap(),
        Some(registry(&["standard", "server"]))
    );
    let standard = dir_of(base, "standard");
    assert_eq!(
        Meta::load(&standard).unwrap(),
        meta(SyncMode::Sync, "Standard", PALETTE[0], Some(SYNC_URL), None)
    );
    assert_eq!(names_in(&standard), [CACHE_FILE, "workspace.json"]);
    assert_eq!(read(standard.join(CACHE_FILE)), CACHE);
    let server = dir_of(base, "server");
    assert_eq!(
        Meta::load(&server).unwrap(),
        meta(
            SyncMode::Server,
            "Server",
            PALETTE[4],
            Some(SERVER_URL),
            Some("admin")
        )
    );
    assert_eq!(names_in(&server), ["workspace.json"]);
    assert_eq!(ports_in(base), [port("server", "ssh", 6000)]);
    assert_eq!(legacy_bytes(base), before);
}

#[test]
fn a_local_install_takes_its_store_and_leaves_the_cache_and_empty_urls() {
    let scratch = Scratch::new("local");
    let base = &scratch.0;
    legacy(
        base,
        &[
            (
                SETTINGS,
                // The settings dialog saves an empty field as "".
                &settings(
                    json!({"mode": "local", "url": "", "serverUrl": " ", "lastUsername": ""}),
                ),
            ),
            (CACHE_FILE, CACHE),
            (LOCAL_FILE, LOCAL),
        ],
    );
    write_ports(
        base,
        &[
            (DEFAULT_OWNER, "ssh", 6000, 6000),
            ("other", "ssh", 6000, 23001),
        ],
    );
    let before = legacy_bytes(base);

    migrate(base).unwrap();

    assert_eq!(Registry::load(base).unwrap(), Some(registry(&["standard"])));
    let standard = dir_of(base, "standard");
    assert_eq!(
        Meta::load(&standard).unwrap(),
        meta(SyncMode::Local, "Standard", PALETTE[0], None, None)
    );
    assert_eq!(names_in(&standard), [LOCAL_FILE, "workspace.json"]);
    assert_eq!(read(standard.join(LOCAL_FILE)), LOCAL);
    // No server workspace takes the ports of the old owner: they go.
    assert_eq!(ports_in(base), [port("other", "ssh", 23001)]);
    assert_eq!(legacy_bytes(base), before);
}

#[test]
fn a_local_install_from_before_the_split_takes_the_cache_file_as_its_store() {
    let scratch = Scratch::new("pre-split");
    let base = &scratch.0;
    let old = r#"[{"id":"from-before-the-split"}]"#;
    legacy(
        base,
        &[
            (
                SETTINGS,
                &settings(json!({"mode": "local", "url": null, "serverUrl": null})),
            ),
            (CACHE_FILE, old),
        ],
    );

    migrate(base).unwrap();

    let standard = dir_of(base, "standard");
    assert_eq!(names_in(&standard), [LOCAL_FILE, "workspace.json"]);
    assert_eq!(read(standard.join(LOCAL_FILE)), old);
    assert_eq!(Registry::load(base).unwrap(), Some(registry(&["standard"])));
}

#[test]
fn without_settings_the_standard_workspace_is_local_with_the_defaults() {
    let scratch = Scratch::new("no-settings");
    let base = &scratch.0;
    // Who never opened the settings has local connections and no settings.json.
    legacy(base, &[(LOCAL_FILE, LOCAL)]);

    migrate(base).unwrap();

    let standard = dir_of(base, "standard");
    assert_eq!(
        Meta::load(&standard).unwrap(),
        Meta {
            interval_minutes: 1,
            allow_self_signed_certs: false,
            ..meta(SyncMode::Local, "Standard", PALETTE[0], None, None)
        }
    );
    assert_eq!(read(standard.join(LOCAL_FILE)), LOCAL);
    assert_eq!(
        prefs_in(base),
        json!({
            "schemaVersion": crate::storage::SCHEMA_VERSION,
            "language": null,
            "storePasswords": false,
            "rdpScalingMode": "auto",
            "rdpWindowMode": "fit",
            "rdpCustomSize": null,
            "rdpPerformanceProfile": "auto",
            "osNotifications": false,
            // A settings.json before 0.47 has no console, no terminal options and no restore switch.
            "sshConsole": "embedded",
            "ansibleConsole": null,
            "rdpClient": "os",
            "rdpH264": true,
            "restoreSessions": false,
            "terminal": {
                "fontSize": 13,
                "theme": "cave",
                "cursor": "block",
                "scrollback": 10000,
                "copyOnSelect": true,
                "rightClickPaste": true,
                "confirmClose": true,
                "confirmMultilinePaste": false,
            },
        })
    );
    assert_eq!(Registry::load(base).unwrap(), Some(registry(&["standard"])));
}

#[test]
fn a_first_start_makes_an_empty_local_standard_workspace() {
    let scratch = Scratch::new("first-start");
    let base = &scratch.0;
    assert!(!base.exists());

    migrate(base).unwrap();

    assert_eq!(Registry::load(base).unwrap(), Some(registry(&["standard"])));
    let standard = dir_of(base, "standard");
    assert_eq!(names_in(&standard), ["workspace.json"]);
    assert_eq!(Meta::load(&standard).unwrap().kind, SyncMode::Local);
    assert!(!base.join(PORT_MAP).exists());
}

#[test]
fn a_local_store_that_does_not_parse_still_moves_into_lokal() {
    // It is the user's data all the same; the copy keeps it byte for byte.
    let scratch = Scratch::new("local-broken");
    let base = &scratch.0;
    legacy(base, &[(SETTINGS, SERVER_SETTINGS), (LOCAL_FILE, "{oops")]);

    migrate(base).unwrap();

    assert_eq!(read(dir_of(base, "lokal").join(LOCAL_FILE)), "{oops");
}

#[test]
fn settings_that_do_not_parse_are_set_aside_and_standard_is_built_as_without_them() {
    // What a run makes of the same install without settings.
    let reference = Scratch::new("settings-none");
    server_install(&reference.0);
    fs::remove_file(reference.0.join(SETTINGS)).unwrap();
    migrate_now(&reference.0).unwrap();
    let mut expected = snapshot(&reference.0);
    expected.remove(REGISTRY_FILE);

    // Torn, and well-formed with a value no version wrote.
    let torn = &SERVER_SETTINGS[..SERVER_SETTINGS.len() / 2];
    for broken in [torn, r#"{"mode": "geheim"}"#] {
        let scratch = Scratch::new("settings-broken");
        let base = &scratch.0;
        install_with_settings(base, broken);

        migrate_now(base).unwrap();

        // As it was, under a name of its own, which the registry keeps for the picker.
        let mut migrated = snapshot(base);
        assert_eq!(
            migrated.remove(SET_ASIDE),
            Some(Some(broken.as_bytes().to_vec())),
            "{broken}"
        );
        assert_eq!(
            Registry::load(base).unwrap(),
            Some(registry_set_aside(SET_ASIDE)),
            "{broken}"
        );
        // The rest as without settings: "Standard" local with the local store, the prefs
        // from the defaults, the ports of the old owner gone, the other old files kept.
        migrated.remove(REGISTRY_FILE);
        assert_eq!(migrated, expected, "{broken}");
        let standard = dir_of(base, "standard");
        assert_eq!(Meta::load(&standard).unwrap().kind, SyncMode::Local);
        assert_eq!(read(standard.join(LOCAL_FILE)), LOCAL);

        // The next run finds the registry, and no settings to set aside.
        let done = snapshot(base);
        migrate(base).unwrap();
        assert_eq!(snapshot(base), done, "{broken}");
    }
}

#[test]
fn settings_that_do_not_read_are_set_aside_as_they_are() {
    // A directory in its place: no platform reads it, and root does not either.
    let scratch = Scratch::new("settings-unread");
    let base = &scratch.0;
    server_install(base);
    fs::remove_file(base.join(SETTINGS)).unwrap();
    fs::create_dir(base.join(SETTINGS)).unwrap();
    fs::write(base.join(SETTINGS).join("keep"), "mine").unwrap();

    migrate_now(base).unwrap();

    assert!(!base.join(SETTINGS).exists());
    assert_eq!(names_in(&base.join(SET_ASIDE)), ["keep"]);
    assert_eq!(read(base.join(SET_ASIDE).join("keep")), "mine");
    assert_eq!(
        Registry::load(base).unwrap(),
        Some(registry_set_aside(SET_ASIDE))
    );
    assert_eq!(
        Meta::load(&dir_of(base, "standard")).unwrap().kind,
        SyncMode::Local
    );
}

#[test]
fn an_abort_after_setting_the_settings_aside_ends_where_a_run_without_one_does() {
    let broken = r#"{"mode": "geheim"}"#;
    let reference = Scratch::new("aside-reference");
    install_with_settings(&reference.0, broken);
    let mut steps = Vec::new();
    migrate_with(&reference.0, NOW, &mut |step| {
        steps.push(step.to_string());
        Ok(())
    })
    .unwrap();
    assert_eq!(
        steps,
        [
            "set aside",
            "cleared",
            "built standard",
            "placed standard",
            "prefs",
            "ports",
        ]
    );
    let expected = snapshot(&reference.0);

    // An abort, then a second run that aborts too (or runs through), then a last run at
    // another time: the runs after the first find the name it set the settings aside under.
    for first in 0..steps.len() {
        for second in 0..=steps.len() {
            let after = format!(
                "abort after {:?}, then after {:?}",
                steps[first],
                steps.get(second)
            );
            let scratch = Scratch::new(&format!("aside-abort-{first}-{second}"));
            install_with_settings(&scratch.0, broken);

            let error = run_aborting_at(&scratch.0, first).unwrap_err().to_string();
            assert!(
                error.ends_with(&format!(
                    "settings.json did not load and is now {SET_ASIDE}"
                )),
                "{after}: {error}"
            );
            assert_eq!(read(scratch.0.join(SET_ASIDE)), broken, "{after}");
            assert_eq!(Registry::load(&scratch.0).unwrap(), None, "{after}");
            assert_eq!(
                run_aborting_at(&scratch.0, second).is_ok(),
                second == steps.len(),
                "{after}"
            );
            migrate(&scratch.0).unwrap();

            assert_eq!(snapshot(&scratch.0), expected, "{after}");
        }
    }
}

#[test]
fn a_finished_workspace_without_its_registry_stops_before_the_settings_are_set_aside() {
    let scratch = Scratch::new("aside-finished");
    let base = &scratch.0;
    install_with_settings(base, r#"{"mode": "geheim"}"#);
    let standard = dir_of(base, "standard");
    fs::create_dir_all(&standard).unwrap();
    fs::write(standard.join("workspace.json"), "{}").unwrap();
    let before = snapshot(base);

    let error = migrate_now(base).unwrap_err().to_string();

    assert!(error.contains("nothing was moved or deleted"), "{error}");
    assert_eq!(snapshot(base), before);
}

#[test]
fn settings_written_after_an_aborted_run_win_and_replace_nothing_it_set_aside() {
    let broken = r#"{"mode": "geheim"}"#;

    // An older version, started after the abort, wrote them anew: they are read.
    let scratch = Scratch::new("aside-rewritten");
    let base = &scratch.0;
    install_with_settings(base, broken);
    assert!(run_aborting_at(base, 0).is_err());
    fs::write(base.join(SETTINGS), SERVER_SETTINGS).unwrap();

    migrate_now(base).unwrap();

    assert_eq!(
        Registry::load(base).unwrap(),
        Some(registry(&["standard", "lokal", "sync"]))
    );
    assert_eq!(read(base.join(SETTINGS)), SERVER_SETTINGS);
    assert_eq!(read(base.join(SET_ASIDE)), broken);

    // Torn again, and set aside in the same second: under a name of its own as well.
    let scratch = Scratch::new("aside-twice");
    let base = &scratch.0;
    install_with_settings(base, broken);
    assert!(run_aborting_at(base, 0).is_err());
    fs::write(base.join(SETTINGS), "{torn").unwrap();

    migrate_now(base).unwrap();

    let second = format!("{SET_ASIDE}-2");
    assert_eq!(read(base.join(SET_ASIDE)), broken);
    assert_eq!(read(base.join(&second)), "{torn");
    assert!(!base.join(SETTINGS).exists());
    assert_eq!(
        Registry::load(base).unwrap(),
        Some(registry_set_aside(&second))
    );
}

#[cfg(unix)]
#[test]
fn settings_that_cannot_be_set_aside_stop_the_migration_and_leave_all_be() {
    use std::os::unix::fs::PermissionsExt;

    /// Gives the dir its rights back, so the scratch can go.
    struct Writable<'a>(&'a Path);

    impl Drop for Writable<'_> {
        fn drop(&mut self) {
            let _ = fs::set_permissions(self.0, fs::Permissions::from_mode(0o700));
        }
    }

    let scratch = Scratch::new("aside-refused");
    let base = &scratch.0;
    install_with_settings(base, r#"{"mode": "geheim"}"#);
    // From an earlier start: a dir that takes no new names takes no new lock file either.
    File::create(base.join(LOCK_FILE)).unwrap();
    let before = snapshot(base);
    let writable = Writable(base);
    fs::set_permissions(base, fs::Permissions::from_mode(0o500)).unwrap();
    assert!(
        fs::write(base.join("probe"), "").is_err(),
        "the dir takes new names all the same (root?)"
    );

    let error = migrate_now(base).unwrap_err().to_string();

    // The log line of the start names the file and where it breaks, and quotes nothing.
    assert!(
        error.starts_with("settings.json: does not parse (Data error at line 1"),
        "{error}"
    );
    assert!(
        error.contains(&format!("it was not set aside as {SET_ASIDE}")),
        "{error}"
    );
    assert!(!error.contains("geheim"), "{error}");
    drop(writable);
    assert_eq!(snapshot(base), before);
}

#[cfg(windows)]
#[test]
fn settings_another_process_holds_open_stop_the_migration_and_leave_all_be() {
    use std::os::windows::fs::OpenOptionsExt;

    let scratch = Scratch::new("aside-held");
    let base = &scratch.0;
    install_with_settings(base, r#"{"mode": "geheim"}"#);
    let before = snapshot(base);
    // Shared for reading alone (FILE_SHARE_READ): no other handle may rename it.
    let held = File::options()
        .read(true)
        .share_mode(0x1)
        .open(base.join(SETTINGS))
        .unwrap();

    let error = migrate_now(base).unwrap_err().to_string();

    assert!(error.starts_with("settings.json: "), "{error}");
    assert!(
        error.contains(&format!("it was not set aside as {SET_ASIDE}")),
        "{error}"
    );
    assert!(!error.contains("geheim"), "{error}");
    drop(held);
    assert_eq!(snapshot(base), before);
}

#[test]
fn a_registry_that_does_not_parse_still_counts_as_migrated() {
    // Earlier builds wrote the registry in place on Windows, where a crash left it empty or
    // torn. A run that took that for "not migrated" would build the workspaces anew from
    // the old files, over what was done in them since.
    let scratch = Scratch::new("registry-torn");
    let base = &scratch.0;
    server_install(base);
    migrate(base).unwrap();
    let added_later = r#"[{"id":"mine"},{"id":"added-in-the-workspace"}]"#;
    fs::write(dir_of(base, "lokal").join(LOCAL_FILE), added_later).unwrap();
    let registry = fs::read(base.join(REGISTRY_FILE)).unwrap();

    for torn in [&registry[..0], &registry[..registry.len() / 2]] {
        fs::write(base.join(REGISTRY_FILE), torn).unwrap();
        let before = snapshot(base);

        migrate(base).unwrap();

        assert_eq!(snapshot(base), before);
        assert_eq!(read(dir_of(base, "lokal").join(LOCAL_FILE)), added_later);
    }
}

#[test]
fn an_abort_after_any_step_ends_where_a_run_without_one_does() {
    let reference = Scratch::new("abort-reference");
    server_install(&reference.0);
    let mut steps = Vec::new();
    migrate_with(&reference.0, NOW, &mut |step| {
        steps.push(step.to_string());
        Ok(())
    })
    .unwrap();
    assert_eq!(
        steps,
        [
            "cleared",
            "built standard",
            "placed standard",
            "built lokal",
            "placed lokal",
            "built sync",
            "placed sync",
            "prefs",
            "ports",
        ]
    );
    let expected = snapshot(&reference.0);

    // An abort, then a second run that aborts too (or runs through), then a last run.
    for first in 0..steps.len() {
        for second in 0..=steps.len() {
            let after = format!(
                "abort after {:?}, then after {:?}",
                steps[first],
                steps.get(second)
            );
            let scratch = Scratch::new(&format!("abort-{first}-{second}"));
            server_install(&scratch.0);
            let before = legacy_bytes(&scratch.0);

            assert!(run_aborting_at(&scratch.0, first).is_err(), "{after}");
            assert_eq!(Registry::load(&scratch.0).unwrap(), None, "{after}");
            assert_eq!(
                run_aborting_at(&scratch.0, second).is_ok(),
                second == steps.len(),
                "{after}"
            );
            migrate(&scratch.0).unwrap();

            assert_eq!(snapshot(&scratch.0), expected, "{after}");
            assert_eq!(legacy_bytes(&scratch.0), before, "{after}");
        }
    }
}

#[test]
fn leftovers_of_an_aborted_run_are_built_anew_and_other_workspaces_stay() {
    let plant_foreign = |base: &Path| {
        // A workspace that is no migration's: not touched.
        fs::create_dir_all(dir_of(base, "w-0a1b2c3d")).unwrap();
        fs::write(dir_of(base, "w-0a1b2c3d").join("keep"), "mine").unwrap();
    };
    let reference = Scratch::new("leftovers-reference");
    server_install(&reference.0);
    plant_foreign(&reference.0);
    migrate(&reference.0).unwrap();
    let expected = snapshot(&reference.0);

    let scratch = Scratch::new("leftovers");
    let base = &scratch.0;
    server_install(base);
    plant_foreign(base);
    for (path, content) in [
        ("workspaces/standard.partial/connections.json", "torn"),
        ("workspaces/standard/connections.json", "stale"),
        ("workspaces/standard/workspace.json", "{torn"),
        // A workspace of an earlier run that this one does not make.
        ("workspaces/server/workspace.json", "{}"),
        ("workspaces/lokal.partial/workspace.json", ""),
        ("prefs.json", "{torn"),
        ("prefs.json.tmp", "torn"),
        ("workspaces.json.tmp", "{torn"),
    ] {
        let path = base.join(path);
        fs::create_dir_all(path.parent().unwrap()).unwrap();
        fs::write(path, content).unwrap();
    }
    fs::create_dir_all(dir_of(base, "sync.partial")).unwrap();
    // The run that left them had begun.
    fs::write(base.join("migrate.started"), "").unwrap();

    migrate(base).unwrap();

    assert_eq!(snapshot(base), expected);
}

#[test]
fn a_finished_workspace_without_a_registry_stops_the_migration_and_stays() {
    let scratch = Scratch::new("no-registry");
    let base = &scratch.0;
    server_install(base);
    migrate(base).unwrap();
    fs::write(dir_of(base, "lokal").join("mine"), "data").unwrap();
    fs::remove_file(base.join("workspaces.json")).unwrap();
    let before = snapshot(base);

    let err = migrate(base).unwrap_err().to_string();

    assert!(err.contains("workspaces.json"), "{err}");
    assert!(
        err.contains(&dir_of(base, "standard").display().to_string()),
        "{err}"
    );
    assert_eq!(snapshot(base), before);
}

#[test]
fn the_temps_an_aborted_run_left_are_gone_after_the_next() {
    let scratch = Scratch::new("temps");
    let base = &scratch.0;
    server_install(base);
    for name in ["prefs.json.tmp", "workspaces.json.tmp"] {
        fs::write(base.join(name), "torn").unwrap();
    }

    migrate(base).unwrap();

    let temps: Vec<String> = names_in(base)
        .into_iter()
        .filter(|name| name.ends_with(".tmp"))
        .collect();
    assert!(temps.is_empty(), "{temps:?}");
    assert_eq!(
        Registry::load(base).unwrap(),
        Some(registry(&["standard", "lokal", "sync"]))
    );
}

#[test]
fn a_run_after_a_finished_one_changes_nothing_even_if_the_old_files_change() {
    let scratch = Scratch::new("again");
    let base = &scratch.0;
    server_install(base);
    migrate(base).unwrap();
    let migrated = snapshot(base);

    migrate(base).unwrap();
    assert_eq!(snapshot(base), migrated);

    // An older version, started in between, changes the old files: they are its own now.
    legacy(
        base,
        &[
            (SETTINGS, &settings(json!({"mode": "local"}))),
            (LOCAL_FILE, "[]"),
        ],
    );
    write_ports(base, &[(DEFAULT_OWNER, "web", 6002, 6002)]);
    let changed = snapshot(base);
    migrate(base).unwrap();
    assert_eq!(snapshot(base), changed);
    assert_eq!(
        Meta::load(&dir_of(base, "standard")).unwrap().kind,
        SyncMode::Server
    );
}

#[test]
fn two_runs_at_once_end_in_one_result() {
    let reference = Scratch::new("concurrent-reference");
    server_install(&reference.0);
    migrate(&reference.0).unwrap();

    let scratch = Scratch::new("concurrent");
    server_install(&scratch.0);
    let start = Arc::new(Barrier::new(2));
    let runs: Vec<_> = (0..2)
        .map(|_| {
            let base = scratch.0.clone();
            let start = Arc::clone(&start);
            thread::spawn(move || {
                start.wait();
                migrate(&base)
            })
        })
        .collect();
    for run in runs {
        run.join().unwrap().unwrap();
    }

    assert_eq!(snapshot(&scratch.0), snapshot(&reference.0));
}

#[test]
fn a_run_waits_for_the_lock_of_another() {
    let scratch = Scratch::new("lock");
    server_install(&scratch.0);
    let held = File::options()
        .read(true)
        .write(true)
        .create(true)
        .truncate(false)
        .open(scratch.0.join(LOCK_FILE))
        .unwrap();
    held.lock().unwrap();

    let (started_tx, started) = std::sync::mpsc::channel();
    let migrating = {
        let base = scratch.0.clone();
        thread::spawn(move || {
            started_tx.send(()).unwrap();
            migrate(&base)
        })
    };
    started.recv_timeout(Duration::from_secs(30)).unwrap();
    thread::sleep(Duration::from_millis(200));
    assert!(!migrating.is_finished(), "ran past the held lock");
    assert!(!scratch.0.join("workspaces").exists());

    held.unlock().unwrap();
    drop(held);
    migrating.join().unwrap().unwrap();
    assert_eq!(
        Registry::load(&scratch.0).unwrap(),
        Some(registry(&["standard", "lokal", "sync"]))
    );
}

#[test]
fn the_server_workspace_takes_no_more_than_its_share_of_the_old_port_map() {
    let scratch = Scratch::new("port-share");
    let base = &scratch.0;
    legacy(base, &[(SETTINGS, SERVER_SETTINGS)]);
    // A map from before the caps of 500 visitors and 250 fallback ports (23000-23999) an
    // owner may hold: 300 fallback ports and 260 others.
    let names: Vec<String> = (0..560).map(|i| format!("v{i}")).collect();
    let mut entries = vec![("other", "ssh", 6000, 23999)];
    for (i, name) in (0u16..).zip(&names) {
        let local = if i < 300 { 23000 + i } else { 30000 + i };
        entries.push((DEFAULT_OWNER, name.as_str(), local, local));
    }
    write_ports(base, &entries);

    migrate(base).unwrap();

    let ports = ports_in(base);
    let standard: Vec<u16> = ports
        .iter()
        .filter(|(owner, _, _)| owner == "standard")
        .map(|&(_, _, local)| local)
        .collect();
    assert_eq!(standard.len(), 500);
    assert_eq!(
        standard
            .iter()
            .filter(|local| (23000..=23999).contains(*local))
            .count(),
        250
    );
    assert!(ports.contains(&port("other", "ssh", 23999)));
    assert!(ports.iter().all(|(owner, _, _)| owner != DEFAULT_OWNER));
}

#[cfg(unix)]
#[test]
fn the_data_dirs_of_the_workspaces_are_private() {
    use std::os::unix::fs::PermissionsExt;
    let scratch = Scratch::new("private-dirs");
    let base = &scratch.0;
    server_install(base);

    migrate(base).unwrap();

    for dir in [
        base.join("workspaces"),
        dir_of(base, "standard"),
        dir_of(base, "lokal"),
        dir_of(base, "sync"),
    ] {
        let mode = fs::metadata(&dir).unwrap().permissions().mode() & 0o777;
        assert_eq!(mode, 0o700, "{}", dir.display());
    }
}

#[cfg(unix)]
#[test]
fn a_workspaces_dir_that_is_a_symlink_stops_the_migration_before_the_cleanup() {
    let scratch = Scratch::new("workspaces-link");
    let base = &scratch.0;
    server_install(base);
    // What the cleanup would take through the link: a dir of a migration id, and its temp.
    let elsewhere = base.join("elsewhere");
    for dir in ["standard", "standard.partial"] {
        fs::create_dir_all(elsewhere.join(dir)).unwrap();
        fs::write(elsewhere.join(dir).join("keep"), "mine").unwrap();
    }
    std::os::unix::fs::symlink(&elsewhere, base.join("workspaces")).unwrap();
    let before = snapshot(&elsewhere);

    let error = migrate(base).unwrap_err().to_string();

    assert!(error.contains("symlink"), "{error}");
    assert_eq!(snapshot(&elsewhere), before);
    assert_eq!(Registry::load(base).unwrap(), None);
    assert!(!base.join("prefs.json").exists());
}
