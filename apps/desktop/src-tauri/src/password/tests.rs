// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

use std::cell::RefCell;
use std::collections::BTreeSet;
use std::fs;
use std::path::Path;
use std::time::Duration;

use super::termsrv::TermsrvEntry::{Foreign, Missing, Own};
use super::termsrv::*;
#[cfg(target_os = "windows")]
use super::termsrv_windows::*;
use super::*;
#[cfg(target_os = "windows")]
use crate::credman::*;
use crate::keyring_store::MemoryKeyring;
use crate::models::ConnectionKind;
use crate::workspace::WorkspaceId;

/// An app data dir of its own for one test case under the system temp dir, gone with the
/// guard.
struct Scratch(std::path::PathBuf);

impl Scratch {
    fn new(case: &str) -> Self {
        let dir = std::env::temp_dir().join(format!("ah-password-{case}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        Self(dir)
    }
}

impl Drop for Scratch {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}

fn rdp(
    host: Option<&str>,
    port: Option<u16>,
    user: Option<&str>,
    domain: Option<&str>,
) -> Connection {
    Connection {
        id: "c1".into(),
        name: "T".into(),
        kind: ConnectionKind::Rdp,
        host: host.map(String::from),
        port,
        username: user.map(String::from),
        domain: domain.map(String::from),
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

#[cfg(target_os = "windows")]
fn windows_read_credential(target: &str) -> Result<String, AppError> {
    windows_try_read_credential(target)?
        .ok_or_else(|| AppError::Keyring(format!("no entry {target}")))
}

#[test]
fn rdp_port_defaults_to_3389() {
    assert_eq!(rdp_port(&rdp(Some("h"), None, Some("u"), None)), 3389);
    assert_eq!(rdp_port(&rdp(Some("h"), Some(3390), Some("u"), None)), 3390);
}

/// `Host.COM:3390` as `Admin` in `CORP`, under the connection id `id`.
fn rdp_with_id(id: &str) -> Connection {
    Connection {
        id: id.into(),
        ..rdp(Some("Host.COM"), Some(3390), Some("Admin"), Some("CORP"))
    }
}

/// Where an RDP password for `rdp_with_id` was stored before keys carried the
/// connection id.
#[cfg(unix)]
const LEGACY_KEY: &str = "rdp|host.com|3390|admin|corp";

// The storage key is the credential cache key: it must be host/user/domain
// case-insensitive (so "Host"/"host" don't double-store) and carry the port.
#[test]
fn storage_key_lowercases_and_joins_fields() {
    let c = rdp(Some("Host.COM"), Some(3390), Some("Admin"), Some("CORP"));
    assert_eq!(
        rdp_storage_key(&c).as_deref(),
        Some("rdp|c1|host.com|3390|admin|corp")
    );
}

#[test]
fn storage_key_uses_default_port_and_empty_domain() {
    let c = rdp(Some("h"), None, Some("u"), None);
    assert_eq!(rdp_storage_key(&c).as_deref(), Some("rdp|c1|h|3389|u|"));
}

fn with_rdp_options(gateway: Option<&str>, nla: Option<bool>) -> Connection {
    let mut c = rdp_with_id("c1");
    c.options = Some(crate::models::ConnectionOptions {
        ssh: None,
        rdp: Some(crate::models::RdpConnectionOptions {
            gateway: gateway.map(String::from),
            nla,
            ..Default::default()
        }),
    });
    c
}

#[test]
fn storage_key_carries_the_gateway_and_nla_off() {
    let plain = rdp_storage_key(&rdp_with_id("c1"));
    assert_eq!(plain.as_deref(), Some("rdp|c1|host.com|3390|admin|corp"));
    // Without a route the key stays the one passwords were stored under before.
    for (gateway, nla) in [(None, None), (None, Some(true)), (Some("  "), None)] {
        assert_eq!(
            rdp_storage_key(&with_rdp_options(gateway, nla)),
            plain,
            "{gateway:?} {nla:?}"
        );
    }
    assert_eq!(
        rdp_storage_key(&with_rdp_options(Some(" GW.example:443 "), None)).as_deref(),
        Some("rdp|c1|host.com|3390|admin|corp|gw=gw.example:443")
    );
    assert_eq!(
        rdp_storage_key(&with_rdp_options(None, Some(false))).as_deref(),
        Some("rdp|c1|host.com|3390|admin|corp|nla=off")
    );
    assert_eq!(
        rdp_storage_key(&with_rdp_options(Some("gw.example"), Some(false))).as_deref(),
        Some("rdp|c1|host.com|3390|admin|corp|gw=gw.example|nla=off")
    );
    assert_ne!(
        rdp_storage_key(&with_rdp_options(Some("a.example"), None)),
        rdp_storage_key(&with_rdp_options(Some("b.example"), None))
    );
}

#[test]
fn storage_key_keeps_the_connection_id_as_it_is() {
    assert_eq!(
        rdp_storage_key(&rdp_with_id("Conn-A")).as_deref(),
        Some("rdp|Conn-A|host.com|3390|admin|corp")
    );
}

// Two connections to the same target, user and domain, e.g. from two servers,
// keep their passwords apart.
#[test]
fn storage_key_differs_by_connection_id() {
    let a = rdp_storage_key(&rdp_with_id("a"));
    let b = rdp_storage_key(&rdp_with_id("b"));
    assert!(a.is_some() && b.is_some());
    assert_ne!(a, b);
}

#[test]
fn storage_key_is_none_for_an_empty_id_or_one_with_the_separator() {
    for id in ["", "a|b", "|"] {
        let c = rdp_with_id(id);
        assert!(rdp_storage_key(&c).is_none(), "{id:?}");
        assert!(
            matches!(rdp_storage_key_required(&c), Err(AppError::Validation(_))),
            "{id:?}"
        );
    }
}

#[test]
fn storage_key_is_none_without_host_or_user() {
    assert!(rdp_storage_key(&rdp(None, None, Some("u"), None)).is_none());
    assert!(rdp_storage_key(&rdp(Some("h"), None, None, None)).is_none());
    assert!(rdp_storage_key(&rdp(Some("   "), None, Some("u"), None)).is_none());
}

#[test]
fn storage_key_required_errors_when_host_or_user_missing() {
    assert!(rdp_storage_key_required(&rdp(None, None, Some("u"), None)).is_err());
    assert!(rdp_storage_key_required(&rdp(Some("h"), None, None, None)).is_err());
    assert_eq!(
        rdp_storage_key_required(&rdp(Some("H"), Some(3389), Some("U"), None)).unwrap(),
        "rdp|c1|h|3389|u|"
    );
}

// The keyring tests up to R-0431 run in the migrated workspace, whose keys carry
// no prefix: the key names in them are its keys.

#[cfg(unix)]
#[test]
fn a_stored_password_belongs_to_one_connection() {
    let keyring = MemoryKeyring::default();
    let base = Scratch::new("one-connection");
    let ctx = &serving(&base.0, standard(), &keyring);
    let a = rdp_with_id("a");
    let b = rdp_with_id("b");
    save_password(ctx, &a, "secret-a").unwrap();
    assert!(password_state(ctx, &a).unwrap().stored);
    assert!(!password_state(ctx, &b).unwrap().stored);
    assert_eq!(
        load_password_keyring(ctx, &a).unwrap().as_deref(),
        Some("secret-a")
    );
    assert_eq!(load_password_keyring(ctx, &b).unwrap(), None);
}

#[cfg(unix)]
#[test]
fn a_legacy_password_goes_to_the_first_connection_that_loads_it() {
    let keyring = MemoryKeyring::default();
    let base = Scratch::new("first-load");
    let ctx = &serving(&base.0, standard(), &keyring);
    keyring.set(LEGACY_KEY, "old").unwrap();
    let a = rdp_with_id("a");
    let b = rdp_with_id("b");

    // The state finds the legacy entry for both and leaves it where it is.
    assert!(password_state(ctx, &a).unwrap().stored);
    assert!(password_state(ctx, &b).unwrap().stored);
    assert_eq!(keyring.try_get(LEGACY_KEY).unwrap().as_deref(), Some("old"));

    assert_eq!(
        load_password_keyring(ctx, &a).unwrap().as_deref(),
        Some("old")
    );
    assert_eq!(
        keyring
            .try_get("rdp|a|host.com|3390|admin|corp")
            .unwrap()
            .as_deref(),
        Some("old")
    );
    assert_eq!(keyring.try_get(LEGACY_KEY).unwrap(), None);
    assert_eq!(
        load_password_keyring(ctx, &a).unwrap().as_deref(),
        Some("old")
    );

    assert!(!password_state(ctx, &b).unwrap().stored);
    assert_eq!(load_password_keyring(ctx, &b).unwrap(), None);
}

#[cfg(unix)]
#[test]
fn the_connection_key_wins_over_a_legacy_entry() {
    let keyring = MemoryKeyring::default();
    let base = Scratch::new("key-wins");
    let ctx = &serving(&base.0, standard(), &keyring);
    let a = rdp_with_id("a");
    save_password(ctx, &a, "new").unwrap();
    keyring.set(LEGACY_KEY, "old").unwrap();
    assert_eq!(
        load_password_keyring(ctx, &a).unwrap().as_deref(),
        Some("new")
    );
    assert_eq!(keyring.try_get(LEGACY_KEY).unwrap().as_deref(), Some("old"));
}

#[cfg(unix)]
#[test]
fn saving_writes_only_the_connection_key() {
    let keyring = MemoryKeyring::default();
    let base = Scratch::new("save-key-only");
    let ctx = &serving(&base.0, standard(), &keyring);
    save_password(ctx, &rdp_with_id("a"), "secret").unwrap();
    assert_eq!(
        keyring
            .try_get("rdp|a|host.com|3390|admin|corp")
            .unwrap()
            .as_deref(),
        Some("secret")
    );
    assert_eq!(keyring.try_get(LEGACY_KEY).unwrap(), None);
}

#[cfg(unix)]
#[test]
fn deleting_removes_the_connection_key_and_the_legacy_entry() {
    let keyring = MemoryKeyring::default();
    let base = Scratch::new("delete-both");
    let ctx = &serving(&base.0, standard(), &keyring);
    let a = rdp_with_id("a");
    save_password(ctx, &a, "new").unwrap();
    keyring.set(LEGACY_KEY, "old").unwrap();
    delete_password(ctx, &a).unwrap();
    assert_eq!(
        keyring.try_get("rdp|a|host.com|3390|admin|corp").unwrap(),
        None
    );
    assert_eq!(keyring.try_get(LEGACY_KEY).unwrap(), None);
    assert!(!password_state(ctx, &a).unwrap().stored);
}

#[cfg(unix)]
#[test]
fn a_connection_without_a_key_stores_and_takes_over_nothing() {
    let keyring = MemoryKeyring::default();
    let base = Scratch::new("no-key");
    let ctx = &serving(&base.0, standard(), &keyring);
    keyring.set(LEGACY_KEY, "old").unwrap();
    for id in ["", "a|b"] {
        let c = rdp_with_id(id);
        assert!(!password_state(ctx, &c).unwrap().stored, "{id:?}");
        assert_eq!(load_password_keyring(ctx, &c).unwrap(), None, "{id:?}");
        assert!(
            matches!(save_password(ctx, &c, "x"), Err(AppError::Validation(_))),
            "{id:?}"
        );
        delete_password(ctx, &c).unwrap();
    }
    for key in [
        "rdp||host.com|3390|admin|corp",
        "rdp|a|b|host.com|3390|admin|corp",
    ] {
        assert_eq!(keyring.try_get(key).unwrap(), None, "{key}");
    }
    assert_eq!(keyring.try_get(LEGACY_KEY).unwrap().as_deref(), Some("old"));
}

/// Hosts that name this machine.
#[cfg(unix)]
const THIS_MACHINE: &[&str] = &[
    "127.0.0.1",
    "localhost",
    "LocalHost",
    "::1",
    "127.0.0.2",
    "[::1]",
    "::ffff:127.0.0.1",
    "[::ffff:127.0.0.1]",
    "0.0.0.0",
    "::",
    "localhost.",
    "LOCALHOST.",
    "app.localhost",
];

/// The connection `a` to `host:3390` as `Admin` in `CORP`, its key and the
/// legacy key of its target.
#[cfg(unix)]
fn rdp_to(host: &str) -> (Connection, String, String) {
    let connection = Connection {
        id: "a".into(),
        ..rdp(Some(host), Some(3390), Some("Admin"), Some("CORP"))
    };
    let target = format!("{}|3390|admin|corp", host.to_lowercase());
    (
        connection,
        format!("rdp|a|{target}"),
        format!("rdp|{target}"),
    )
}

// Connections of different servers can name the same target on this machine,
// e.g. 127.0.0.1 and the same port, so a legacy entry for it may belong to
// any of them.
#[cfg(unix)]
#[test]
fn no_connection_takes_over_a_legacy_entry_for_this_machine() {
    let keyring = MemoryKeyring::default();
    let base = Scratch::new("this-machine");
    let ctx = &serving(&base.0, standard(), &keyring);
    for &host in THIS_MACHINE {
        let (c, key, legacy) = rdp_to(host);
        keyring.set(&legacy, "old").unwrap();
        assert!(!password_state(ctx, &c).unwrap().stored, "{host}");
        assert_eq!(load_password_keyring(ctx, &c).unwrap(), None, "{host}");
        assert_eq!(keyring.try_get(&key).unwrap(), None, "{host}");
        assert_eq!(
            keyring.try_get(&legacy).unwrap().as_deref(),
            Some("old"),
            "{host}"
        );

        // The connection's own key still works for such a target.
        save_password(ctx, &c, "new").unwrap();
        assert!(password_state(ctx, &c).unwrap().stored, "{host}");
        assert_eq!(
            load_password_keyring(ctx, &c).unwrap().as_deref(),
            Some("new"),
            "{host}"
        );
        assert_eq!(
            keyring.try_get(&legacy).unwrap().as_deref(),
            Some("old"),
            "{host}"
        );
        keyring.delete(&key).unwrap();
    }
}

#[cfg(unix)]
#[test]
fn a_legacy_entry_for_another_host_is_still_taken_over() {
    let keyring = MemoryKeyring::default();
    let base = Scratch::new("other-host");
    let ctx = &serving(&base.0, standard(), &keyring);
    for host in [
        "192.0.2.10",
        "2001:db8::1",
        "localhost.example.com",
        "127.example.com",
        "notlocalhost",
    ] {
        let (c, key, legacy) = rdp_to(host);
        keyring.set(&legacy, "old").unwrap();
        assert!(password_state(ctx, &c).unwrap().stored, "{host}");
        assert_eq!(
            load_password_keyring(ctx, &c).unwrap().as_deref(),
            Some("old"),
            "{host}"
        );
        assert_eq!(
            keyring.try_get(&key).unwrap().as_deref(),
            Some("old"),
            "{host}"
        );
        assert_eq!(keyring.try_get(&legacy).unwrap(), None, "{host}");
    }
}

#[cfg(unix)]
#[test]
fn deleting_removes_a_legacy_entry_for_this_machine() {
    let keyring = MemoryKeyring::default();
    let base = Scratch::new("delete-this-machine");
    let ctx = &serving(&base.0, standard(), &keyring);
    for &host in THIS_MACHINE {
        let (c, _, legacy) = rdp_to(host);
        keyring.set(&legacy, "old").unwrap();
        delete_password(ctx, &c).unwrap();
        assert_eq!(keyring.try_get(&legacy).unwrap(), None, "{host}");
    }
}

// ── R-0431: RDP passwords per workspace ────────────────────────────────

/// A migrated workspace: its keys carry no prefix, as before workspaces.
fn standard() -> Workspace {
    Workspace {
        id: WorkspaceId::parse("standard").unwrap(),
        name: "Standard".to_string(),
        legacy_keys: true,
    }
}

/// A workspace created after the migration: its keys carry its id.
fn created(id: &str) -> Workspace {
    Workspace::for_test(id)
}

/// The process of `workspace` in `base` with the keyring `keyring`.
fn serving(base: &Path, workspace: Workspace, keyring: &MemoryKeyring) -> AppContext {
    AppContext::with_secrets(base, Some(workspace), keyring.clone())
}

/// The launcher in `base` with the keyring `keyring`.
#[cfg(unix)]
fn launcher(base: &Path, keyring: &MemoryKeyring) -> AppContext {
    AppContext::with_secrets(base, None, keyring.clone())
}

/// The key of the connection `a` in the migrated workspace, as desktop-hardening stored it.
#[cfg(unix)]
const STANDARD_KEY: &str = "rdp|a|host.com|3390|admin|corp";

#[cfg(unix)]
#[test]
fn workspace_keys_standard_keeps_its_keys_and_takes_over_a_legacy_entry() {
    let keyring = MemoryKeyring::default();
    let base = Scratch::new("ws-standard");
    let ctx = &serving(&base.0, standard(), &keyring);
    let a = rdp_with_id("a");

    keyring.set(LEGACY_KEY, "old").unwrap();
    assert!(password_state(ctx, &a).unwrap().stored);
    assert_eq!(
        load_password_keyring(ctx, &a).unwrap().as_deref(),
        Some("old")
    );
    assert_eq!(
        keyring.try_get(STANDARD_KEY).unwrap().as_deref(),
        Some("old")
    );
    assert_eq!(keyring.try_get(LEGACY_KEY).unwrap(), None);

    save_password(ctx, &a, "new").unwrap();
    assert_eq!(
        keyring.try_get(STANDARD_KEY).unwrap().as_deref(),
        Some("new")
    );
}

#[cfg(unix)]
#[test]
fn workspace_keys_two_new_workspaces_keep_their_rdp_passwords_apart() {
    let keyring = MemoryKeyring::default();
    let base = Scratch::new("ws-two");
    let a = rdp_with_id("a");
    let first = created("w-0a1b2c3d");
    let first_key = format!("{}{STANDARD_KEY}", first.keyring_prefix());
    {
        let ctx = &serving(&base.0, first, &keyring);
        save_password(ctx, &a, "first").unwrap();
        assert!(password_state(ctx, &a).unwrap().stored);
    }
    assert_eq!(
        keyring.try_get(&first_key).unwrap().as_deref(),
        Some("first")
    );
    assert_eq!(keyring.try_get(STANDARD_KEY).unwrap(), None);

    // The same connection id in another workspace, e.g. the same server twice.
    let ctx = &serving(&base.0, created("w-4e5f6a7b"), &keyring);
    assert!(!password_state(ctx, &a).unwrap().stored);
    assert_eq!(load_password_keyring(ctx, &a).unwrap(), None);
    save_password(ctx, &a, "second").unwrap();
    assert_eq!(
        load_password_keyring(ctx, &a).unwrap().as_deref(),
        Some("second")
    );
    delete_password(ctx, &a).unwrap();
    assert_eq!(
        keyring.try_get(&first_key).unwrap().as_deref(),
        Some("first")
    );
}

// A new workspace has no entries from before workspaces: those of the migrated workspaces
// stay theirs, whether under the old key or under the key with the connection id.
#[cfg(unix)]
#[test]
fn workspace_keys_a_new_workspace_reads_and_deletes_no_key_of_the_migrated_ones() {
    let keyring = MemoryKeyring::default();
    let base = Scratch::new("ws-no-legacy");
    keyring.set(LEGACY_KEY, "old").unwrap();
    keyring.set(STANDARD_KEY, "standard").unwrap();
    let ctx = &serving(&base.0, created("w-0a1b2c3d"), &keyring);
    let a = rdp_with_id("a");

    assert!(!password_state(ctx, &a).unwrap().stored);
    assert_eq!(load_password_keyring(ctx, &a).unwrap(), None);
    delete_password(ctx, &a).unwrap();

    assert_eq!(keyring.try_get(LEGACY_KEY).unwrap().as_deref(), Some("old"));
    assert_eq!(
        keyring.try_get(STANDARD_KEY).unwrap().as_deref(),
        Some("standard")
    );
}

#[cfg(unix)]
#[test]
fn workspace_keys_the_launcher_reads_and_writes_no_rdp_password() {
    let keyring = MemoryKeyring::default();
    let base = Scratch::new("ws-launcher");
    keyring.set(LEGACY_KEY, "old").unwrap();
    keyring.set(STANDARD_KEY, "standard").unwrap();
    let a = rdp_with_id("a");

    assert!(password_state(&launcher(&base.0, &keyring), &a).is_err());
    assert!(load_password_keyring(&launcher(&base.0, &keyring), &a).is_err());
    assert!(save_password(&launcher(&base.0, &keyring), &a, "new").is_err());
    assert!(delete_password(&launcher(&base.0, &keyring), &a).is_err());

    // Nothing fell back to the keys without a prefix.
    assert_eq!(keyring.try_get(LEGACY_KEY).unwrap().as_deref(), Some("old"));
    assert_eq!(
        keyring.try_get(STANDARD_KEY).unwrap().as_deref(),
        Some("standard")
    );
}

/// The index of the RDP keys in the data dir of `workspace` under the app data dir `base`.
fn index_path(base: &std::path::Path, workspace: &Workspace) -> std::path::PathBuf {
    workspace.data_dir(base).join("secrets.json")
}

fn index_of(path: &std::path::Path) -> serde_json::Value {
    serde_json::from_slice(&std::fs::read(path).unwrap()).unwrap()
}

#[cfg(unix)]
#[test]
fn workspace_keys_the_index_lists_each_saved_key_until_it_is_deleted() {
    use std::os::unix::fs::PermissionsExt;
    let keyring = MemoryKeyring::default();
    let base = Scratch::new("ws-index");
    let workspace = created("w-0a1b2c3d");
    let prefix = workspace.keyring_prefix();
    let index = index_path(&base.0, &workspace);
    let ctx = &serving(&base.0, workspace, &keyring);
    let (a, b) = (rdp_with_id("a"), rdp_with_id("b"));
    let key_a = format!("{prefix}{STANDARD_KEY}");
    let key_b = format!("{prefix}rdp|b|host.com|3390|admin|corp");

    save_password(ctx, &b, "secret-b").unwrap();
    save_password(ctx, &a, "secret-a").unwrap();
    save_password(ctx, &a, "secret-a again").unwrap();

    assert_eq!(
        index_of(&index),
        serde_json::json!({ "keys": [key_a, key_b] })
    );
    assert!(!std::fs::read_to_string(&index).unwrap().contains("secret"));
    let mode = std::fs::metadata(&index).unwrap().permissions().mode() & 0o777;
    assert_eq!(mode, 0o600);
    let names: Vec<_> = std::fs::read_dir(index.parent().unwrap())
        .unwrap()
        .map(|entry| entry.unwrap().file_name())
        .collect();
    assert_eq!(names, ["secrets.json"], "no temp file left");

    delete_password(ctx, &a).unwrap();
    assert_eq!(index_of(&index), serde_json::json!({ "keys": [key_b] }));
    delete_password(ctx, &a).unwrap();
    delete_password(ctx, &b).unwrap();
    assert_eq!(index_of(&index), serde_json::json!({ "keys": [] }));
}

#[cfg(unix)]
#[test]
fn workspace_keys_each_workspace_keeps_its_own_index() {
    let keyring = MemoryKeyring::default();
    let base = Scratch::new("ws-index-own");
    let a = rdp_with_id("a");
    let created = created("w-0a1b2c3d");
    let created_key = format!("{}{STANDARD_KEY}", created.keyring_prefix());
    let created_index = index_path(&base.0, &created);
    let standard_index = index_path(&base.0, &standard());
    {
        let ctx = &serving(&base.0, standard(), &keyring);
        save_password(ctx, &a, "standard").unwrap();
    }
    let ctx = &serving(&base.0, created, &keyring);
    save_password(ctx, &a, "created").unwrap();

    assert_eq!(
        index_of(&standard_index),
        serde_json::json!({ "keys": [STANDARD_KEY] })
    );
    assert_eq!(
        index_of(&created_index),
        serde_json::json!({ "keys": [created_key] })
    );
}

// A key in the keyring that the index does not name would outlive the deletion of its
// workspace, so the name goes first.
#[cfg(unix)]
#[test]
fn workspace_keys_the_index_names_the_key_before_the_password_is_written() {
    let base = Scratch::new("ws-index-first");
    let workspace = created("w-0a1b2c3d");
    let key = format!("{}{STANDARD_KEY}", workspace.keyring_prefix());
    let index = index_path(&base.0, &workspace);
    let ctx = &AppContext::for_test(&base.0, Some(workspace));

    // Without a keyring every write fails, as a locked one would.
    assert!(save_password(ctx, &rdp_with_id("a"), "secret").is_err());

    assert_eq!(index_of(&index), serde_json::json!({ "keys": [key] }));
}

#[cfg(unix)]
#[test]
fn workspace_keys_a_broken_index_stores_no_password() {
    let keyring = MemoryKeyring::default();
    let base = Scratch::new("ws-index-broken");
    let workspace = created("w-0a1b2c3d");
    let key = format!("{}{STANDARD_KEY}", workspace.keyring_prefix());
    let index = index_path(&base.0, &workspace);
    std::fs::create_dir_all(index.parent().unwrap()).unwrap();
    std::fs::write(&index, "{not json").unwrap();
    let ctx = &serving(&base.0, workspace, &keyring);

    assert!(save_password(ctx, &rdp_with_id("a"), "secret").is_err());

    assert_eq!(keyring.try_get(&key).unwrap(), None);
    assert_eq!(std::fs::read_to_string(&index).unwrap(), "{not json");
}

#[cfg(unix)]
#[test]
fn workspace_keys_neither_the_launcher_nor_a_delete_without_a_key_writes_an_index() {
    let keyring = MemoryKeyring::default();
    let base = Scratch::new("ws-index-none");
    let a = rdp_with_id("a");

    assert!(save_password(&launcher(&base.0, &keyring), &a, "secret").is_err());
    assert!(delete_password(&launcher(&base.0, &keyring), &a).is_err());
    let ctx = &serving(&base.0, created("w-0a1b2c3d"), &keyring);
    delete_password(ctx, &a).unwrap();

    assert_eq!(std::fs::read_dir(&base.0).unwrap().count(), 0);
}

// A key from before workspaces stands in no index: a migrated workspace names it once it
// loads it, so the purge of the last migrated workspace deletes it (T37).
#[test]
fn workspace_keys_a_migrated_workspace_names_each_key_from_before_workspaces_it_loads() {
    let keyring = MemoryKeyring::default();
    let base = Scratch::new("ws-index-load");
    let index = index_path(&base.0, &standard());
    let ctx = &serving(&base.0, standard(), &keyring);
    let (a, b, c) = (rdp_with_id("a"), rdp_with_id("b"), rdp_with_id("c"));
    let key_a = "rdp|a|host.com|3390|admin|corp";
    let key_b = "rdp|b|host.com|3390|admin|corp";
    // Stored before connection ids, and with them before workspaces.
    keyring.set("rdp|host.com|3390|admin|corp", "old").unwrap();
    keyring.set(key_b, "b").unwrap();

    assert_eq!(
        load_password_keyring(ctx, &a).unwrap().as_deref(),
        Some("old")
    );
    assert_eq!(index_of(&index), serde_json::json!({ "keys": [key_a] }));
    assert_eq!(
        load_password_keyring(ctx, &b).unwrap().as_deref(),
        Some("b")
    );
    assert_eq!(
        load_password_keyring(ctx, &a).unwrap().as_deref(),
        Some("old")
    );
    assert_eq!(load_password_keyring(ctx, &c).unwrap(), None);
    assert_eq!(
        index_of(&index),
        serde_json::json!({ "keys": [key_a, key_b] })
    );
    assert_eq!(keyring.try_get(key_a).unwrap().as_deref(), Some("old"));

    // A workspace made after the migration names its keys on the save, not on a load.
    let created = created("w-0a1b2c3d");
    let created_index = index_path(&base.0, &created);
    keyring
        .set(&format!("{}{key_a}", created.keyring_prefix()), "created")
        .unwrap();
    let ctx = &serving(&base.0, created, &keyring);
    assert_eq!(
        load_password_keyring(ctx, &a).unwrap().as_deref(),
        Some("created")
    );
    assert!(!created_index.exists());
}

// Taken over, the key would stand in no index: the entry from before stays where it is.
#[test]
fn workspace_keys_a_broken_index_takes_over_no_key_from_before_workspaces() {
    let keyring = MemoryKeyring::default();
    let base = Scratch::new("ws-index-load-broken");
    let index = index_path(&base.0, &standard());
    std::fs::create_dir_all(index.parent().unwrap()).unwrap();
    std::fs::write(&index, "{not json").unwrap();
    let ctx = &serving(&base.0, standard(), &keyring);
    let legacy = "rdp|host.com|3390|admin|corp";
    keyring.set(legacy, "old").unwrap();

    assert!(load_password_keyring(ctx, &rdp_with_id("a")).is_err());

    assert_eq!(keyring.try_get(legacy).unwrap().as_deref(), Some("old"));
    assert_eq!(
        keyring.try_get("rdp|a|host.com|3390|admin|corp").unwrap(),
        None
    );
    assert_eq!(std::fs::read_to_string(&index).unwrap(), "{not json");
}

// ── R-0431: TERMSRV just in time for mstsc ─────────────────────────────

/// Another target and this machine, both at port 3390 in the plans below.
const ELSEWHERE: &str = "192.0.2.10";
const HERE: &str = "127.0.0.1";

/// The steps named in `steps` for `host` at port 3390; `clear` stands for both names.
fn termsrv_steps(host: &str, steps: &[&str]) -> Vec<TermsrvStep> {
    let target = format!("TERMSRV/{host}:3390");
    steps
        .iter()
        .flat_map(|&step| match step {
            "clear" => vec![
                TermsrvStep::Clear(target.clone()),
                TermsrvStep::Clear(format!("TERMSRV/{host}")),
            ],
            "discard" => vec![TermsrvStep::Discard(target.clone())],
            "keep" => vec![TermsrvStep::Keep(target.clone())],
            "write" => vec![TermsrvStep::Write(target.clone())],
            "launch" => vec![TermsrvStep::Launch],
            "remove" => vec![TermsrvStep::Remove {
                target: target.clone(),
                after: TERMSRV_HOLD,
            }],
            other => panic!("no step {other}"),
        })
        .collect()
}

#[test]
fn termsrv_plan_holds_a_stored_password_only_for_the_start() {
    assert_eq!(
        termsrv_plan(ELSEWHERE, 3390, false, Missing, true),
        termsrv_steps(ELSEWHERE, &["write", "launch", "remove"])
    );
}

// An entry for another target may be the user's own; mstsc uses it as before.
#[test]
fn termsrv_plan_without_a_password_leaves_the_entry_of_another_target() {
    for entry in [Missing, Foreign] {
        assert_eq!(
            termsrv_plan(ELSEWHERE, 3390, false, entry, false),
            termsrv_steps(ELSEWHERE, &["launch"]),
            "{entry:?}"
        );
    }
}

// The rest of an earlier start, perhaps of another connection, after a crash or past its
// time: mstsc would take its password for this start, which has none (T39). At worst mstsc
// asks for the password.
#[test]
fn termsrv_plan_without_a_password_discards_the_rest_of_an_earlier_start() {
    assert_eq!(
        termsrv_plan(ELSEWHERE, 3390, false, Own, false),
        termsrv_steps(ELSEWHERE, &["discard", "launch"])
    );
}

// A port on this machine may lead to another server than when its entry was written,
// and mstsc would send that server the password.
#[test]
fn termsrv_plan_clears_the_entry_for_this_machine_even_without_a_password() {
    assert_eq!(
        termsrv_plan(HERE, 3390, true, Missing, false),
        termsrv_steps(HERE, &["clear", "launch"])
    );
}

// Whatever the entry under its name holds, with or without the marker, it goes first.
#[test]
fn termsrv_plan_clears_the_entry_for_this_machine_before_it_writes_the_password() {
    for entry in [Missing, Own, Foreign] {
        assert_eq!(
            termsrv_plan(HERE, 3390, true, entry, true),
            termsrv_steps(HERE, &["clear", "write", "launch", "remove"]),
            "{entry:?}"
        );
    }
}

// `CredWriteW` would replace it: the user's own entry (`cmdkey`) or the password of a
// version before R-0431. mstsc takes that one.
#[test]
fn termsrv_plan_writes_over_no_entry_of_another_target_without_the_marker() {
    assert_eq!(
        termsrv_plan(ELSEWHERE, 3390, false, Foreign, true),
        termsrv_steps(ELSEWHERE, &["keep", "launch"])
    );
}

// The rest of a start that could not remove it, e.g. after a crash.
#[test]
fn termsrv_plan_writes_over_the_rest_of_an_earlier_start() {
    assert_eq!(
        termsrv_plan(ELSEWHERE, 3390, false, Own, true),
        termsrv_steps(ELSEWHERE, &["write", "launch", "remove"])
    );
}

// Which of the two names mstsc looks up for this machine is not verified, so both go, at
// 3389 as well; the one written is the name this app has always used.
#[test]
fn termsrv_plan_at_the_default_port_writes_the_name_without_it_and_clears_both() {
    assert_eq!(
        termsrv_plan("localhost", 3389, true, Missing, true),
        vec![
            TermsrvStep::Clear("TERMSRV/localhost:3389".to_string()),
            TermsrvStep::Clear("TERMSRV/localhost".to_string()),
            TermsrvStep::Write("TERMSRV/localhost".to_string()),
            TermsrvStep::Launch,
            TermsrvStep::Remove {
                target: "TERMSRV/localhost".to_string(),
                after: TERMSRV_HOLD,
            },
        ]
    );
}

/// The plans for the RDP host `host`, which carries a port, at `port`, with and without a
/// stored password, against the names `clear` of the entries they delete first.
fn assert_plans_of_a_host_with_a_port(host: &str, port: u16, clear: &[&str]) {
    let target = termsrv_name(host, port);
    let cleared = || {
        clear
            .iter()
            .map(|name| TermsrvStep::Clear(name.to_string()))
    };
    let with_password: Vec<_> = cleared()
        .chain([
            TermsrvStep::Write(target.clone()),
            TermsrvStep::Launch,
            TermsrvStep::Remove {
                target: target.clone(),
                after: TERMSRV_HOLD,
            },
        ])
        .collect();
    let without: Vec<_> = cleared().chain([TermsrvStep::Launch]).collect();
    assert_eq!(
        termsrv_plan(host, port, true, Missing, true),
        with_password,
        "{host} at {port}"
    );
    assert_eq!(
        termsrv_plan(host, port, true, Missing, false),
        without,
        "{host} at {port}"
    );
}

// mstsc gets `full address:s:127.0.0.1:6000:3390`: which of the two ports it takes is not
// verified (T8), nor under which name it looks up (spike, point 4), so the names of the host
// part at either port go as well.
#[test]
fn termsrv_plan_clears_the_names_of_a_host_with_a_port_at_either_port() {
    assert_plans_of_a_host_with_a_port(
        "127.0.0.1:6000",
        3390,
        &[
            "TERMSRV/127.0.0.1:6000:3390",
            "TERMSRV/127.0.0.1:6000",
            "TERMSRV/127.0.0.1:3390",
            "TERMSRV/127.0.0.1",
        ],
    );
}

// The names of the host part carry the port at 3389 too, as both names of a plain host do
// (`termsrv_plan_at_the_default_port_writes_the_name_without_it_and_clears_both`): mstsc may
// take 3389 from `full address:s:127.0.0.1:6000:3389` and look up the name with it.
#[test]
fn termsrv_plan_clears_the_names_of_a_host_with_a_port_at_the_default_port() {
    assert_plans_of_a_host_with_a_port(
        "127.0.0.1:6000",
        3389,
        &[
            "TERMSRV/127.0.0.1:6000:3389",
            "TERMSRV/127.0.0.1:6000",
            "TERMSRV/127.0.0.1:3389",
            "TERMSRV/127.0.0.1",
        ],
    );
    assert_plans_of_a_host_with_a_port(
        "127.0.0.1:3389",
        3390,
        &[
            "TERMSRV/127.0.0.1:3389:3390",
            "TERMSRV/127.0.0.1:3389",
            "TERMSRV/127.0.0.1:3390",
            "TERMSRV/127.0.0.1",
        ],
    );
    assert_plans_of_a_host_with_a_port(
        "[::1]:6000",
        3389,
        &[
            "TERMSRV/[::1]:6000:3389",
            "TERMSRV/[::1]:6000",
            "TERMSRV/::1:6000",
            "TERMSRV/::1:3389",
            "TERMSRV/::1",
        ],
    );
}

#[test]
fn termsrv_name_omits_the_default_port() {
    assert_eq!(termsrv_name("srv", 3389), "TERMSRV/srv");
    assert_eq!(termsrv_name("srv", 3390), "TERMSRV/srv:3390");
}

// The host as it stands in the `.rdp` file: with a port in it, both ports may be the one
// mstsc takes (as in `tunnel.rs`), and what the check cannot read may be this machine.
#[test]
fn termsrv_this_machine_reads_a_port_in_the_host_and_takes_what_it_cannot_read() {
    for host in [
        "127.0.0.1",
        "127.0.0.2",
        "127.1",
        "localhost",
        "LocalHost",
        "localhost.",
        "app.localhost",
        "::1",
        "[::1]",
        "::ffff:127.0.0.1",
        "0.0.0.0",
        "::",
        "127.0.0.1:6000",
        "localhost:6000",
        "[::1]:6000",
        "fe80::1%eth0",
        "user@192.0.2.10",
        "rdp.example.com:port",
    ] {
        assert!(termsrv_this_machine(host), "{host}");
    }
    for host in [
        "192.0.2.10",
        "rdp.example.com",
        "2001:db8::1",
        "[2001:db8::1]",
        "192.0.2.10:6000",
        "rdp.example.com:6000",
        "[2001:db8::1]:6000",
        "127.example.com",
        "notlocalhost",
    ] {
        assert!(!termsrv_this_machine(host), "{host}");
    }
}

#[test]
fn termsrv_entry_is_own_only_with_the_marker() {
    assert_eq!(TermsrvEntry::of(None), Missing);
    assert_eq!(TermsrvEntry::of(Some(TERMSRV_MARKER)), Own);
    assert_eq!(TermsrvEntry::of(Some("")), Foreign);
    assert_eq!(TermsrvEntry::of(Some("com.admincave.adminhelper")), Foreign);
}

#[test]
fn termsrv_remove_takes_only_the_entry_a_start_wrote_for_its_user() {
    let written = WrittenTermsrv {
        target: "TERMSRV/192.0.2.10:3390".to_string(),
        username: "CORP\\admin".to_string(),
        hold: None,
    };
    assert!(written.is(TERMSRV_MARKER, "CORP\\admin"));
    // Written over by a start for another user.
    assert!(!written.is(TERMSRV_MARKER, "CORP\\other"));
    // The user's own, or one from before R-0431, even for the same user.
    assert!(!written.is("", "CORP\\admin"));
    assert!(!written.is("my server", "CORP\\admin"));
}

/// An entry written under `target` for the user `u`, without a hold.
fn written(target: &str) -> WrittenTermsrv {
    WrittenTermsrv {
        target: target.to_string(),
        username: "u".to_string(),
        hold: None,
    }
}

#[test]
fn termsrv_pending_removes_go_once_by_their_timer_or_at_the_exit() {
    let mut pending = PendingRemoves::new();
    let first = pending.add(written("TERMSRV/a"));
    let second = pending.add(written("TERMSRV/b"));
    let third = pending.add(written("TERMSRV/c"));

    assert_eq!(pending.take(second), Some(written("TERMSRV/b")));
    assert_eq!(pending.take(second), None, "a timer takes its own once");
    assert_eq!(
        pending.take_all(),
        [written("TERMSRV/a"), written("TERMSRV/c")]
    );
    // A timer that wakes after the exit finds nothing, not even a later start's entry
    // under the same name.
    let later = pending.add(written("TERMSRV/a"));
    assert_ne!(later, first);
    assert_eq!(pending.take(first), None);
    assert_eq!(pending.take(third), None);
    assert_eq!(pending.take_all(), [written("TERMSRV/a")]);
}

// A second start of the same connection extends the time of its entry (T39): the timer of
// the first must not delete it before, nor would its user tell them apart.
#[test]
fn termsrv_pending_removes_a_later_start_takes_over_the_remove_of_its_name() {
    let mut pending = PendingRemoves::new();
    let first = pending.add(written("TERMSRV/a"));
    let other = pending.add(written("TERMSRV/b"));
    let again = pending.add(written("TERMSRV/a"));

    assert_eq!(pending.take(first), None, "the later start's remove counts");
    assert_eq!(pending.take(again), Some(written("TERMSRV/a")));
    assert_eq!(pending.take(other), Some(written("TERMSRV/b")));
    assert_eq!(pending.take_all(), []);
}

/// The Credential Manager of a start as a log of what it was told, failing at `failing`.
struct Recorded<'a> {
    calls: &'a RefCell<Vec<String>>,
    failing: Option<&'static str>,
}

impl Recorded<'_> {
    fn call(&mut self, step: &'static str, target: &str) -> Result<(), AppError> {
        self.calls.borrow_mut().push(format!("{step} {target}"));
        if self.failing == Some(step) {
            Err(AppError::Keyring(format!("{step} fails")))
        } else {
            Ok(())
        }
    }
}

impl TermsrvStore for Recorded<'_> {
    fn clear(&mut self, target: &str) -> Result<(), AppError> {
        self.call("clear", target)
    }

    fn discard(&mut self, target: &str) -> Result<(), AppError> {
        self.call("discard", target)
    }

    fn write(&mut self, target: &str) -> Result<(), AppError> {
        self.call("write", target)
    }

    fn remove(&mut self, target: &str) -> Result<(), AppError> {
        self.call("remove", target)
    }

    fn remove_after(&mut self, target: &str, after: Duration) {
        self.calls
            .borrow_mut()
            .push(format!("remove {target} after {}s", after.as_secs()));
    }
}

/// Runs `steps` against a store failing at `failing`, mstsc starting if `starts`: what the
/// store was told, the start of mstsc in between, and the outcome.
fn run(
    steps: &[TermsrvStep],
    failing: Option<&'static str>,
    starts: bool,
) -> (Vec<String>, Result<(), AppError>) {
    let calls = RefCell::new(Vec::new());
    let mut store = Recorded {
        calls: &calls,
        failing,
    };
    let outcome = run_termsrv_plan(steps, &mut store, || {
        calls.borrow_mut().push("launch".to_string());
        if starts {
            Ok(())
        } else {
            Err(AppError::Connection("mstsc does not start".to_string()))
        }
    });
    (calls.into_inner(), outcome)
}

#[test]
fn termsrv_run_holds_the_written_entry_until_its_time() {
    let (calls, outcome) = run(&termsrv_plan(HERE, 3390, true, Missing, true), None, true);
    assert!(outcome.is_ok(), "{outcome:?}");
    assert_eq!(
        calls,
        [
            "clear TERMSRV/127.0.0.1:3390",
            "clear TERMSRV/127.0.0.1",
            "write TERMSRV/127.0.0.1:3390",
            "launch",
            "remove TERMSRV/127.0.0.1:3390 after 60s",
        ]
    );
}

#[test]
fn termsrv_run_removes_the_entry_at_once_if_mstsc_does_not_start() {
    let steps = termsrv_plan(ELSEWHERE, 3390, false, Missing, true);
    let (calls, outcome) = run(&steps, None, false);
    assert!(
        matches!(outcome, Err(AppError::Connection(_))),
        "{outcome:?}"
    );
    assert_eq!(
        calls,
        [
            "write TERMSRV/192.0.2.10:3390",
            "launch",
            "remove TERMSRV/192.0.2.10:3390"
        ]
    );

    // A removal that fails leaves the entry to the end of the logon session; the start
    // still reports why mstsc did not start.
    let (calls, outcome) = run(&steps, Some("remove"), false);
    assert!(
        matches!(outcome, Err(AppError::Connection(_))),
        "{outcome:?}"
    );
    assert_eq!(calls.last().unwrap(), "remove TERMSRV/192.0.2.10:3390");
}

// mstsc never runs while an entry for this machine may still be there, nor without the
// one the start meant to write. The removal runs at once, so the hold of the start goes
// with it (T39).
#[test]
fn termsrv_run_starts_no_mstsc_after_a_step_fails() {
    let steps = termsrv_plan(HERE, 3390, true, Missing, true);
    let (calls, outcome) = run(&steps, Some("clear"), true);
    assert!(matches!(outcome, Err(AppError::Keyring(_))), "{outcome:?}");
    assert_eq!(
        calls,
        [
            "clear TERMSRV/127.0.0.1:3390",
            "remove TERMSRV/127.0.0.1:3390"
        ]
    );

    let (calls, outcome) = run(&steps, Some("write"), true);
    assert!(matches!(outcome, Err(AppError::Keyring(_))), "{outcome:?}");
    assert_eq!(
        calls,
        [
            "clear TERMSRV/127.0.0.1:3390",
            "clear TERMSRV/127.0.0.1",
            "write TERMSRV/127.0.0.1:3390",
            "remove TERMSRV/127.0.0.1:3390"
        ]
    );

    // Without a password nothing is written, and nothing removed.
    let steps = termsrv_plan(ELSEWHERE, 3390, false, Own, false);
    let (calls, outcome) = run(&steps, Some("discard"), true);
    assert!(matches!(outcome, Err(AppError::Keyring(_))), "{outcome:?}");
    assert_eq!(calls, ["discard TERMSRV/192.0.2.10:3390"]);
}

#[test]
fn termsrv_run_discards_the_rest_of_an_earlier_start_before_mstsc() {
    let (calls, outcome) = run(
        &termsrv_plan(ELSEWHERE, 3390, false, Own, false),
        None,
        true,
    );
    assert!(outcome.is_ok(), "{outcome:?}");
    assert_eq!(calls, ["discard TERMSRV/192.0.2.10:3390", "launch"]);
}

#[test]
fn termsrv_run_leaves_an_entry_without_the_marker_alone() {
    let (calls, outcome) = run(
        &termsrv_plan(ELSEWHERE, 3390, false, Foreign, true),
        None,
        true,
    );
    assert!(outcome.is_ok(), "{outcome:?}");
    assert_eq!(calls, ["launch"]);
}

#[test]
fn termsrv_legacy_entry_only_in_a_migrated_workspace_and_for_a_connection_with_a_key() {
    let a = rdp_with_id("a");
    assert_eq!(
        legacy_termsrv(&standard(), &a).as_deref(),
        Some("TERMSRV/Host.COM:3390")
    );
    assert_eq!(
        readable_legacy_termsrv(&standard(), &a).as_deref(),
        Some("TERMSRV/Host.COM:3390")
    );
    let at_default_port = Connection {
        id: "a".into(),
        ..rdp(Some(" srv "), None, Some("u"), None)
    };
    assert_eq!(
        legacy_termsrv(&standard(), &at_default_port).as_deref(),
        Some("TERMSRV/srv")
    );

    assert_eq!(legacy_termsrv(&created("w-0a1b2c3d"), &a), None);
    for id in ["", "a|b"] {
        assert_eq!(
            legacy_termsrv(&standard(), &rdp_with_id(id)),
            None,
            "{id:?}"
        );
    }
}

#[test]
fn termsrv_legacy_entry_is_no_stored_password_for_a_route() {
    for (gateway, nla) in [(Some("gw.example"), None), (None, Some(false))] {
        let c = with_rdp_options(gateway, nla);
        assert_eq!(
            legacy_termsrv(&standard(), &c).as_deref(),
            Some("TERMSRV/Host.COM:3390"),
            "{gateway:?} {nla:?}"
        );
        assert_eq!(
            readable_legacy_termsrv(&standard(), &c),
            None,
            "{gateway:?} {nla:?}"
        );
    }
    assert_eq!(
        readable_legacy_termsrv(&standard(), &with_rdp_options(None, Some(true))).as_deref(),
        Some("TERMSRV/Host.COM:3390")
    );
}

// A start deletes the entries for this machine before mstsc runs, so such an entry is no
// stored password; deleting the password still takes it.
#[test]
fn termsrv_legacy_entry_for_this_machine_is_no_stored_password() {
    for host in ["127.0.0.1", "localhost", "127.0.0.1:6000", "[::1]"] {
        let c = Connection {
            id: "a".into(),
            ..rdp(Some(host), Some(3390), Some("u"), None)
        };
        assert_eq!(
            legacy_termsrv(&standard(), &c),
            Some(format!("TERMSRV/{host}:3390")),
            "{host}"
        );
        assert_eq!(readable_legacy_termsrv(&standard(), &c), None, "{host}");
    }
}

// T40: a start takes over the password from before R-0431 only in a migrated workspace,
// only while the app namespace holds none for the connection, only from an entry without
// the marker, only for a connection without a tunnel, and only for the user of the
// connection, as a start writes it (Kevin 2026-10-20). Any other entry stays.
#[test]
fn termsrv_legacy_entry_is_taken_over_only_by_a_direct_connection_of_its_user() {
    const USER: &str = "CORP\\probe";
    const OTHER: &str = "CORP\\other";
    const DIRECT: bool = false;
    const TUNNEL: bool = true;
    assert_eq!(
        legacy_termsrv_takeover(true, false, Foreign, DIRECT, USER, USER),
        LegacyTakeover::Take
    );
    assert_eq!(
        legacy_termsrv_takeover(true, false, Foreign, DIRECT, "probe", "probe"),
        LegacyTakeover::Take,
        "without a domain"
    );
    // Through a tunnel a start would hand the password to an endpoint the server of the
    // workspace sets up, the one of the same user as well.
    for entry_user in [USER, OTHER] {
        assert_eq!(
            legacy_termsrv_takeover(true, false, Foreign, TUNNEL, entry_user, USER),
            LegacyTakeover::Tunnel,
            "{entry_user}"
        );
    }
    for (entry_user, case) in [
        (OTHER, "another user"),
        ("OTHER\\probe", "another domain"),
        ("probe", "the user without the domain"),
        ("corp\\Probe", "another spelling"),
        ("", "no user"),
    ] {
        assert_eq!(
            legacy_termsrv_takeover(true, false, Foreign, DIRECT, entry_user, USER),
            LegacyTakeover::OtherUser,
            "{case}"
        );
    }
    for (legacy_keys, stored, entry, via_tunnel, entry_user, case) in [
        (false, false, Foreign, DIRECT, USER, "a new workspace"),
        (false, false, Foreign, TUNNEL, USER, "a new one, a tunnel"),
        (false, false, Foreign, DIRECT, OTHER, "new, another user"),
        (true, true, Foreign, DIRECT, USER, "a password in the app"),
        (true, true, Foreign, TUNNEL, USER, "a password, a tunnel"),
        (true, true, Foreign, DIRECT, OTHER, "password, another user"),
        (true, false, Own, DIRECT, USER, "a start wrote the entry"),
        (true, false, Own, TUNNEL, OTHER, "a start, a tunnel"),
        (true, false, Missing, DIRECT, "", "no entry"),
    ] {
        assert_eq!(
            legacy_termsrv_takeover(legacy_keys, stored, entry, via_tunnel, entry_user, USER),
            LegacyTakeover::Leave,
            "{case}"
        );
    }
}

// ── T39: every start holds the names of its mstsc for its time, across the processes ──

/// A moment in milliseconds since the Unix epoch, where the holds below begin.
const T0: u64 = 1_800_000_000_000;

/// How long a hold lasts: the 60 s of the entry and a margin of 10 s.
const HELD: u64 = 70_000;

/// How far the clock may go back before a hold counts as one from a clock that went back.
const SLACK: u64 = 10_000;

fn holder(workspace: &str, connection: &str) -> TermsrvHolder {
    TermsrvHolder {
        workspace: workspace.to_string(),
        connection: connection.to_string(),
    }
}

/// A hold of `holder` until `until` on the names `lookup` and `write`, in lower case.
fn hold_of(holder: &TermsrvHolder, lookup: &[&str], write: &[&str], until: u64) -> TermsrvHold {
    let lowered = |names: &[&str]| names.iter().map(|name| name.to_lowercase()).collect();
    TermsrvHold {
        holder: holder.clone(),
        lookup: lowered(lookup),
        write: lowered(write),
        until,
    }
}

/// The names a start with the plan for `host:port` may look up and writes, each once.
fn names_of(
    (host, port): (&str, u16),
    steps: &[TermsrvStep],
) -> (BTreeSet<String>, BTreeSet<String>) {
    let (lookup, write) = termsrv_names(host, port, steps);
    (lookup.into_iter().collect(), write.into_iter().collect())
}

fn set(names: &[&str]) -> BTreeSet<String> {
    names.iter().map(|name| name.to_string()).collect()
}

// mstsc may look up the address with its port or without (spike, point 4).
#[test]
fn termsrv_names_are_the_address_what_the_start_deletes_and_what_it_writes() {
    let (target, bare) = ("TERMSRV/192.0.2.10:3390", "TERMSRV/192.0.2.10");
    assert_eq!(
        names_of(
            (ELSEWHERE, 3390),
            &termsrv_plan(ELSEWHERE, 3390, false, Missing, true)
        ),
        (set(&[target, bare]), set(&[target]))
    );
    for entry in [Missing, Own, Foreign] {
        assert_eq!(
            names_of(
                (ELSEWHERE, 3390),
                &termsrv_plan(ELSEWHERE, 3390, false, entry, false)
            ),
            (set(&[target, bare]), set(&[])),
            "{entry:?}"
        );
    }
    assert_eq!(
        names_of(
            (ELSEWHERE, 3389),
            &termsrv_plan(ELSEWHERE, 3389, false, Missing, true)
        ),
        (set(&[bare]), set(&[bare]))
    );
    assert_eq!(
        names_of(
            (HERE, 13389),
            &termsrv_plan(HERE, 13389, true, Missing, true)
        ),
        (
            set(&["TERMSRV/127.0.0.1:13389", "TERMSRV/127.0.0.1"]),
            set(&["TERMSRV/127.0.0.1:13389"])
        )
    );
    assert_eq!(
        names_of(
            (HERE, 3389),
            &termsrv_plan(HERE, 3389, true, Missing, false)
        ),
        (
            set(&["TERMSRV/127.0.0.1:3389", "TERMSRV/127.0.0.1"]),
            set(&[])
        )
    );
}

// One start writes a name the mstsc of the other may look up: that mstsc would take the
// password of the other, or the start would delete the entry of the other.
#[test]
fn termsrv_hold_of_another_connection_turns_a_start_away_for_the_time_left() {
    let (x, y) = ("TERMSRV/127.0.0.1:13389", "TERMSRV/127.0.0.1");
    let held = hold_of(&holder("w-a", "c1"), &[x, y], &[x], T0 + HELD);
    // Another connection of the workspace, or the same id in another workspace.
    for other in [holder("w-a", "c2"), holder("w-b", "c1")] {
        assert_eq!(
            termsrv_hold_left(&held, T0, &other, &[y], &[y]),
            Some((y, Duration::from_millis(HELD))),
            "it writes a name the hold may look up: {other:?}"
        );
        assert_eq!(
            termsrv_hold_left(&held, T0 + HELD - 1, &other, &[x], &[]),
            Some((x, Duration::from_millis(1))),
            "it may look up the name the hold wrote: {other:?}"
        );
        assert_eq!(
            termsrv_hold_left(&held, T0, &other, &["TERMSRV/127.0.0.1:13390", y], &[]),
            None,
            "both only look up {y}: {other:?}"
        );
    }
    // Names compare without case, as host names do.
    let upper = "TERMSRV/Host.COM:3390";
    let held = hold_of(&holder("w-a", "c1"), &[upper], &[upper], T0 + HELD);
    let lower = "TERMSRV/host.com:3390";
    assert_eq!(
        termsrv_hold_left(&held, T0, &holder("w-b", "c2"), &[lower], &[]),
        Some((lower, Duration::from_millis(HELD)))
    );
}

#[test]
fn termsrv_hold_lets_the_same_connection_start_again() {
    let own = holder("w-a", "c1");
    let name = "TERMSRV/192.0.2.10:3390";
    let held = hold_of(&own, &[name], &[name], T0 + HELD);
    assert_eq!(termsrv_hold_left(&held, T0, &own, &[name], &[name]), None);
}

// A hold whose time is up is the rest of a start that crashed. One with a little more time
// left than a fresh hold has comes from a clock that went back a little since and stands;
// with more than the slack on top, the clock went back further.
#[test]
fn termsrv_hold_ends_with_its_time_or_when_the_clock_went_back() {
    assert_eq!(termsrv_hold_millis(), HELD);
    let name = "TERMSRV/192.0.2.10:3390";
    let other = holder("w-b", "c2");
    let left = |until: u64, now: u64| {
        let held = hold_of(&holder("w-a", "c1"), &[name], &[name], until);
        termsrv_hold_left(&held, now, &other, &[name], &[name]).map(|(_, left)| left)
    };
    assert_eq!(left(T0 + HELD, T0), Some(Duration::from_millis(HELD)));
    assert_eq!(left(T0 + HELD, T0 + HELD), None);
    assert_eq!(left(T0 + HELD, T0 + 3_600_000), None);
    assert_eq!(
        left(T0 + HELD + 5, T0),
        Some(Duration::from_millis(HELD + 5)),
        "the clock went back 5 ms"
    );
    assert_eq!(
        left(T0 + HELD + SLACK, T0),
        Some(Duration::from_millis(HELD + SLACK))
    );
    assert_eq!(left(T0 + HELD + SLACK + 1, T0), None, "the clock went back");
    assert_eq!(
        left(T0 + 3_600_000, T0),
        None,
        "the clock went back an hour"
    );
}

/// [`hold_termsrv`] in `base` for a start of `who` at `now` with `steps` to `host:port`.
fn take(
    base: &Path,
    (host, port): (&str, u16),
    steps: &[TermsrvStep],
    who: &TermsrvHolder,
    now: u64,
) -> Result<Option<TakenHold>, AppError> {
    hold_termsrv(base, (host, port), steps, who, now)
}

/// What a start was told when it was turned away.
fn turned_away(outcome: Result<Option<TakenHold>, AppError>) -> String {
    match outcome {
        Err(AppError::Connection(message)) => message,
        other => panic!("the start was not turned away: {other:?}"),
    }
}

/// The holds in the file in `base`, as the next start reads them.
fn holds_in(base: &Path) -> Vec<TermsrvHold> {
    read_termsrv_holds(base).unwrap().holds
}

const ELSEWHERE_3390: (&str, u16) = (ELSEWHERE, 3390);

#[test]
fn termsrv_hold_a_start_with_a_password_holds_its_names_in_the_app_data_dir() {
    let base = Scratch::new("termsrv-hold");
    let writes = termsrv_plan(ELSEWHERE, 3390, false, Missing, true);
    let (a, b) = (holder("w-a", "c1"), holder("w-b", "c1"));
    let (name, bare) = ("TERMSRV/192.0.2.10:3390", "TERMSRV/192.0.2.10");

    let taken = take(&base.0, ELSEWHERE_3390, &writes, &a, T0)
        .unwrap()
        .expect("a start that writes holds its names");
    assert_eq!(
        taken,
        TakenHold {
            base: base.0.clone(),
            hold: hold_of(&a, &[name, bare], &[name], T0 + HELD),
        }
    );
    // Not in a workspace: every workspace process reads the same file.
    assert_eq!(
        serde_json::from_slice::<serde_json::Value>(
            &fs::read(base.0.join("termsrv-holds.json")).unwrap()
        )
        .unwrap(),
        serde_json::json!({ "holds": [{
            "workspace": "w-a",
            "connection": "c1",
            "lookup": ["termsrv/192.0.2.10", "termsrv/192.0.2.10:3390"],
            "write": ["termsrv/192.0.2.10:3390"],
            "until": T0 + HELD,
        }] })
    );

    let message = turned_away(take(&base.0, ELSEWHERE_3390, &writes, &b, T0 + 17_500));
    assert!(
        message.contains(name) && message.ends_with("try again in 53 s"),
        "{message}"
    );

    // The same connection again adds a later hold.
    let again = take(&base.0, ELSEWHERE_3390, &writes, &a, T0 + 30_000)
        .unwrap()
        .unwrap();
    assert_eq!(
        again.hold,
        hold_of(&a, &[name, bare], &[name], T0 + 30_000 + HELD)
    );
    let message = turned_away(take(&base.0, ELSEWHERE_3390, &writes, &b, T0 + HELD));
    assert!(message.ends_with("try again in 30 s"), "{message}");

    // Past their time the holds go, as after a crash.
    let taken = take(&base.0, ELSEWHERE_3390, &writes, &b, T0 + 30_000 + HELD)
        .unwrap()
        .unwrap();
    assert_eq!(holds_in(&base.0), [taken.hold]);
}

// Before `a` writes or while its entry is there, mstsc of another start to the same address
// could take the password of `a`; with its own password it would write over it.
#[test]
fn termsrv_hold_turns_away_every_start_of_another_connection_to_the_address() {
    let base = Scratch::new("termsrv-hold-any");
    let (a, b, c) = (
        holder("w-a", "c1"),
        holder("w-b", "c2"),
        holder("w-c", "c3"),
    );
    let writes = termsrv_plan(ELSEWHERE, 3390, false, Missing, true);
    take(&base.0, ELSEWHERE_3390, &writes, &a, T0).unwrap();

    for (entry, password) in [
        (Missing, false),
        (Own, false),
        (Foreign, false),
        (Own, true),
        (Foreign, true),
    ] {
        let steps = termsrv_plan(ELSEWHERE, 3390, false, entry, password);
        turned_away(take(&base.0, ELSEWHERE_3390, &steps, &b, T0 + 1_000));
    }

    // A start that writes nothing holds what its mstsc may look up, until its time is up: a
    // third connection may not write it before.
    let discards = termsrv_plan(ELSEWHERE, 3390, false, Own, false);
    assert_eq!(
        take(&base.0, ELSEWHERE_3390, &discards, &b, T0 + HELD).unwrap(),
        None,
        "a hold without a removal is not handed back"
    );
    let looks_up = "TERMSRV/192.0.2.10:3390";
    assert_eq!(
        holds_in(&base.0),
        [hold_of(
            &b,
            &[looks_up, "TERMSRV/192.0.2.10"],
            &[],
            T0 + 2 * HELD
        )]
    );
    turned_away(take(&base.0, ELSEWHERE_3390, &writes, &c, T0 + HELD + 1));
    assert!(take(&base.0, ELSEWHERE_3390, &writes, &c, T0 + 2 * HELD)
        .unwrap()
        .is_some());
}

// At a port other than 3389, mstsc may look up the name without the port, which a start at
// 3389 writes; another port of the same host shares no name it writes.
#[test]
fn termsrv_hold_another_target_counts_the_name_without_the_port() {
    let (a, b) = (holder("w-a", "c1"), holder("w-b", "c2"));
    let writes = |port: u16| termsrv_plan(ELSEWHERE, port, false, Missing, true);

    let base = Scratch::new("termsrv-hold-bare");
    take(&base.0, (ELSEWHERE, 3389), &writes(3389), &a, T0)
        .unwrap()
        .unwrap();
    let message = turned_away(take(&base.0, ELSEWHERE_3390, &writes(3390), &b, T0));
    assert!(message.contains("TERMSRV/192.0.2.10 "), "{message}");

    let base = Scratch::new("termsrv-hold-bare-back");
    take(&base.0, ELSEWHERE_3390, &writes(3390), &a, T0)
        .unwrap()
        .unwrap();
    let message = turned_away(take(&base.0, (ELSEWHERE, 3389), &writes(3389), &b, T0));
    assert!(message.contains("TERMSRV/192.0.2.10 "), "{message}");
    assert!(take(&base.0, (ELSEWHERE, 3391), &writes(3391), &b, T0)
        .unwrap()
        .is_some());
}

/// The plan for this machine at `port`, with a stored password if `password`.
fn here(port: u16, password: bool) -> Vec<TermsrvStep> {
    termsrv_plan(HERE, port, true, Missing, password)
}

// mstsc of `a` at 13389 may look up `TERMSRV/127.0.0.1` (spike, point 4). A start at 3389
// writes that name: mstsc of `a` would send its password to the server of `a`. Without a
// password it writes nothing and deletes no name `a` wrote, and its mstsc looks up neither,
// so it may.
#[test]
fn termsrv_hold_for_this_machine_turns_away_a_start_that_writes_a_name_the_first_may_look_up() {
    let base = Scratch::new("termsrv-hold-here");
    let (a, b) = (holder("w-a", "c1"), holder("w-b", "c2"));
    let first = take(&base.0, (HERE, 13389), &here(13389, true), &a, T0)
        .unwrap()
        .unwrap();

    let message = turned_away(take(&base.0, (HERE, 3389), &here(3389, true), &b, T0));
    assert!(message.contains("TERMSRV/127.0.0.1 "), "{message}");
    assert_eq!(
        take(&base.0, (HERE, 3389), &here(3389, false), &b, T0).unwrap(),
        None
    );

    first.release().unwrap();
    assert!(take(&base.0, (HERE, 3389), &here(3389, true), &b, T0)
        .unwrap()
        .is_some());
}

// The other way round: `b` at 3389 wrote `TERMSRV/127.0.0.1`, which mstsc of a start at 13389
// may look up, and which that start deletes, with or without a password.
#[test]
fn termsrv_hold_for_this_machine_turns_away_a_start_that_may_look_up_the_entry_of_the_first() {
    let base = Scratch::new("termsrv-hold-here-back");
    let (a, b) = (holder("w-a", "c1"), holder("w-b", "c2"));
    take(&base.0, (HERE, 3389), &here(3389, true), &b, T0)
        .unwrap()
        .unwrap();

    for password in [true, false] {
        let message = turned_away(take(&base.0, (HERE, 13389), &here(13389, password), &a, T0));
        assert!(message.contains("TERMSRV/127.0.0.1 "), "{message}");
    }
}

// Two tunnels at different local ports only share a name both may look up, which neither
// writes: they do not hold each other up, with or without a password. Nor do two starts
// without a password, at the same port as well.
#[test]
fn termsrv_hold_two_tunnels_at_different_ports_of_this_machine_do_not_conflict() {
    let base = Scratch::new("termsrv-hold-tunnels");
    let who = |i: u8| holder(&format!("w-{i}"), &format!("c{i}"));
    assert!(
        take(&base.0, (HERE, 13389), &here(13389, true), &who(1), T0)
            .unwrap()
            .is_some()
    );
    assert!(
        take(&base.0, (HERE, 13390), &here(13390, true), &who(2), T0)
            .unwrap()
            .is_some()
    );
    for (i, port) in [(3, 13391), (4, 13392), (5, 13392)] {
        assert_eq!(
            take(&base.0, (HERE, port), &here(port, false), &who(i), T0).unwrap(),
            None,
            "{port}"
        );
    }
    assert!(
        take(&base.0, (HERE, 13393), &here(13393, true), &who(6), T0)
            .unwrap()
            .is_some()
    );
    assert_eq!(holds_in(&base.0).len(), 6);
}

// The finding of security, round 2: `t` starts at 13389 without a password and deletes
// `TERMSRV/127.0.0.1`, which its mstsc may look up. A start at 3389 that wrote that name now
// would send its password to the server behind 13389.
#[test]
fn termsrv_hold_a_start_without_a_password_holds_what_its_mstsc_may_look_up() {
    let base = Scratch::new("termsrv-hold-nopw");
    let (t, s) = (holder("w-x", "c1"), holder("w-y", "c2"));
    assert_eq!(
        take(&base.0, (HERE, 13389), &here(13389, false), &t, T0).unwrap(),
        None
    );
    assert_eq!(
        holds_in(&base.0),
        [hold_of(
            &t,
            &["TERMSRV/127.0.0.1:13389", "TERMSRV/127.0.0.1"],
            &[],
            T0 + HELD
        )]
    );

    let message = turned_away(take(&base.0, (HERE, 3389), &here(3389, true), &s, T0 + 1));
    assert!(message.contains("TERMSRV/127.0.0.1 "), "{message}");
    assert_eq!(
        take(&base.0, (HERE, 3389), &here(3389, false), &s, T0 + 1).unwrap(),
        None,
        "it writes nothing"
    );
    // The hold has no removal: it ends with its time.
    assert!(
        take(&base.0, (HERE, 3389), &here(3389, true), &s, T0 + HELD)
            .unwrap()
            .is_some()
    );
}

// A restart of the same connection stays allowed: its hold without a password holds up no
// later start of its own with one.
#[test]
fn termsrv_hold_a_start_without_a_password_holds_up_no_start_of_its_own_connection() {
    let base = Scratch::new("termsrv-hold-nopw-own");
    let t = holder("w-x", "c1");
    assert_eq!(
        take(&base.0, (HERE, 13389), &here(13389, false), &t, T0).unwrap(),
        None
    );
    assert!(take(&base.0, (HERE, 13389), &here(13389, true), &t, T0 + 1)
        .unwrap()
        .is_some());
    assert!(take(&base.0, (HERE, 3389), &here(3389, true), &t, T0 + 2)
        .unwrap()
        .is_some());
}

// mstsc gets `full address:s:127.0.0.1:6000:3390` and may look up `TERMSRV/127.0.0.1:3390`;
// a start of another connection to 127.0.0.1 at 3390 writes that name.
#[test]
fn termsrv_hold_a_host_with_a_port_counts_the_names_of_its_host_part() {
    let base = Scratch::new("termsrv-hold-host-port");
    let (a, b) = (holder("w-a", "c1"), holder("w-b", "c2"));
    let with_port = termsrv_plan("127.0.0.1:6000", 3390, true, Missing, true);
    take(&base.0, ("127.0.0.1:6000", 3390), &with_port, &a, T0)
        .unwrap()
        .unwrap();

    let message = turned_away(take(&base.0, (HERE, 3390), &here(3390, true), &b, T0));
    assert!(message.contains("TERMSRV/127.0.0.1:3390"), "{message}");
    assert_eq!(
        take(&base.0, (HERE, 3390), &here(3390, false), &b, T0).unwrap(),
        None
    );
}

// Away from this machine as well (security T39, round 3): mstsc gets
// `full address:s:192.0.2.10:6000:3390` and may look up the names of the host part at either
// port or without one, which a start of another connection to 192.0.2.10 at 3390, 6000 or
// 3389 writes. The first start holds them with a password and without one.
#[test]
fn termsrv_hold_a_host_with_a_port_elsewhere_counts_the_names_of_its_host_part() {
    const WITH_PORT: &str = "192.0.2.10:6000";
    let (a, b) = (holder("w-a", "c1"), holder("w-b", "c2"));
    let first = |password: bool| termsrv_plan(WITH_PORT, 3390, false, Missing, password);
    let other = |port: u16, password: bool| termsrv_plan(ELSEWHERE, port, false, Missing, password);
    assert_eq!(
        names_of((WITH_PORT, 3390), &first(true)),
        (
            set(&[
                "TERMSRV/192.0.2.10:6000:3390",
                "TERMSRV/192.0.2.10:6000",
                "TERMSRV/192.0.2.10:3390",
                "TERMSRV/192.0.2.10",
            ]),
            set(&["TERMSRV/192.0.2.10:6000:3390"])
        )
    );

    for password in [true, false] {
        for port in [3390, 6000, 3389] {
            let base = Scratch::new(&format!(
                "termsrv-hold-host-port-elsewhere-{password}-{port}"
            ));
            take(&base.0, (WITH_PORT, 3390), &first(password), &a, T0).unwrap();

            let name = termsrv_name(ELSEWHERE, port);
            let message = turned_away(take(&base.0, (ELSEWHERE, port), &other(port, true), &b, T0));
            assert!(
                message.contains(&format!("{name} ")),
                "{password} {port}: {message}"
            );
            assert_eq!(
                take(&base.0, (ELSEWHERE, port), &other(port, false), &b, T0).unwrap(),
                None,
                "{password} {port}"
            );
        }
    }
}

// Host names compare without case, and so do the names of the holds.
#[test]
fn termsrv_hold_names_compare_without_case() {
    let base = Scratch::new("termsrv-hold-case");
    let upper = termsrv_plan("Host.COM", 3390, false, Missing, true);
    let lower = termsrv_plan("host.com", 3390, false, Missing, true);
    take(
        &base.0,
        ("Host.COM", 3390),
        &upper,
        &holder("w-a", "c1"),
        T0,
    )
    .unwrap();
    turned_away(take(
        &base.0,
        ("host.com", 3390),
        &lower,
        &holder("w-b", "c2"),
        T0,
    ));
}

#[test]
fn termsrv_hold_goes_with_the_remove_of_its_start_only() {
    let base = Scratch::new("termsrv-hold-release");
    let writes = termsrv_plan(ELSEWHERE, 3390, false, Missing, true);
    let (a, b) = (holder("w-a", "c1"), holder("w-b", "c2"));
    let entry = |taken: &TakenHold| WrittenTermsrv {
        hold: Some(taken.clone()),
        ..written("TERMSRV/192.0.2.10:3390")
    };

    let first = take(&base.0, ELSEWHERE_3390, &writes, &a, T0)
        .unwrap()
        .unwrap();
    let again = take(&base.0, ELSEWHERE_3390, &writes, &a, T0 + 30_000)
        .unwrap()
        .unwrap();
    // The removal of the first start leaves the hold of the second one.
    entry(&first).release();
    assert_eq!(holds_in(&base.0), std::slice::from_ref(&again.hold));
    turned_away(take(&base.0, ELSEWHERE_3390, &writes, &b, T0 + 31_000));
    // An entry without a hold gives up none.
    written("TERMSRV/192.0.2.10:3390").release();
    turned_away(take(&base.0, ELSEWHERE_3390, &writes, &b, T0 + 31_000));

    entry(&again).release();
    assert_eq!(holds_in(&base.0), []);
    let taken = take(&base.0, ELSEWHERE_3390, &writes, &b, T0 + 31_000)
        .unwrap()
        .unwrap();
    // A removal of `a` that comes late leaves the hold `b` took since.
    entry(&again).release();
    assert_eq!(holds_in(&base.0), [taken.hold]);
}

// The rest of a crash and a hold from before the clock went back go with the next start; a
// hold that stands stays.
#[test]
fn termsrv_hold_a_hold_that_no_longer_stands_goes() {
    let base = Scratch::new("termsrv-hold-prune");
    let name = "TERMSRV/192.0.2.10:3390";
    let elsewhere = "TERMSRV/198.51.100.7";
    let standing = hold_of(&holder("w-c", "c3"), &[elsewhere], &[elsewhere], T0 + 1_000);
    store_termsrv_holds(
        &base.0,
        &TermsrvHolds {
            holds: vec![
                hold_of(&holder("w-a", "c1"), &[name], &[name], T0),
                hold_of(
                    &holder("w-b", "c2"),
                    &[name],
                    &[name],
                    T0 + HELD + SLACK + 1,
                ),
                standing.clone(),
            ],
        },
    )
    .unwrap();
    let writes = termsrv_plan(ELSEWHERE, 3390, false, Missing, true);
    let taken = take(&base.0, ELSEWHERE_3390, &writes, &holder("w-d", "c4"), T0)
        .unwrap()
        .unwrap();
    assert_eq!(holds_in(&base.0), [standing, taken.hold]);
}

// A clock that went back a few milliseconds, or up to the slack, leaves the holds standing.
#[test]
fn termsrv_hold_lasts_through_a_clock_that_went_back_a_little() {
    let base = Scratch::new("termsrv-hold-clock");
    let writes = termsrv_plan(ELSEWHERE, 3390, false, Missing, true);
    let (a, b) = (holder("w-a", "c1"), holder("w-b", "c2"));
    take(&base.0, ELSEWHERE_3390, &writes, &a, T0)
        .unwrap()
        .unwrap();
    for back in [5, SLACK] {
        turned_away(take(&base.0, ELSEWHERE_3390, &writes, &b, T0 - back));
    }
    assert!(take(&base.0, ELSEWHERE_3390, &writes, &b, T0 - SLACK - 1)
        .unwrap()
        .is_some());
}

// Only processes of the same user write there; a file no start can read must not bar the
// address for good.
#[test]
fn termsrv_hold_a_file_that_does_not_parse_holds_nothing() {
    let base = Scratch::new("termsrv-hold-broken");
    fs::write(base.0.join("termsrv-holds.json"), b"{ \"holds\": [").unwrap();
    let writes = termsrv_plan(ELSEWHERE, 3390, false, Missing, true);
    let taken = take(&base.0, ELSEWHERE_3390, &writes, &holder("w-a", "c1"), T0)
        .unwrap()
        .unwrap();
    assert_eq!(holds_in(&base.0), [taken.hold]);
}

// Checking and taking happen under one lock: of starts at the same moment, one gets the
// name. The lock is a file lock, which two handles of one process contend for as two
// processes do.
#[test]
fn termsrv_hold_starts_at_once_take_a_name_once() {
    let base = Scratch::new("termsrv-hold-race");
    let writes = termsrv_plan(ELSEWHERE, 3390, false, Missing, true);
    let starts = 8;
    let barrier = std::sync::Barrier::new(starts);
    let taken = std::thread::scope(|scope| {
        let handles: Vec<_> = (0..starts)
            .map(|i| {
                let (base, writes, barrier) = (&base.0, &writes, &barrier);
                scope.spawn(move || {
                    let who = holder("w-a", &format!("c{i}"));
                    barrier.wait();
                    take(base, ELSEWHERE_3390, writes, &who, T0)
                })
            })
            .collect();
        handles
            .into_iter()
            .map(|handle| handle.join().unwrap())
            .collect::<Vec<_>>()
    });
    assert_eq!(
        taken
            .iter()
            .filter(|outcome| matches!(outcome, Ok(Some(_))))
            .count(),
        1,
        "{taken:?}"
    );
    assert_eq!(
        taken
            .iter()
            .filter(|outcome| matches!(outcome, Err(AppError::Connection(_))))
            .count(),
        starts - 1,
        "{taken:?}"
    );
}

/// A host no one has (`.invalid`, RFC 2606), of this run and this call only.
#[cfg(target_os = "windows")]
fn probe_host() -> String {
    static CALLS: std::sync::atomic::AtomicU32 = std::sync::atomic::AtomicU32::new(0);
    let call = CALLS.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
    let nanos = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|elapsed| elapsed.as_nanos())
        .unwrap_or(0);
    format!(
        "adminhelper-probe-{}-{nanos}-{call}.invalid",
        std::process::id()
    )
}

