// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

use std::cell::RefCell;
use std::fs;
use std::io;
use std::path::{Path, PathBuf};
use std::process::ExitStatus;
use std::sync::atomic::{AtomicU32, Ordering};
use std::sync::Arc;
use std::time::{Duration, Instant};

use super::delete::{delete_within, purge_outcome, shares_identity, EXIT_LOCAL_ONLY};
use super::edit::{is_taken, new_id};
use super::spawn::open_within;
use super::{
    delete, drop_orphans, list, open, open_launcher, purge, purge_exit_code, save, Spawned, Spawner,
};
use crate::context::AppContext;
use crate::enrollment::{self, ResetOutcome};
use crate::error::AppError;
use crate::keyring_store::{self, MemoryKeyring, SecretStore};
use crate::models::{
    Connection, ConnectionKind, Settings, SyncMode, WorkspaceDraft, WorkspaceList,
};
use crate::password::load_password_keyring;
use crate::workspace::{
    self, acquire, is_open, server_origin, startup, InstanceLock, Meta, Registry, RegistryEntry,
    WorkspaceId, EXIT_FAILED, EXIT_TAKEN, EXIT_UNKNOWN, PALETTE, REGISTRY_FILE,
};

/// A directory of its own for one test case under the system temp dir, gone with the guard.
struct Scratch(PathBuf);

impl Scratch {
    fn new(case: &str) -> Self {
        let dir = std::env::temp_dir().join(format!("ah-launcher-{case}-{}", std::process::id()));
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

const PORT_MAP: &str = "port-registry.json";

fn id(id: &str) -> WorkspaceId {
    WorkspaceId::parse(id).unwrap()
}

/// The data dir of the workspace `id` in `base`, spelled out rather than taken from the code
/// under test.
fn dir_of(base: &Path, id: &str) -> PathBuf {
    base.join("workspaces").join(id)
}

fn lock_of(base: &Path, id: &str) -> PathBuf {
    dir_of(base, id).join("instance.lock")
}

/// A workspace as the migration or an earlier edit left it, with every field off the
/// defaults of a new one.
fn meta(kind: SyncMode, name: &str, url: Option<&str>) -> Meta {
    Meta {
        kind,
        name: name.to_string(),
        color: PALETTE[0].to_string(),
        url: url.map(String::from),
        interval_minutes: 7,
        allow_self_signed_certs: true,
        last_username: Some("admin".to_string()),
        legacy_keys: true,
        favorite_connections: Vec::new(),
        open_sessions: Vec::new(),
        snippets: None,
        probe_reachability: true,
    }
}

/// Lays out `base` as the migration and earlier launches left it: a data dir for each of
/// `workspaces`, the registry naming them in that order, the first one last used.
fn install(base: &Path, workspaces: &[(&str, Meta)], migrated_notice: bool) {
    for (ws, meta) in workspaces {
        meta.store(&dir_of(base, ws)).unwrap();
    }
    Registry {
        workspaces: workspaces
            .iter()
            .map(|(ws, _)| RegistryEntry { id: id(ws) })
            .collect(),
        last_used: workspaces.first().map(|(ws, _)| id(ws)),
        migrated_notice,
        unreadable_settings: None,
    }
    .store(base)
    .unwrap();
}

fn registry_of(base: &Path) -> Registry {
    Registry::load(base).unwrap().expect("a registry")
}

fn registry_bytes(base: &Path) -> Vec<u8> {
    fs::read(base.join(REGISTRY_FILE)).unwrap()
}

/// The names in `base/workspaces`, sorted; none if there is no such dir.
fn workspace_dirs(base: &Path) -> Vec<String> {
    let Ok(entries) = fs::read_dir(base.join("workspaces")) else {
        return Vec::new();
    };
    let mut names: Vec<String> = entries
        .map(|entry| entry.unwrap().file_name().to_string_lossy().into_owned())
        .collect();
    names.sort();
    names
}

/// A listed workspace as (id, name, colour, kind, host, open).
type Listed = (String, String, String, SyncMode, Option<String>, bool);

fn listed(list: &WorkspaceList) -> Vec<Listed> {
    list.workspaces
        .iter()
        .map(|ws| {
            (
                ws.id.to_string(),
                ws.name.clone(),
                ws.color.clone(),
                ws.kind.clone(),
                ws.host.clone(),
                ws.open,
            )
        })
        .collect()
}

fn row(id: &str, name: &str, kind: SyncMode, host: Option<&str>, open: bool) -> Listed {
    (
        id.to_string(),
        name.to_string(),
        PALETTE[0].to_string(),
        kind,
        host.map(String::from),
        open,
    )
}

fn draft(kind: SyncMode, name: &str, url: Option<&str>) -> WorkspaceDraft {
    WorkspaceDraft {
        id: None,
        kind,
        name: name.to_string(),
        color: PALETTE[3].to_string(),
        url: url.map(String::from),
    }
}

fn assert_new_id(id: &WorkspaceId) {
    let id = id.to_string();
    let hex = id.strip_prefix("w-").unwrap_or_else(|| panic!("{id}"));
    assert!(
        hex.len() == 8 && hex.bytes().all(|b| b"0123456789abcdef".contains(&b)),
        "{id}"
    );
}

#[cfg(unix)]
fn assert_private_dir(path: &Path) {
    use std::os::unix::fs::PermissionsExt;
    let mode = fs::metadata(path).unwrap().permissions().mode() & 0o777;
    assert_eq!(mode, 0o700, "{}", path.display());
}

#[cfg(not(unix))]
fn assert_private_dir(_path: &Path) {}

fn assert_validation_error<T: std::fmt::Debug>(result: Result<T, AppError>, case: &str) {
    assert!(
        matches!(result, Err(AppError::Validation(_))),
        "{case}: {result:?}"
    );
}

#[test]
fn list_names_each_workspace_and_whether_it_is_open() {
    let scratch = Scratch::new("list");
    let base = &scratch.0;
    install(
        base,
        &[
            (
                "standard",
                meta(
                    SyncMode::Server,
                    "Standard",
                    Some("https://AH.example.com:8443/x"),
                ),
            ),
            ("lokal", meta(SyncMode::Local, "Lokal", None)),
            (
                "sync",
                meta(
                    SyncMode::Sync,
                    "Sync",
                    Some("https://sync.example.com/c.json"),
                ),
            ),
            ("server", meta(SyncMode::Server, "Server", None)),
        ],
        false,
    );
    let held = acquire(&lock_of(base, "sync")).unwrap().unwrap();

    let listing = list(base).unwrap();

    assert_eq!(
        listed(&listing),
        [
            row(
                "standard",
                "Standard",
                SyncMode::Server,
                Some("ah.example.com"),
                false
            ),
            row("lokal", "Lokal", SyncMode::Local, None, false),
            row(
                "sync",
                "Sync",
                SyncMode::Sync,
                Some("sync.example.com"),
                true
            ),
            row("server", "Server", SyncMode::Server, None, false),
        ]
    );
    assert_eq!(listing.last_used, Some(id("standard")));
    assert!(!listing.migrated_notice);
    // The probe took nothing from the holder.
    assert!(is_open(&lock_of(base, "sync")).unwrap());

    drop(held);
    assert!(listed(&list(base).unwrap()).iter().all(|ws| !ws.5));
}

#[test]
fn list_gives_the_migration_note_exactly_once() {
    let scratch = Scratch::new("notice");
    let base = &scratch.0;
    install(
        base,
        &[("standard", meta(SyncMode::Local, "Standard", None))],
        true,
    );
    let before = registry_of(base);

    assert!(list(base).unwrap().migrated_notice);
    assert!(!list(base).unwrap().migrated_notice);
    assert_eq!(
        registry_of(base),
        Registry {
            migrated_notice: false,
            ..before
        }
    );
    // With no note due, a listing writes nothing.
    let quiet = registry_bytes(base);
    assert!(!list(base).unwrap().migrated_notice);
    assert_eq!(registry_bytes(base), quiet);
}

#[test]
fn list_names_the_settings_the_migration_set_aside_exactly_once() {
    let scratch = Scratch::new("set-aside");
    let base = &scratch.0;
    fs::write(base.join("settings.json"), "{torn").unwrap();
    crate::migration::migrate(base).unwrap();
    let before = registry_of(base);
    let name = before.unreadable_settings.clone().expect("a name");
    // The name alone, in the app data dir, with the UTC time of the run.
    let stamp = name
        .strip_prefix("settings.json.unreadable-")
        .expect("the name of the settings");
    assert!(
        chrono::NaiveDateTime::parse_from_str(stamp, "%Y%m%dT%H%M%SZ").is_ok(),
        "{name}"
    );
    assert_eq!(fs::read_to_string(base.join(&name)).unwrap(), "{torn");

    let listing = list(base).unwrap();

    assert_eq!(listing.unreadable_settings.as_deref(), Some(name.as_str()));
    assert!(listing.migrated_notice);
    let wire = serde_json::to_value(&listing).unwrap();
    assert_eq!(wire["unreadableSettings"], serde_json::json!(name));
    assert_eq!(list(base).unwrap().unreadable_settings, None);
    assert_eq!(
        registry_of(base),
        Registry {
            migrated_notice: false,
            unreadable_settings: None,
            ..before
        }
    );
}

#[test]
fn list_leaves_out_a_registry_entry_without_a_directory() {
    let scratch = Scratch::new("no-dir");
    let base = &scratch.0;
    install(
        base,
        &[("standard", meta(SyncMode::Local, "Standard", None))],
        false,
    );
    Registry {
        workspaces: vec![
            RegistryEntry { id: id("gone") },
            RegistryEntry { id: id("standard") },
        ],
        last_used: Some(id("gone")),
        migrated_notice: false,
        unreadable_settings: None,
    }
    .store(base)
    .unwrap();

    let listing = list(base).unwrap();

    assert_eq!(
        listed(&listing),
        [row("standard", "Standard", SyncMode::Local, None, false)]
    );
    assert_eq!(
        listing.last_used, None,
        "the picker selects no workspace it lacks"
    );
    assert!(!dir_of(base, "gone").exists());
}

#[test]
fn list_leaves_out_a_workspace_whose_meta_does_not_load_and_keeps_it_otherwise() {
    let scratch = Scratch::new("broken-meta");
    let base = &scratch.0;
    install(
        base,
        &[
            ("broken", meta(SyncMode::Server, "Broken", None)),
            ("standard", meta(SyncMode::Local, "Standard", None)),
            ("bare", meta(SyncMode::Local, "Bare", None)),
        ],
        false,
    );
    let broken_meta = dir_of(base, "broken").join("workspace.json");
    fs::write(&broken_meta, "{not json").unwrap();
    fs::remove_file(dir_of(base, "bare").join("workspace.json")).unwrap();
    let registry = registry_bytes(base);

    let listing = list(base).unwrap();

    assert_eq!(
        listed(&listing),
        [row("standard", "Standard", SyncMode::Local, None, false)]
    );
    assert_eq!(
        listing.last_used, None,
        "the last used one is the broken one"
    );
    assert_eq!(registry_bytes(base), registry);

    // Left out of the list, it is still a workspace: its id stays taken, its ports stay, and
    // an edit fails without writing.
    for ws in ["broken", "bare"] {
        assert!(is_taken(base, &registry_of(base), &id(ws)).unwrap(), "{ws}");
        let mut edit = draft(SyncMode::Local, "Kunde A", None);
        edit.id = Some(id(ws));
        assert!(
            save(&AppContext::for_test(base, None), &edit).is_err(),
            "{ws}"
        );
    }
    assert_eq!(fs::read_to_string(&broken_meta).unwrap(), "{not json");
    assert!(!dir_of(base, "bare").join("workspace.json").exists());
    write_port_map(
        base,
        &[
            ("standard", "ssh", 6000),
            ("broken", "ssh", 23000),
            ("bare", "rdp", 23001),
        ],
    );
    drop_orphans(base).unwrap();
    assert_eq!(port_owners(base), ["standard", "broken", "bare"]);
    assert_eq!(registry_bytes(base), registry);
}

#[test]
fn save_makes_a_workspace_of_each_kind() {
    let scratch = Scratch::new("create");
    let base = &scratch.0;
    install(
        base,
        &[("standard", meta(SyncMode::Local, "Standard", None))],
        true,
    );
    let defaults = Settings::default();
    for (kind, url, kept, host) in [
        (
            SyncMode::Server,
            Some(" https://ah.example.com "),
            Some("https://ah.example.com"),
            Some("ah.example.com"),
        ),
        (
            SyncMode::Server,
            Some("http://127.0.0.1:8000"),
            Some("http://127.0.0.1:8000"),
            Some("127.0.0.1"),
        ),
        (SyncMode::Server, None, None, None),
        (
            SyncMode::Sync,
            Some("https://sync.example.com/c.json"),
            Some("https://sync.example.com/c.json"),
            Some("sync.example.com"),
        ),
        (SyncMode::Sync, Some("  "), None, None),
        (SyncMode::Local, None, None, None),
    ] {
        let case = format!("{kind:?} {url:?}");
        let before = registry_of(base);

        let made = save(
            &AppContext::for_test(base, None),
            &draft(kind.clone(), "  Kunde A  ", url),
        )
        .unwrap();

        assert_new_id(&made);
        let dir = dir_of(base, &made.to_string());
        assert_eq!(
            Meta::load(&dir).unwrap(),
            Meta {
                kind: kind.clone(),
                name: "Kunde A".to_string(),
                color: PALETTE[3].to_string(),
                url: kept.map(String::from),
                interval_minutes: defaults.interval_minutes,
                allow_self_signed_certs: defaults.allow_self_signed_certs,
                last_username: None,
                legacy_keys: false,
                favorite_connections: Vec::new(),
                open_sessions: Vec::new(),
                snippets: None,
                probe_reachability: true,
            },
            "{case}"
        );
        assert_private_dir(&dir);
        // Appended, and nothing else in the registry changed.
        let mut expected = before.clone();
        expected.workspaces.push(RegistryEntry { id: made.clone() });
        assert_eq!(registry_of(base), expected, "{case}");
        assert!(
            workspace_dirs(base)
                .iter()
                .all(|name| !name.ends_with(".partial")),
            "{case}: {:?}",
            workspace_dirs(base)
        );
        let listing = list(base).unwrap();
        let new = listing
            .workspaces
            .iter()
            .find(|ws| ws.id == made)
            .unwrap_or_else(|| panic!("{case}: not listed"));
        assert_eq!(new.host.as_deref(), host, "{case}");
        assert!(!new.open, "{case}");
    }
}

/// Gives `path` the Unix `mode` until it drops, then 0700 again.
#[cfg(unix)]
struct Mode<'a>(&'a Path);

#[cfg(unix)]
impl<'a> Mode<'a> {
    fn set(path: &'a Path, mode: u32) -> Self {
        use std::os::unix::fs::PermissionsExt;
        fs::set_permissions(path, fs::Permissions::from_mode(mode)).unwrap();
        Self(path)
    }
}

#[cfg(unix)]
impl Drop for Mode<'_> {
    fn drop(&mut self) {
        use std::os::unix::fs::PermissionsExt;
        let _ = fs::set_permissions(self.0, fs::Permissions::from_mode(0o700));
    }
}

