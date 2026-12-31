// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

use std::ffi::OsString;
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::thread;
use std::time::{Duration, Instant};

use url::Url;

use super::{
    acquire, acquire_within, check_side, check_sign_in_once, context, is_open, metas, own_url,
    same_server, shown_url, sign_in_url, startup, sync_url, AppContext, AppError, Held,
    InstanceLock, Meta, Mode, Plan, Registry, RegistryEntry, Side, Workspace, WorkspaceId,
    ACQUIRE_TIMEOUT, EXIT_FAILED, EXIT_TAKEN, EXIT_UNKNOWN, LAUNCHER_TITLE, META_FILE, PALETTE,
    REGISTRY_FILE, USAGE,
};
use crate::keyring_store::NoKeyring;
use crate::models::SyncMode;

/// A directory of its own for one test case under the system temp dir, gone with the guard.
struct Scratch(PathBuf);

impl Scratch {
    fn new(case: &str) -> Self {
        let dir = std::env::temp_dir().join(format!("ah-workspace-{case}-{}", std::process::id()));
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

/// Short enough for a test that expects the lock to stay taken.
const BRIEF: Duration = Duration::from_millis(100);

#[cfg(unix)]
fn assert_private(path: &Path) {
    use std::os::unix::fs::PermissionsExt;
    let mode = fs::metadata(path).unwrap().permissions().mode() & 0o777;
    assert_eq!(mode, 0o600, "{}", path.display());
}

#[cfg(not(unix))]
fn assert_private(_path: &Path) {}

/// The names in `dir`, sorted.
fn names_in(dir: &Path) -> Vec<String> {
    let mut names: Vec<String> = fs::read_dir(dir)
        .unwrap()
        .map(|entry| entry.unwrap().file_name().to_string_lossy().into_owned())
        .collect();
    names.sort();
    names
}

fn parse(args: &[&str]) -> Result<Mode, AppError> {
    Mode::from_args(args.iter().map(OsString::from))
}

fn id(id: &str) -> WorkspaceId {
    WorkspaceId::parse(id).unwrap()
}

fn workspace(id_: &str, name: &str, legacy_keys: bool) -> Workspace {
    Workspace {
        id: id(id_),
        name: name.to_string(),
        legacy_keys,
    }
}

/// `workspace` as a start holds it: with the lock in its data dir in `base`.
fn held(base: &Path, workspace: Workspace) -> Held {
    let lock = workspace.lock_path(base);
    fs::create_dir_all(lock.parent().unwrap()).unwrap();
    Held {
        lock: Some(acquire(&lock).unwrap().expect("a fresh lock is free")),
        workspace,
    }
}

fn assert_usage_error(result: Result<Mode, AppError>, case: &str) {
    match result {
        Err(AppError::Validation(msg)) => {
            assert!(msg.contains(USAGE), "{case}: no usage line in {msg:?}")
        }
        other => panic!("{case}: expected a usage error, got {other:?}"),
    }
}

#[test]
fn no_arguments_start_the_launcher() {
    assert_eq!(parse(&[]).unwrap(), Mode::Launcher);
}

#[test]
fn the_workspace_flag_starts_that_workspace() {
    assert_eq!(
        parse(&["--workspace", "standard"]).unwrap(),
        Mode::Workspace(id("standard"))
    );
    assert_eq!(
        parse(&["--workspace", "w-0a1b2c3d"]).unwrap(),
        Mode::Workspace(id("w-0a1b2c3d"))
    );
}

#[test]
fn the_purge_flag_in_either_order_purges_the_workspace() {
    assert_eq!(
        parse(&["--workspace", "w-0a1b2c3d", "--purge"]).unwrap(),
        Mode::Purge(id("w-0a1b2c3d"))
    );
    assert_eq!(
        parse(&["--purge", "--workspace", "w-0a1b2c3d"]).unwrap(),
        Mode::Purge(id("w-0a1b2c3d"))
    );
}

#[test]
fn an_id_of_32_characters_is_the_longest() {
    let longest = "a".repeat(32);
    assert_eq!(
        parse(&["--workspace", &longest]).unwrap(),
        Mode::Workspace(id(&longest))
    );
    assert_usage_error(parse(&["--workspace", &"a".repeat(33)]), "33 characters");
}

#[test]
fn bad_ids_are_usage_errors() {
    for bad in [
        "", "../x", "a/b", "Standard", "STANDARD", "über", "a b", "a_b", "a.b", "a|b", "\u{0}",
    ] {
        assert_usage_error(parse(&["--workspace", bad]), &format!("id {bad:?}"));
    }
}

#[test]
fn missing_ids_and_unknown_arguments_are_usage_errors() {
    for bad in [
        &["--workspace"][..],
        &["--purge"],
        &["--workspace", "a", "--workspace", "b"],
        &["--workspace", "a", "--purge", "--purge"],
        &["--workspace=a"],
        &["--verbose"],
        &["-w", "a"],
        &["standard"],
        &["--workspace", "a", "extra"],
    ] {
        assert_usage_error(parse(bad), &format!("{bad:?}"));
    }
}

#[cfg(unix)]
#[test]
fn an_id_that_is_no_utf8_is_a_usage_error() {
    use std::os::unix::ffi::OsStringExt;
    let args = [
        OsString::from("--workspace"),
        OsString::from_vec(vec![b'a', 0xff]),
    ];
    assert_usage_error(Mode::from_args(args), "non-UTF-8 id");
}

#[test]
fn the_paths_lie_in_the_workspace_dir() {
    let ws = workspace("w-0a1b2c3d", "Kunde A", false);
    let base = Path::new("/data");
    let dir = base.join("workspaces").join("w-0a1b2c3d");
    assert_eq!(ws.data_dir(base), dir);
    assert_eq!(ws.run_dir(base), dir.join("run"));
    assert_eq!(ws.lock_path(base), dir.join("instance.lock"));
}

#[test]
fn legacy_keys_carry_no_prefix() {
    assert_eq!(workspace("standard", "Standard", true).keyring_prefix(), "");
}

#[test]
fn new_keys_carry_the_workspace_id() {
    let expected = if cfg!(windows) {
        "com.admincave.adminhelper/ws:w-0a1b2c3d|"
    } else {
        "ws:w-0a1b2c3d|"
    };
    assert_eq!(
        workspace("w-0a1b2c3d", "Kunde A", false).keyring_prefix(),
        expected
    );
    // The separator ends the id: no key of workspace "ab" starts with the prefix of "a".
    let key_of_ab = format!(
        "{}enroll|key",
        workspace("ab", "AB", false).keyring_prefix()
    );
    assert!(!key_of_ab.starts_with(&workspace("a", "A", false).keyring_prefix()));
}

#[test]
fn the_window_title_names_the_workspace() {
    assert_eq!(
        workspace("w-0a1b2c3d", "Kunde A", false).window_title(),
        "Kunde A — AdminHelper"
    );
    assert_eq!(LAUNCHER_TITLE, "AdminHelper");
}

#[test]
fn the_log_name_names_the_workspace() {
    assert_eq!(
        workspace("w-0a1b2c3d", "Kunde A", false).log_name(),
        "adminhelper-w-0a1b2c3d"
    );
    assert_eq!(Mode::Launcher.log_name(), "adminhelper");
    assert_eq!(
        Mode::Workspace(id("w-0a1b2c3d")).log_name(),
        "adminhelper-w-0a1b2c3d"
    );
    // The purge child writes its own workspace's log, never the launcher's.
    assert_eq!(
        Mode::Purge(id("w-0a1b2c3d")).log_name(),
        "adminhelper-w-0a1b2c3d"
    );
}

#[test]
fn the_lock_is_held_as_long_as_any_clone_of_the_context_lives() {
    let scratch = Scratch::new("context-lock");
    let ws = workspace("a", "A", false);
    let lock = ws.lock_path(&scratch.0);
    let ctx = AppContext::new(
        Some(held(&scratch.0, ws)),
        scratch.0.clone(),
        scratch.0.clone(),
        Arc::new(NoKeyring),
    );
    let clone = ctx.clone();
    drop(ctx);
    assert!(is_open(&lock).unwrap());
    drop(clone);
    assert!(!is_open(&lock).unwrap());
}

#[test]
fn a_second_acquire_finds_the_lock_taken_until_the_first_drops() {
    let scratch = Scratch::new("lock-twice");
    let path = workspace("a", "A", false).lock_path(&scratch.0);
    fs::create_dir_all(path.parent().unwrap()).unwrap();

    let first = acquire(&path).unwrap().expect("a fresh lock is free");
    assert_private(&path);
    let started = Instant::now();
    assert!(acquire(&path).unwrap().is_none(), "taken twice");
    assert!(
        started.elapsed() >= ACQUIRE_TIMEOUT,
        "gave up after {:?}",
        started.elapsed()
    );

    drop(first);
    // At once, not when Windows gets round to the closed handle.
    assert!(acquire_within(&path, Duration::ZERO).unwrap().is_some());
}

#[test]
fn acquire_never_creates_the_directory_of_a_workspace() {
    let scratch = Scratch::new("lock-nodir");
    let path = workspace("gone", "Gone", false).lock_path(&scratch.0);

    assert!(acquire(&path).is_err());
    assert!(!path.parent().unwrap().exists());
}

#[test]
fn is_open_answers_whether_the_lock_is_held_and_leaves_it_be() {
    let scratch = Scratch::new("lock-probe");
    let path = scratch.0.join("instance.lock");

    // A workspace that never ran has no lock file, and the probe leaves none behind.
    assert!(!is_open(&path).unwrap());
    assert!(!path.exists());
    assert!(!is_open(&scratch.0.join("missing").join("instance.lock")).unwrap());

    let held = acquire(&path).unwrap().unwrap();
    assert!(is_open(&path).unwrap());
    // The probe took nothing from the holder.
    assert!(acquire_within(&path, BRIEF).unwrap().is_none());

    drop(held);
    assert!(!is_open(&path).unwrap());
    // ... and holds nothing once it answered, not even until Windows gets round to its
    // closed handle.
    assert!(acquire_within(&path, Duration::ZERO).unwrap().is_some());
}

#[test]
fn acquire_outlasts_a_probe_that_holds_the_lock_as_it_starts() {
    let scratch = Scratch::new("lock-race");
    let path = scratch.0.join("instance.lock");
    // The picker probes just as the workspace process starts: the probe has the lock first.
    let probe = acquire(&path).unwrap().unwrap();

    let (started_tx, started) = std::sync::mpsc::channel();
    let starting = {
        let path = path.clone();
        thread::spawn(move || {
            started_tx.send(()).unwrap();
            acquire(&path)
        })
    };
    started.recv_timeout(Duration::from_secs(30)).unwrap();
    thread::sleep(Duration::from_millis(200));
    assert!(
        !starting.is_finished(),
        "acquire gave up on the probe's lock"
    );

    drop(probe);
    let held = starting.join().unwrap().unwrap();
    assert!(held.is_some(), "the starting process lost its lock");
    assert!(is_open(&path).unwrap());
}

fn registry() -> Registry {
    Registry {
        workspaces: vec![
            RegistryEntry { id: id("standard") },
            RegistryEntry {
                id: id("w-0a1b2c3d"),
            },
        ],
        last_used: Some(id("standard")),
        migrated_notice: true,
        unreadable_settings: Some("settings.json.unreadable-20261021T080000Z".to_string()),
    }
}

fn meta() -> Meta {
    Meta {
        kind: SyncMode::Server,
        name: "Kunde A".to_string(),
        color: PALETTE[1].to_string(),
        url: Some("https://ah.example.com".to_string()),
        interval_minutes: 5,
        allow_self_signed_certs: true,
        last_username: Some("admin".to_string()),
        legacy_keys: false,
        favorite_connections: Vec::new(),
        open_sessions: Vec::new(),
        snippets: None,
        probe_reachability: true,
    }
}

#[test]
fn the_registry_round_trips_under_its_wire_names() {
    let scratch = Scratch::new("registry");
    assert_eq!(Registry::load(&scratch.0).unwrap(), None, "no registry yet");

    registry().store(&scratch.0).unwrap();

    assert_eq!(Registry::load(&scratch.0).unwrap(), Some(registry()));
    let path = scratch.0.join(REGISTRY_FILE);
    let written: serde_json::Value = serde_json::from_slice(&fs::read(&path).unwrap()).unwrap();
    assert_eq!(
        written,
        serde_json::json!({
            "workspaces": [{"id": "standard"}, {"id": "w-0a1b2c3d"}],
            "lastUsed": "standard",
            "migratedNotice": true,
            "unreadableSettings": "settings.json.unreadable-20261021T080000Z",
        })
    );
    assert_eq!(names_in(&scratch.0), [REGISTRY_FILE]);
    assert_private(&path);
}

#[test]
fn the_meta_round_trips_under_its_wire_names() {
    let scratch = Scratch::new("meta");
    let dir = workspace("w-0a1b2c3d", "Kunde A", false).data_dir(&scratch.0);

    meta().store(&dir).unwrap();

    assert_eq!(Meta::load(&dir).unwrap(), meta());
    let local = Meta {
        kind: SyncMode::Local,
        url: None,
        last_username: None,
        legacy_keys: true,
        ..meta()
    };
    local.store(&dir).unwrap();
    assert_eq!(Meta::load(&dir).unwrap(), local);

    let path = dir.join(META_FILE);
    let written: serde_json::Value = serde_json::from_slice(&fs::read(&path).unwrap()).unwrap();
    assert_eq!(
        written,
        serde_json::json!({
            "kind": "local",
            "name": "Kunde A",
            "color": PALETTE[1],
            "url": null,
            "intervalMinutes": 5,
            "allowSelfSignedCerts": true,
            "lastUsername": null,
            "legacyKeys": true,
            "favoriteConnections": [],
            "openSessions": [],
            "snippets": null,
            "probeReachability": true,
            "schemaVersion": crate::storage::SCHEMA_VERSION,
        })
    );
    assert_eq!(names_in(&dir), [META_FILE]);
    assert_private(&path);
}

#[test]
fn a_broken_registry_is_an_error_and_stays_as_it_is() {
    let scratch = Scratch::new("registry-broken");
    let path = scratch.0.join(REGISTRY_FILE);
    for broken in [
        "{not json",
        "",
        r#"{"workspaces": [{"id": "../x"}], "lastUsed": null, "migratedNotice": false}"#,
        r#"{"workspaces": [{"id": "a"}], "lastUsed": "Standard", "migratedNotice": false}"#,
        r#"{"workspaces": [{"name": "a"}], "lastUsed": null, "migratedNotice": false}"#,
        r#"{"lastUsed": null, "migratedNotice": false}"#,
    ] {
        fs::write(&path, broken).unwrap();
        assert!(Registry::load(&scratch.0).is_err(), "{broken:?} loaded");
        assert_eq!(fs::read_to_string(&path).unwrap(), broken);
    }
}

#[test]
fn a_missing_or_broken_meta_is_an_error() {
    let scratch = Scratch::new("meta-broken");
    assert!(Meta::load(&scratch.0).is_err(), "no workspace.json");

    let mut cloud = serde_json::to_value(meta()).unwrap();
    cloud["kind"] = "cloud".into();
    let mut nameless = serde_json::to_value(meta()).unwrap();
    nameless.as_object_mut().unwrap().remove("name");
    for broken in [
        "{not json".to_string(),
        cloud.to_string(),
        nameless.to_string(),
    ] {
        fs::write(scratch.0.join(META_FILE), &broken).unwrap();
        assert!(Meta::load(&scratch.0).is_err(), "{broken:?} loaded");
    }
}

#[test]
fn the_palette_holds_distinct_css_hex_colours() {
    assert!(PALETTE.len() >= 6);
    for (i, colour) in PALETTE.iter().enumerate() {
        let hex = colour
            .strip_prefix('#')
            .unwrap_or_else(|| panic!("{colour}"));
        assert!(
            hex.len() == 6 && hex.bytes().all(|b| b"0123456789abcdef".contains(&b)),
            "{colour}"
        );
        assert!(!PALETTE[..i].contains(colour), "{colour} twice");
    }
}

#[test]
fn the_context_is_the_launcher_or_the_workspace_of_this_process_under_its_wire_names() {
    let scratch = Scratch::new("context");
    let ws = workspace("w-0a1b2c3d", "Kunde A", false);
    meta().store(&ws.data_dir(&scratch.0)).unwrap();

    let launcher = context(&AppContext::for_test(&scratch.0, None)).unwrap();
    assert_eq!(
        serde_json::to_value(launcher).unwrap(),
        serde_json::json!({ "launcher": true, "workspace": null })
    );

    let ctx = AppContext::for_test(&scratch.0, Some(ws.clone()));
    let own = context(&ctx).unwrap();
    assert_eq!(
        serde_json::to_value(own).unwrap(),
        serde_json::json!({
            "launcher": false,
            "workspace": {
                "id": "w-0a1b2c3d",
                "name": "Kunde A",
                "color": PALETTE[1],
                "kind": "server",
                "url": "https://ah.example.com",
                "host": "ah.example.com",
                "open": true,
            },
        })
    );

    // A workspace without a URL has neither a URL nor a host.
    let local = Meta {
        kind: SyncMode::Local,
        url: None,
        ..meta()
    };
    local.store(&ws.data_dir(&scratch.0)).unwrap();
    let own = context(&ctx).unwrap().workspace.expect("a workspace");
    assert_eq!(own.url, None);
    assert_eq!(own.host, None);
    assert_eq!(own.kind, SyncMode::Local);
}

#[test]
fn the_info_names_the_workspace_url_with_the_user_masked_and_otherwise_as_kept() {
    let info = |url: Option<&str>| {
        Meta {
            url: url.map(String::from),
            ..meta()
        }
        .info(id("w-0a1b2c3d"), false)
    };

    // Without a user, a query and a fragment, the URL as kept, however it is spelled.
    for kept in [
        "https://ah.example.com",
        "https://AH.example.com:8443/base/",
        "https://sync.example.com/connections.json",
    ] {
        assert_eq!(info(Some(kept)).url.as_deref(), Some(kept));
    }

    // A user, a password or both are one `***@`, the parser spells the rest; the host stays.
    for (kept, shown, host) in [
        (
            "https://admin:secret@ah.example.com",
            "https://***@ah.example.com/",
            "ah.example.com",
        ),
        (
            "https://admin@ah.example.com:8443/base",
            "https://***@ah.example.com:8443/base",
            "ah.example.com",
        ),
        (
            "https://:secret@ah.example.com/x",
            "https://***@ah.example.com/x",
            "ah.example.com",
        ),
        (
            "https://user:pw@sync.example.com/connections.json?a=b",
            "https://***@sync.example.com/connections.json?a=***",
            "sync.example.com",
        ),
    ] {
        let info = info(Some(kept));
        assert_eq!(info.url.as_deref(), Some(shown), "{kept}");
        assert_eq!(info.host.as_deref(), Some(host), "{kept}");
    }

    // No URL is none, and so is one that does not parse: nothing of it reaches the webview.
    assert_eq!(info(None).url, None);
    let unparsed = info(Some("https://admin:secret@ah example.com"));
    assert_eq!(unparsed.url, None);
    assert_eq!(unparsed.host, None);
}

#[test]
fn the_shown_workspace_url_masks_the_query_values_and_the_fragment_and_stays_so() {
    for (kept, shown) in [
        // Each value of the query, a key twice as well; the keys stay, in the parser's
        // spelling.
        (
            "https://sync.example.com/c.json?token=abc&user=me&token=def&a%20b=x%26y",
            "https://sync.example.com/c.json?token=***&user=***&token=***&a+b=***",
        ),
        // A part without a value may be the token itself; one with an empty value goes too.
        (
            "https://sync.example.com/c.json?s3cr3t&token=&a=1",
            "https://sync.example.com/c.json?***&***&a=***",
        ),
        // The fragment, whatever it holds.
        (
            "https://ah.example.com/#access_token=abc",
            "https://ah.example.com/#***",
        ),
        (
            "https://ah.example.com/app#/route?x=1",
            "https://ah.example.com/app#***",
        ),
        // A user and a password, the query and the fragment at once.
        (
            "https://admin:secret@sync.example.com:8443/c.json?token=abc#frag",
            "https://***@sync.example.com:8443/c.json?token=***#***",
        ),
        (
            "https://admin@AH.example.com/?k=v",
            "https://***@ah.example.com/?k=***",
        ),
        // An empty query and an empty fragment hide nothing: as kept.
        ("https://ah.example.com/?#", "https://ah.example.com/?#"),
    ] {
        assert_eq!(shown_url(kept).as_deref(), Some(shown), "{kept}");
        // Masking what it shows changes nothing: the launcher tells an unchanged URL by it.
        assert_eq!(shown_url(shown).as_deref(), Some(shown), "{shown}");
    }

    assert_eq!(shown_url("https://ah example.com/?token=abc"), None);
}

#[test]
fn the_shown_workspace_url_masks_the_user_and_the_password_as_one_and_stays_so() {
    for (kept, shown, gone) in [
        // A user and a password, a user alone, a password alone: one `***@`.
        (
            "https://admin:secret@ah.example.com/base",
            "https://***@ah.example.com/base",
            &["admin", "secret"][..],
        ),
        (
            "https://admin@ah.example.com/base",
            "https://***@ah.example.com/base",
            &["admin"][..],
        ),
        (
            "https://:secret@ah.example.com/base",
            "https://***@ah.example.com/base",
            &["secret"][..],
        ),
        // Percent-encoded as kept, or by the parser: neither spelling is left.
        (
            "https://ad%40min:se%3Acr%C3%A9t@ah.example.com",
            "https://***@ah.example.com/",
            &["ad%40min", "ad@min", "se%3Acr%C3%A9t", "se:crét", "%"][..],
        ),
        (
            "https://ad min:sé@ah.example.com",
            "https://***@ah.example.com/",
            &["ad min", "ad%20min", "sé", "s%C3%A9", "%"][..],
        ),
        // An `@` in the user: the last one ends the user info, all of it goes.
        (
            "https://admin@corp:secret@ah.example.com/",
            "https://***@ah.example.com/",
            &["admin", "corp", "secret", "%40"][..],
        ),
        // A user masked before keeps the mask, a password goes; the port and the host stay.
        (
            "https://***:secret@[::1]:8443/",
            "https://***@[::1]:8443/",
            &["secret"][..],
        ),
    ] {
        let masked = shown_url(kept).unwrap_or_else(|| panic!("{kept} does not parse"));
        assert_eq!(masked, shown, "{kept}");
        for part in gone {
            assert!(!masked.contains(part), "{part} of {kept} in {masked}");
        }
        let parsed = Url::parse(&masked).unwrap();
        assert_eq!(
            (parsed.username(), parsed.password()),
            ("***", None),
            "{masked}"
        );
        // Masking what it shows changes nothing: the launcher tells an unchanged URL by it.
        assert_eq!(shown_url(shown).as_deref(), Some(shown), "{shown}");
    }
}

#[test]
fn the_context_of_a_workspace_whose_workspace_json_does_not_load_is_an_error() {
    let scratch = Scratch::new("context-broken");
    let ws = workspace("w-0a1b2c3d", "Kunde A", false);
    let dir = ws.data_dir(&scratch.0);
    fs::create_dir_all(&dir).unwrap();
    fs::write(dir.join(META_FILE), "{not json").unwrap();
    assert!(context(&AppContext::for_test(&scratch.0, Some(ws))).is_err());
}

#[test]
fn a_command_runs_only_in_the_process_it_is_for() {
    let ws = workspace("w-0a1b2c3d", "Kunde A", false);
    assert!(check_side(Side::Launcher, None).is_ok());
    assert!(check_side(Side::Workspace, Some(&ws)).is_ok());

    let in_a_workspace = check_side(Side::Launcher, Some(&ws)).unwrap_err();
    assert!(
        matches!(&in_a_workspace, AppError::Validation(msg)
            if msg.contains("only the launcher") && msg.contains("w-0a1b2c3d")),
        "{in_a_workspace:?}"
    );
    let in_the_launcher = check_side(Side::Workspace, None).unwrap_err();
    assert!(
        matches!(&in_the_launcher, AppError::Validation(msg)
            if msg.contains("only the process of a workspace")),
        "{in_the_launcher:?}"
    );
}

// ── Where a workspace signs in, and that a user of a server signs in in one workspace ──

/// [`meta`] as a server workspace with `url`.
fn server(url: Option<&str>) -> Meta {
    Meta {
        kind: SyncMode::Server,
        url: url.map(String::from),
        ..meta()
    }
}

/// The workspace `id_` named `name` at the server `url`, last signed in as `user`.
fn signed_in(id_: &str, name: &str, url: &str, user: &str) -> (WorkspaceId, Meta) {
    let meta = Meta {
        name: name.to_string(),
        last_username: Some(user.to_string()),
        ..server(Some(url))
    };
    (id(id_), meta)
}

fn assert_refused<T: std::fmt::Debug>(result: Result<T, AppError>, says: &str, case: &str) {
    assert!(
        matches!(&result, Err(AppError::Validation(msg)) if msg.contains(says)),
        "{case}: {result:?}"
    );
}

#[test]
fn login_binding_takes_the_url_of_the_workspace_and_refuses_another_server() {
    let kept = server(Some("https://ah.example.com"));
    // The server of the workspace, however the URL names it: the sign-in goes to the URL of
    // the workspace.
    for same in [
        "https://ah.example.com",
        " https://ah.example.com/ ",
        "https://AH.example.com:443",
        "https://ah.example.com/somewhere",
    ] {
        assert_eq!(
            sign_in_url(&kept, same).unwrap(),
            "https://ah.example.com",
            "{same:?}"
        );
    }
    for other in [
        "https://other.example.com",
        "https://ah.example.com:8443",
        "http://ah.example.com",
        "https://ah.example.com.other.example",
        "https://user@other.example.com",
        "ah.example.com",
        "",
    ] {
        assert_refused(
            sign_in_url(&kept, other),
            "this workspace belongs to the server https://ah.example.com",
            other,
        );
    }
    // A URL of the workspace that does not parse names no server to match.
    assert_refused(
        sign_in_url(&server(Some("not a url")), "not a url"),
        "this workspace belongs to the server",
        "unparsed",
    );
}

#[test]
fn login_binding_without_a_url_of_the_workspace_takes_the_one_sent() {
    assert_eq!(
        sign_in_url(&server(None), " https://ah.example.com/ ").unwrap(),
        "https://ah.example.com/"
    );
}

#[test]
fn login_binding_https_h_and_https_h_443_are_one_server() {
    assert_eq!(
        sign_in_url(&server(Some("https://H")), "https://h:443/").unwrap(),
        "https://H"
    );
    assert_eq!(
        sign_in_url(&server(Some("https://h:443/")), "https://H").unwrap(),
        "https://h:443/"
    );
    let other = signed_in("w-0000000a", "Kunde A", "https://H", "admin");
    assert_refused(
        check_sign_in_once(&id("w-0000000b"), "https://h:443/", "admin", &[other]),
        "\"Kunde A\"",
        "one server",
    );
}

#[test]
fn login_binding_only_a_server_workspace_signs_in_or_registers() {
    for kind in [SyncMode::Sync, SyncMode::Local] {
        for url in [Some("https://ah.example.com"), None] {
            let meta = Meta {
                kind: kind.clone(),
                url: url.map(String::from),
                ..meta()
            };
            assert_refused(
                sign_in_url(&meta, "https://ah.example.com"),
                "only a server workspace",
                &format!("{kind:?} {url:?}"),
            );
        }
    }
}

#[test]
fn login_binding_the_url_of_the_workspace_comes_trimmed_and_an_error_names_its_origin_only() {
    let kept = server(Some(
        " https://ops:geheim@AH.example.com:443/base?token=t1 ",
    ));
    assert_eq!(
        sign_in_url(&kept, "https://ah.example.com").unwrap(),
        "https://ops:geheim@AH.example.com:443/base?token=t1"
    );
    assert_eq!(
        sign_in_url(&kept, "https://other.example.com")
            .unwrap_err()
            .to_string(),
        "this workspace belongs to the server https://ah.example.com; another server is \
         another workspace"
    );
    // A URL of the workspace that does not parse, or names no server, names no server
    // either, nor itself.
    for broken in ["ops:geheim@not a url", "https://ops:geheim@", "geheim"] {
        let refused = sign_in_url(&server(Some(broken)), "https://ah.example.com")
            .unwrap_err()
            .to_string();
        assert!(
            refused.starts_with("this workspace belongs to the server its URL names;"),
            "{broken}: {refused}"
        );
        assert!(!refused.contains("geheim"), "{broken}: {refused}");
    }
}

#[test]
fn login_binding_the_window_of_a_workspace_means_the_server_it_keeps() {
    // A sync workspace keeps the server of its source.
    let sync = Meta {
        kind: SyncMode::Sync,
        url: Some("https://sync.example.com/connections.json".to_string()),
        ..meta()
    };
    assert_eq!(
        own_url(&sync, " https://SYNC.example.com:443/ ").unwrap(),
        "https://sync.example.com/connections.json"
    );
    assert_refused(
        own_url(&sync, "https://ah.example.com"),
        "this workspace belongs to the server https://sync.example.com;",
        "sync",
    );
    // Until it has one, the one sent.
    let fresh = Meta { url: None, ..sync };
    assert_eq!(
        own_url(&fresh, " https://ah.example.com ").unwrap(),
        "https://ah.example.com"
    );
    // A local workspace has no server to mean.
    for url in [Some("https://ah.example.com"), None] {
        let local = Meta {
            kind: SyncMode::Local,
            url: url.map(String::from),
            ..meta()
        };
        assert_refused(
            own_url(&local, "https://ah.example.com"),
            "a local workspace has no server",
            &format!("{url:?}"),
        );
    }
    // One server however a URL spells it; none for a URL that does not parse.
    assert!(same_server("https://H", "https://h:443/path?q"));
    assert!(same_server("http://127.0.0.1", "http://127.0.0.1:80/"));
    assert!(!same_server("https://h", "http://h"));
    assert!(!same_server("https://h", "https://h:8443"));
    assert!(!same_server("not a url", "not a url"));
}

// ── Where the sync of a workspace loads from ──

const SOURCE: &str = "https://sync.example/c.json?api_key=k1";

/// [`meta`] as a sync workspace with `url`.
fn sync_meta(url: Option<&str>) -> Meta {
    Meta {
        kind: SyncMode::Sync,
        url: url.map(String::from),
        ..meta()
    }
}

#[test]
fn sync_binding_a_sync_workspace_loads_the_source_it_keeps() {
    for sent in [SOURCE, " https://sync.example/c.json?api_key=k1\n"] {
        assert_eq!(
            sync_url(&sync_meta(Some(SOURCE)), sent).unwrap(),
            SOURCE,
            "{sent:?}"
        );
    }
    // The source as it keeps it, trimmed.
    assert_eq!(
        sync_url(
            &sync_meta(Some(" https://sync.example/c.json?api_key=k1 ")),
            SOURCE
        )
        .unwrap(),
        SOURCE
    );
}

#[test]
fn sync_binding_the_source_as_the_webview_got_it_loads_the_one_kept() {
    let shown = shown_url(SOURCE).unwrap();
    assert_ne!(shown, SOURCE);
    assert_eq!(sync_url(&sync_meta(Some(SOURCE)), &shown).unwrap(), SOURCE);
}

#[test]
fn sync_binding_another_source_is_refused_and_the_error_names_no_url() {
    for other in [
        "https://sync.example/d.json?api_key=k1",
        "https://sync.example/c.json?api_key=k2",
        "https://sync.example/c.json",
        "https://SYNC.example/c.json?api_key=k1",
        "https://sync.example:443/c.json?api_key=k1",
        "https://other.example/c.json?api_key=k1",
        "",
    ] {
        let refused = sync_url(&sync_meta(Some(SOURCE)), other).unwrap_err();
        assert!(
            matches!(&refused, AppError::Validation(msg)
                if msg == "this workspace syncs only from the sync URL it keeps"),
            "{other:?}: {refused:?}"
        );
    }
}

#[test]
fn sync_binding_a_sync_workspace_without_a_source_syncs_nothing() {
    assert_refused(
        sync_url(&sync_meta(None), SOURCE),
        "this sync workspace has no sync URL yet",
        "no source",
    );
}

#[test]
fn sync_binding_only_a_sync_workspace_syncs() {
    for kind in [SyncMode::Server, SyncMode::Local] {
        for url in [Some(SOURCE), Some("https://ah.example"), None] {
            let meta = Meta {
                kind: kind.clone(),
                url: url.map(String::from),
                ..meta()
            };
            assert_refused(
                sync_url(&meta, url.unwrap_or(SOURCE)),
                "only a sync workspace syncs",
                &format!("{kind:?} {url:?}"),
            );
        }
    }
}

#[test]
fn login_binding_refuses_the_same_user_at_the_same_server_in_another_workspace() {
    let own = id("w-0000000b");
    let url = "https://ah.example.com";
    let workspaces = [
        signed_in("w-0000000a", "Kunde A", "https://ah.example.com", "Admin"),
        signed_in("w-0000000b", "Kunde B", url, "ops-admin"),
    ];

    for user in ["admin", " ADMIN "] {
        assert_refused(
            check_sign_in_once(&own, url, user, &workspaces),
            "the workspace \"Kunde A\" signs in to this server as this user",
            user,
        );
    }
    // Another user of the same server, the one the workspace itself last signed in as too.
    check_sign_in_once(&own, url, "ops-admin", &workspaces).unwrap();
    check_sign_in_once(&own, url, "ops", &workspaces).unwrap();
    // The same user of another server.
    for other in [
        "https://other.example.com",
        "https://ah.example.com:8443",
        "http://localhost",
    ] {
        check_sign_in_once(&own, other, "admin", &workspaces).unwrap();
    }
    // The workspace that last signed in as that user signs in again.
    check_sign_in_once(&id("w-0000000a"), url, "admin", &workspaces).unwrap();
    // Nor does a workspace without a server count, nor one that never signed in.
    let sync = Meta {
        kind: SyncMode::Sync,
        ..signed_in("w-0000000c", "Sync", url, "admin").1
    };
    let never = Meta {
        last_username: None,
        ..server(Some(url))
    };
    let others = [(id("w-0000000c"), sync), (id("w-0000000d"), never)];
    check_sign_in_once(&own, url, "admin", &others).unwrap();
    // A URL that does not parse names no server to sign in to.
    assert!(check_sign_in_once(&own, "not a url", "admin", &others).is_err());
}

#[test]
fn login_binding_reads_every_workspace_that_opens() {
    let scratch = Scratch::new("metas");
    let base = &scratch.0;
    assert_refused(metas(base), "there is no workspaces.json", "no registry");

    let kept = signed_in("w-0000000a", "Kunde A", "https://ah.example.com", "admin");
    kept.1
        .store(&workspace("w-0000000a", "", false).data_dir(base))
        .unwrap();
    let broken = workspace("w-0000000b", "", false).data_dir(base);
    fs::create_dir_all(&broken).unwrap();
    fs::write(broken.join(META_FILE), r#"{"kind": "geheim"}"#).unwrap();
    Registry {
        workspaces: ["w-0000000a", "w-0000000b", "w-dir-gone"]
            .map(|ws| RegistryEntry { id: id(ws) })
            .into(),
        last_used: None,
        migrated_notice: false,
        unreadable_settings: None,
    }
    .store(base)
    .unwrap();

    assert_eq!(metas(base).unwrap(), [kept]);

    fs::write(
        base.join(REGISTRY_FILE),
        r#"{"workspaces": [{"id": "../geheim"}]}"#,
    )
    .unwrap();
    let refused = metas(base).unwrap_err().to_string();
    assert!(
        refused.starts_with("workspaces.json does not load"),
        "{refused}"
    );
    assert!(!refused.contains("geheim"), "{refused}");
}

#[test]
fn login_binding_a_workspace_json_that_does_not_load_names_the_file_and_no_value() {
    let scratch = Scratch::new("context-value");
    let ws = workspace("w-0a1b2c3d", "Kunde A", false);
    let dir = ws.data_dir(&scratch.0);
    fs::create_dir_all(&dir).unwrap();
    fs::write(dir.join(META_FILE), r#"{"kind": "geheim"}"#).unwrap();
    let ctx = AppContext::for_test(&scratch.0, Some(ws));

    let refused = context(&ctx).unwrap_err().to_string();
    assert!(
        refused.starts_with("the workspace.json of the workspace w-0a1b2c3d does not load")
            && refused.contains("line 1"),
        "{refused}"
    );
    assert!(!refused.contains("geheim"), "{refused}");
}

/// A `lock` for [`startup`] that must not be called: the start ends before the lock.
fn no_lock(path: &Path) -> Result<Option<InstanceLock>, AppError> {
    panic!("took the lock at {}", path.display())
}

fn standard() -> Workspace {
    workspace("standard", "Standard", true)
}

/// The code and line of a start that ends; a panic for one that does not.
fn exit_of(plan: Plan) -> (i32, String) {
    match plan {
        Plan::Exit { code, line } => (code, line),
        other => panic!("expected an exit, got {other:?}"),
    }
}

#[test]
fn startup_of_the_launcher_moves_the_data_and_opens_the_picker() {
    let scratch = Scratch::new("startup-launcher");

    let plan = startup(Mode::Launcher, &scratch.0, no_lock);

    assert!(matches!(plan, Plan::Launcher), "{plan:?}");
    assert_eq!(plan.log_name().as_deref(), Some("adminhelper"));
    let registry = Registry::load(&scratch.0)
        .unwrap()
        .expect("the migration ran");
    assert_eq!(registry.workspaces, [RegistryEntry { id: id("standard") }]);
}

#[test]
fn startup_of_a_known_workspace_holds_its_lock_before_it_names_it() {
    let scratch = Scratch::new("startup-known");
    let base = &scratch.0;
    let lock_path = standard().lock_path(base);
    let dir = standard().data_dir(base);

    // A first start straight into the workspace: the migration makes it.
    let mut asked = None;
    let plan = startup(Mode::Workspace(id("standard")), base, |path| {
        asked = Some(path.to_path_buf());
        let lock = acquire(path);
        // The picker renamed the workspace under its lock until just now: the start reads
        // the workspace once it holds the lock, so it finds the new name.
        let renamed = Meta {
            name: "Kunde A".to_string(),
            ..Meta::load(&dir).unwrap()
        };
        renamed.store(&dir).unwrap();
        lock
    });

    assert_eq!(asked.as_deref(), Some(lock_path.as_path()));
    let Plan::Workspace(held) = &plan else {
        panic!("expected the workspace, got {plan:?}");
    };
    assert_eq!(held.workspace, workspace("standard", "Kunde A", true));
    assert_eq!(held.workspace.window_title(), "Kunde A — AdminHelper");
    assert_eq!(plan.log_name().as_deref(), Some("adminhelper-standard"));
    assert!(is_open(&lock_path).unwrap(), "the plan holds the lock");
    drop(plan);
    assert!(!is_open(&lock_path).unwrap(), "gone with the plan");
}

#[test]
fn startup_of_a_purge_holds_its_workspace_too() {
    let scratch = Scratch::new("startup-purge");
    let base = &scratch.0;

    let plan = startup(Mode::Purge(id("standard")), base, acquire);

    let Plan::Purge(held, meta) = &plan else {
        panic!("expected the purge, got {plan:?}");
    };
    assert_eq!(held.workspace, standard());
    assert_eq!(
        meta.as_ref(),
        Some(&Meta::load(&standard().data_dir(base)).unwrap())
    );
    assert!(is_open(&standard().lock_path(base)).unwrap());
    assert_eq!(plan.log_name().as_deref(), Some("adminhelper-standard"));
}

#[test]
fn startup_of_a_purge_goes_by_the_id_when_the_workspace_json_does_not_load() {
    let scratch = Scratch::new("startup-purge-meta");
    let base = &scratch.0;
    startup(Mode::Launcher, base, no_lock);
    let made = workspace("w-0a1b2c3d", "", false);
    meta().store(&made.data_dir(base)).unwrap();
    let mut registry = Registry::load(base).unwrap().unwrap();
    registry.workspaces.push(RegistryEntry {
        id: made.id.clone(),
    });
    registry.store(base).unwrap();

    // Whether it keeps its keys without a prefix follows from its id: the migration made
    // `standard`, the launcher the other one.
    for expected in [workspace("standard", "", true), made] {
        let meta_path = expected.data_dir(base).join(META_FILE);
        let lock_path = expected.lock_path(base);
        for broken in [Some(r#"{"kind": "geheim"}"#), None] {
            let case = format!("{} {broken:?}", expected.id);
            match broken {
                Some(broken) => fs::write(&meta_path, broken).unwrap(),
                None => fs::remove_file(&meta_path).unwrap(),
            }

            let plan = startup(Mode::Purge(expected.id.clone()), base, acquire);

            let Plan::Purge(held, meta) = &plan else {
                panic!("{case}: expected the purge, got {plan:?}");
            };
            assert_eq!(meta, &None, "{case}");
            assert_eq!(held.workspace, expected, "{case}");
            assert!(is_open(&lock_path).unwrap(), "{case}");
            assert_eq!(plan.log_name(), Some(expected.log_name()), "{case}");
            drop(plan);
            assert!(!is_open(&lock_path).unwrap(), "{case}");
        }
    }
}

#[test]
fn startup_of_a_purge_goes_by_the_id_when_the_directory_is_gone() {
    let scratch = Scratch::new("startup-purge-nodir");
    let base = &scratch.0;
    startup(Mode::Launcher, base, no_lock);
    let mut registry = Registry::load(base).unwrap().unwrap();
    for gone in ["w-dir-gone", "server"] {
        registry.workspaces.push(RegistryEntry { id: id(gone) });
    }
    registry.store(base).unwrap();

    for expected in [
        workspace("w-dir-gone", "", false),
        workspace("server", "", true),
    ] {
        let plan = startup(Mode::Purge(expected.id.clone()), base, no_lock);

        let Plan::Purge(held, meta) = &plan else {
            panic!("expected the purge, got {plan:?}");
        };
        assert_eq!(meta, &None);
        assert_eq!(held.workspace, expected);
        // It holds no lock, so the log of the workspace is not its own.
        assert_eq!(plan.log_name(), None);
        assert!(!expected.data_dir(base).exists());
    }
}

#[test]
fn startup_of_an_unknown_workspace_ends_with_2_before_its_lock() {
    let scratch = Scratch::new("startup-unknown");
    let base = &scratch.0;
    startup(Mode::Launcher, base, no_lock);
    // Named by the registry without a directory, a directory the registry does not name.
    let mut registry = Registry::load(base).unwrap().unwrap();
    registry.workspaces.push(RegistryEntry {
        id: id("w-dir-gone"),
    });
    registry.store(base).unwrap();
    let unlisted = workspace("w-unlisted", "Unlisted", false).data_dir(base);
    meta().store(&unlisted).unwrap();

    for unknown in ["w-0a1b2c3d", "w-dir-gone", "w-unlisted"] {
        for mode in [Mode::Workspace(id(unknown)), Mode::Purge(id(unknown))] {
            if unknown == "w-dir-gone" && matches!(mode, Mode::Purge(_)) {
                // A purge needs no more than the registry entry
                // (`startup_of_a_purge_goes_by_the_id_when_the_directory_is_gone`).
                continue;
            }
            let case = format!("{mode:?}");
            let plan = startup(mode, base, no_lock);
            assert_eq!(plan.log_name(), None, "{case}");
            let (code, line) = exit_of(plan);
            assert_eq!(code, EXIT_UNKNOWN, "{case}");
            assert_eq!(line, format!("there is no workspace {unknown}"), "{case}");
        }
    }
    // A start never brings back the directory of a workspace.
    assert!(!workspace("w-dir-gone", "", false).data_dir(base).exists());
    assert!(!workspace("w-0a1b2c3d", "", false).data_dir(base).exists());
}

#[test]
fn startup_with_a_taken_lock_ends_with_3_and_writes_no_log_file() {
    let scratch = Scratch::new("startup-taken");
    let base = &scratch.0;
    let holder = startup(Mode::Workspace(id("standard")), base, acquire);
    assert!(matches!(holder, Plan::Workspace(_)), "{holder:?}");

    for mode in [Mode::Workspace(id("standard")), Mode::Purge(id("standard"))] {
        let case = format!("{mode:?}");
        let second = startup(mode, base, |path| acquire_within(path, BRIEF));
        // Not the holder's log, which the log plugin would open and may rotate: the line of
        // a process that does not start goes to stderr alone.
        assert_eq!(second.log_name(), None, "{case}");
        // No workspace held, so no context of it (`AppContext::new` takes a `Held`): what this
        // process would do in the data dir, emptying `run/` first of all, stays with the
        // holder.
        let (code, line) = exit_of(second);
        assert_eq!(code, EXIT_TAKEN, "{case}");
        assert_eq!(line, "the workspace standard is open in another process");
    }
    assert!(is_open(&standard().lock_path(base)).unwrap(), "still held");
    drop(holder);
}

#[test]
fn startup_after_a_failed_migration_starts_no_process() {
    let scratch = Scratch::new("startup-migration");
    let base = &scratch.0;
    // A file where the workspaces go stops the migration, before it sets aside the settings
    // that do not parse.
    let broken = r#"{"mode": "geheim"}"#;
    fs::write(base.join("workspaces"), "").unwrap();
    fs::write(base.join("settings.json"), broken).unwrap();

    for mode in [Mode::Launcher, Mode::Workspace(id("standard"))] {
        let case = format!("{mode:?}");
        let (code, line) = exit_of(startup(mode, base, no_lock));
        assert_eq!(code, EXIT_FAILED, "{case}");
        assert!(
            line.contains("workspaces is a symlink, a junction or a file"),
            "{line}"
        );
        assert_eq!(Registry::load(base).unwrap(), None, "{case}");
        assert_eq!(
            fs::read_to_string(base.join("settings.json")).unwrap(),
            broken,
            "{case}"
        );
    }
}

#[test]
fn startup_after_a_migration_that_set_the_settings_aside_opens_standard() {
    // Settings that do not parse end no start: the app started with them before R-0431.
    let scratch = Scratch::new("startup-set-aside");
    let base = &scratch.0;
    fs::write(base.join("settings.json"), r#"{"mode": "geheim"}"#).unwrap();

    let plan = startup(Mode::Launcher, base, no_lock);

    assert!(matches!(plan, Plan::Launcher), "{plan:?}");
    let registry = Registry::load(base).unwrap().expect("the migration ran");
    assert!(registry.unreadable_settings.is_some(), "{registry:?}");
    let plan = startup(Mode::Workspace(id("standard")), base, acquire);
    let Plan::Workspace(held) = &plan else {
        panic!("expected the workspace, got {plan:?}");
    };
    assert_eq!(held.workspace, standard());
    assert_eq!(
        Meta::load(&standard().data_dir(base)).unwrap().kind,
        SyncMode::Local
    );
}

#[test]
fn startup_with_a_workspace_json_that_does_not_load_ends_with_1() {
    let scratch = Scratch::new("startup-meta");
    let base = &scratch.0;
    startup(Mode::Launcher, base, no_lock);
    let dir = standard().data_dir(base);
    fs::write(dir.join(META_FILE), r#"{"kind": "geheim"}"#).unwrap();

    let (code, line) = exit_of(startup(Mode::Workspace(id("standard")), base, acquire));

    assert_eq!(code, EXIT_FAILED);
    assert!(
        line.starts_with("the workspace.json of the workspace standard"),
        "{line}"
    );
    assert!(!line.contains("geheim"), "{line}");
    assert!(!is_open(&standard().lock_path(base)).unwrap(), "given back");
}