/// A `TERMSRV/…` name no host has, of this run only.
#[cfg(target_os = "windows")]
fn probe_target() -> String {
    termsrv_name(&probe_host(), 3390)
}

/// Deletes the probe entry, also after a failed assertion.
#[cfg(target_os = "windows")]
struct ProbeEntry(String);

#[cfg(target_os = "windows")]
impl Drop for ProbeEntry {
    fn drop(&mut self) {
        let _ = windows_delete_credential(&self.0);
    }
}

/// Type, persistence and user of the generic credential `target`, as `CredReadW` reads them.
#[cfg(target_os = "windows")]
fn probe_read(
    target: &str,
) -> (
    windows::Win32::Security::Credentials::CRED_TYPE,
    windows::Win32::Security::Credentials::CRED_PERSIST,
    String,
) {
    use std::ptr::null_mut;
    use windows::core::PCWSTR;
    use windows::Win32::Security::Credentials::{
        CredFree, CredReadW, CREDENTIALW, CRED_TYPE_GENERIC,
    };

    let target_w = to_utf16_null(target);
    let mut credential_ptr: *mut CREDENTIALW = null_mut();
    unsafe {
        CredReadW(
            PCWSTR(target_w.as_ptr()),
            CRED_TYPE_GENERIC,
            Some(0),
            &mut credential_ptr,
        )
    }
    .unwrap();
    let credential = unsafe { &*credential_ptr };
    let user = if credential.UserName.is_null() {
        String::new()
    } else {
        unsafe { credential.UserName.to_string() }.unwrap()
    };
    let read = (credential.Type, credential.Persist, user);
    unsafe { CredFree(credential_ptr as *const _) };
    read
}