#[cfg(unix)]
#[test]
fn save_takes_back_a_new_workspace_the_registry_does_not_take() {
    let scratch = Scratch::new("create-undo");
    let base = &scratch.0;
    install(
        base,
        &[("standard", meta(SyncMode::Local, "Standard", None))],
        false,
    );
    let registry = registry_bytes(base);
    let dirs = workspace_dirs(base);
    // The app data dir turns read-only, `workspaces/` stays writable: the workspace is built
    // and named, then the registry cannot be written.
    let _read_only = Mode::set(base, 0o500);
    assert!(
        fs::write(base.join("probe"), b"").is_err(),
        "{} stays writable: this test needs a user bound by file modes (not root)",
        base.display()
    );

    assert!(save(
        &AppContext::for_test(base, None),
        &draft(SyncMode::Local, "Kunde A", None)
    )
    .is_err());

    assert_eq!(workspace_dirs(base), dirs);
    assert_eq!(registry_bytes(base), registry);
}

#[test]
fn save_refuses_what_a_workspace_cannot_take_and_changes_nothing() {
    let scratch = Scratch::new("invalid");
    let base = &scratch.0;
    install(
        base,
        &[("standard", meta(SyncMode::Local, "Standard", None))],
        false,
    );
    let registry = registry_bytes(base);
    let dirs = workspace_dirs(base);
    let longest = "ä".repeat(40);
    let too_long = "a".repeat(41);
    let mut cases = Vec::new();
    for name in [
        "",
        "   ",
        too_long.as_str(),
        "Kun\nde",
        "Kunde\u{7}",
        "\u{0}",
        "\tKunde",
    ] {
        cases.push((format!("name {name:?}"), draft(SyncMode::Local, name, None)));
    }
    for color in ["", "blue", "#000000", "#3B82F6", " #3b82f6"] {
        let mut bad = draft(SyncMode::Local, "Kunde A", None);
        bad.color = color.to_string();
        cases.push((format!("colour {color:?}"), bad));
    }
    for (kind, url) in [
        (SyncMode::Server, "http://ah.example.com"),
        (SyncMode::Server, "ftp://ah.example.com"),
        (SyncMode::Server, "ah.example.com"),
        (SyncMode::Sync, "http://sync.example.com/c.json"),
        (SyncMode::Sync, "http://127.0.0.1/c.json"),
        (SyncMode::Sync, "not a url"),
        (SyncMode::Local, "https://ah.example.com"),
    ] {
        cases.push((
            format!("{kind:?} url {url:?}"),
            draft(kind, "Kunde A", Some(url)),
        ));
    }

    for (case, bad) in cases {
        assert_validation_error(save(&AppContext::for_test(base, None), &bad), &case);
        assert_eq!(registry_bytes(base), registry, "{case}");
        assert_eq!(workspace_dirs(base), dirs, "{case}");
    }
    // The edges hold: 40 characters, however many bytes.
    assert_new_id(
        &save(
            &AppContext::for_test(base, None),
            &draft(SyncMode::Local, &longest, None),
        )
        .unwrap(),
    );
}

#[test]
fn save_edits_name_colour_and_url_of_a_closed_workspace_and_keeps_the_rest() {
    let scratch = Scratch::new("edit");
    let base = &scratch.0;
    let before = meta(SyncMode::Server, "Standard", Some("https://ah.example.com"));
    install(base, &[("standard", before.clone())], false);
    let registry = registry_bytes(base);

    let edited = save(
        &AppContext::for_test(base, None),
        &WorkspaceDraft {
            id: Some(id("standard")),
            kind: SyncMode::Server,
            name: " Kunde A ".to_string(),
            color: PALETTE[5].to_string(),
            url: Some("https://other.example.com".to_string()),
        },
    )
    .unwrap();

    assert_eq!(edited, id("standard"));
    assert_eq!(
        Meta::load(&dir_of(base, "standard")).unwrap(),
        Meta {
            name: "Kunde A".to_string(),
            color: PALETTE[5].to_string(),
            url: Some("https://other.example.com".to_string()),
            ..before
        }
    );
    assert_eq!(registry_bytes(base), registry);
    // The lock went with the edit.
    assert!(!is_open(&lock_of(base, "standard")).unwrap());
}

#[test]
fn save_refuses_to_edit_an_open_workspace() {
    let scratch = Scratch::new("edit-open");
    let base = &scratch.0;
    let before = meta(SyncMode::Server, "Standard", Some("https://ah.example.com"));
    install(base, &[("standard", before.clone())], false);
    let held = acquire(&lock_of(base, "standard")).unwrap().unwrap();

    let result = save(
        &AppContext::for_test(base, None),
        &WorkspaceDraft {
            id: Some(id("standard")),
            kind: SyncMode::Server,
            name: "Kunde A".to_string(),
            color: PALETTE[0].to_string(),
            url: Some("https://ah.example.com".to_string()),
        },
    );

    assert_validation_error(result, "open");
    assert_eq!(Meta::load(&dir_of(base, "standard")).unwrap(), before);
    assert!(is_open(&lock_of(base, "standard")).unwrap());
    drop(held);
}

#[test]
fn save_keeps_the_kind_and_edits_no_workspace_it_does_not_know() {
    let scratch = Scratch::new("edit-kind");
    let base = &scratch.0;
    let before = meta(SyncMode::Server, "Standard", Some("https://ah.example.com"));
    install(base, &[("standard", before.clone())], false);
    // Named by the registry, its directory gone.
    let mut registry = registry_of(base);
    registry.workspaces.push(RegistryEntry { id: id("gone") });
    registry.store(base).unwrap();
    // A directory the registry does not name.
    meta(SyncMode::Local, "Stray", None)
        .store(&dir_of(base, "w-00000000"))
        .unwrap();
    let registry = registry_bytes(base);

    let edit = |ws: &str, kind: SyncMode| {
        save(
            &AppContext::for_test(base, None),
            &WorkspaceDraft {
                id: Some(id(ws)),
                kind,
                name: "Kunde A".to_string(),
                color: PALETTE[0].to_string(),
                url: None,
            },
        )
    };

    assert_validation_error(edit("standard", SyncMode::Local), "other kind");
    assert_validation_error(edit("gone", SyncMode::Server), "no directory");
    assert_validation_error(edit("w-00000000", SyncMode::Local), "not registered");
    assert_validation_error(edit("w-11111111", SyncMode::Local), "unknown");
    assert_eq!(Meta::load(&dir_of(base, "standard")).unwrap(), before);
    assert_eq!(registry_bytes(base), registry);
    assert!(!dir_of(base, "gone").exists());
    assert!(!dir_of(base, "w-11111111").exists());
}

#[test]
fn login_binding_the_url_of_a_workspace_with_a_device_identity_keeps_its_server() {
    let scratch = Scratch::new("edit-identity");
    let base = &scratch.0;
    let keyring = MemoryKeyring::default();
    let url = "https://ah.example.com";
    let enrolled = created(SyncMode::Server, "Kunde A", Some(url));
    let fresh = created(SyncMode::Server, "Kunde B", Some(url));
    let first = created(SyncMode::Server, "Kunde C", None);
    let migrated = meta(SyncMode::Server, "Standard", Some(url));
    install(
        base,
        &[
            ("w-0000000a", enrolled.clone()),
            ("w-0000000b", fresh),
            ("w-0000000c", first.clone()),
            ("standard", migrated.clone()),
        ],
        false,
    );
    store(&keyring, &behind(&prefix_of("w-0000000a"), &IDENTITY[..3]));
    // What a crash between the writes of an enrollment left: an identity all the same.
    store(&keyring, &behind(&prefix_of("w-0000000c"), &["enroll|ca"]));
    // The identity from before workspaces, which the migrated workspace keeps.
    store(&keyring, &behind("", &["enroll|key", "enroll|cert"]));
    // The leaf a reset remembers is none.
    store(
        &keyring,
        &behind(&prefix_of("w-0000000b"), &["enroll|replaces"]),
    );
    let edit = |ws: &str, name: &str, url: Option<&str>| {
        save(
            &launcher(base, &keyring),
            &WorkspaceDraft {
                id: Some(id(ws)),
                kind: SyncMode::Server,
                name: name.to_string(),
                color: PALETTE[0].to_string(),
                url: url.map(String::from),
            },
        )
    };
    let refused = |result: Result<WorkspaceId, AppError>, ws: &str, case: &str| {
        assert!(
            matches!(&result, Err(AppError::Validation(msg))
                if msg.contains(&format!("the workspace {ws} has a device identity"))),
            "{ws} {case}: {result:?}"
        );
    };

    // Another server, or none, would take the revoke of its purge: refused, nothing written.
    for other in [
        Some("https://other.example.com"),
        Some("https://ah.example.com:8443"),
        Some("http://localhost"),
        None,
    ] {
        refused(
            edit("w-0000000a", "Kunde A", other),
            "w-0000000a",
            &format!("{other:?}"),
        );
        refused(
            edit("standard", "Standard", other),
            "standard",
            &format!("{other:?}"),
        );
    }
    // The first URL names a server as well: the identity may be another one's.
    refused(
        edit("w-0000000c", "Kunde C", Some(url)),
        "w-0000000c",
        "first",
    );
    assert_eq!(Meta::load(&dir_of(base, "w-0000000a")).unwrap(), enrolled);
    assert_eq!(Meta::load(&dir_of(base, "standard")).unwrap(), migrated);
    assert_eq!(Meta::load(&dir_of(base, "w-0000000c")).unwrap(), first);

    // The same server, however the URL names it, and a new name: taken.
    edit(
        "w-0000000a",
        "Kunde A2",
        Some("https://AH.example.com:443/x"),
    )
    .unwrap();
    assert_eq!(
        Meta::load(&dir_of(base, "w-0000000a")).unwrap(),
        Meta {
            name: "Kunde A2".to_string(),
            url: Some("https://AH.example.com:443/x".to_string()),
            ..enrolled
        }
    );
    // Without an identity, another server is taken.
    edit("w-0000000b", "Kunde B", Some("https://other.example.com")).unwrap();
    assert_eq!(
        Meta::load(&dir_of(base, "w-0000000b"))
            .unwrap()
            .url
            .as_deref(),
        Some("https://other.example.com")
    );
    for ws in ["w-0000000a", "w-0000000b", "w-0000000c", "standard"] {
        assert!(!is_open(&lock_of(base, ws)).unwrap(), "{ws}");
    }
}

