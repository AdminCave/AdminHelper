// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

use std::fs::{self, File};
use std::io::{Read, Write};
use std::path::{Path, PathBuf};
use std::thread;
use std::time::{Duration, SystemTime};

use serde_json::{json, Value};

use super::{
    base_for, keep_enrolled_url, keep_unchanged, load_connections, load_settings_in,
    save_connections, save_settings_in, write_json_atomic, write_json_pretty, Prefs, PrefsLock,
    SeenPrefs, IDENTITY_WITHOUT_URL, PREFS_FILE, SEEN_PREFS, URL_KEPT, URL_TAKEN,
};
use crate::context::AppContext;
use crate::error::AppError;
use crate::keyring_store::{MemoryKeyring, SecretStore};
use crate::models::{
    Connection, RdpClient, RdpScalingMode, RdpWindowMode, Settings, Snippet, SshConsole, SyncMode,
    TerminalCursor, TerminalPrefs, TerminalTheme,
};
use crate::workspace::{self, Meta, Workspace, PALETTE};

/// A directory of its own for one test case under the system temp dir, gone with the guard.
struct Scratch(PathBuf);

impl Scratch {
    fn new(case: &str) -> Self {
        let dir = std::env::temp_dir().join(format!("ah-storage-{case}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        Self(dir)
    }
}

impl Drop for Scratch {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

const SERVER_URL: &str = "https://ah.example.com";
const SYNC_URL: &str = "https://sync.example.com/connections.json";
/// What the one workspace before R-0431 left in the app data dir.
const LEGACY_CONNECTIONS: &str = r#"[{"id":"old","name":"old","kind":"ssh"}]"#;

fn workspace(id: &str) -> Workspace {
    Workspace::for_test(id)
}

fn meta(kind: SyncMode, url: Option<&str>) -> Meta {
    Meta {
        kind,
        name: "Kunde A".to_string(),
        color: PALETTE[0].to_string(),
        url: url.map(String::from),
        interval_minutes: 5,
        allow_self_signed_certs: false,
        last_username: None,
        legacy_keys: false,
        favorite_connections: Vec::new(),
        open_sessions: Vec::new(),
        snippets: None,
        probe_reachability: true,
    }
}

/// Builds the workspace `id` in `base`, as the launcher would.
fn make(base: &Path, id: &str, meta: &Meta) {
    meta.store(&workspace(id).data_dir(base)).unwrap();
}

/// The launcher in `base`.
fn launcher(base: &Path) -> AppContext {
    AppContext::for_test(base, None)
}

fn meta_in(base: &Path, id: &str) -> Meta {
    Meta::load(&workspace(id).data_dir(base)).unwrap()
}

fn json_of(path: &Path) -> Value {
    serde_json::from_slice(&fs::read(path).unwrap()).unwrap()
}

/// Settings as the webview gets them; `Settings` has no `PartialEq`.
fn wire(settings: &Settings) -> Value {
    serde_json::to_value(settings).unwrap()
}

fn connections(ids: &[&str]) -> Vec<Connection> {
    ids.iter()
        .map(|id| serde_json::from_value(json!({"id": id, "name": id, "kind": "ssh"})).unwrap())
        .collect()
}

fn ids(connections: &[Connection]) -> Vec<String> {
    connections.iter().map(|c| c.id.clone()).collect()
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

#[test]
fn settings_round_trip_through_the_prefs_and_the_workspace() {
    let scratch = Scratch::new("settings-round-trip");
    let base = &scratch.0;
    make(base, "a", &meta(SyncMode::Server, None));
    let ctx = &AppContext::of(base, "a");
    let process = SeenPrefs::new();

    let mut settings = load_settings_in(ctx, Some(&process)).unwrap();
    assert_eq!(settings.mode, SyncMode::Server, "the kind is the mode");
    settings.language = Some("en".to_string());
    settings.store_passwords = true;
    settings.rdp_scaling_mode = RdpScalingMode::Hdpi;
    settings.rdp_custom_size = Some("1600x900".to_string());
    settings.os_notifications = true;
    settings.server_url = Some(SERVER_URL.to_string());
    settings.interval_minutes = 9;
    settings.allow_self_signed_certs = true;
    settings.last_username = Some("admin".to_string());
    settings.favorite_connections = vec!["c1".to_string(), "c2".to_string()];
    settings.ssh_console = SshConsole::External;
    settings.ansible_console = Some(SshConsole::Embedded);
    settings.terminal = TerminalPrefs {
        font_size: 16,
        theme: TerminalTheme::Contrast,
        cursor: TerminalCursor::Underline,
        scrollback: 100_000,
        copy_on_select: false,
        right_click_paste: false,
        confirm_close: false,
        confirm_multiline_paste: true,
    };
    settings.restore_sessions = true;
    settings.open_sessions = vec!["c2".to_string(), "c1".to_string()];
    settings.snippets = Some(vec![snippet("Disk", "df -h")]);
    save_settings_in(ctx, &process, &settings).unwrap();

    // The next process of the workspace reads what this one saved.
    assert_eq!(wire(&load_settings_in(ctx, None).unwrap()), wire(&settings));
    // The device's half in prefs.json, the workspace's in its workspace.json.
    assert_eq!(
        json_of(&base.join(PREFS_FILE)),
        json!({
            "language": "en",
            "storePasswords": true,
            "rdpScalingMode": "hdpi",
            "rdpWindowMode": "fit",
            "rdpCustomSize": "1600x900",
            "rdpPerformanceProfile": "auto",
            "osNotifications": true,
            "sshConsole": "external",
            "ansibleConsole": "embedded",
            "rdpClient": "os",
            "rdpH264": true,
            "terminal": {
                "fontSize": 16,
                "theme": "contrast",
                "cursor": "underline",
                "scrollback": 100000,
                "copyOnSelect": false,
                "rightClickPaste": false,
                "confirmClose": false,
                "confirmMultilinePaste": true,
            },
            "restoreSessions": true,
            "schemaVersion": super::SCHEMA_VERSION,
        })
    );
    assert_eq!(
        meta_in(base, "a"),
        Meta {
            url: Some(SERVER_URL.to_string()),
            interval_minutes: 9,
            allow_self_signed_certs: true,
            last_username: Some("admin".to_string()),
            favorite_connections: vec!["c1".to_string(), "c2".to_string()],
            open_sessions: vec!["c2".to_string(), "c1".to_string()],
            snippets: Some(vec![snippet("Disk", "df -h")]),
            ..meta(SyncMode::Server, None)
        }
    );
    // The settings file of the one workspace before R-0431 is neither read nor written.
    assert!(!base.join("settings.json").exists());
}

#[test]
fn favorites_belong_to_their_workspace_and_old_metas_have_none() {
    let scratch = Scratch::new("settings-favorites");
    let base = &scratch.0;
    make(base, "a", &meta(SyncMode::Local, None));
    // A workspace.json written before R-1065: no favoriteConnections.
    let dir_b = workspace("b").data_dir(base);
    fs::create_dir_all(&dir_b).unwrap();
    let mut old = serde_json::to_value(meta(SyncMode::Local, None)).unwrap();
    old.as_object_mut().unwrap().remove("favoriteConnections");
    fs::write(dir_b.join("workspace.json"), old.to_string()).unwrap();
    {
        let ctx = &AppContext::of(base, "a");
        let process = SeenPrefs::new();
        let mut settings = load_settings_in(ctx, Some(&process)).unwrap();
        settings.favorite_connections = vec!["fav".to_string()];
        // A device-wide change too, so prefs.json is written.
        settings.language = Some("en".to_string());
        save_settings_in(ctx, &process, &settings).unwrap();
    }
    let ctx = &AppContext::of(base, "b");
    assert!(load_settings_in(ctx, None)
        .unwrap()
        .favorite_connections
        .is_empty());
    assert_eq!(
        meta_in(base, "a").favorite_connections,
        vec!["fav".to_string()]
    );
    // The device-wide half does not carry them.
    let prefs = json_of(&base.join(PREFS_FILE));
    assert_eq!(prefs["language"], "en");
    assert!(prefs.get("favoriteConnections").is_none());
}

// R-1710: the probes of the connection list, on or off per workspace.
#[test]
fn the_reachability_probe_belongs_to_its_workspace_and_is_on_in_old_metas() {
    let scratch = Scratch::new("settings-probe");
    let base = &scratch.0;
    make(base, "a", &meta(SyncMode::Local, None));
    // A workspace.json written before R-1710: no probeReachability.
    let dir_b = workspace("b").data_dir(base);
    fs::create_dir_all(&dir_b).unwrap();
    let mut old = serde_json::to_value(meta(SyncMode::Local, None)).unwrap();
    old.as_object_mut().unwrap().remove("probeReachability");
    fs::write(dir_b.join("workspace.json"), old.to_string()).unwrap();
    assert!(Settings::default().probe_reachability);
    {
        let ctx = &AppContext::of(base, "a");
        let process = SeenPrefs::new();
        let mut settings = load_settings_in(ctx, Some(&process)).unwrap();
        assert!(settings.probe_reachability, "on unless turned off");
        settings.probe_reachability = false;
        settings.language = Some("en".to_string());
        save_settings_in(ctx, &process, &settings).unwrap();
        assert!(!load_settings_in(ctx, None).unwrap().probe_reachability);
    }
    assert!(!meta_in(base, "a").probe_reachability);
    let ctx = &AppContext::of(base, "b");
    assert!(load_settings_in(ctx, None).unwrap().probe_reachability);
    // The device-wide half does not carry it.
    let prefs = json_of(&base.join(PREFS_FILE));
    assert_eq!(prefs["language"], "en");
    assert!(prefs.get("probeReachability").is_none());
}

#[test]
fn open_sessions_belong_to_their_workspace_and_old_files_have_none() {
    let scratch = Scratch::new("settings-open-sessions");
    let base = &scratch.0;
    make(base, "a", &meta(SyncMode::Local, None));
    // A workspace.json and a prefs.json written before R-1070.
    let dir_b = workspace("b").data_dir(base);
    fs::create_dir_all(&dir_b).unwrap();
    let mut old = serde_json::to_value(meta(SyncMode::Local, None)).unwrap();
    old.as_object_mut().unwrap().remove("openSessions");
    fs::write(dir_b.join("workspace.json"), old.to_string()).unwrap();
    let mut old_prefs = serde_json::to_value(Prefs::default()).unwrap();
    old_prefs.as_object_mut().unwrap().remove("restoreSessions");
    fs::write(base.join(PREFS_FILE), old_prefs.to_string()).unwrap();
    {
        let ctx = &AppContext::of(base, "b");
        let settings = load_settings_in(ctx, None).unwrap();
        assert!(!settings.restore_sessions, "restoring is off unless chosen");
        assert!(settings.open_sessions.is_empty());
    }
    {
        let ctx = &AppContext::of(base, "a");
        let process = SeenPrefs::new();
        let mut settings = load_settings_in(ctx, Some(&process)).unwrap();
        settings.open_sessions = vec!["s2".to_string(), "s1".to_string()];
        settings.restore_sessions = true;
        save_settings_in(ctx, &process, &settings).unwrap();
    }
    assert_eq!(
        meta_in(base, "a").open_sessions,
        vec!["s2".to_string(), "s1".to_string()],
        "the tab order is kept"
    );
    // The switch is the device's, the tabs are the workspace's.
    let prefs = json_of(&base.join(PREFS_FILE));
    assert_eq!(prefs["restoreSessions"], true);
    assert!(prefs.get("openSessions").is_none());
    let ctx = &AppContext::of(base, "b");
    let in_b = load_settings_in(ctx, None).unwrap();
    assert!(in_b.restore_sessions);
    assert!(in_b.open_sessions.is_empty());
}

#[test]
fn keep_unchanged_keeps_what_this_version_did_not_change() {
    let old = json!({
        "changed": 1, "same": "x", "dropped": 2, "unknown": {"k": 1},
        "nested": {"known": 1, "later": true}, "lenient": "tiled",
    });
    let seen = json!({
        "changed": 1, "same": "x", "dropped": 2, "nested": {"known": 1}, "lenient": "fit",
    });
    let new = json!({"changed": 2, "same": "x", "nested": {"known": 1}, "lenient": "fit"});
    assert_eq!(
        keep_unchanged(&old, &seen, new),
        json!({
            "changed": 2, "same": "x", "unknown": {"k": 1},
            "nested": {"known": 1, "later": true}, "lenient": "tiled",
        })
    );
}

#[test]
fn prefs_of_a_newer_version_load_and_keep_what_this_one_does_not_know() {
    let scratch = Scratch::new("settings-newer-prefs");
    let base = &scratch.0;
    make(base, "a", &meta(SyncMode::Local, None));
    let ctx = &AppContext::of(base, "a");
    let mut newer = serde_json::to_value(Prefs::default()).unwrap();
    newer["rdpWindowMode"] = json!("tiled");
    newer["sshConsole"] = json!("tmux");
    newer["terminal"]["theme"] = json!("solarized");
    newer["laterOption"] = json!({"on": true});
    newer["schemaVersion"] = json!(7);
    fs::write(base.join(PREFS_FILE), newer.to_string()).unwrap();

    let process = SeenPrefs::new();
    let mut settings = load_settings_in(ctx, Some(&process)).unwrap();
    assert_eq!(
        settings.rdp_window_mode,
        RdpWindowMode::Fit,
        "unknown: the default"
    );
    assert_eq!(settings.ssh_console, SshConsole::default());
    assert_eq!(settings.terminal.theme, TerminalTheme::default());
    settings.language = Some("en".to_string());
    save_settings_in(ctx, &process, &settings).unwrap();
    let prefs = json_of(&base.join(PREFS_FILE));
    assert_eq!(prefs["language"], "en");
    assert_eq!(prefs["rdpWindowMode"], "tiled");
    assert_eq!(prefs["sshConsole"], "tmux");
    assert_eq!(prefs["terminal"]["theme"], "solarized");
    assert_eq!(prefs["laterOption"], json!({"on": true}));
    assert_eq!(prefs["schemaVersion"], 7, "a newer schema keeps its number");

    // A field changed here is written as changed.
    settings.rdp_window_mode = RdpWindowMode::Fullscreen;
    save_settings_in(ctx, &process, &settings).unwrap();
    let prefs = json_of(&base.join(PREFS_FILE));
    assert_eq!(prefs["rdpWindowMode"], "fullscreen");
    assert_eq!(prefs["laterOption"], json!({"on": true}));
}

#[test]
fn a_workspace_json_has_a_schema_and_keeps_fields_of_a_newer_version() {
    let scratch = Scratch::new("meta-newer");
    let base = &scratch.0;
    make(
        base,
        "a",
        &meta(SyncMode::Server, Some("https://srm.example")),
    );
    let path = workspace("a").data_dir(base).join("workspace.json");
    let mut newer = json_of(&path);
    assert_eq!(newer["schemaVersion"], super::SCHEMA_VERSION);
    newer["laterField"] = json!([1]);
    fs::write(&path, newer.to_string()).unwrap();

    let mut changed = meta_in(base, "a");
    changed.name = "Kunde B".to_string();
    changed.url = None;
    changed.store(&workspace("a").data_dir(base)).unwrap();
    let after = json_of(&path);
    assert_eq!(after["name"], "Kunde B");
    assert_eq!(after["laterField"], json!([1]));
    assert!(after["url"].is_null(), "a removed value does not come back");
    assert_eq!(meta_in(base, "a"), changed);
}

#[test]
fn h264_is_on_without_prefs_and_in_old_prefs_and_off_stays_off() {
    let scratch = Scratch::new("settings-h264");
    let base = &scratch.0;
    make(base, "a", &meta(SyncMode::Local, None));
    let ctx = &AppContext::of(base, "a");
    assert!(
        load_settings_in(ctx, None).unwrap().rdp_h264,
        "no prefs.json"
    );
    // A prefs.json written before R-1102.
    let mut old_prefs = serde_json::to_value(Prefs::default()).unwrap();
    old_prefs.as_object_mut().unwrap().remove("rdpH264");
    fs::write(base.join(PREFS_FILE), old_prefs.to_string()).unwrap();
    let process = SeenPrefs::new();
    let mut settings = load_settings_in(ctx, Some(&process)).unwrap();
    assert!(settings.rdp_h264, "an old prefs.json");
    settings.rdp_h264 = false;
    save_settings_in(ctx, &process, &settings).unwrap();
    assert_eq!(json_of(&base.join(PREFS_FILE))["rdpH264"], false);
    assert!(!load_settings_in(ctx, None).unwrap().rdp_h264);
}

fn snippet(name: &str, command: &str) -> Snippet {
    Snippet {
        name: name.to_string(),
        command: command.to_string(),
    }
}

#[test]
fn snippets_belong_to_their_workspace_and_none_differs_from_empty() {
    let scratch = Scratch::new("settings-snippets");
    let base = &scratch.0;
    make(base, "a", &meta(SyncMode::Local, None));
    // A workspace.json written before R-1071.
    let dir_b = workspace("b").data_dir(base);
    fs::create_dir_all(&dir_b).unwrap();
    let mut old = serde_json::to_value(meta(SyncMode::Local, None)).unwrap();
    old.as_object_mut().unwrap().remove("snippets");
    fs::write(dir_b.join("workspace.json"), old.to_string()).unwrap();
    {
        let ctx = &AppContext::of(base, "b");
        let settings = load_settings_in(ctx, None).unwrap();
        assert_eq!(
            settings.snippets, None,
            "no list of its own: the default list"
        );
    }
    let saved = |snippets: Option<Vec<Snippet>>| {
        let ctx = &AppContext::of(base, "a");
        let process = SeenPrefs::new();
        let mut settings = load_settings_in(ctx, Some(&process)).unwrap();
        settings.snippets = snippets;
        save_settings_in(ctx, &process, &settings).unwrap();
        (
            meta_in(base, "a").snippets,
            load_settings_in(ctx, None).unwrap().snippets,
        )
    };
    let list = vec![
        snippet("Disk", "df -h"),
        snippet("Two lines", "cd /tmp\nls -la\t-h"),
    ];
    assert_eq!(saved(Some(list.clone())), (Some(list.clone()), Some(list)));
    assert_eq!(
        saved(Some(Vec::new())),
        (Some(Vec::new()), Some(Vec::new())),
        "empty stays empty"
    );
    assert_eq!(saved(None), (None, None));
    // The list is the workspace's: neither prefs.json nor another workspace has it.
    let ctx = &AppContext::of(base, "a");
    let process = SeenPrefs::new();
    let mut settings = load_settings_in(ctx, Some(&process)).unwrap();
    settings.snippets = Some(vec![snippet("Up", "uptime")]);
    settings.language = Some("en".to_string());
    save_settings_in(ctx, &process, &settings).unwrap();
    assert_eq!(json_of(&base.join(PREFS_FILE))["language"], "en");
    assert!(json_of(&base.join(PREFS_FILE)).get("snippets").is_none());
    let wire = json_of(&workspace("a").data_dir(base).join("workspace.json"));
    assert_eq!(
        wire["snippets"],
        serde_json::json!([{"name": "Up", "command": "uptime"}])
    );
    let ctx = &AppContext::of(base, "b");
    assert_eq!(load_settings_in(ctx, None).unwrap().snippets, None);
}

#[test]
fn a_snippet_out_of_bounds_saves_nothing() {
    let scratch = Scratch::new("settings-snippets-bounds");
    let base = &scratch.0;
    make(base, "a", &meta(SyncMode::Local, None));
    let ctx = &AppContext::of(base, "a");
    let process = SeenPrefs::new();
    let mut settings = load_settings_in(ctx, Some(&process)).unwrap();
    settings.language = Some("en".to_string());
    settings.snippets = Some(vec![snippet("", "df -h")]);
    assert!(matches!(
        save_settings_in(ctx, &process, &settings),
        Err(AppError::Validation(_))
    ));
    assert_eq!(meta_in(base, "a").snippets, None);
    assert!(
        !base.join(PREFS_FILE).exists(),
        "the language was not saved either"
    );
}

#[test]
fn only_the_main_window_sets_the_base_of_the_prefs() {
    let scratch = Scratch::new("settings-window-base");
    let base = &scratch.0;
    make(base, "a", &meta(SyncMode::Local, None));
    let ctx = &AppContext::of(base, "a");
    let process = SeenPrefs::new();

    for label in ["terminal-3", "rdp-7", "launcher"] {
        load_settings_in(ctx, base_for(label, &process)).unwrap();
        assert!(process.lock().is_none(), "{label} set the base");
    }
    load_settings_in(ctx, base_for(crate::pty::MAIN, &process)).unwrap();
    assert!(process.lock().is_some());
}

#[test]
fn the_webview_gets_the_url_masked_and_may_send_it_back() {
    let scratch = Scratch::new("settings-masked-url");
    let base = &scratch.0;
    let kept = "https://ops:geheim@sync.example.com/c.json?token=t0ken";
    make(base, "s", &meta(SyncMode::Sync, Some(kept)));
    let ctx = &AppContext::of(base, "s");
    let process = SeenPrefs::new();

    let mut settings = load_settings_in(ctx, Some(&process)).unwrap();
    let shown = settings.sync_url.clone().unwrap();
    assert!(
        !shown.contains("geheim") && !shown.contains("t0ken"),
        "{shown}"
    );
    assert_eq!(Some(shown), workspace::shown_url(kept));

    settings.interval_minutes = 7;
    save_settings_in(ctx, &process, &settings).unwrap();
    assert_eq!(meta_in(base, "s").url.as_deref(), Some(kept));
    assert_eq!(meta_in(base, "s").interval_minutes, 7);
}

#[test]
fn two_processes_keep_each_others_change_of_the_prefs() {
    let scratch = Scratch::new("settings-two-processes");
    let base = &scratch.0;
    make(base, "a", &meta(SyncMode::Local, None));
    make(base, "b", &meta(SyncMode::Server, Some(SERVER_URL)));
    let (first, second) = (SeenPrefs::new(), SeenPrefs::new());
    // Both windows open on the prefs as they were.
    let mut in_a = {
        let ctx = &AppContext::of(base, "a");
        load_settings_in(ctx, Some(&first)).unwrap()
    };
    let mut in_b = {
        let ctx = &AppContext::of(base, "b");
        load_settings_in(ctx, Some(&second)).unwrap()
    };

    in_a.language = Some("en".to_string());
    {
        let ctx = &AppContext::of(base, "a");
        save_settings_in(ctx, &first, &in_a).unwrap();
    }
    // The second window still shows the old language and changes another field.
    in_b.store_passwords = true;
    {
        let ctx = &AppContext::of(base, "b");
        save_settings_in(ctx, &second, &in_b).unwrap();
    }

    for id in ["a", "b"] {
        let ctx = &AppContext::of(base, id);
        let settings = load_settings_in(ctx, None).unwrap();
        assert_eq!(
            settings.language.as_deref(),
            Some("en"),
            "{id}: first change lost"
        );
        assert!(settings.store_passwords, "{id}: second change lost");
    }
    // Saved again from its old view, the second window still leaves the language be.
    {
        let ctx = &AppContext::of(base, "b");
        save_settings_in(ctx, &second, &in_b).unwrap();
    }
    assert_eq!(json_of(&base.join(PREFS_FILE))["language"], "en");
}

#[test]
fn prefs_of_an_older_version_load_the_terminal_defaults() {
    let scratch = Scratch::new("settings-old-prefs");
    let base = &scratch.0;
    // prefs.json as 0.46 wrote it: no sshConsole, no terminal.
    fs::write(
        base.join(PREFS_FILE),
        json!({
            "language": "en",
            "storePasswords": false,
            "rdpScalingMode": "auto",
            "rdpWindowMode": "fit",
            "rdpCustomSize": null,
            "rdpPerformanceProfile": "auto",
            "osNotifications": false,
        })
        .to_string(),
    )
    .unwrap();
    let settings = load_settings_in(&launcher(base), None).unwrap();
    assert_eq!(settings.language.as_deref(), Some("en"));
    assert_eq!(settings.ssh_console, SshConsole::Embedded);
    // Ansible runs where SSH opens, as before it had a console of its own (R-1927).
    assert_eq!(settings.ansible_console, None);
    assert_eq!(settings.rdp_client, RdpClient::Os);
    assert_eq!(wire(&settings)["rdpClient"], "os");
    assert_eq!(settings.terminal, TerminalPrefs::default());
    assert_eq!(
        wire(&settings)["terminal"],
        json!({
            "fontSize": 13,
            "theme": "cave",
            "cursor": "block",
            "scrollback": 10000,
            "copyOnSelect": true,
            "rightClickPaste": true,
            "confirmClose": true,
            "confirmMultilinePaste": false,
        })
    );

    // A terminal edited by hand down to one option keeps it and has the defaults for the rest.
    let mut partial = json_of(&base.join(PREFS_FILE));
    partial["terminal"] = json!({"fontSize": 18});
    fs::write(base.join(PREFS_FILE), partial.to_string()).unwrap();
    assert_eq!(
        load_settings_in(&launcher(base), None).unwrap().terminal,
        TerminalPrefs {
            font_size: 18,
            ..TerminalPrefs::default()
        }
    );
}

#[test]
fn rdp_client_is_saved_and_read_back_per_device() {
    let scratch = Scratch::new("settings-rdp-client");
    let base = &scratch.0;
    make(base, "a", &meta(SyncMode::Local, None));
    let ctx = &AppContext::of(base, "a");
    let seen = SeenPrefs::new();
    for client in [RdpClient::Embedded, RdpClient::Os] {
        let mut settings = load_settings_in(ctx, Some(&seen)).unwrap();
        settings.rdp_client = client;
        save_settings_in(ctx, &seen, &settings).unwrap();
        assert_eq!(load_settings_in(ctx, None).unwrap().rdp_client, client);
        let wire_name = if client == RdpClient::Embedded {
            "embedded"
        } else {
            "os"
        };
        assert_eq!(json_of(&base.join(PREFS_FILE))["rdpClient"], wire_name);
    }
}

#[test]
fn two_processes_keep_each_others_console_and_the_last_terminal_options() {
    let scratch = Scratch::new("settings-terminal-two-processes");
    let base = &scratch.0;
    make(base, "a", &meta(SyncMode::Local, None));
    make(base, "b", &meta(SyncMode::Local, None));
    let (first, second) = (SeenPrefs::new(), SeenPrefs::new());
    let mut in_a = {
        let ctx = &AppContext::of(base, "a");
        load_settings_in(ctx, Some(&first)).unwrap()
    };
    let mut in_b = {
        let ctx = &AppContext::of(base, "b");
        load_settings_in(ctx, Some(&second)).unwrap()
    };

    in_a.terminal.font_size = 16;
    {
        let ctx = &AppContext::of(base, "a");
        save_settings_in(ctx, &first, &in_a).unwrap();
    }
    // The second window, on the old view, changes the console only.
    in_b.ssh_console = SshConsole::External;
    {
        let ctx = &AppContext::of(base, "b");
        save_settings_in(ctx, &second, &in_b).unwrap();
    }
    let both = load_settings_in(&launcher(base), None).unwrap();
    assert_eq!(both.terminal.font_size, 16, "the first change is lost");
    assert_eq!(
        both.ssh_console,
        SshConsole::External,
        "the second change is lost"
    );

    // The terminal options go as a whole: a change of another option in the second window
    // takes its whole view, the old font size with it.
    in_b.terminal.theme = TerminalTheme::Light;
    {
        let ctx = &AppContext::of(base, "b");
        save_settings_in(ctx, &second, &in_b).unwrap();
    }
    assert_eq!(
        load_settings_in(&launcher(base), None).unwrap().terminal,
        TerminalPrefs {
            theme: TerminalTheme::Light,
            ..TerminalPrefs::default()
        }
    );
}

#[test]
fn a_read_for_rust_leaves_the_base_of_the_webview_alone() {
    let scratch = Scratch::new("settings-rust-read");
    let base = &scratch.0;
    make(base, "a", &meta(SyncMode::Local, None));
    make(base, "b", &meta(SyncMode::Local, None));
    // The only test on the base of this process (`SEEN_PREFS`, which `load_settings` and
    // the commands share); every other test takes one of its own.
    let mut in_a = {
        let ctx = &AppContext::of(base, "a");
        load_settings_in(ctx, Some(&SEEN_PREFS)).unwrap()
    };
    // Another window changes the language.
    {
        let ctx = &AppContext::of(base, "b");
        let other = SeenPrefs::new();
        let mut in_b = load_settings_in(ctx, Some(&other)).unwrap();
        in_b.language = Some("en".to_string());
        save_settings_in(ctx, &other, &in_b).unwrap();
    }
    {
        let ctx = &AppContext::of(base, "a");
        // Rust reads the settings for itself: a sync tick, a connection being opened ...
        let read = load_settings_in(ctx, None).unwrap();
        assert_eq!(read.language.as_deref(), Some("en"));
        // ... while the webview still shows the old language and changes another field.
        in_a.store_passwords = true;
        save_settings_in(ctx, &SEEN_PREFS, &in_a).unwrap();
    }

    let saved = load_settings_in(&launcher(base), None).unwrap();
    assert_eq!(
        saved.language.as_deref(),
        Some("en"),
        "the other window's change is gone"
    );
    assert!(saved.store_passwords);
}

#[test]
fn a_save_without_a_base_takes_every_pref() {
    let scratch = Scratch::new("settings-no-base");
    let base = &scratch.0;
    make(base, "a", &meta(SyncMode::Local, None));
    make(base, "b", &meta(SyncMode::Local, None));
    // Another window changes the language.
    {
        let ctx = &AppContext::of(base, "b");
        let other = SeenPrefs::new();
        let mut in_b = load_settings_in(ctx, Some(&other)).unwrap();
        in_b.language = Some("en".to_string());
        save_settings_in(ctx, &other, &in_b).unwrap();
    }

    // A process whose webview never loaded through the base (until R-0431 T14 every one)
    // saves all of the prefs it sends, as every save did before the split.
    let ctx = &AppContext::of(base, "a");
    let mine = Settings {
        language: None,
        store_passwords: true,
        ..load_settings_in(ctx, None).unwrap()
    };
    save_settings_in(ctx, &SeenPrefs::new(), &mine).unwrap();

    let mut expected = serde_json::to_value(Prefs::from(&mine)).unwrap();
    expected["schemaVersion"] = json!(super::SCHEMA_VERSION);
    assert_eq!(json_of(&base.join(PREFS_FILE)), expected);
}

#[test]
fn saving_never_changes_the_kind_of_a_workspace() {
    let scratch = Scratch::new("settings-kind");
    let base = &scratch.0;
    make(base, "a", &meta(SyncMode::Server, Some(SERVER_URL)));
    let ctx = &AppContext::of(base, "a");
    let process = SeenPrefs::new();

    let mut settings = load_settings_in(ctx, Some(&process)).unwrap();
    settings.mode = SyncMode::Local;
    save_settings_in(ctx, &process, &settings).unwrap();

    assert_eq!(meta_in(base, "a").kind, SyncMode::Server);
    assert_eq!(load_settings_in(ctx, None).unwrap().mode, SyncMode::Server);
}

#[test]
fn a_workspace_takes_its_first_url_and_refuses_another() {
    let scratch = Scratch::new("settings-url");
    let base = &scratch.0;
    make(base, "a", &meta(SyncMode::Server, None));
    let ctx = &AppContext::of(base, "a");
    let process = SeenPrefs::new();
    let mut settings = load_settings_in(ctx, Some(&process)).unwrap();
    assert_eq!(settings.server_url, None);

    // The first login brings the URL.
    settings.server_url = Some(SERVER_URL.to_string());
    save_settings_in(ctx, &process, &settings).unwrap();
    assert_eq!(meta_in(base, "a").url.as_deref(), Some(SERVER_URL));

    // The same URL with blanks around it, an empty field or none keep it.
    for same in [Some(format!(" {SERVER_URL} ")), Some(String::new()), None] {
        settings.server_url = same.clone();
        save_settings_in(ctx, &process, &settings).unwrap();
        assert_eq!(
            meta_in(base, "a").url.as_deref(),
            Some(SERVER_URL),
            "{same:?}"
        );
    }

    // Another one is another installation: refused, and nothing of that save lands.
    let prefs_before = fs::read(base.join(PREFS_FILE)).ok();
    let other = Settings {
        server_url: Some("https://other.example.com".to_string()),
        interval_minutes: 30,
        language: Some("en".to_string()),
        ..settings.clone()
    };
    assert!(matches!(
        save_settings_in(ctx, &process, &other),
        Err(AppError::Validation(_))
    ));
    assert_eq!(
        meta_in(base, "a"),
        Meta {
            url: Some(SERVER_URL.to_string()),
            ..meta(SyncMode::Server, None)
        }
    );
    assert_eq!(fs::read(base.join(PREFS_FILE)).ok(), prefs_before);
    assert_eq!(
        load_settings_in(ctx, None).unwrap().server_url.as_deref(),
        Some(SERVER_URL)
    );
}

#[test]
fn a_sync_workspace_keeps_its_source_in_the_url_field() {
    let scratch = Scratch::new("settings-sync");
    let base = &scratch.0;
    make(base, "s", &meta(SyncMode::Sync, Some(SYNC_URL)));
    let ctx = &AppContext::of(base, "s");
    let process = SeenPrefs::new();

    let mut settings = load_settings_in(ctx, Some(&process)).unwrap();
    assert_eq!(settings.mode, SyncMode::Sync);
    assert_eq!(settings.sync_url.as_deref(), Some(SYNC_URL));
    assert_eq!(settings.server_url, None);

    // A server URL has no place in a sync workspace.
    settings.server_url = Some(SERVER_URL.to_string());
    save_settings_in(ctx, &process, &settings).unwrap();
    assert_eq!(meta_in(base, "s").url.as_deref(), Some(SYNC_URL));
    assert_eq!(load_settings_in(ctx, None).unwrap().server_url, None);

    // Another source is another workspace.
    settings.sync_url = Some("https://elsewhere.example.com/connections.json".to_string());
    assert!(matches!(
        save_settings_in(ctx, &process, &settings),
        Err(AppError::Validation(_))
    ));
    assert_eq!(meta_in(base, "s").url.as_deref(), Some(SYNC_URL));
}

#[test]
fn login_binding_the_save_after_a_sign_in_keeps_the_server_url_however_it_is_spelled() {
    let scratch = Scratch::new("settings-spelling");
    let base = &scratch.0;
    let kept = "https://ops:geheim@ah.example.com/base";
    make(base, "a", &meta(SyncMode::Server, Some(kept)));
    make(base, "s", &meta(SyncMode::Sync, Some(SYNC_URL)));
    let process = SeenPrefs::new();
    {
        let ctx = &AppContext::of(base, "a");
        let mut settings = load_settings_in(ctx, Some(&process)).unwrap();
        // What the session saves after a sign-in at the same server, spelled otherwise.
        settings.server_url = Some(" https://AH.example.com:443/ ".to_string());
        settings.last_username = Some("admin".to_string());
        save_settings_in(ctx, &process, &settings).unwrap();
        assert_eq!(
            meta_in(base, "a"),
            Meta {
                url: Some(kept.to_string()),
                last_username: Some("admin".to_string()),
                ..meta(SyncMode::Server, None)
            }
        );

        // Another server stays refused, and the error names no part of the URL kept.
        for other in [
            "https://ah.example.com:8443",
            "http://ah.example.com",
            "https://other.example.com/base",
        ] {
            settings.server_url = Some(other.to_string());
            settings.last_username = Some("ops".to_string());
            let refused = save_settings_in(ctx, &process, &settings).unwrap_err();
            assert!(
                matches!(&refused, AppError::Validation(msg) if msg.as_str() == URL_KEPT),
                "{other}: {refused:?}"
            );
            assert_eq!(meta_in(base, "a").url.as_deref(), Some(kept), "{other}");
            assert_eq!(
                meta_in(base, "a").last_username.as_deref(),
                Some("admin"),
                "{other}"
            );
        }
    }
    // A sync source is the same one only as it is spelled: another path is another source.
    let ctx = &AppContext::of(base, "s");
    let mut settings = load_settings_in(ctx, Some(&process)).unwrap();
    settings.sync_url = Some("https://sync.example.com/other.json".to_string());
    assert!(matches!(
        save_settings_in(ctx, &process, &settings),
        Err(AppError::Validation(_))
    ));
    assert_eq!(meta_in(base, "s").url.as_deref(), Some(SYNC_URL));
}

#[test]
fn login_binding_a_workspace_takes_only_a_valid_first_url() {
    let scratch = Scratch::new("settings-first-url");
    let base = &scratch.0;
    make(base, "a", &meta(SyncMode::Server, None));
    make(base, "s", &meta(SyncMode::Sync, None));
    let process = SeenPrefs::new();
    {
        let ctx = &AppContext::of(base, "a");
        let mut settings = load_settings_in(ctx, Some(&process)).unwrap();
        for bad in [
            "http://ah.example.com",
            "ftp://ah.example.com",
            "ah.example.com",
        ] {
            settings.server_url = Some(bad.to_string());
            assert!(
                matches!(
                    save_settings_in(ctx, &process, &settings),
                    Err(AppError::Validation(_))
                ),
                "{bad}"
            );
            assert_eq!(meta_in(base, "a").url, None, "{bad}");
        }
        // As the workspace list and the sign-in take it: http only on loopback.
        settings.server_url = Some("http://127.0.0.1:8000".to_string());
        save_settings_in(ctx, &process, &settings).unwrap();
        assert_eq!(
            meta_in(base, "a").url.as_deref(),
            Some("http://127.0.0.1:8000")
        );
    }
    let ctx = &AppContext::of(base, "s");
    let mut settings = load_settings_in(ctx, Some(&process)).unwrap();
    for bad in [
        "http://sync.example.com/connections.json",
        "http://127.0.0.1/connections.json",
    ] {
        settings.sync_url = Some(bad.to_string());
        assert!(save_settings_in(ctx, &process, &settings).is_err(), "{bad}");
        assert_eq!(meta_in(base, "s").url, None, "{bad}");
    }
    settings.sync_url = Some(SYNC_URL.to_string());
    save_settings_in(ctx, &process, &settings).unwrap();
    assert_eq!(meta_in(base, "s").url.as_deref(), Some(SYNC_URL));
}

/// The process of the workspace `id` in `base` with the keyring `keyring`.
fn opened(base: &Path, keyring: &MemoryKeyring, id: &str) -> AppContext {
    AppContext::with_secrets(base, Some(workspace(id)), keyring.clone())
}

/// A device identity behind the keyring prefix of the workspace `id`, as far as
/// `enrollment::holds_identity` looks: one entry of it is one.
fn hold_identity(keyring: &MemoryKeyring, id: &str) {
    let key = format!("{}enroll|cert", workspace(id).keyring_prefix());
    keyring.set(&key, "pem").unwrap();
}

#[test]
fn login_binding_a_server_workspace_with_a_device_identity_takes_no_first_url() {
    let keyring = MemoryKeyring::default();
    let scratch = Scratch::new("settings-identity");
    let base = &scratch.0;
    make(base, "a", &meta(SyncMode::Server, None));
    make(base, "b", &meta(SyncMode::Server, Some(SERVER_URL)));
    make(base, "s", &meta(SyncMode::Sync, None));
    for id in ["a", "b", "s"] {
        hold_identity(&keyring, id);
    }
    let process = SeenPrefs::new();
    {
        // No first URL beside an identity: the purge would revoke it there.
        let ctx = &opened(base, &keyring, "a");
        let mut settings = load_settings_in(ctx, Some(&process)).unwrap();
        settings.server_url = Some(SERVER_URL.to_string());
        settings.last_username = Some("admin".to_string());
        let refused = save_settings_in(ctx, &process, &settings).unwrap_err();
        assert!(
            matches!(&refused, AppError::Validation(msg) if msg.as_str() == IDENTITY_WITHOUT_URL),
            "{refused:?}"
        );
        assert_eq!(meta_in(base, "a"), meta(SyncMode::Server, None));
    }
    {
        // Nor another server for one that has a URL; its own, however spelled, goes.
        let ctx = &opened(base, &keyring, "b");
        let mut settings = load_settings_in(ctx, Some(&process)).unwrap();
        settings.server_url = Some("https://other.example.com".to_string());
        let refused = save_settings_in(ctx, &process, &settings).unwrap_err();
        assert!(
            matches!(&refused, AppError::Validation(msg) if msg.as_str() == URL_KEPT),
            "{refused:?}"
        );
        assert_eq!(meta_in(base, "b").url.as_deref(), Some(SERVER_URL));
        settings.server_url = Some("https://AH.example.com/".to_string());
        settings.last_username = Some("admin".to_string());
        save_settings_in(ctx, &process, &settings).unwrap();
        assert_eq!(meta_in(base, "b").url.as_deref(), Some(SERVER_URL));
        assert_eq!(meta_in(base, "b").last_username.as_deref(), Some("admin"));
    }
    // A sync workspace has no identity of its own (a migrated one sees the one of the
    // server workspace): its first source goes.
    let ctx = &opened(base, &keyring, "s");
    let mut settings = load_settings_in(ctx, Some(&process)).unwrap();
    settings.sync_url = Some(SYNC_URL.to_string());
    save_settings_in(ctx, &process, &settings).unwrap();
    assert_eq!(meta_in(base, "s").url.as_deref(), Some(SYNC_URL));
}

#[test]
fn login_binding_a_registration_keeps_its_url_for_the_sign_in_that_follows() {
    let keyring = MemoryKeyring::default();
    let scratch = Scratch::new("settings-enrolled-url");
    let base = &scratch.0;
    make(base, "a", &meta(SyncMode::Server, None));
    make(base, "b", &meta(SyncMode::Server, Some(SERVER_URL)));

    // The launcher keeps no URL.
    let no_workspace = launcher(base).workspace().unwrap_err().to_string();
    let refused = keep_enrolled_url(&launcher(base), SERVER_URL).unwrap_err();
    assert_eq!(refused.to_string(), no_workspace);
    {
        // The registration of a workspace without a URL makes its URL the workspace's.
        let ctx = &opened(base, &keyring, "a");
        keep_enrolled_url(ctx, SERVER_URL).unwrap();
        hold_identity(&keyring, "a");
        assert_eq!(
            meta_in(base, "a"),
            Meta {
                url: Some(SERVER_URL.to_string()),
                ..meta(SyncMode::Server, None)
            }
        );
        // The sign-in after it saves as ever, under another spelling of that server too.
        let process = SeenPrefs::new();
        let mut settings = load_settings_in(ctx, Some(&process)).unwrap();
        settings.server_url = Some("https://AH.example.com:443/".to_string());
        settings.last_username = Some("admin".to_string());
        save_settings_in(ctx, &process, &settings).unwrap();
        assert_eq!(meta_in(base, "a").url.as_deref(), Some(SERVER_URL));
        assert_eq!(meta_in(base, "a").last_username.as_deref(), Some("admin"));
    }
    // A workspace with a URL keeps it: as it is for a registration at that server, as an
    // error for one at another (the caller resets that identity).
    let ctx = &opened(base, &keyring, "b");
    keep_enrolled_url(ctx, "https://AH.example.com:443/").unwrap();
    let refused = keep_enrolled_url(ctx, "https://other.example.com").unwrap_err();
    assert!(
        matches!(&refused, AppError::Validation(msg) if msg.as_str() == URL_TAKEN),
        "{refused:?}"
    );
    assert_eq!(meta_in(base, "b"), meta(SyncMode::Server, Some(SERVER_URL)));
}

#[test]
fn the_launcher_has_the_prefs_and_no_connections() {
    let scratch = Scratch::new("settings-launcher");
    let base = &scratch.0;
    write_json_pretty(
        &base.join(PREFS_FILE),
        &Prefs {
            language: Some("en".to_string()),
            store_passwords: true,
            ..Prefs::default()
        },
    )
    .unwrap();
    fs::write(base.join("connections.local.json"), LEGACY_CONNECTIONS).unwrap();

    // No workspace in this process: the launcher.
    let settings = load_settings_in(&launcher(base), None).unwrap();
    assert_eq!(
        wire(&settings),
        wire(&Settings {
            language: Some("en".to_string()),
            store_passwords: true,
            ..Settings::default()
        })
    );

    assert!(matches!(
        load_connections(&launcher(base)),
        Err(AppError::Validation(_))
    ));
    assert!(matches!(
        save_connections(&launcher(base), &connections(&["new"])),
        Err(AppError::Validation(_))
    ));
    assert_eq!(
        fs::read_to_string(base.join("connections.local.json")).unwrap(),
        LEGACY_CONNECTIONS
    );
}

#[test]
fn the_connections_lie_in_the_workspace_dir_in_the_file_of_its_kind() {
    let scratch = Scratch::new("settings-connections");
    let base = &scratch.0;
    for legacy in ["connections.json", "connections.local.json"] {
        fs::write(base.join(legacy), LEGACY_CONNECTIONS).unwrap();
    }
    make(base, "l", &meta(SyncMode::Local, None));
    make(base, "s", &meta(SyncMode::Server, Some(SERVER_URL)));

    for (id, file, saved) in [
        ("l", "connections.local.json", "mine"),
        ("s", "connections.json", "theirs"),
    ] {
        let ctx = &AppContext::of(base, id);
        assert!(
            load_connections(ctx).unwrap().is_empty(),
            "{id} read the old connections"
        );
        save_connections(ctx, &connections(&[saved])).unwrap();
        assert_eq!(ids(&load_connections(ctx).unwrap()), [saved]);
        assert_eq!(
            names_in(&workspace(id).data_dir(base)),
            [file, "workspace.json"]
        );
    }
    for legacy in ["connections.json", "connections.local.json"] {
        assert_eq!(
            fs::read_to_string(base.join(legacy)).unwrap(),
            LEGACY_CONNECTIONS
        );
    }
}

#[test]
fn saving_over_an_unreadable_local_store_sets_it_aside_first() {
    let scratch = Scratch::new("settings-unreadable-store");
    let base = &scratch.0;
    make(base, "l", &meta(SyncMode::Local, None));
    let ctx = &AppContext::of(base, "l");
    let dir = workspace("l").data_dir(base);
    let broken = "[{\"id\": \"mine\", \"name\": ";
    fs::write(dir.join("connections.local.json"), broken).unwrap();
    assert!(load_connections(ctx).is_err());

    save_connections(ctx, &connections(&["new"])).unwrap();

    assert_eq!(ids(&load_connections(ctx).unwrap()), ["new"]);
    let aside: Vec<String> = names_in(&dir)
        .into_iter()
        .filter(|n| n.starts_with("connections.local.json.unreadable-"))
        .collect();
    assert_eq!(aside.len(), 1, "{aside:?}");
    assert_eq!(fs::read_to_string(dir.join(&aside[0])).unwrap(), broken);

    // A readable store is replaced, with no copy beside it.
    save_connections(ctx, &connections(&["newer"])).unwrap();
    assert_eq!(ids(&load_connections(ctx).unwrap()), ["newer"]);
    assert_eq!(names_in(&dir).len(), 3, "{:?}", names_in(&dir));
}

#[test]
fn the_sync_cache_is_overwritten_without_a_copy() {
    let scratch = Scratch::new("settings-unreadable-cache");
    let base = &scratch.0;
    make(base, "s", &meta(SyncMode::Sync, Some(SYNC_URL)));
    let ctx = &AppContext::of(base, "s");
    let dir = workspace("s").data_dir(base);
    fs::write(dir.join("connections.json"), "not json").unwrap();

    save_connections(ctx, &connections(&["theirs"])).unwrap();

    assert_eq!(ids(&load_connections(ctx).unwrap()), ["theirs"]);
    assert_eq!(names_in(&dir), ["connections.json", "workspace.json"]);
}

#[test]
fn connections_of_a_newer_version_load_and_are_kept_on_a_save() {
    let scratch = Scratch::new("connections-newer");
    let base = &scratch.0;
    make(base, "l", &meta(SyncMode::Local, None));
    let ctx = &AppContext::of(base, "l");
    let path = workspace("l").data_dir(base).join("connections.local.json");
    let unknown_kind = json!({"id": "vnc", "name": "vnc", "kind": "vnc", "display": 1});
    let stored = json!([
        {"id": "a", "name": "a", "kind": "ssh", "laterField": {"x": 1}},
        unknown_kind,
        {"id": "b", "name": "b", "kind": "rdp"},
        {"id": "c", "name": "c", "kind": "web"},
    ]);
    fs::write(&path, serde_json::to_vec(&stored).unwrap()).unwrap();

    // The entry this version does not read hides none of the others.
    let mut loaded = load_connections(ctx).unwrap();
    assert_eq!(ids(&loaded), ["a", "b", "c"]);

    // a renamed, b deleted, c as it was, d new.
    loaded[0].name = "renamed".to_string();
    loaded.remove(1);
    loaded.extend(connections(&["d"]));
    save_connections(ctx, &loaded).unwrap();

    let written: Vec<Value> = serde_json::from_slice(&fs::read(&path).unwrap()).unwrap();
    let written_ids: Vec<&str> = written.iter().map(|e| e["id"].as_str().unwrap()).collect();
    assert_eq!(written_ids, ["a", "c", "d", "vnc"]);
    assert_eq!(written[0]["name"], "renamed");
    assert_eq!(written[0]["laterField"], json!({"x": 1}));
    assert_eq!(written[3], unknown_kind);
    assert_eq!(ids(&load_connections(ctx).unwrap()), ["a", "c", "d"]);
    assert_eq!(
        names_in(&workspace("l").data_dir(base)),
        ["connections.local.json", "workspace.json"],
        "a readable array was set aside"
    );
}

#[test]
fn a_workspace_without_its_meta_fails_closed() {
    let scratch = Scratch::new("settings-no-meta");
    let base = &scratch.0;
    fs::create_dir_all(workspace("a").data_dir(base)).unwrap();
    let ctx = &AppContext::of(base, "a");
    let changed = Settings {
        language: Some("en".to_string()),
        ..Settings::default()
    };

    assert!(load_settings_in(ctx, None).is_err());
    assert!(save_settings_in(ctx, &SeenPrefs::new(), &changed).is_err());
    assert!(load_connections(ctx).is_err());
    assert!(!base.join(PREFS_FILE).exists(), "a failed save wrote prefs");
}

#[test]
fn the_prefs_are_read_and_written_under_their_lock() {
    let scratch = Scratch::new("settings-lock");
    let base = scratch.0.clone();
    let held = PrefsLock::exclusive(&base).unwrap();

    // The launcher has the prefs without a workspace.
    let ctx = launcher(&base);
    let (started_tx, started) = std::sync::mpsc::channel();
    let reading = {
        let ctx = ctx.clone();
        let started_tx = started_tx.clone();
        thread::spawn(move || {
            started_tx.send(()).unwrap();
            load_settings_in(&ctx, None).map(|_| ())
        })
    };
    let saving = {
        let changed = Settings {
            language: Some("en".to_string()),
            ..Settings::default()
        };
        thread::spawn(move || {
            started_tx.send(()).unwrap();
            save_settings_in(&ctx, &SeenPrefs::new(), &changed)
        })
    };
    // Both run before the pause: a pause alone proves nothing about a thread not yet started.
    for _ in 0..2 {
        started.recv_timeout(Duration::from_secs(30)).unwrap();
    }
    thread::sleep(Duration::from_millis(200));
    assert!(!reading.is_finished(), "read past the held lock");
    assert!(!saving.is_finished(), "wrote past the held lock");

    drop(held);
    reading.join().unwrap().unwrap();
    saving.join().unwrap().unwrap();
    assert_eq!(json_of(&base.join(PREFS_FILE))["language"], "en");
}

#[test]
fn write_json_atomic_replaces_the_file_whole_and_leaves_no_temp() {
    let scratch = Scratch::new("write-atomic");
    let path = scratch.0.join(PREFS_FILE);
    write_json_atomic(&path, &json!({"a": 1})).unwrap();
    // A reader that has the file open while it is replaced (the launcher reading a
    // workspace.json) neither stops the write nor sees half of it.
    let mut reader = File::open(&path).unwrap();

    write_json_atomic(&path, &json!({"a": 2})).unwrap();

    let mut seen = String::new();
    reader.read_to_string(&mut seen).unwrap();
    let seen: Value = serde_json::from_str(&seen).unwrap();
    assert!(seen == json!({"a": 1}) || seen == json!({"a": 2}), "{seen}");
    assert_eq!(json_of(&path), json!({"a": 2}));
    assert_eq!(names_in(&scratch.0), [PREFS_FILE]);
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        let mode = fs::metadata(&path).unwrap().permissions().mode() & 0o777;
        assert_eq!(mode, 0o600);
    }
}

#[test]
fn write_json_atomic_removes_only_the_stale_temps_of_the_same_file() {
    let scratch = Scratch::new("write-atomic-stale");
    let path = scratch.0.join(PREFS_FILE);
    let hour = Duration::from_secs(60 * 60);
    let now = SystemTime::now();
    let leave = |name: &str, modified: SystemTime| {
        let mut file = File::create(scratch.0.join(name)).unwrap();
        file.write_all(b"{torn").unwrap();
        file.set_modified(modified).unwrap();
    };
    // The numbers are above u32::MAX, so none is a PID: a fixture named after the test
    // process's PID would be the write's own temp file and gone after it.
    // What a process that ended between creating its temp and the rename left an hour ago.
    leave("prefs.json.4294967296.tmp", now - hour);
    // Another process writing prefs.json right now.
    leave("prefs.json.4294967297.tmp", now);
    // A clock that went back: in doubt, kept.
    leave("prefs.json.4294967298.tmp", now + hour);
    // Not a temp of a write of prefs.json.
    leave("other.json.4294967296.tmp", now - hour);
    leave("prefs.json.x4294967296.tmp", now - hour);
    // The fixed name the migration clears.
    leave("prefs.json.tmp", now - hour);

    write_json_atomic(&path, &json!({"a": 1})).unwrap();

    assert_eq!(json_of(&path), json!({"a": 1}));
    assert_eq!(
        names_in(&scratch.0),
        [
            "other.json.4294967296.tmp",
            PREFS_FILE,
            "prefs.json.4294967297.tmp",
            "prefs.json.4294967298.tmp",
            "prefs.json.tmp",
            "prefs.json.x4294967296.tmp",
        ]
    );
}