// The type and persistence of the spike under a `TERMSRV/<host>:<port>` name: the
// Credential Manager takes, returns and deletes such an entry. Whether mstsc reads it
// is not verified here.
#[cfg(target_os = "windows")]
#[test]
fn termsrv_probe_a_generic_entry_of_this_logon_session_is_written_read_and_deleted() {
    use windows::Win32::Security::Credentials::{CRED_PERSIST_SESSION, CRED_TYPE_GENERIC};

    let target = probe_target();
    assert_eq!(windows_generic_entry(&target).unwrap(), None);
    let _entry = ProbeEntry(target.clone());

    windows_write_credential(
        &target,
        "CORP\\probe",
        "pässwort ✓",
        CRED_PERSIST_SESSION,
        None,
    )
    .unwrap();

    assert_eq!(
        windows_generic_entry(&target).unwrap(),
        Some((String::new(), "CORP\\probe".to_string()))
    );
    assert_eq!(
        probe_read(&target),
        (
            CRED_TYPE_GENERIC,
            CRED_PERSIST_SESSION,
            "CORP\\probe".to_string()
        )
    );
    assert_eq!(windows_read_credential(&target).unwrap(), "pässwort ✓");

    windows_delete_credential(&target).unwrap();
    assert_eq!(windows_generic_entry(&target).unwrap(), None);
    // A removal finds nothing once the entry is gone, and that is no error.
    windows_delete_credential(&target).unwrap();
}