#[test]
fn login_binding_an_edit_of_a_workspace_json_that_does_not_load_names_no_value() {
    let scratch = Scratch::new("edit-broken");
    let base = &scratch.0;
    install(
        base,
        &[("standard", meta(SyncMode::Server, "Standard", None))],
        false,
    );
    let path = dir_of(base, "standard").join("workspace.json");
    fs::write(&path, r#"{"kind": "geheim"}"#).unwrap();
    let mut edit = draft(SyncMode::Server, "Kunde A", None);
    edit.id = Some(id("standard"));

    let refused = save(&AppContext::for_test(base, None), &edit)
        .unwrap_err()
        .to_string();

    assert!(
        refused.starts_with("the workspace.json of the workspace standard does not load")
            && refused.contains("line 1"),
        "{refused}"
    );
    assert!(!refused.contains("geheim"), "{refused}");
    assert_eq!(fs::read_to_string(&path).unwrap(), r#"{"kind": "geheim"}"#);
}

#[test]
fn save_keeps_the_workspace_url_the_editor_sends_back_as_shown() {
    let scratch = Scratch::new("edit-shown");
    let base = &scratch.0;
    let keyring = MemoryKeyring::default();
    let sync = created(
        SyncMode::Sync,
        "Sync",
        Some("https://reader:pw@sync.example.com/c.json?token=abc&v=2#frag"),
    );
    let server = meta(
        SyncMode::Server,
        "Standard",
        Some("https://admin@ah.example.com/base?tenant=t1"),
    );
    // What a migration may have taken over: a URL the parser does not read.
    let unparsed = created(
        SyncMode::Server,
        "Alt",
        Some("https://admin:secret@ah example.com"),
    );
    let plain = created(SyncMode::Server, "Plain", Some("https://AH.example.com"));
    let password = created(
        SyncMode::Server,
        "Kennwort",
        Some("https://:secret@ah2.example.com/"),
    );
    let workspaces = [
        ("w-0000000a", sync),
        ("standard", server),
        ("w-0000000b", unparsed.clone()),
        ("w-0000000c", plain),
        ("w-0000000d", password),
    ];
    install(base, &workspaces, false);

    // What the editor gets.
    let shown: Vec<Option<String>> = list(base)
        .unwrap()
        .workspaces
        .into_iter()
        .map(|ws| ws.url)
        .collect();
    assert_eq!(
        shown,
        [
            Some("https://***@sync.example.com/c.json?token=***&v=***#***".to_string()),
            Some("https://***@ah.example.com/base?tenant=***".to_string()),
            None,
            Some("https://AH.example.com".to_string()),
            Some("https://***@ah2.example.com/".to_string()),
        ]
    );

    // Sent back as it came, with another name and colour: the URL stays as kept, the user
    // and the password, the token and the fragment with it, and the one that does not parse
    // as well.
    for ((ws, before), url) in workspaces.iter().zip(shown) {
        save(
            &launcher(base, &keyring),
            &WorkspaceDraft {
                id: Some(id(ws)),
                kind: before.kind.clone(),
                name: "Neu".to_string(),
                color: PALETTE[5].to_string(),
                url,
            },
        )
        .unwrap();
        assert_eq!(
            Meta::load(&dir_of(base, ws)).unwrap(),
            Meta {
                name: "Neu".to_string(),
                color: PALETTE[5].to_string(),
                ..before.clone()
            },
            "{ws}"
        );
    }
    // A blank URL is none, too.
    save(
        &launcher(base, &keyring),
        &WorkspaceDraft {
            id: Some(id("w-0000000b")),
            kind: SyncMode::Server,
            name: "Alt".to_string(),
            color: PALETTE[0].to_string(),
            url: Some("  ".to_string()),
        },
    )
    .unwrap();
    assert_eq!(Meta::load(&dir_of(base, "w-0000000b")).unwrap(), unparsed);
}

#[test]
fn save_replaces_a_changed_workspace_url_and_drops_a_blank_one() {
    let scratch = Scratch::new("edit-changed");
    let base = &scratch.0;
    let keyring = MemoryKeyring::default();
    let before = created(
        SyncMode::Sync,
        "Sync",
        Some("https://reader:pw@sync.example.com/c.json?token=abc"),
    );
    install(base, &[("w-0000000a", before.clone())], false);
    let edit = |url: Option<&str>| {
        before.store(&dir_of(base, "w-0000000a")).unwrap();
        save(
            &launcher(base, &keyring),
            &WorkspaceDraft {
                id: Some(id("w-0000000a")),
                kind: SyncMode::Sync,
                name: "Sync".to_string(),
                color: PALETTE[0].to_string(),
                url: url.map(String::from),
            },
        )
        .unwrap();
        Meta::load(&dir_of(base, "w-0000000a")).unwrap().url
    };

    assert_eq!(
        edit(Some("https://sync.example.com/c.json?token=def")).as_deref(),
        Some("https://sync.example.com/c.json?token=def")
    );
    // A masked value in another URL is taken as sent: nothing of the old URL is carried over.
    assert_eq!(
        edit(Some("https://sync.example.com/d.json?token=***")).as_deref(),
        Some("https://sync.example.com/d.json?token=***")
    );
    assert_eq!(edit(None), None);
    assert_eq!(edit(Some("  ")), None);
}

#[test]
fn save_checks_the_identity_for_a_changed_workspace_url_as_before() {
    let scratch = Scratch::new("edit-shown-identity");
    let base = &scratch.0;
    let keyring = MemoryKeyring::default();
    let enrolled = created(
        SyncMode::Server,
        "Kunde A",
        Some("https://admin@ah.example.com/?k=v"),
    );
    let unparsed = created(
        SyncMode::Server,
        "Alt",
        Some("https://admin:secret@ah example.com"),
    );
    install(
        base,
        &[
            ("w-0000000a", enrolled.clone()),
            ("w-0000000b", unparsed.clone()),
        ],
        false,
    );
    for ws in ["w-0000000a", "w-0000000b"] {
        store(&keyring, &behind(&prefix_of(ws), &IDENTITY[..3]));
    }
    let edit = |ws: &str, url: Option<&str>| {
        save(
            &launcher(base, &keyring),
            &WorkspaceDraft {
                id: Some(id(ws)),
                kind: SyncMode::Server,
                name: "Neu".to_string(),
                color: PALETTE[0].to_string(),
                url: url.map(String::from),
            },
        )
    };
    let refused = |result: Result<WorkspaceId, AppError>, ws: &str, case: &str| {
        assert!(
            matches!(&result, Err(AppError::Validation(msg))
                if msg.contains(&format!("the workspace {ws} has a device identity"))),
            "{ws} {case}: {result:?}"
        );
    };

    // Another server, or none, with the masked query or without: refused, nothing written.
    for other in [
        Some("https://other.example.com/?k=***"),
        Some("https://ah.example.com:8443/?k=***"),
        None,
    ] {
        refused(
            edit("w-0000000a", other),
            "w-0000000a",
            &format!("{other:?}"),
        );
    }
    // A URL the parser reads names a server the one it does not read may not be.
    refused(
        edit("w-0000000b", Some("https://ah.example.com")),
        "w-0000000b",
        "parsed",
    );
    assert_eq!(Meta::load(&dir_of(base, "w-0000000a")).unwrap(), enrolled);
    assert_eq!(Meta::load(&dir_of(base, "w-0000000b")).unwrap(), unparsed);

    // Sent back as shown: the URL stays as kept.
    edit("w-0000000a", Some("https://***@ah.example.com/?k=***")).unwrap();
    edit("w-0000000b", None).unwrap();
    assert_eq!(
        Meta::load(&dir_of(base, "w-0000000a")).unwrap(),
        Meta {
            name: "Neu".to_string(),
            ..enrolled
        }
    );
    assert_eq!(
        Meta::load(&dir_of(base, "w-0000000b")).unwrap(),
        Meta {
            name: "Neu".to_string(),
            ..unparsed
        }
    );

    // The same server under another URL: taken, the user and the query go with the old one.
    edit("w-0000000a", Some("https://ah.example.com/x")).unwrap();
    assert_eq!(
        Meta::load(&dir_of(base, "w-0000000a"))
            .unwrap()
            .url
            .as_deref(),
        Some("https://ah.example.com/x")
    );
}

#[test]
fn save_gives_every_new_workspace_an_id_of_its_own() {
    let scratch = Scratch::new("ids");
    let base = &scratch.0;
    install(
        base,
        &[("standard", meta(SyncMode::Local, "Standard", None))],
        false,
    );

    let made: Vec<WorkspaceId> = (0..20)
        .map(|i| {
            save(
                &AppContext::for_test(base, None),
                &draft(SyncMode::Local, &format!("W{i}"), None),
            )
            .unwrap()
        })
        .collect();

    for (i, made_id) in made.iter().enumerate() {
        assert_new_id(made_id);
        assert!(!made[..i].contains(made_id), "{made_id} twice");
    }
    let mut expected = vec![id("standard")];
    expected.extend(made);
    let registered: Vec<WorkspaceId> = registry_of(base)
        .workspaces
        .into_iter()
        .map(|entry| entry.id)
        .collect();
    assert_eq!(registered, expected);
}

#[test]
fn saves_and_listings_side_by_side_lose_no_workspace() {
    let scratch = Scratch::new("side-by-side");
    let base = scratch.0.clone();
    install(
        &base,
        &[("standard", meta(SyncMode::Local, "Standard", None))],
        true,
    );

    // The commands of one launcher: some make workspaces while others list, the first
    // listing clearing the note.
    let threads: Vec<_> = (0..8)
        .map(|t| {
            let ctx = AppContext::for_test(&base, None);
            std::thread::spawn(move || {
                let mut made = Vec::new();
                for i in 0..5 {
                    if t % 2 == 0 {
                        let name = format!("W{t}-{i}");
                        made.push(save(&ctx, &draft(SyncMode::Local, &name, None)).unwrap());
                    } else {
                        list(ctx.base()).unwrap();
                    }
                }
                made
            })
        })
        .collect();
    let made: Vec<WorkspaceId> = threads
        .into_iter()
        .flat_map(|thread| thread.join().unwrap())
        .collect();

    let registry = registry_of(&base);
    assert_eq!(registry.workspaces.len(), 1 + made.len());
    for made_id in &made {
        assert!(
            registry.workspaces.iter().any(|entry| entry.id == *made_id),
            "{made_id} fell out of the registry"
        );
    }
    assert!(!registry.migrated_notice);
}

#[test]
fn new_id_passes_over_the_ids_taken() {
    let seen = RefCell::new(Vec::new());

    let fresh = new_id(|candidate| {
        seen.borrow_mut().push(candidate.clone());
        Ok(seen.borrow().len() <= 3)
    })
    .unwrap();

    let seen = seen.into_inner();
    assert_eq!(seen.len(), 4);
    assert_eq!(seen[3], fresh);
    assert_new_id(&fresh);
    for (i, candidate) in seen.iter().enumerate() {
        assert!(!seen[..i].contains(candidate), "{candidate} twice");
    }
    // An error of the check ends the search.
    assert!(new_id(|_| Err(AppError::Validation("broken".to_string()))).is_err());
}

#[test]
fn an_id_is_taken_by_the_registry_a_directory_or_a_partial_one() {
    let scratch = Scratch::new("taken");
    let base = &scratch.0;
    install(
        base,
        &[("w-0a1b2c3d", meta(SyncMode::Local, "Kunde A", None))],
        false,
    );
    let mut registry = registry_of(base);
    registry.workspaces.push(RegistryEntry {
        id: id("w-00000001"),
    });
    fs::create_dir_all(dir_of(base, "w-00000002")).unwrap();
    fs::create_dir_all(base.join("workspaces").join("w-00000003.partial")).unwrap();

    for (ws, taken) in [
        ("w-0a1b2c3d", true),
        ("w-00000001", true),
        ("w-00000002", true),
        ("w-00000003", true),
        ("w-00000004", false),
    ] {
        assert_eq!(is_taken(base, &registry, &id(ws)).unwrap(), taken, "{ws}");
    }
}

/// Makes the port map in `base` hold exactly `entries`, each (owner, visitor, local port).
fn write_port_map(base: &Path, entries: &[(&str, &str, u16)]) {
    let entries: Vec<serde_json::Value> = entries
        .iter()
        .map(|&(owner, visitor, local_port)| {
            serde_json::json!({
                "owner": owner,
                "visitor": visitor,
                "serverPort": 6000,
                "localPort": local_port,
            })
        })
        .collect();
    fs::write(
        base.join(PORT_MAP),
        serde_json::to_vec(&serde_json::json!({ "entries": entries })).unwrap(),
    )
    .unwrap();
}

/// The owners in the port map in `base`, in its order.
fn port_owners(base: &Path) -> Vec<String> {
    let map: serde_json::Value =
        serde_json::from_slice(&fs::read(base.join(PORT_MAP)).unwrap()).unwrap();
    map["entries"]
        .as_array()
        .unwrap()
        .iter()
        .map(|entry| entry["owner"].as_str().unwrap().to_string())
        .collect()
}

#[test]
fn drop_orphans_keeps_only_the_entries_of_workspaces_there_are() {
    let scratch = Scratch::new("orphans");
    let base = &scratch.0;
    install(
        base,
        &[
            ("standard", meta(SyncMode::Server, "Standard", None)),
            ("w-0a1b2c3d", meta(SyncMode::Server, "Kunde A", None)),
        ],
        false,
    );
    // Named by the registry, its directory gone: deleted.
    let mut registry = registry_of(base);
    registry.workspaces.push(RegistryEntry {
        id: id("w-deadbeef"),
    });
    registry.store(base).unwrap();
    // A directory the registry does not name: no workspace.
    meta(SyncMode::Server, "Stray", None)
        .store(&dir_of(base, "w-00000000"))
        .unwrap();
    write_port_map(
        base,
        &[
            ("standard", "ssh", 6000),
            ("w-deadbeef", "ssh", 23000),
            ("w-0a1b2c3d", "ssh", 23001),
            ("w-00000000", "ssh", 23002),
            ("default", "rdp", 6001),
            ("standard", "rdp", 23003),
        ],
    );

    drop_orphans(base).unwrap();

    assert_eq!(port_owners(base), ["standard", "w-0a1b2c3d", "standard"]);
}

#[test]
fn the_start_drops_a_workspace_whose_purge_ended_after_its_launcher() {
    let scratch = Scratch::new("gone");
    let base = &scratch.0;
    install(
        base,
        &[
            ("standard", meta(SyncMode::Server, "Standard", None)),
            ("w-0a1b2c3d", meta(SyncMode::Server, "Kunde A", None)),
        ],
        false,
    );
    // The purge deleted the directory after its launcher had ended: the registry still names
    // it, as the last used one.
    let mut registry = registry_of(base);
    registry.workspaces.push(RegistryEntry {
        id: id("w-deadbeef"),
    });
    registry.last_used = Some(id("w-deadbeef"));
    registry.store(base).unwrap();

    drop_orphans(base).unwrap();

    let registry = registry_of(base);
    let ids: Vec<String> = registry
        .workspaces
        .iter()
        .map(|entry| entry.id.to_string())
        .collect();
    assert_eq!(ids, ["standard", "w-0a1b2c3d"]);
    assert_eq!(registry.last_used, None);
    // Gone from the registry, the id is free and no listing has to step over it.
    assert!(!is_taken(base, &registry, &id("w-deadbeef")).unwrap());
}

#[test]
fn without_a_registry_nothing_is_listed_made_or_dropped() {
    let scratch = Scratch::new("no-registry");
    let base = &scratch.0;
    // Data from before the migration: the port map still has the old owner.
    fs::write(base.join("settings.json"), r#"{"mode":"server"}"#).unwrap();
    write_port_map(base, &[("default", "ssh", 6000)]);
    let port_map = fs::read(base.join(PORT_MAP)).unwrap();
    let mut edit = draft(SyncMode::Local, "Kunde A", None);
    edit.id = Some(id("standard"));

    assert!(list(base).is_err());
    assert!(save(
        &AppContext::for_test(base, None),
        &draft(SyncMode::Local, "Kunde A", None)
    )
    .is_err());
    assert!(save(&AppContext::for_test(base, None), &edit).is_err());
    assert!(drop_orphans(base).is_err());

    assert!(
        !base.join(REGISTRY_FILE).exists(),
        "the launcher made a registry"
    );
    assert!(!base.join("workspaces").exists());
    assert_eq!(fs::read(base.join(PORT_MAP)).unwrap(), port_map);
}

/// What a started program does while [`open`] waits for it, counted in the looks it gets.
#[derive(Clone, Copy)]
enum Course {
    /// Takes the lock of its workspace at this look and keeps it.
    TakesLockAt(u32),
    /// Ends at this look, the lock never held.
    EndsAt(u32),
    /// Ends at the first look with this exit code, as a purge does.
    ExitsWith(i32),
    /// Ends at this look with this exit code.
    ExitsWithAt(u32, i32),
    /// Neither ends nor takes the lock.
    Hangs,
}

/// Starts no process: notes the arguments of every start and hands out a child that runs
/// `course`; without a course, a start fails.
struct FakeSpawner {
    base: PathBuf,
    course: Option<Course>,
    starts: RefCell<Vec<Vec<String>>>,
    /// The looks the child of the last start got.
    looks: Arc<AtomicU32>,
}

impl FakeSpawner {
    fn new(base: &Path, course: Option<Course>) -> Self {
        Self {
            base: base.to_path_buf(),
            course,
            starts: RefCell::new(Vec::new()),
            looks: Arc::new(AtomicU32::new(0)),
        }
    }

    fn starts(&self) -> Vec<Vec<String>> {
        self.starts.borrow().clone()
    }

    fn looks(&self) -> u32 {
        self.looks.load(Ordering::SeqCst)
    }
}

struct FakeChild {
    /// The lock of the workspace it was started for; the launcher has none.
    lock: Option<PathBuf>,
    course: Course,
    looks: Arc<AtomicU32>,
    held: Option<InstanceLock>,
}

impl Spawner for FakeSpawner {
    type Child = FakeChild;

    fn spawn(&self, args: &[&str]) -> io::Result<FakeChild> {
        self.starts
            .borrow_mut()
            .push(args.iter().map(|arg| arg.to_string()).collect());
        let course = self
            .course
            .ok_or_else(|| io::Error::from(io::ErrorKind::NotFound))?;
        // As the workspace process does: its lock follows from the id it was given.
        let lock = match args {
            ["--workspace", ws] => Some(lock_of(&self.base, ws)),
            _ => None,
        };
        self.looks.store(0, Ordering::SeqCst);
        Ok(FakeChild {
            lock,
            course,
            looks: Arc::clone(&self.looks),
            held: None,
        })
    }
}

impl Spawned for FakeChild {
    fn try_wait(&mut self) -> io::Result<Option<ExitStatus>> {
        let look = self.looks.fetch_add(1, Ordering::SeqCst) + 1;
        match self.course {
            Course::TakesLockAt(at) if look >= at && self.held.is_none() => {
                let lock = self.lock.as_ref().expect("started for a workspace");
                self.held = Some(acquire(lock).unwrap().expect("the lock is free"));
            }
            Course::EndsAt(at) if look >= at => return Ok(Some(ExitStatus::default())),
            Course::ExitsWith(code) => return Ok(Some(exit_status(code))),
            Course::ExitsWithAt(at, code) if look >= at => return Ok(Some(exit_status(code))),
            _ => {}
        }
        Ok(None)
    }
}

/// How a program reads that ended with `code`.
#[cfg(unix)]
fn exit_status(code: i32) -> ExitStatus {
    std::os::unix::process::ExitStatusExt::from_raw(code << 8)
}

#[cfg(windows)]
fn exit_status(code: i32) -> ExitStatus {
    std::os::windows::process::ExitStatusExt::from_raw(code as u32)
}

/// Short enough for a test, long enough to see each look.
const PROBE: Duration = Duration::from_millis(10);

/// `standard` (last used) and `w-0a1b2c3d`, both closed.
fn install_two(base: &Path) {
    install(
        base,
        &[
            ("standard", meta(SyncMode::Local, "Standard", None)),
            (
                "w-0a1b2c3d",
                meta(SyncMode::Server, "Kunde A", Some("https://ah.example.com")),
            ),
        ],
        true,
    );
}

#[test]
fn open_starts_the_workspace_and_returns_once_it_holds_its_lock() {
    let scratch = Scratch::new("open");
    let base = &scratch.0;
    install_two(base);
    let before = registry_of(base);
    let spawner = FakeSpawner::new(base, Some(Course::TakesLockAt(3)));

    open_within(
        base,
        &id("w-0a1b2c3d"),
        &spawner,
        Duration::from_secs(30),
        PROBE,
    )
    .unwrap();

    assert_eq!(spawner.starts(), [["--workspace", "w-0a1b2c3d"]]);
    // It looked until the lock was held, and no longer.
    assert_eq!(spawner.looks(), 3);
    assert_eq!(
        registry_of(base),
        Registry {
            last_used: Some(id("w-0a1b2c3d")),
            ..before
        }
    );
}

#[test]
fn open_refuses_an_open_workspace_and_starts_nothing() {
    let scratch = Scratch::new("open-open");
    let base = &scratch.0;
    install_two(base);
    let registry = registry_bytes(base);
    let held = acquire(&lock_of(base, "w-0a1b2c3d")).unwrap().unwrap();
    let spawner = FakeSpawner::new(base, Some(Course::TakesLockAt(1)));

    assert_validation_error(open(base, &id("w-0a1b2c3d"), &spawner), "open");

    assert!(spawner.starts().is_empty(), "{:?}", spawner.starts());
    assert_eq!(registry_bytes(base), registry, "last used changed");
    assert!(is_open(&lock_of(base, "w-0a1b2c3d")).unwrap());
    drop(held);
}

#[test]
fn open_starts_no_workspace_it_does_not_know_or_that_does_not_load() {
    let scratch = Scratch::new("open-unknown");
    let base = &scratch.0;
    install(
        base,
        &[
            ("standard", meta(SyncMode::Local, "Standard", None)),
            ("broken", meta(SyncMode::Server, "Broken", None)),
            ("bare", meta(SyncMode::Local, "Bare", None)),
        ],
        false,
    );
    fs::write(dir_of(base, "broken").join("workspace.json"), "{not json").unwrap();
    fs::remove_file(dir_of(base, "bare").join("workspace.json")).unwrap();
    // Named by the registry, its directory gone.
    let mut registry = registry_of(base);
    registry.workspaces.push(RegistryEntry { id: id("gone") });
    registry.store(base).unwrap();
    // A directory the registry does not name.
    meta(SyncMode::Local, "Stray", None)
        .store(&dir_of(base, "w-00000000"))
        .unwrap();
    let registry = registry_bytes(base);
    let spawner = FakeSpawner::new(base, Some(Course::TakesLockAt(1)));

    for ws in ["broken", "bare", "gone", "w-00000000", "w-11111111"] {
        assert_validation_error(open(base, &id(ws), &spawner), ws);
    }

    assert!(spawner.starts().is_empty(), "{:?}", spawner.starts());
    assert_eq!(registry_bytes(base), registry, "last used changed");
    assert!(!dir_of(base, "gone").exists());
    assert!(!dir_of(base, "w-11111111").exists());

    // Without a registry the data has not been moved into workspaces yet.
    let unmigrated = Scratch::new("open-unmigrated");
    assert!(open(&unmigrated.0, &id("standard"), &spawner).is_err());
    assert!(spawner.starts().is_empty(), "{:?}", spawner.starts());
    assert!(!unmigrated.0.join(REGISTRY_FILE).exists());
}

#[test]
fn open_fails_at_once_when_the_workspace_ends_before_it_holds_its_lock() {
    let scratch = Scratch::new("open-ends");
    let base = &scratch.0;
    install_two(base);
    let spawner = FakeSpawner::new(base, Some(Course::EndsAt(1)));
    // Far above the scheduling jitter of a CI runner (1.4 s was seen against 900 ms), still
    // red when the wait runs into the deadline.
    let timeout = Duration::from_secs(10);
    let started = Instant::now();

    let result = open_within(base, &id("w-0a1b2c3d"), &spawner, timeout, PROBE);

    let waited = started.elapsed();
    match result {
        Err(AppError::Io(e)) => assert_ne!(e.kind(), io::ErrorKind::TimedOut, "{e}"),
        other => panic!("expected the end as an error, got {other:?}"),
    }
    assert!(waited < timeout, "waited {waited:?} for the deadline");
    assert_eq!(spawner.looks(), 1);
    assert_eq!(spawner.starts(), [["--workspace", "w-0a1b2c3d"]]);
    assert!(!is_open(&lock_of(base, "w-0a1b2c3d")).unwrap());
}

#[test]
fn open_gives_up_on_a_workspace_that_holds_no_lock_in_time() {
    let scratch = Scratch::new("open-hangs");
    let base = &scratch.0;
    install_two(base);
    let spawner = FakeSpawner::new(base, Some(Course::Hangs));
    let timeout = Duration::from_millis(100);
    let started = Instant::now();

    let result = open_within(
        base,
        &id("w-0a1b2c3d"),
        &spawner,
        timeout,
        Duration::from_millis(20),
    );

    let waited = started.elapsed();
    assert!(
        matches!(&result, Err(AppError::Io(e)) if e.kind() == io::ErrorKind::TimedOut),
        "{result:?}"
    );
    assert!(waited >= timeout, "gave up after {waited:?}");
    // Only "does not hang": a busy Windows runner gave up after 1.95 s against a 100 ms deadline.
    assert!(
        waited < timeout + Duration::from_secs(5),
        "gave up after {waited:?}"
    );
    // It kept looking until the deadline.
    assert!(spawner.looks() >= 2, "{} looks", spawner.looks());
}

#[test]
fn open_launcher_starts_this_program_without_arguments_and_waits_for_nothing() {
    let scratch = Scratch::new("open-launcher");
    let spawner = FakeSpawner::new(&scratch.0, Some(Course::Hangs));

    open_launcher(&spawner).unwrap();

    assert_eq!(spawner.starts(), [Vec::<String>::new()]);
    assert_eq!(spawner.looks(), 0, "it waited for the launcher");
}

#[test]
fn a_start_that_fails_is_an_error() {
    let scratch = Scratch::new("open-fails");
    let base = &scratch.0;
    install_two(base);
    let spawner = FakeSpawner::new(base, None);

    assert!(matches!(
        open(base, &id("w-0a1b2c3d"), &spawner),
        Err(AppError::Io(_))
    ));
    assert!(matches!(open_launcher(&spawner), Err(AppError::Io(_))));
    assert_eq!(
        spawner.starts(),
        [vec!["--workspace", "w-0a1b2c3d"], Vec::<&str>::new()]
    );
}

// ── Delete: the launcher starts the purge and waits for its exit code ──

const OUTCOMES: [ResetOutcome; 4] = [
    ResetOutcome::Revoked,
    ResetOutcome::LocalOnly,
    ResetOutcome::Unreadable,
    ResetOutcome::NotEnrolled,
];

fn purge_args(ws: &str) -> Vec<String> {
    ["--workspace", ws, "--purge"].map(String::from).into()
}

#[test]
fn purge_exit_codes_stand_apart_from_every_other_end_of_a_process() {
    let codes = OUTCOMES.map(purge_exit_code);
    for (i, outcome) in OUTCOMES.into_iter().enumerate() {
        assert_eq!(purge_outcome(codes[i]), Some(outcome));
        assert!(!codes[..i].contains(&codes[i]), "{outcome:?}");
    }
    // A start that fails, an app that ended as apps do, a panic.
    for code in [EXIT_FAILED, EXIT_UNKNOWN, EXIT_TAKEN, 0, 101, -1] {
        assert_eq!(purge_outcome(code), None, "{code}");
    }
}

#[test]
fn delete_takes_the_workspace_out_of_the_registry_once_its_purge_says_how_it_went() {
    for outcome in OUTCOMES {
        let scratch = Scratch::new("delete");
        let base = &scratch.0;
        install_two(base);
        let before = registry_of(base);
        let spawner = FakeSpawner::new(base, Some(Course::ExitsWith(purge_exit_code(outcome))));

        assert_eq!(delete(base, &id("w-0a1b2c3d"), &spawner).unwrap(), outcome);

        assert_eq!(spawner.starts(), [purge_args("w-0a1b2c3d")]);
        assert_eq!(
            registry_of(base),
            Registry {
                workspaces: vec![RegistryEntry { id: id("standard") }],
                ..before.clone()
            },
            "{outcome:?}"
        );

        // The one used last: the picker selects none after it.
        assert_eq!(delete(base, &id("standard"), &spawner).unwrap(), outcome);
        assert_eq!(
            registry_of(base),
            Registry {
                workspaces: Vec::new(),
                last_used: None,
                ..before
            },
            "{outcome:?}"
        );
    }
}

#[test]
fn delete_keeps_the_workspace_when_its_purge_ends_without_an_outcome() {
    let scratch = Scratch::new("delete-fails");
    let base = &scratch.0;
    install_two(base);
    let registry = registry_bytes(base);

    for code in [EXIT_FAILED, EXIT_UNKNOWN, EXIT_TAKEN, 0, 101] {
        let spawner = FakeSpawner::new(base, Some(Course::ExitsWith(code)));

        let result = delete(base, &id("w-0a1b2c3d"), &spawner);

        assert!(matches!(result, Err(AppError::Io(_))), "{code}: {result:?}");
        assert_eq!(spawner.starts(), [purge_args("w-0a1b2c3d")], "{code}");
        assert_eq!(registry_bytes(base), registry, "{code}");
    }
    // Nor does a purge that does not start.
    let spawner = FakeSpawner::new(base, None);
    assert!(matches!(
        delete(base, &id("w-0a1b2c3d"), &spawner),
        Err(AppError::Io(_))
    ));
    assert_eq!(spawner.starts(), [purge_args("w-0a1b2c3d")]);
    assert_eq!(registry_bytes(base), registry);
}

#[test]
fn delete_refuses_an_open_workspace_and_one_it_does_not_know_and_starts_nothing() {
    let scratch = Scratch::new("delete-refused");
    let base = &scratch.0;
    install_two(base);
    // A directory the registry does not name.
    meta(SyncMode::Local, "Stray", None)
        .store(&dir_of(base, "w-00000000"))
        .unwrap();
    let registry = registry_bytes(base);
    let held = acquire(&lock_of(base, "w-0a1b2c3d")).unwrap().unwrap();
    let spawner = FakeSpawner::new(
        base,
        Some(Course::ExitsWith(purge_exit_code(
            ResetOutcome::NotEnrolled,
        ))),
    );

    for ws in ["w-0a1b2c3d", "w-00000000", "w-11111111"] {
        assert_validation_error(delete(base, &id(ws), &spawner), ws);
    }

    assert!(spawner.starts().is_empty(), "{:?}", spawner.starts());
    assert_eq!(registry_bytes(base), registry);
    assert!(dir_of(base, "w-0a1b2c3d").exists());
    assert!(dir_of(base, "w-00000000").exists());
    assert!(is_open(&lock_of(base, "w-0a1b2c3d")).unwrap());
    drop(held);

    // Without a registry the data has not been moved into workspaces yet.
    let unmigrated = Scratch::new("delete-unmigrated");
    assert!(delete(&unmigrated.0, &id("standard"), &spawner).is_err());
    assert!(spawner.starts().is_empty(), "{:?}", spawner.starts());
    assert!(!unmigrated.0.join(REGISTRY_FILE).exists());
}

#[test]
fn delete_goes_by_the_id_of_a_workspace_without_its_directory_or_workspace_json() {
    let scratch = Scratch::new("delete-broken");
    let base = &scratch.0;
    install(
        base,
        &[
            ("standard", meta(SyncMode::Local, "Standard", None)),
            ("broken", meta(SyncMode::Server, "Broken", None)),
            ("bare", meta(SyncMode::Local, "Bare", None)),
        ],
        false,
    );
    fs::write(dir_of(base, "broken").join("workspace.json"), "{not json").unwrap();
    fs::remove_file(dir_of(base, "bare").join("workspace.json")).unwrap();
    // Named by the registry, its directory gone.
    let mut registry = registry_of(base);
    registry.workspaces.push(RegistryEntry { id: id("gone") });
    registry.store(base).unwrap();

    for ws in ["broken", "bare", "gone"] {
        let spawner = FakeSpawner::new(
            base,
            Some(Course::ExitsWith(purge_exit_code(
                ResetOutcome::NotEnrolled,
            ))),
        );
        assert_eq!(
            delete(base, &id(ws), &spawner).unwrap(),
            ResetOutcome::NotEnrolled,
            "{ws}"
        );
        assert_eq!(spawner.starts(), [purge_args(ws)], "{ws}");
    }

    assert_eq!(
        registry_of(base).workspaces,
        [RegistryEntry { id: id("standard") }]
    );
}

#[test]
fn delete_gives_up_on_a_purge_that_does_not_end_in_time_and_the_purge_still_counts() {
    let scratch = Scratch::new("delete-late");
    let base = &scratch.0;
    install_two(base);
    let registry = registry_bytes(base);
    // 100 ms looking every 20 ms are at most six looks: the purge ends well after the time.
    let spawner = FakeSpawner::new(base, Some(Course::ExitsWithAt(60, EXIT_LOCAL_ONLY)));
    let timeout = Duration::from_millis(100);
    let started = Instant::now();

    let result = delete_within(
        base,
        &id("w-0a1b2c3d"),
        &spawner,
        timeout,
        Duration::from_millis(20),
    );

    let waited = started.elapsed();
    assert!(
        matches!(&result, Err(AppError::Io(e))
            if e.kind() == io::ErrorKind::TimedOut && e.to_string().contains("goes on")),
        "{result:?}"
    );
    assert!(waited >= timeout, "gave up after {waited:?}");
    assert!(
        waited < timeout + Duration::from_secs(5),
        "gave up after {waited:?}"
    );
    assert!(spawner.looks() >= 2, "{} looks", spawner.looks());
    assert_eq!(registry_bytes(base), registry);

    // The next delete waits for the purge, which dropped the workspace: nothing to start.
    // In a thread, as the wait for the purge has no end of its own.
    let again = FakeSpawner::new(base, Some(Course::ExitsWith(EXIT_LOCAL_ONLY)));
    let (done, ended) = std::sync::mpsc::channel();
    let again_base = base.to_path_buf();
    std::thread::spawn(move || {
        let result = delete_within(
            &again_base,
            &id("w-0a1b2c3d"),
            &again,
            timeout,
            Duration::from_millis(20),
        );
        let _ = done.send((result, again));
    });
    let (result, again) = ended
        .recv_timeout(Duration::from_secs(60))
        .expect("the next delete still waits for the purge");

    assert!(
        matches!(&result, Err(AppError::Validation(m)) if m.contains("no workspace")),
        "{result:?}"
    );
    assert!(again.starts().is_empty(), "{:?}", again.starts());
    assert_eq!(spawner.looks(), 60);
    assert_eq!(
        registry_of(base).workspaces,
        [RegistryEntry { id: id("standard") }]
    );
}

// ── Purge: what the child of a delete does, against the in-memory keyring ──

/// The keyring prefix of the workspace `id` made after the migration, spelled out rather
/// than taken from the code under test.
fn prefix_of(id: &str) -> String {
    if cfg!(windows) {
        format!("com.admincave.adminhelper/ws:{id}|")
    } else {
        format!("ws:{id}|")
    }
}

const IDENTITY: [&str; 4] = ["enroll|key", "enroll|cert", "enroll|ca", "enroll|replaces"];
const RDP: [&str; 2] = [
    "rdp|c1|host.example.com|3389|admin|",
    "rdp|c2|192.0.2.10|3390|admin|corp",
];

/// Each of `entries` behind `prefix`.
fn behind(prefix: &str, entries: &[&str]) -> Vec<String> {
    entries
        .iter()
        .map(|entry| format!("{prefix}{entry}"))
        .collect()
}

/// The launcher in `base` with the keyring `keyring`.
fn launcher(base: &Path, keyring: &MemoryKeyring) -> AppContext {
    AppContext::with_secrets(base, None, keyring.clone())
}

/// Stores a value in `keyring` under each of `keys`.
fn store(keyring: &MemoryKeyring, keys: &[String]) {
    for key in keys {
        keyring.set(key, "secret").unwrap();
    }
}

/// Those of `keys` that `keyring` holds.
fn held_keys(keyring: &MemoryKeyring, keys: &[String]) -> Vec<String> {
    keys.iter()
        .filter(|key| keyring.get(key).is_some())
        .cloned()
        .collect()
}

/// Makes the index of the RDP keys of the workspace `ws` in `base` name `keys`.
fn index(base: &Path, ws: &str, keys: &[String]) {
    fs::write(
        dir_of(base, ws).join("secrets.json"),
        serde_json::to_vec(&serde_json::json!({ "keys": keys })).unwrap(),
    )
    .unwrap();
}

/// In the app data dir: the RDP keys without a prefix handed over to the last migrated
/// workspace, spelled out.
const HANDED_OVER: &str = "legacy-secrets.json";

/// The names handed over in `base`; none without the file.
fn handed_over(base: &Path) -> Vec<String> {
    let Ok(bytes) = fs::read(base.join(HANDED_OVER)) else {
        return Vec::new();
    };
    let index: serde_json::Value = serde_json::from_slice(&bytes).unwrap();
    index["keys"]
        .as_array()
        .unwrap()
        .iter()
        .map(|key| key.as_str().unwrap().to_string())
        .collect()
}

/// Makes the names handed over in `base` `keys`, as an earlier purge left them.
fn hand_over(base: &Path, keys: &[String]) {
    fs::write(
        base.join(HANDED_OVER),
        serde_json::to_vec(&serde_json::json!({ "keys": keys })).unwrap(),
    )
    .unwrap();
}

#[cfg(unix)]
fn assert_private_file(path: &Path) {
    use std::os::unix::fs::PermissionsExt;
    let mode = fs::metadata(path).unwrap().permissions().mode() & 0o777;
    assert_eq!(mode, 0o600, "{}", path.display());
}

#[cfg(not(unix))]
fn assert_private_file(_path: &Path) {}

/// A workspace made after the migration: its keys carry its id.
fn created(kind: SyncMode, name: &str, url: Option<&str>) -> Meta {
    Meta {
        legacy_keys: false,
        ..meta(kind, name, url)
    }
}

/// The start of the purge child of a delete (`main.rs`) with the keyring `keyring`: its
/// process, which holds the lock, and its `workspace.json`.
fn purge_start(
    base: &Path,
    local_base: &Path,
    keyring: &MemoryKeyring,
    ws: &str,
) -> (AppContext, Option<Meta>) {
    let (held, meta) = match startup(workspace::Mode::Purge(id(ws)), base, acquire) {
        workspace::Plan::Purge(held, meta) => (held, meta),
        other => panic!("expected the purge of {ws}, got {other:?}"),
    };
    let ctx = AppContext::new(
        Some(held),
        base.to_path_buf(),
        local_base.to_path_buf(),
        Arc::new(keyring.clone()),
    );
    (ctx, meta)
}

/// What the purge child does: its start, then the purge in its workspace, with the lock held
/// throughout.
fn purge_child(
    base: &Path,
    keyring: &MemoryKeyring,
    ws: &str,
    revoke: impl FnOnce(&str) -> ResetOutcome,
) -> Result<ResetOutcome, AppError> {
    let (ctx, meta) = purge_start(base, base, keyring, ws);
    purge(&ctx, meta.as_ref(), |url| Ok(revoke(url)))
}

#[test]
fn purge_removes_the_directory_in_the_local_base_too() {
    let keyring = MemoryKeyring::default();
    let (scratch, local) = (Scratch::new("purge-roaming"), Scratch::new("purge-local"));
    let base = &scratch.0;
    install_two(base);
    for ws in ["standard", "w-0a1b2c3d"] {
        let run = dir_of(&local.0, ws).join("run");
        fs::create_dir_all(&run).unwrap();
        fs::write(run.join("visitor.toml"), "token").unwrap();
    }
    let (ctx, meta) = purge_start(base, &local.0, &keyring, "w-0a1b2c3d");

    purge(&ctx, meta.as_ref(), |_| Ok(ResetOutcome::NotEnrolled)).unwrap();

    assert_eq!(workspace_dirs(base), ["standard"]);
    assert_eq!(workspace_dirs(&local.0), ["standard"]);
}

/// A `revoke` for a purge that must not ask a server.
fn no_revoke(url: &str) -> ResetOutcome {
    panic!("asked the server at {url}")
}

#[test]
fn purge_of_a_server_workspace_revokes_its_device_then_leaves_nothing_of_it() {
    let scratch = Scratch::new("purge-server");
    let base = &scratch.0;
    let keyring = MemoryKeyring::default();
    install(
        base,
        &[
            (
                "standard",
                meta(
                    SyncMode::Server,
                    "Standard",
                    Some("https://old.example.com"),
                ),
            ),
            (
                "w-0a1b2c3d",
                created(SyncMode::Server, "Kunde A", Some("https://ah.example.com")),
            ),
            (
                "w-4e5f6a7b",
                created(SyncMode::Server, "Kunde B", Some("https://b.example.com")),
            ),
        ],
        false,
    );
    let prefix = prefix_of("w-0a1b2c3d");
    let own = [behind(&prefix, &IDENTITY), behind(&prefix, &RDP)].concat();
    index(base, "w-0a1b2c3d", &behind(&prefix, &RDP));
    // The keys of the migrated workspace and of another one, and a pin, which is global.
    let others = [
        behind("", &IDENTITY),
        behind("", &RDP),
        behind(&prefix_of("w-4e5f6a7b"), &IDENTITY),
        behind(&prefix_of("w-4e5f6a7b"), &RDP),
        vec!["tofu|cert|ah.example.com:443".to_string()],
    ]
    .concat();
    store(&keyring, &own);
    store(&keyring, &others);
    write_port_map(
        base,
        &[
            ("standard", "ssh", 6000),
            ("w-0a1b2c3d", "ssh", 23000),
            ("w-4e5f6a7b", "ssh", 23001),
            ("w-0a1b2c3d", "rdp", 23002),
        ],
    );
    let registry = registry_bytes(base);
    let mut asked = Vec::new();

    let outcome = purge_child(base, &keyring, "w-0a1b2c3d", |url| {
        // The certificate proves which device to revoke: it is still there, and no
        // process can open the workspace meanwhile.
        assert_eq!(
            held_keys(&keyring, &own),
            own,
            "the identity went before the revoke"
        );
        assert!(is_open(&lock_of(base, "w-0a1b2c3d")).unwrap());
        asked.push(url.to_string());
        ResetOutcome::Revoked
    })
    .unwrap();

    assert_eq!(outcome, ResetOutcome::Revoked);
    assert_eq!(asked, ["https://ah.example.com"]);
    assert_eq!(held_keys(&keyring, &own), Vec::<String>::new());
    assert_eq!(held_keys(&keyring, &others), others);
    assert_eq!(port_owners(base), ["standard", "w-4e5f6a7b"]);
    assert_eq!(workspace_dirs(base), ["standard", "w-4e5f6a7b"]);
    // The launcher takes it out of the registry once the purge said how it went.
    assert_eq!(registry_bytes(base), registry);
}

#[test]
fn a_revoke_that_fails_stops_the_purge_before_anything_goes() {
    let scratch = Scratch::new("purge-revoke-fails");
    let base = &scratch.0;
    let keyring = MemoryKeyring::default();
    install(
        base,
        &[(
            "w-0a1b2c3d",
            created(SyncMode::Server, "Kunde A", Some("https://ah.example.com")),
        )],
        false,
    );
    let prefix = prefix_of("w-0a1b2c3d");
    let own = [behind(&prefix, &IDENTITY), behind(&prefix, &RDP)].concat();
    index(base, "w-0a1b2c3d", &behind(&prefix, &RDP));
    store(&keyring, &own);
    write_port_map(base, &[("w-0a1b2c3d", "ssh", 23000)]);
    let (ctx, meta) = purge_start(base, base, &keyring, "w-0a1b2c3d");

    let error = purge(&ctx, meta.as_ref(), |_| {
        Err(AppError::Keyring(
            "deleting it on this device failed".into(),
        ))
    })
    .unwrap_err()
    .to_string();

    // The purge can run again: nothing of the workspace went.
    assert!(
        error.contains("deleting it on this device failed"),
        "{error}"
    );
    assert_eq!(held_keys(&keyring, &own), own);
    assert_eq!(port_owners(base), ["w-0a1b2c3d"]);
    assert_eq!(workspace_dirs(base), ["w-0a1b2c3d"]);
}

#[test]
fn purge_without_a_server_to_ask_deletes_an_identity_here_only() {
    for (case, made, enrolled, expected) in [
        (
            "local",
            created(SyncMode::Local, "Lokal", None),
            false,
            ResetOutcome::NotEnrolled,
        ),
        (
            "sync",
            created(
                SyncMode::Sync,
                "Sync",
                Some("https://sync.example.com/c.json"),
            ),
            false,
            ResetOutcome::NotEnrolled,
        ),
        (
            "server without a URL",
            created(SyncMode::Server, "Kunde A", None),
            true,
            ResetOutcome::LocalOnly,
        ),
        (
            "local with an identity",
            created(SyncMode::Local, "Lokal", None),
            true,
            ResetOutcome::LocalOnly,
        ),
    ] {
        let scratch = Scratch::new("purge-no-server");
        let base = &scratch.0;
        let keyring = MemoryKeyring::default();
        install(
            base,
            &[
                (
                    "standard",
                    meta(
                        SyncMode::Server,
                        "Standard",
                        Some("https://old.example.com"),
                    ),
                ),
                ("w-0a1b2c3d", made),
            ],
            false,
        );
        let prefix = prefix_of("w-0a1b2c3d");
        let mut own = behind(&prefix, &RDP);
        index(base, "w-0a1b2c3d", &own);
        if enrolled {
            own.extend(behind(&prefix, &IDENTITY));
        }
        let others = [behind("", &IDENTITY), behind("", &RDP)].concat();
        store(&keyring, &own);
        store(&keyring, &others);
        write_port_map(
            base,
            &[("w-0a1b2c3d", "ssh", 23000), ("standard", "ssh", 6000)],
        );

        assert_eq!(
            purge_child(base, &keyring, "w-0a1b2c3d", no_revoke).unwrap(),
            expected,
            "{case}"
        );

        assert_eq!(held_keys(&keyring, &own), Vec::<String>::new(), "{case}");
        assert_eq!(held_keys(&keyring, &others), others, "{case}");
        assert_eq!(port_owners(base), ["standard"], "{case}");
        assert_eq!(workspace_dirs(base), ["standard"], "{case}");
    }
}

#[test]
fn purge_without_a_server_to_ask_deletes_a_damaged_identity_too() {
    let scratch = Scratch::new("purge-damaged");
    let base = &scratch.0;
    let keyring = MemoryKeyring::default();
    let made = created(SyncMode::Server, "Kunde A", None);
    install(base, &[("w-0a1b2c3d", made)], false);
    let own = behind(&prefix_of("w-0a1b2c3d"), &IDENTITY);
    store(&keyring, &own);
    keyring.set(&own[0], keyring_store::REFUSED).unwrap();
    // One that cannot be read now may be read later: nothing goes.
    purge_child(base, &keyring, "w-0a1b2c3d", no_revoke).unwrap_err();
    assert_eq!(held_keys(&keyring, &own), own);

    keyring.set(&own[0], keyring_store::DAMAGED).unwrap();

    assert_eq!(
        purge_child(base, &keyring, "w-0a1b2c3d", no_revoke).unwrap(),
        ResetOutcome::Unreadable
    );
    assert_eq!(held_keys(&keyring, &own), Vec::<String>::new());
    assert_eq!(workspace_dirs(base), Vec::<String>::new());
}

#[test]
fn purge_of_a_migrated_server_workspace_revokes_and_hands_its_rdp_keys_to_the_last_one() {
    let scratch = Scratch::new("purge-migrated");
    let base = &scratch.0;
    let keyring = MemoryKeyring::default();
    install(
        base,
        &[
            (
                "standard",
                meta(SyncMode::Server, "Standard", Some("https://ah.example.com")),
            ),
            ("lokal", meta(SyncMode::Local, "Lokal", None)),
            (
                "w-0a1b2c3d",
                created(SyncMode::Server, "Kunde A", Some("https://b.example.com")),
            ),
        ],
        false,
    );
    // Without a prefix: the identity from before workspaces, and an RDP password each of
    // the two migrated workspaces saved.
    let identity = behind("", &IDENTITY);
    let [of_standard, of_lokal] = RDP.map(String::from);
    index(base, "standard", std::slice::from_ref(&of_standard));
    index(base, "lokal", std::slice::from_ref(&of_lokal));
    let prefix = prefix_of("w-0a1b2c3d");
    let of_created = [behind(&prefix, &IDENTITY), behind(&prefix, &RDP)].concat();
    store(&keyring, &identity);
    store(&keyring, &[of_standard.clone(), of_lokal.clone()]);
    store(&keyring, &of_created);
    write_port_map(
        base,
        &[
            ("standard", "ssh", 6000),
            ("lokal", "ssh", 23000),
            ("w-0a1b2c3d", "ssh", 23001),
        ],
    );
    let mut asked = Vec::new();

    // `lokal` has no server, so the identity is the server workspace's alone; its RDP
    // password may be `lokal`'s too.
    let outcome = purge_child(base, &keyring, "standard", |url| {
        asked.push(url.to_string());
        ResetOutcome::Revoked
    })
    .unwrap();

    assert_eq!(outcome, ResetOutcome::Revoked);
    assert_eq!(asked, ["https://ah.example.com"]);
    assert_eq!(held_keys(&keyring, &identity), Vec::<String>::new());
    assert_eq!(
        held_keys(&keyring, &[of_standard.clone(), of_lokal.clone()]),
        [of_standard.clone(), of_lokal.clone()]
    );
    assert_eq!(handed_over(base), std::slice::from_ref(&of_standard));
    assert_private_file(&base.join(HANDED_OVER));
    assert_eq!(held_keys(&keyring, &of_created), of_created);
    assert_eq!(port_owners(base), ["lokal", "w-0a1b2c3d"]);
    assert_eq!(workspace_dirs(base), ["lokal", "w-0a1b2c3d"]);

    // The last migrated workspace deletes its RDP keys and those handed over to it.
    assert_eq!(
        purge_child(base, &keyring, "lokal", no_revoke).unwrap(),
        ResetOutcome::NotEnrolled
    );
    assert_eq!(
        held_keys(&keyring, &[of_standard, of_lokal]),
        Vec::<String>::new()
    );
    assert!(!base.join(HANDED_OVER).exists());
    assert_eq!(held_keys(&keyring, &of_created), of_created);
    assert_eq!(port_owners(base), ["w-0a1b2c3d"]);
    assert_eq!(workspace_dirs(base), ["w-0a1b2c3d"]);
}

#[test]
fn purge_of_a_migrated_workspace_leaves_the_identity_to_another_one_of_its_installation() {
    let scratch = Scratch::new("purge-same-origin");
    let base = &scratch.0;
    let keyring = MemoryKeyring::default();
    install(
        base,
        &[
            (
                "standard",
                meta(SyncMode::Server, "Standard", Some("https://ah.example.com")),
            ),
            (
                "server",
                meta(
                    SyncMode::Server,
                    "Server",
                    Some("https://AH.example.com:443/"),
                ),
            ),
        ],
        false,
    );
    let identity = behind("", &IDENTITY);
    let rdp = behind("", &RDP);
    index(base, "standard", &rdp);
    store(&keyring, &identity);
    store(&keyring, &rdp);

    assert_eq!(
        purge_child(base, &keyring, "standard", no_revoke).unwrap(),
        ResetOutcome::NotEnrolled
    );
    assert_eq!(held_keys(&keyring, &identity), identity);
    assert_eq!(held_keys(&keyring, &rdp), rdp);
    assert_eq!(handed_over(base), rdp);

    // The last one of the installation revokes the device.
    let mut asked = Vec::new();
    let outcome = purge_child(base, &keyring, "server", |url| {
        asked.push(url.to_string());
        ResetOutcome::Revoked
    })
    .unwrap();

    assert_eq!(outcome, ResetOutcome::Revoked);
    assert_eq!(asked, ["https://AH.example.com:443/"]);
    assert_eq!(held_keys(&keyring, &identity), Vec::<String>::new());
    assert_eq!(held_keys(&keyring, &rdp), Vec::<String>::new());
    assert!(!base.join(HANDED_OVER).exists());
    assert_eq!(workspace_dirs(base), Vec::<String>::new());
}

#[test]
fn an_identity_is_shared_by_a_migrated_server_workspace_of_the_same_installation() {
    let server = |url: &str| meta(SyncMode::Server, "Server", Some(url));
    let own = server_origin(&server("https://ah.example.com"));
    assert!(own.is_some());
    for (other, shared) in [
        (Some(server("https://AH.example.com:443/x")), true),
        (Some(server("https://ah.example.com:8443")), false),
        (Some(server("http://ah.example.com")), false),
        (Some(meta(SyncMode::Server, "Server", None)), false),
        (Some(meta(SyncMode::Local, "Lokal", None)), false),
        (
            Some(meta(
                SyncMode::Sync,
                "Sync",
                Some("https://ah.example.com/c.json"),
            )),
            false,
        ),
        // Its workspace.json does not load: it may be the server workspace.
        (None, true),
    ] {
        assert_eq!(
            shares_identity(own.as_ref(), other.as_ref()),
            shared,
            "{other:?}"
        );
    }
    // Without a known server of its own, any migrated server workspace may hold it.
    assert!(shares_identity(
        None,
        Some(&server("https://other.example.com"))
    ));
    assert!(!shares_identity(
        None,
        Some(&meta(SyncMode::Local, "Lokal", None))
    ));
    assert_eq!(server_origin(&meta(SyncMode::Local, "Lokal", None)), None);
}

#[test]
fn purge_of_the_last_migrated_workspace_revokes_and_deletes_the_keys_without_a_prefix() {
    let scratch = Scratch::new("purge-last-migrated");
    let base = &scratch.0;
    let keyring = MemoryKeyring::default();
    install(
        base,
        &[
            (
                "server",
                meta(SyncMode::Server, "Server", Some("https://ah.example.com")),
            ),
            ("w-0a1b2c3d", created(SyncMode::Local, "Kunde A", None)),
        ],
        false,
    );
    // A migrated workspace whose purge removed its directory and did not reach the
    // registry: it shares nothing any more, and handed over an RDP key.
    let mut registry = registry_of(base);
    registry
        .workspaces
        .push(RegistryEntry { id: id("standard") });
    registry.store(base).unwrap();
    let of_standard = "rdp|c9|192.0.2.20|3389|admin|".to_string();
    hand_over(base, std::slice::from_ref(&of_standard));
    let own = [behind("", &IDENTITY), behind("", &RDP), vec![of_standard]].concat();
    index(base, "server", &behind("", &RDP));
    let prefix = prefix_of("w-0a1b2c3d");
    let others = [
        behind(&prefix, &IDENTITY),
        behind(&prefix, &RDP),
        vec!["tofu|cert|ah.example.com:443".to_string()],
    ]
    .concat();
    store(&keyring, &own);
    store(&keyring, &others);
    let mut asked = Vec::new();

    let outcome = purge_child(base, &keyring, "server", |url| {
        asked.push(url.to_string());
        ResetOutcome::Revoked
    })
    .unwrap();

    assert_eq!(outcome, ResetOutcome::Revoked);
    assert_eq!(asked, ["https://ah.example.com"]);
    assert_eq!(held_keys(&keyring, &own), Vec::<String>::new());
    assert!(!base.join(HANDED_OVER).exists());
    assert_eq!(held_keys(&keyring, &others), others);
    assert_eq!(workspace_dirs(base), ["w-0a1b2c3d"]);
}

#[test]
fn purge_counts_a_workspace_whose_workspace_json_does_not_load_as_migrated_by_its_id() {
    // `lokal`, made by the migration, may be the server workspace: it shares everything.
    let scratch = Scratch::new("purge-shared-broken");
    let base = &scratch.0;
    let keyring = MemoryKeyring::default();
    install(
        base,
        &[
            (
                "server",
                meta(SyncMode::Server, "Server", Some("https://ah.example.com")),
            ),
            ("lokal", meta(SyncMode::Local, "Lokal", None)),
        ],
        false,
    );
    fs::write(dir_of(base, "lokal").join("workspace.json"), "{not json").unwrap();
    let identity = behind("", &IDENTITY);
    let rdp = behind("", &RDP);
    index(base, "server", &rdp);
    store(&keyring, &identity);
    store(&keyring, &rdp);

    assert_eq!(
        purge_child(base, &keyring, "server", no_revoke).unwrap(),
        ResetOutcome::NotEnrolled
    );

    assert_eq!(held_keys(&keyring, &identity), identity);
    assert_eq!(handed_over(base), rdp);
    assert_eq!(held_keys(&keyring, &rdp), rdp);
    assert_eq!(workspace_dirs(base), ["lokal"]);

    // A workspace the launcher made shares nothing, whatever its workspace.json says.
    let scratch = Scratch::new("purge-unshared-broken");
    let base = &scratch.0;
    let keyring = MemoryKeyring::default();
    install(
        base,
        &[
            (
                "server",
                meta(SyncMode::Server, "Server", Some("https://ah.example.com")),
            ),
            ("w-0a1b2c3d", meta(SyncMode::Server, "Kunde A", None)),
        ],
        false,
    );
    fs::write(
        dir_of(base, "w-0a1b2c3d").join("workspace.json"),
        "{not json",
    )
    .unwrap();
    index(base, "server", &rdp);
    store(&keyring, &identity);
    store(&keyring, &rdp);
    let mut asked = Vec::new();

    let outcome = purge_child(base, &keyring, "server", |url| {
        asked.push(url.to_string());
        ResetOutcome::Revoked
    })
    .unwrap();

    assert_eq!(outcome, ResetOutcome::Revoked);
    assert_eq!(asked, ["https://ah.example.com"]);
    assert_eq!(held_keys(&keyring, &identity), Vec::<String>::new());
    assert_eq!(held_keys(&keyring, &rdp), Vec::<String>::new());
    assert_eq!(workspace_dirs(base), ["w-0a1b2c3d"]);
}

#[test]
fn purge_of_a_migrated_workspace_whose_workspace_json_does_not_load_goes_by_its_id() {
    let identity = behind("", &IDENTITY);
    let rdp = behind("", &RDP);

    // `standard`, beside `lokal`: its RDP keys without a prefix are taken and handed over;
    // `lokal` has no server, so the identity goes, with no server known to ask.
    let scratch = Scratch::new("purge-migrated-broken");
    let base = &scratch.0;
    let keyring = MemoryKeyring::default();
    install(
        base,
        &[
            (
                "standard",
                meta(SyncMode::Server, "Standard", Some("https://ah.example.com")),
            ),
            ("lokal", meta(SyncMode::Local, "Lokal", None)),
        ],
        false,
    );
    fs::write(dir_of(base, "standard").join("workspace.json"), "{not json").unwrap();
    index(base, "standard", &rdp);
    store(&keyring, &identity);
    store(&keyring, &rdp);

    assert_eq!(
        purge_child(base, &keyring, "standard", no_revoke).unwrap(),
        ResetOutcome::LocalOnly
    );

    assert_eq!(held_keys(&keyring, &identity), Vec::<String>::new());
    assert_eq!(handed_over(base), rdp);
    assert_eq!(workspace_dirs(base), ["lokal"]);

    // The last migrated workspace, its index empty: the identity is not left behind.
    let scratch = Scratch::new("purge-last-migrated-broken");
    let base = &scratch.0;
    let keyring = MemoryKeyring::default();
    install(
        base,
        &[
            (
                "server",
                meta(SyncMode::Server, "Server", Some("https://ah.example.com")),
            ),
            ("w-0a1b2c3d", created(SyncMode::Local, "Kunde A", None)),
        ],
        false,
    );
    fs::remove_file(dir_of(base, "server").join("workspace.json")).unwrap();
    store(&keyring, &identity);

    assert_eq!(
        purge_child(base, &keyring, "server", no_revoke).unwrap(),
        ResetOutcome::LocalOnly
    );

    assert_eq!(held_keys(&keyring, &identity), Vec::<String>::new());
    assert_eq!(workspace_dirs(base), ["w-0a1b2c3d"]);
}

#[test]
fn purge_stops_before_it_changes_a_thing_on_a_name_that_is_no_rdp_key_of_its_own() {
    let created_rdp = format!("{}{}", prefix_of("w-0a1b2c3d"), RDP[0]);
    let created_key = format!("{}enroll|key", prefix_of("w-0a1b2c3d"));
    let other_rdp = format!("{}{}", prefix_of("w-4e5f6a7b"), RDP[0]);
    let keys = |names: &[&str]| serde_json::json!({ "keys": names }).to_string();
    // (workspace purged, the file in its data dir or the one in the app data dir, content)
    let cases = [
        (
            "w-0a1b2c3d",
            "secrets.json",
            keys(&[created_rdp.as_str(), other_rdp.as_str()]),
        ),
        (
            "w-0a1b2c3d",
            "secrets.json",
            keys(&[created_rdp.as_str(), RDP[1]]),
        ),
        (
            "w-0a1b2c3d",
            "secrets.json",
            keys(&[created_rdp.as_str(), created_key.as_str()]),
        ),
        (
            "w-0a1b2c3d",
            "secrets.json",
            keys(&["tofu|cert|ah.example.com:443"]),
        ),
        ("w-0a1b2c3d", "secrets.json", "{not json".to_string()),
        (
            "w-0a1b2c3d",
            "secrets.json",
            r#"{"keys": "geheim"}"#.to_string(),
        ),
        // The last migrated workspace: no prefix, but RDP keys only.
        (
            "server",
            "secrets.json",
            keys(&[RDP[0], other_rdp.as_str()]),
        ),
        ("server", "secrets.json", keys(&[RDP[0], "enroll|key"])),
        (
            "server",
            "secrets.json",
            keys(&["tofu|cert|ah.example.com:443"]),
        ),
        (
            "server",
            "secrets.json",
            r#"{"keys": "geheim"}"#.to_string(),
        ),
        // ... and so are those handed over to it.
        ("server", HANDED_OVER, keys(&[RDP[0], other_rdp.as_str()])),
        ("server", HANDED_OVER, keys(&["enroll|key"])),
        ("server", HANDED_OVER, "{not json".to_string()),
        (
            "server",
            HANDED_OVER,
            r#"{"keys": ["geheim", 7]}"#.to_string(),
        ),
    ];
    for (ws, file, content) in cases {
        let case = format!("{ws} {file} {content}");
        let scratch = Scratch::new("purge-foreign");
        let base = &scratch.0;
        let keyring = MemoryKeyring::default();
        install(
            base,
            &[
                (
                    "server",
                    meta(SyncMode::Server, "Server", Some("https://old.example.com")),
                ),
                (
                    "w-0a1b2c3d",
                    created(SyncMode::Server, "Kunde A", Some("https://ah.example.com")),
                ),
                (
                    "w-4e5f6a7b",
                    created(SyncMode::Server, "Kunde B", Some("https://b.example.com")),
                ),
            ],
            false,
        );
        let path = if file == HANDED_OVER {
            base.join(file)
        } else {
            dir_of(base, ws).join(file)
        };
        fs::write(&path, &content).unwrap();
        let all = [
            behind("", &IDENTITY),
            behind("", &RDP),
            behind(&prefix_of("w-0a1b2c3d"), &IDENTITY),
            behind(&prefix_of("w-0a1b2c3d"), &RDP),
            behind(&prefix_of("w-4e5f6a7b"), &IDENTITY),
            behind(&prefix_of("w-4e5f6a7b"), &RDP),
            vec!["tofu|cert|ah.example.com:443".to_string()],
        ]
        .concat();
        store(&keyring, &all);
        write_port_map(
            base,
            &[
                ("server", "ssh", 6000),
                ("w-0a1b2c3d", "ssh", 23000),
                ("w-4e5f6a7b", "ssh", 23001),
            ],
        );
        let registry = registry_bytes(base);

        let error = purge_child(base, &keyring, ws, no_revoke)
            .unwrap_err()
            .to_string();

        // The file and what is wrong with it, never a value from it.
        assert!(error.contains(file), "{case}: {error}");
        assert!(!error.contains("geheim"), "{case}: {error}");
        assert_eq!(held_keys(&keyring, &all), all, "{case}");
        assert_eq!(
            port_owners(base),
            ["server", "w-0a1b2c3d", "w-4e5f6a7b"],
            "{case}"
        );
        assert_eq!(
            workspace_dirs(base),
            ["server", "w-0a1b2c3d", "w-4e5f6a7b"],
            "{case}"
        );
        assert_eq!(fs::read_to_string(&path).unwrap(), content, "{case}");
        assert_eq!(registry_bytes(base), registry, "{case}");
    }
}

#[test]
fn purge_reads_the_keys_handed_over_before_it_revokes_and_only_with_keys_to_hand_over() {
    // `standard` revokes the identity alone (`lokal` has no server) and hands its RDP keys
    // to `lokal`; the file it hands them over to does not load.
    for with_keys in [true, false] {
        let case = format!("with keys to hand over: {with_keys}");
        let scratch = Scratch::new("purge-hand-over-unreadable");
        let base = &scratch.0;
        let keyring = MemoryKeyring::default();
        install(
            base,
            &[
                (
                    "standard",
                    meta(SyncMode::Server, "Standard", Some("https://ah.example.com")),
                ),
                ("lokal", meta(SyncMode::Local, "Lokal", None)),
            ],
            false,
        );
        let identity = behind("", &IDENTITY);
        let rdp = behind("", &RDP[..1]);
        if with_keys {
            index(base, "standard", &rdp);
        }
        store(&keyring, &identity);
        store(&keyring, &rdp);
        let broken = "{not json";
        fs::write(base.join(HANDED_OVER), broken).unwrap();
        write_port_map(base, &[("standard", "ssh", 6000), ("lokal", "ssh", 23000)]);
        let registry = registry_bytes(base);
        let mut asked = Vec::new();

        let purged = purge_child(base, &keyring, "standard", |url| {
            asked.push(url.to_string());
            ResetOutcome::Revoked
        });

        if with_keys {
            let error = purged.unwrap_err().to_string();
            assert!(error.contains(HANDED_OVER), "{case}: {error}");
            assert_eq!(asked, Vec::<String>::new(), "{case}: revoked");
            assert_eq!(held_keys(&keyring, &identity), identity, "{case}");
            assert!(
                dir_of(base, "standard").join("secrets.json").exists(),
                "{case}"
            );
            assert_eq!(port_owners(base), ["standard", "lokal"], "{case}");
            assert_eq!(workspace_dirs(base), ["lokal", "standard"], "{case}");
        } else {
            // Nothing to hand over: the file is not read, and the purge goes through.
            assert_eq!(purged.unwrap(), ResetOutcome::Revoked, "{case}");
            assert_eq!(asked, ["https://ah.example.com"], "{case}");
            assert_eq!(
                held_keys(&keyring, &identity),
                Vec::<String>::new(),
                "{case}"
            );
            assert_eq!(port_owners(base), ["lokal"], "{case}");
            assert_eq!(workspace_dirs(base), ["lokal"], "{case}");
        }
        // Never a key of another workspace: the RDP key may be `lokal`'s.
        assert_eq!(held_keys(&keyring, &rdp), rdp, "{case}");
        assert_eq!(
            fs::read_to_string(base.join(HANDED_OVER)).unwrap(),
            broken,
            "{case}"
        );
        assert_eq!(registry_bytes(base), registry, "{case}");
    }
}

#[test]
fn purge_goes_by_the_id_when_the_workspace_json_does_not_load() {
    for broken in [Some("{not json"), None] {
        let scratch = Scratch::new("purge-broken-meta");
        let base = &scratch.0;
        let keyring = MemoryKeyring::default();
        install(
            base,
            &[
                (
                    "standard",
                    meta(SyncMode::Server, "Standard", Some("https://ah.example.com")),
                ),
                (
                    "w-0a1b2c3d",
                    created(SyncMode::Server, "Kunde A", Some("https://ah.example.com")),
                ),
            ],
            false,
        );
        let meta_path = dir_of(base, "w-0a1b2c3d").join("workspace.json");
        match broken {
            Some(broken) => fs::write(&meta_path, broken).unwrap(),
            None => fs::remove_file(&meta_path).unwrap(),
        }
        let prefix = prefix_of("w-0a1b2c3d");
        let own = [behind(&prefix, &IDENTITY), behind(&prefix, &RDP)].concat();
        index(base, "w-0a1b2c3d", &behind(&prefix, &RDP));
        // The launcher made it: keys without a prefix are never its own.
        let others = [behind("", &IDENTITY), behind("", &RDP)].concat();
        store(&keyring, &own);
        store(&keyring, &others);
        write_port_map(
            base,
            &[("standard", "ssh", 6000), ("w-0a1b2c3d", "ssh", 23000)],
        );

        // Its server is not known: the identity goes here only.
        assert_eq!(
            purge_child(base, &keyring, "w-0a1b2c3d", no_revoke).unwrap(),
            ResetOutcome::LocalOnly,
            "{broken:?}"
        );

        assert_eq!(
            held_keys(&keyring, &own),
            Vec::<String>::new(),
            "{broken:?}"
        );
        assert_eq!(held_keys(&keyring, &others), others, "{broken:?}");
        assert_eq!(port_owners(base), ["standard"], "{broken:?}");
        assert_eq!(workspace_dirs(base), ["standard"], "{broken:?}");
    }
}

#[test]
fn a_purge_that_stops_on_the_way_runs_again() {
    let scratch = Scratch::new("purge-again");
    let base = &scratch.0;
    let keyring = MemoryKeyring::default();
    install(
        base,
        &[(
            "w-0a1b2c3d",
            created(SyncMode::Server, "Kunde A", Some("https://ah.example.com")),
        )],
        false,
    );
    let prefix = prefix_of("w-0a1b2c3d");
    let own = [behind(&prefix, &IDENTITY), behind(&prefix, &RDP)].concat();
    index(base, "w-0a1b2c3d", &behind(&prefix, &RDP));
    store(&keyring, &own);
    write_port_map(base, &[("w-0a1b2c3d", "ssh", 23000)]);
    // The port map cannot be locked: the purge stops after the keys.
    let blocker = base.join("port-registry.lock");
    fs::create_dir(&blocker).unwrap();

    let first = purge_child(base, &keyring, "w-0a1b2c3d", |_| ResetOutcome::Revoked);

    assert!(first.is_err(), "{first:?}");
    assert_eq!(held_keys(&keyring, &own), Vec::<String>::new());
    assert!(!dir_of(base, "w-0a1b2c3d").join("secrets.json").exists());
    assert!(dir_of(base, "w-0a1b2c3d").exists());

    fs::remove_dir(&blocker).unwrap();
    // Nothing is left to revoke now, as the real reset finds.
    let again = purge_child(base, &keyring, "w-0a1b2c3d", |_| ResetOutcome::NotEnrolled);

    assert_eq!(again.unwrap(), ResetOutcome::NotEnrolled);
    assert_eq!(port_owners(base), Vec::<String>::new());
    assert_eq!(workspace_dirs(base), Vec::<String>::new());
}

#[cfg(unix)]
#[test]
fn remove_dir_takes_a_link_and_leaves_what_it_points_to() {
    let scratch = Scratch::new("purge-link");
    let target = scratch.0.join("elsewhere");
    fs::create_dir_all(&target).unwrap();
    fs::write(target.join("keep"), "x").unwrap();
    let link = scratch.0.join("workspace");
    std::os::unix::fs::symlink(&target, &link).unwrap();

    super::delete::remove_dir(&link).unwrap();

    assert!(fs::symlink_metadata(&link).is_err());
    assert!(target.join("keep").exists());
}

#[test]
fn purge_goes_by_the_id_when_the_directory_is_gone() {
    let scratch = Scratch::new("purge-no-dir");
    let base = &scratch.0;
    let keyring = MemoryKeyring::default();
    install(
        base,
        &[("standard", meta(SyncMode::Local, "Standard", None))],
        false,
    );
    let mut registry = registry_of(base);
    registry.workspaces.push(RegistryEntry {
        id: id("w-0a1b2c3d"),
    });
    registry.store(base).unwrap();
    let own = behind(&prefix_of("w-0a1b2c3d"), &IDENTITY);
    let others = [behind("", &IDENTITY), behind("", &RDP)].concat();
    store(&keyring, &own);
    store(&keyring, &others);
    write_port_map(
        base,
        &[("standard", "ssh", 6000), ("w-0a1b2c3d", "ssh", 23000)],
    );

    assert_eq!(
        purge_child(base, &keyring, "w-0a1b2c3d", no_revoke).unwrap(),
        ResetOutcome::LocalOnly
    );

    assert_eq!(held_keys(&keyring, &own), Vec::<String>::new());
    assert_eq!(held_keys(&keyring, &others), others);
    assert_eq!(port_owners(base), ["standard"]);
    assert_eq!(
        workspace_dirs(base),
        ["standard"],
        "a purge made a directory"
    );
}

// ── T37: the keys from before workspaces go with the last migrated workspace ──

/// The connection `id` to `host:port` as `Admin` in `CORP`, as a connections file holds it.
fn rdp_connection(id: &str, host: &str, port: u16) -> Connection {
    Connection {
        id: id.to_string(),
        name: id.to_string(),
        kind: ConnectionKind::Rdp,
        host: Some(host.to_string()),
        port: Some(port),
        username: Some("Admin".to_string()),
        domain: Some("CORP".to_string()),
        key_path: None,
        url: None,
        notes: None,
        tags: Vec::new(),
        trust_cert: false,
        last_used: None,
        server_id: None,
        options: None,
    }
}

/// Makes `file` in the data dir of the workspace `ws` in `base` hold `connections`.
fn write_connections(base: &Path, ws: &str, file: &str, connections: &[Connection]) {
    fs::write(
        dir_of(base, ws).join(file),
        serde_json::to_vec(connections).unwrap(),
    )
    .unwrap();
}

/// The migrated workspace `ws`, as its process holds it.
fn migrated(ws: &str) -> workspace::Workspace {
    workspace::Workspace {
        id: id(ws),
        name: ws.to_string(),
        legacy_keys: true,
    }
}

#[test]
fn workspace_keys_a_key_a_migrated_workspace_takes_over_goes_with_the_last_one() {
    let scratch = Scratch::new("purge-taken-over");
    let base = &scratch.0;
    let keyring = MemoryKeyring::default();
    install(
        base,
        &[
            (
                "standard",
                meta(SyncMode::Server, "Standard", Some("https://ah.example.com")),
            ),
            ("lokal", meta(SyncMode::Local, "Lokal", None)),
            ("w-0a1b2c3d", created(SyncMode::Local, "Kunde A", None)),
        ],
        false,
    );
    // Stored before connection ids; no connections file names the connection.
    let legacy = "rdp|192.0.2.10|3390|admin|corp".to_string();
    let taken = "rdp|c1|192.0.2.10|3390|admin|corp".to_string();
    let of_created = behind(&prefix_of("w-0a1b2c3d"), &RDP);
    store(&keyring, std::slice::from_ref(&legacy));
    store(&keyring, &of_created);
    {
        let ctx = AppContext::with_secrets(base, Some(migrated("standard")), keyring.clone());
        let loaded = load_password_keyring(&ctx, &rdp_connection("c1", "192.0.2.10", 3390));
        assert_eq!(loaded.unwrap().as_deref(), Some("secret"));
    }
    assert_eq!(
        held_keys(&keyring, &[legacy.clone(), taken.clone()]),
        std::slice::from_ref(&taken)
    );
    let index: serde_json::Value =
        serde_json::from_slice(&fs::read(dir_of(base, "standard").join("secrets.json")).unwrap())
            .unwrap();
    assert_eq!(index, serde_json::json!({ "keys": [taken] }));

    // `lokal` may load it as well: the purge of `standard` hands it over.
    purge_child(base, &keyring, "standard", |_| ResetOutcome::Revoked).unwrap();
    assert_eq!(
        held_keys(&keyring, std::slice::from_ref(&taken)),
        std::slice::from_ref(&taken)
    );
    assert_eq!(handed_over(base), std::slice::from_ref(&taken));

    purge_child(base, &keyring, "lokal", no_revoke).unwrap();
    assert_eq!(held_keys(&keyring, &[taken]), Vec::<String>::new());
    assert_eq!(held_keys(&keyring, &of_created), of_created);
    assert_eq!(workspace_dirs(base), ["w-0a1b2c3d"]);
}

#[test]
fn workspace_keys_the_last_migrated_workspace_deletes_the_keys_its_connections_name() {
    for meta_loads in [true, false] {
        let case = format!("workspace.json loads: {meta_loads}");
        let scratch = Scratch::new("purge-unindexed");
        let base = &scratch.0;
        let keyring = MemoryKeyring::default();
        install(
            base,
            &[
                (
                    "server",
                    meta(SyncMode::Server, "Server", Some("https://ah.example.com")),
                ),
                ("w-0a1b2c3d", created(SyncMode::Local, "Kunde A", None)),
            ],
            false,
        );
        let to_elsewhere = rdp_connection("c1", "192.0.2.10", 3390);
        let to_here = rdp_connection("c2", "127.0.0.1", 3389);
        let ssh = Connection {
            kind: ConnectionKind::Ssh,
            ..rdp_connection("c3", "192.0.2.30", 22)
        };
        if meta_loads {
            write_connections(
                base,
                "server",
                "connections.json",
                &[to_elsewhere, to_here, ssh],
            );
        } else {
            // Its kind is not known: the connections in either file are its own.
            fs::write(dir_of(base, "server").join("workspace.json"), "{not json").unwrap();
            write_connections(base, "server", "connections.local.json", &[to_elsewhere]);
            write_connections(base, "server", "connections.json", &[to_here, ssh]);
        }
        // Stored before workspaces and never loaded since: no index names them.
        let unindexed = [
            "rdp|c1|192.0.2.10|3390|admin|corp",
            "rdp|192.0.2.10|3390|admin|corp",
            "rdp|c2|127.0.0.1|3389|admin|corp",
            // No load takes it over, as it may be any connection's to this machine; with
            // no migrated workspace left, it goes all the same.
            "rdp|127.0.0.1|3389|admin|corp",
        ]
        .map(String::from);
        let others = [
            // No RDP connection names them: another id, another target, an SSH one.
            "rdp|c9|192.0.2.10|3390|admin|corp".to_string(),
            "rdp|192.0.2.99|3389|admin|corp".to_string(),
            "rdp|c3|192.0.2.30|22|admin|corp".to_string(),
            "rdp|192.0.2.30|22|admin|corp".to_string(),
            // The same connection in a workspace made after the migration.
            format!(
                "{}rdp|c1|192.0.2.10|3390|admin|corp",
                prefix_of("w-0a1b2c3d")
            ),
            "tofu|cert|ah.example.com:443".to_string(),
        ];
        store(&keyring, &unindexed);
        store(&keyring, &others);

        purge_child(base, &keyring, "server", |_| ResetOutcome::Revoked).unwrap();

        assert_eq!(
            held_keys(&keyring, &unindexed),
            Vec::<String>::new(),
            "{case}"
        );
        assert_eq!(held_keys(&keyring, &others), others, "{case}");
        assert_eq!(workspace_dirs(base), ["w-0a1b2c3d"], "{case}");
    }
}

#[test]
fn workspace_keys_a_migrated_workspace_beside_another_hands_over_the_keys_its_connections_name() {
    let scratch = Scratch::new("purge-unindexed-shared");
    let base = &scratch.0;
    let keyring = MemoryKeyring::default();
    install(
        base,
        &[
            (
                "standard",
                meta(SyncMode::Server, "Standard", Some("https://ah.example.com")),
            ),
            ("lokal", meta(SyncMode::Local, "Lokal", None)),
        ],
        false,
    );
    let of_standard = rdp_connection("c1", "192.0.2.10", 3390);
    let of_lokal = rdp_connection("c5", "192.0.2.50", 3389);
    write_connections(
        base,
        "standard",
        "connections.json",
        std::slice::from_ref(&of_standard),
    );
    write_connections(
        base,
        "lokal",
        "connections.local.json",
        std::slice::from_ref(&of_lokal),
    );
    // Stored before workspaces and never loaded since: no index names them.
    let keys = [
        "rdp|192.0.2.10|3390|admin|corp",
        "rdp|c1|192.0.2.10|3390|admin|corp",
    ]
    .map(String::from);
    let own_of_lokal = "rdp|c5|192.0.2.50|3389|admin|corp".to_string();
    // No connection names it.
    let other = "rdp|192.0.2.99|3389|admin|corp".to_string();
    store(&keyring, &keys);
    store(&keyring, &[own_of_lokal.clone(), other.clone()]);

    purge_child(base, &keyring, "standard", |_| ResetOutcome::Revoked).unwrap();

    assert_eq!(held_keys(&keyring, &keys), keys);
    assert_eq!(handed_over(base), keys);
    {
        // They may be `lokal`'s: a connection there with the same id loads them.
        let ctx = &AppContext::with_secrets(base, Some(migrated("lokal")), keyring.clone());
        assert_eq!(
            load_password_keyring(ctx, &of_standard).unwrap().as_deref(),
            Some("secret")
        );
        assert_eq!(
            load_password_keyring(ctx, &of_lokal).unwrap().as_deref(),
            Some("secret")
        );
    }

    // The last migrated workspace deletes them with its own.
    purge_child(base, &keyring, "lokal", no_revoke).unwrap();
    assert_eq!(
        held_keys(
            &keyring,
            &[keys.as_slice(), &[own_of_lokal, other.clone()]].concat()
        ),
        [other]
    );
    assert!(!base.join(HANDED_OVER).exists());
    assert_eq!(workspace_dirs(base), Vec::<String>::new());
}

#[test]
fn workspace_keys_a_connections_file_that_does_not_load_stops_every_migrated_purge() {
    // (the content, whether another migrated workspace is there)
    let cases = [
        ("{not json", false),
        (
            r#"[{"id": "c1", "name": "geheim", "kind": "geheim"}]"#,
            false,
        ),
        ("{not json", true),
    ];
    for (content, beside) in cases {
        let case = format!("{content} beside another: {beside}");
        let scratch = Scratch::new("purge-connections-unreadable");
        let base = &scratch.0;
        let keyring = MemoryKeyring::default();
        let mut workspaces = vec![(
            "server",
            meta(SyncMode::Server, "Server", Some("https://ah.example.com")),
        )];
        if beside {
            workspaces.push(("lokal", meta(SyncMode::Local, "Lokal", None)));
        }
        install(base, &workspaces, false);
        let mut dirs: Vec<&str> = workspaces.iter().map(|(ws, _)| *ws).collect();
        dirs.sort_unstable();
        let path = dir_of(base, "server").join("connections.json");
        fs::write(&path, content).unwrap();
        let all = [behind("", &IDENTITY), behind("", &RDP)].concat();
        index(base, "server", &behind("", &RDP));
        store(&keyring, &all);
        write_port_map(base, &[("server", "ssh", 6000)]);
        let registry = registry_bytes(base);
        let mut asked = Vec::new();

        let error = purge_child(base, &keyring, "server", |url| {
            asked.push(url.to_string());
            ResetOutcome::Revoked
        })
        .unwrap_err()
        .to_string();

        // The file and where it breaks, never a value from it; nothing changed.
        assert!(error.contains("connections.json"), "{case}: {error}");
        assert!(!error.contains("geheim"), "{case}: {error}");
        assert_eq!(asked, Vec::<String>::new(), "{case}");
        assert_eq!(held_keys(&keyring, &all), all, "{case}");
        assert!(!base.join(HANDED_OVER).exists(), "{case}");
        assert_eq!(port_owners(base), ["server"], "{case}");
        assert_eq!(workspace_dirs(base), dirs, "{case}");
        assert_eq!(fs::read_to_string(&path).unwrap(), content, "{case}");
        assert_eq!(registry_bytes(base), registry, "{case}");
    }
}

/// (cert_pem, key_pem) of a self-signed leaf.
fn leaf() -> (String, String) {
    use rcgen::{CertificateParams, KeyPair, PKCS_ECDSA_P256_SHA256};
    let key = KeyPair::generate_for(&PKCS_ECDSA_P256_SHA256).unwrap();
    let cert = CertificateParams::new(vec![])
        .unwrap()
        .self_signed(&key)
        .unwrap();
    (cert.pem(), key.serialize_pem())
}

#[test]
fn purge_leaves_no_leaf_the_reset_remembers_for_an_enrollment_that_does_not_come() {
    let scratch = Scratch::new("purge-reset");
    let base = &scratch.0;
    let keyring = MemoryKeyring::default();
    // Held, not freed: nobody listens on the port, and no parallel test's server can be
    // handed it.
    let (_reserved, port) = crate::test_tls::refused_port();
    let url = format!("http://127.0.0.1:{port}");
    install(
        base,
        &[(
            "w-0a1b2c3d",
            created(SyncMode::Server, "Kunde A", Some(&url)),
        )],
        false,
    );
    let prefix = prefix_of("w-0a1b2c3d");
    let (cert, key) = leaf();
    keyring.set(&format!("{prefix}enroll|key"), &key).unwrap();
    keyring.set(&format!("{prefix}enroll|cert"), &cert).unwrap();
    keyring.set(&format!("{prefix}enroll|ca"), &cert).unwrap();
    let replaces = format!("{prefix}enroll|replaces");

    // The real reset, as `main.rs` hands it to the purge.
    let (ctx, meta) = purge_start(base, base, &keyring, "w-0a1b2c3d");
    let outcome = purge(&ctx, meta.as_ref(), |url| {
        let runtime = tokio::runtime::Builder::new_current_thread()
            .enable_all()
            .build()
            .unwrap();
        let outcome = runtime.block_on(enrollment::reset_identity(&ctx, url));
        assert!(
            keyring.get(&replaces).is_some(),
            "the server was out of reach, yet the reset remembered no leaf"
        );
        outcome
    })
    .unwrap();

    assert_eq!(outcome, ResetOutcome::LocalOnly);
    assert_eq!(
        held_keys(&keyring, &behind(&prefix, &IDENTITY)),
        Vec::<String>::new()
    );
    assert_eq!(workspace_dirs(base), Vec::<String>::new());
}

#[test]
fn purge_in_the_launcher_deletes_nothing() {
    let scratch = Scratch::new("purge-launcher");
    let base = &scratch.0;
    let keyring = MemoryKeyring::default();
    install(
        base,
        &[(
            "w-0a1b2c3d",
            created(SyncMode::Server, "Kunde A", Some("https://ah.example.com")),
        )],
        false,
    );
    let keys = [
        behind("", &IDENTITY),
        behind(&prefix_of("w-0a1b2c3d"), &IDENTITY),
    ]
    .concat();
    store(&keyring, &keys);
    write_port_map(base, &[("w-0a1b2c3d", "ssh", 23000)]);
    let meta = Meta::load(&dir_of(base, "w-0a1b2c3d")).unwrap();

    let result = purge(&launcher(base, &keyring), Some(&meta), |url| {
        Ok(no_revoke(url))
    });

    assert!(matches!(result, Err(AppError::Validation(_))), "{result:?}");
    assert_eq!(held_keys(&keyring, &keys), keys);
    assert_eq!(port_owners(base), ["w-0a1b2c3d"]);
    assert_eq!(workspace_dirs(base), ["w-0a1b2c3d"]);
}

/// Waits for `child` to end, as long as a loaded runner may need, and gives how it ended;
/// asked again, the child says the same.
#[cfg(any(target_os = "linux", windows))]
fn ended(child: &mut impl Spawned) -> ExitStatus {
    let deadline = Instant::now() + Duration::from_secs(30);
    let status = loop {
        if let Some(status) = child.try_wait().unwrap() {
            break status;
        }
        assert!(Instant::now() < deadline, "the program did not end");
        std::thread::sleep(PROBE);
    };
    assert_eq!(child.try_wait().unwrap(), Some(status), "asked again");
    status
}

/// The real start, a shell in place of this program: no app process starts in a test.
#[cfg(target_os = "linux")]
#[test]
fn a_detached_program_leads_a_group_of_its_own_without_stdio_and_its_end_is_seen() {
    use super::AppSpawner;

    let scratch = Scratch::new("detached");
    let report = scratch.0.join("report");
    // The shell writes its /proc stat line and where its stdio goes, then ends with 3. The
    // links are read before any output goes to the report: dash redirects in the shell
    // itself while a command runs.
    let script = r#"stdio="$(readlink /proc/$$/fd/0 /proc/$$/fd/1 /proc/$$/fd/2)"
read -r stat < /proc/$$/stat
printf '%s\n%s\n' "$stat" "$stdio" > "$1"
exit 3"#;

    let spawner = AppSpawner {
        program: PathBuf::from("/bin/sh"),
    };

    let mut child = spawner
        .spawn(&["-c", script, "sh", report.to_str().unwrap()])
        .unwrap();

    assert_eq!(ended(&mut child).code(), Some(3));
    let report = fs::read_to_string(&report).unwrap();
    let mut lines = report.lines();
    // pid (comm) state ppid pgrp …
    let stat: Vec<&str> = lines.next().unwrap().split(' ').collect();
    assert_eq!(stat[4], stat[0], "not a group of its own: {stat:?}");
    assert_eq!(
        lines.collect::<Vec<_>>(),
        ["/dev/null", "/dev/null", "/dev/null"]
    );
}

/// The real start on Windows, `cmd.exe` in place of this program: CreateProcess takes the
/// creation flags, and the end is seen. Runs only in the CI job rust-windows.
#[cfg(windows)]
#[test]
fn a_detached_program_starts_with_the_creation_flags_and_its_end_is_seen() {
    use super::AppSpawner;

    let program = std::env::var_os("ComSpec")
        .map(PathBuf::from)
        .unwrap_or_else(|| {
            PathBuf::from(std::env::var_os("SystemRoot").expect("SystemRoot is set"))
                .join("System32")
                .join("cmd.exe")
        });
    let spawner = AppSpawner { program };

    let mut child = spawner.spawn(&["/c", "exit", "3"]).unwrap();

    assert_eq!(ended(&mut child).code(), Some(3));
}

#[test]
fn after_an_update_the_program_at_the_old_path_starts() {
    use super::spawn::program_after_update;

    let replaced = PathBuf::from("/usr/bin/adminhelper-desktop (deleted)");
    let installed = Path::new("/usr/bin/adminhelper-desktop");

    assert_eq!(
        program_after_update(replaced.clone(), |path| path == installed),
        installed
    );
    // Gone without a successor: the path stays as it was, and the start names it.
    assert_eq!(program_after_update(replaced.clone(), |_| false), replaced);
    // A program that was not replaced is never asked about.
    assert_eq!(
        program_after_update(installed.to_path_buf(), |_| panic!("asked")),
        installed
    );
}