#[cfg(target_os = "windows")]
#[test]
fn termsrv_probe_a_start_removes_only_the_entry_it_wrote() {
    use windows::Win32::Security::Credentials::{CRED_PERSIST_SESSION, CRED_TYPE_GENERIC};

    let target = probe_target();
    let _entry = ProbeEntry(target.clone());
    let mut start = WindowsTermsrv {
        username: "CORP\\probe".to_string(),
        password: "pässwort ✓",
        hold: None,
    };

    start.write(&target).unwrap();
    assert_eq!(
        windows_generic_entry(&target).unwrap(),
        Some((TERMSRV_MARKER.to_string(), "CORP\\probe".to_string()))
    );
    assert_eq!(windows_termsrv_entry(&target).unwrap(), Own);
    assert_eq!(
        probe_read(&target),
        (
            CRED_TYPE_GENERIC,
            CRED_PERSIST_SESSION,
            "CORP\\probe".to_string()
        )
    );
    assert_eq!(windows_read_credential(&target).unwrap(), "pässwort ✓");

    // The removal of a start for another user leaves it.
    WindowsTermsrv {
        username: "CORP\\other".to_string(),
        password: "",
        hold: None,
    }
    .remove(&target)
    .unwrap();
    assert_eq!(windows_termsrv_entry(&target).unwrap(), Own);
    start.remove(&target).unwrap();
    assert_eq!(windows_termsrv_entry(&target).unwrap(), Missing);

    // An entry without the marker, as `cmdkey` writes it, stays even for the same user.
    windows_write_credential(&target, "CORP\\probe", "own", CRED_PERSIST_SESSION, None).unwrap();
    start.remove(&target).unwrap();
    assert_eq!(windows_termsrv_entry(&target).unwrap(), Foreign);

    // A clear takes it whoever wrote it, and finds nothing of either type afterwards.
    start.clear(&target).unwrap();
    assert_eq!(windows_termsrv_entry(&target).unwrap(), Missing);
    start.clear(&target).unwrap();
}

/// The connection `a` to `host:3390` as `probe` in `CORP`.
#[cfg(target_os = "windows")]
fn probe_connection(host: &str) -> Connection {
    Connection {
        id: "a".into(),
        ..rdp(Some(host), Some(3390), Some("probe"), Some("CORP"))
    }
}

#[cfg(target_os = "windows")]
#[test]
fn termsrv_probe_a_failed_start_removes_its_entry_at_once_a_running_one_at_the_exit() {
    let base = Scratch::new("termsrv-probe-exit");
    let ctx = &AppContext::for_test(&base.0, Some(created("w-0a1b2c3d")));
    let host = probe_host();
    let target = termsrv_name(&host, 3390);
    let _entry = ProbeEntry(target.clone());
    let connection = probe_connection(&host);

    let failed = start_mstsc(ctx, &host, 3390, &connection, Some("pässwort"), || {
        assert_eq!(windows_termsrv_entry(&target).unwrap(), Own);
        assert_eq!(holds_in(&base.0).len(), 1);
        Err(AppError::Connection("mstsc does not start".to_string()))
    });
    assert!(matches!(failed, Err(AppError::Connection(_))), "{failed:?}");
    assert_eq!(windows_termsrv_entry(&target).unwrap(), Missing);
    assert_eq!(holds_in(&base.0), []);

    start_mstsc(ctx, &host, 3390, &connection, Some("pässwort"), || Ok(())).unwrap();
    assert_eq!(windows_read_credential(&target).unwrap(), "pässwort");
    assert_eq!(windows_termsrv_entry(&target).unwrap(), Own);
    remove_pending_termsrv();
    assert_eq!(windows_termsrv_entry(&target).unwrap(), Missing);
    assert_eq!(holds_in(&base.0), []);
}

#[cfg(target_os = "windows")]
#[test]
fn termsrv_probe_a_start_writes_over_no_entry_without_the_marker() {
    use windows::Win32::Security::Credentials::CRED_PERSIST_SESSION;

    let base = Scratch::new("termsrv-probe-foreign");
    let ctx = &AppContext::for_test(&base.0, Some(created("w-0a1b2c3d")));
    let host = probe_host();
    let target = termsrv_name(&host, 3390);
    let _entry = ProbeEntry(target.clone());
    windows_write_credential(&target, "CORP\\probe", "own", CRED_PERSIST_SESSION, None).unwrap();

    start_mstsc(
        ctx,
        &host,
        3390,
        &probe_connection(&host),
        Some("stored"),
        || Ok(()),
    )
    .unwrap();

    assert_eq!(windows_read_credential(&target).unwrap(), "own");
    assert_eq!(windows_termsrv_entry(&target).unwrap(), Foreign);
}

// While a start holds its entry, a start of another connection to the address is turned
// away, with or without a password, from another workspace as well; the entry stays the
// first one's. The checks run inside the first start, before its removal is pending: a
// test beside this one may run the pending removals of the process at any time.
#[cfg(target_os = "windows")]
#[test]
fn termsrv_probe_a_second_start_of_another_connection_is_turned_away_while_the_first_holds() {
    use windows::Win32::Security::Credentials::CRED_PERSIST_SESSION;

    let base = Scratch::new("termsrv-probe-hold");
    let ctx = &AppContext::for_test(&base.0, Some(created("w-0a1b2c3d")));
    let host = probe_host();
    let target = termsrv_name(&host, 3390);
    let _entry = ProbeEntry(target.clone());
    let first = probe_connection(&host);
    let second = Connection {
        id: "b".into(),
        ..probe_connection(&host)
    };
    let refused = |outcome: Result<(), AppError>| match outcome {
        Err(AppError::Connection(message)) => {
            assert!(message.contains("try again"), "{message}")
        }
        other => panic!("the second start was not turned away: {other:?}"),
    };
    let never = || -> Result<(), AppError> {
        Err(AppError::Validation(
            "mstsc of the second start ran".to_string(),
        ))
    };

    let failed = start_mstsc(ctx, &host, 3390, &first, Some("first"), || {
        refused(start_mstsc(
            ctx,
            &host,
            3390,
            &second,
            Some("second"),
            never,
        ));
        refused(start_mstsc(ctx, &host, 3390, &second, None, never));
        {
            let ctx = &AppContext::for_test(&base.0, Some(created("w-0a1b2c3e")));
            refused(start_mstsc(ctx, &host, 3390, &first, None, never));
        }
        assert_eq!(windows_read_credential(&target).unwrap(), "first");
        Err(AppError::Connection("mstsc does not start".to_string()))
    });
    assert!(matches!(failed, Err(AppError::Connection(_))), "{failed:?}");

    // The failed start gave up its hold with its entry. A crashed one leaves an entry with the
    // marker and no hold: a start without a password deletes it before mstsc runs.
    windows_write_credential(
        &target,
        "CORP\\probe",
        "left",
        CRED_PERSIST_SESSION,
        Some(TERMSRV_MARKER),
    )
    .unwrap();
    start_mstsc(ctx, &host, 3390, &second, None, || {
        assert_eq!(windows_termsrv_entry(&target).unwrap(), Missing);
        Ok(())
    })
    .unwrap();
}

#[cfg(target_os = "windows")]
#[test]
fn workspace_keys_windows_the_password_lives_in_the_app_namespace() {
    let keyring = MemoryKeyring::default();
    let base = Scratch::new("windows-app-namespace");
    let workspace = created("w-0a1b2c3d");
    let index = index_path(&base.0, &workspace);
    let ctx = &serving(&base.0, workspace, &keyring);
    let a = rdp_with_id("a");
    let key = "com.admincave.adminhelper/ws:w-0a1b2c3d|rdp|a|host.com|3390|admin|corp";

    assert!(!password_state(ctx, &a).unwrap().stored);
    save_password(ctx, &a, "secret").unwrap();
    assert_eq!(keyring.try_get(key).unwrap().as_deref(), Some("secret"));
    assert_eq!(index_of(&index), serde_json::json!({ "keys": [key] }));
    assert!(password_state(ctx, &a).unwrap().stored);
    assert_eq!(
        load_password_keyring(ctx, &a).unwrap().as_deref(),
        Some("secret")
    );

    delete_password(ctx, &a).unwrap();
    assert_eq!(keyring.try_get(key).unwrap(), None);
    assert_eq!(index_of(&index), serde_json::json!({ "keys": [] }));
    assert!(!password_state(ctx, &a).unwrap().stored);
}

// Before R-0431 the password stood in `TERMSRV/<address as listed>`; only a migrated
// workspace counts it as stored, and deleting the password there takes it.
#[cfg(target_os = "windows")]
#[test]
fn workspace_keys_windows_a_migrated_workspace_finds_and_deletes_the_entry_from_before() {
    use windows::Win32::Security::Credentials::CRED_PERSIST_SESSION;
    let keyring = MemoryKeyring::default();
    let base = Scratch::new("windows-legacy-termsrv");
    let host = probe_host();
    let target = termsrv_name(&host, 3390);
    let _entry = ProbeEntry(target.clone());
    let a = probe_connection(&host);
    let before = |password: &str, comment: Option<&str>| {
        windows_write_credential(
            &target,
            "CORP\\probe",
            password,
            CRED_PERSIST_SESSION,
            comment,
        )
        .unwrap()
    };
    before("old", None);

    {
        let ctx = &serving(&base.0, created("w-0a1b2c3d"), &keyring);
        assert!(!password_state(ctx, &a).unwrap().stored);
        delete_password(ctx, &a).unwrap();
        assert_eq!(windows_termsrv_entry(&target).unwrap(), Foreign);
    }

    let ctx = &serving(&base.0, standard(), &keyring);
    assert!(password_state(ctx, &a).unwrap().stored);
    // An entry a start wrote is no password from before.
    before("jit", Some(TERMSRV_MARKER));
    assert!(!password_state(ctx, &a).unwrap().stored);
    before("old", None);
    delete_password(ctx, &a).unwrap();
    assert_eq!(windows_termsrv_entry(&target).unwrap(), Missing);
    assert!(!password_state(ctx, &a).unwrap().stored);
}

// T40: a start in a migrated workspace moves the password of a version before R-0431 from
// `TERMSRV/<address as listed>` into the app namespace, deletes that entry and then starts
// with an entry of its own for the start only. A new workspace takes over nothing, nor does a
// migrated one once the app namespace holds a password.
#[cfg(target_os = "windows")]
#[test]
fn termsrv_probe_a_migrated_workspace_takes_over_the_entry_from_before_and_deletes_it() {
    use windows::Win32::Security::Credentials::CRED_PERSIST_SESSION;
    let keyring = MemoryKeyring::default();
    let base = Scratch::new("termsrv-probe-take-over");
    let host = probe_host();
    let target = termsrv_name(&host, 3390);
    let _entry = ProbeEntry(target.clone());
    let a = probe_connection(&host);
    let key = format!("rdp|a|{host}|3390|probe|corp");
    let before = |password: &str| {
        windows_write_credential(&target, "CORP\\probe", password, CRED_PERSIST_SESSION, None)
            .unwrap()
    };
    before("old");

    {
        let ctx = &serving(&base.0, created("w-0a1b2c3d"), &keyring);
        assert_eq!(load_password_for_mstsc(ctx, &a, false).unwrap(), None);
        assert_eq!(windows_termsrv_entry(&target).unwrap(), Foreign);
        assert_eq!(windows_read_credential(&target).unwrap(), "old");
    }

    let ctx = &serving(&base.0, standard(), &keyring);
    let taken = load_password_for_mstsc(ctx, &a, false).unwrap();
    assert_eq!(taken.as_deref(), Some("old"));
    assert_eq!(keyring.try_get(&key).unwrap().as_deref(), Some("old"));
    assert_eq!(
        index_of(&index_path(&base.0, &standard())),
        serde_json::json!({ "keys": [key] })
    );
    assert_eq!(windows_termsrv_entry(&target).unwrap(), Missing);
    assert!(password_state(ctx, &a).unwrap().stored);

    // The plan of T17 runs with it and writes the entry of the start. The start fails here, so
    // that entry goes at once and no removal stays pending.
    let failed = start_mstsc(ctx, &host, 3390, &a, taken.as_deref(), || {
        assert_eq!(windows_termsrv_entry(&target).unwrap(), Own);
        assert_eq!(windows_read_credential(&target).unwrap(), "old");
        Err(AppError::Connection("mstsc does not start".to_string()))
    });
    assert!(matches!(failed, Err(AppError::Connection(_))), "{failed:?}");
    assert_eq!(windows_termsrv_entry(&target).unwrap(), Missing);

    // Once the app namespace holds the password, an entry without the marker stays.
    before("own");
    assert_eq!(
        load_password_for_mstsc(ctx, &a, false).unwrap().as_deref(),
        Some("old")
    );
    assert_eq!(windows_read_credential(&target).unwrap(), "own");
}

// An entry with the marker holds the password of a start, not one from before; an entry from
// before of another user stays, and so does one for a connection with a tunnel. And an entry
// from before stays while its password does not reach the app namespace (fail safe).
#[cfg(target_os = "windows")]
#[test]
fn termsrv_probe_an_entry_from_before_stays_unless_the_app_namespace_takes_its_password() {
    use windows::Win32::Security::Credentials::CRED_PERSIST_SESSION;
    let base = Scratch::new("termsrv-probe-take-over-fails");
    let host = probe_host();
    let target = termsrv_name(&host, 3390);
    let _entry = ProbeEntry(target.clone());
    let a = probe_connection(&host);
    let migrated = standard();
    let index = index_path(&base.0, &migrated);

    windows_write_credential(
        &target,
        "CORP\\probe",
        "jit",
        CRED_PERSIST_SESSION,
        Some(TERMSRV_MARKER),
    )
    .unwrap();
    {
        let ctx = &serving(&base.0, standard(), &MemoryKeyring::default());
        assert_eq!(load_password_for_mstsc(ctx, &a, false).unwrap(), None);
        assert_eq!(windows_termsrv_entry(&target).unwrap(), Own);
        assert_eq!(windows_read_credential(&target).unwrap(), "jit");
    }

    windows_delete_credential(&target).unwrap();
    windows_write_credential(&target, "CORP\\other", "other", CRED_PERSIST_SESSION, None).unwrap();
    {
        let ctx = &serving(&base.0, standard(), &MemoryKeyring::default());
        assert_eq!(load_password_for_mstsc(ctx, &a, false).unwrap(), None);
        assert_eq!(
            windows_generic_entry(&target).unwrap(),
            Some((String::new(), "CORP\\other".to_string()))
        );
        assert_eq!(windows_read_credential(&target).unwrap(), "other");
        assert!(!index.exists(), "nothing stored");
    }

    // Through a tunnel nothing is taken over, the entry of the same user neither.
    windows_delete_credential(&target).unwrap();
    windows_write_credential(&target, "CORP\\probe", "old", CRED_PERSIST_SESSION, None).unwrap();
    {
        let ctx = &serving(&base.0, standard(), &MemoryKeyring::default());
        assert_eq!(load_password_for_mstsc(ctx, &a, true).unwrap(), None);
        assert_eq!(windows_termsrv_entry(&target).unwrap(), Foreign);
        assert_eq!(windows_read_credential(&target).unwrap(), "old");
        assert!(!index.exists(), "nothing stored");
    }

    // Without a keyring every write fails, as a locked one would.
    let ctx = &AppContext::for_test(&base.0, Some(standard()));
    assert!(load_password_for_mstsc(ctx, &a, false).is_err());
    assert_eq!(windows_termsrv_entry(&target).unwrap(), Foreign);
    assert_eq!(windows_read_credential(&target).unwrap(), "old");
}

#[cfg(target_os = "windows")]
#[test]
fn windows_username_prefixes_domain_with_backslash() {
    assert_eq!(
        rdp_windows_username(&rdp(Some("h"), None, Some("u"), None)).unwrap(),
        "u"
    );
    assert_eq!(
        rdp_windows_username(&rdp(Some("h"), None, Some("u"), Some("CORP"))).unwrap(),
        "CORP\\u"
    );
    assert!(rdp_windows_username(&rdp(Some("h"), None, None, None)).is_err());
}

#[cfg(target_os = "windows")]
#[test]
fn utf16_null_appends_terminator() {
    assert_eq!(to_utf16_null("AB"), vec![0x41u16, 0x42, 0x00]);
    assert_eq!(to_utf16_null(""), vec![0x00u16]);
}

#[cfg(target_os = "windows")]
#[test]
fn utf16_bytes_are_little_endian_without_terminator() {
    // 'A' = U+0041 → LE bytes 0x41 0x00; no trailing NUL.
    assert_eq!(utf16_bytes("A"), vec![0x41u8, 0x00]);
    assert_eq!(utf16_bytes("AB"), vec![0x41u8, 0x00, 0x42, 0x00]);
}
