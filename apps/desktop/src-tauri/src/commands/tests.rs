// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

use super::{
    ansible_run_with, blocking, control_dir, delete_workspace_in, detached_id, detached_label,
    enroll_with_token_in, list_workspaces_in, may_open_terminal, may_reach, open_launcher_with,
    open_workspace_in, pin_server_cert_in, reject_foreign_port, reject_foreign_targets,
    reset_device_identity_in, reset_server_cert_pin_in, run_with_deadline, save_workspace_in,
    sign_in_target, ssh_credential_spawn, ssh_journal_spawn, ssh_spawn, sync_source, typed_input,
    with_control_master, with_sftp,
};

const LINUX: crate::connection::ssh::JournalPlatform =
    crate::connection::ssh::JournalPlatform::Linux;
use crate::ansible::{AnsibleTarget, Playbook};
use crate::context::AppContext;
use crate::enrollment::{self, ResetOutcome};
use crate::error::AppError;
use crate::keyring_store::{MemoryKeyring, SecretStore};
use crate::launcher::{Spawned, Spawner};
use crate::models::{Connection, ConnectionKind, Settings, SyncMode, WorkspaceDraft};
use crate::port_registry::PortRegistry;
use crate::storage;
use crate::workspace::{self, Meta, Registry, RegistryEntry, PALETTE};
use std::cell::{Cell, RefCell};
use std::path::{Path, PathBuf};
use std::process::ExitStatus;
use std::sync::{Arc, Mutex};
use std::time::Duration;
use std::{fs, io};
use tauri::http::HeaderMap;
use tauri::ipc::InvokeBody;

#[tokio::test]
async fn run_with_deadline_returns_ok_for_fast_work() {
    assert!(run_with_deadline(Duration::from_secs(30), |_| Ok(()))
        .await
        .is_ok());
}

#[tokio::test]
async fn run_with_deadline_maps_a_hung_task_to_a_timeout_error() {
    // 4.3: a blocking task that overruns the deadline surfaces a Connection error (the
    // user gets a message, not a frozen webview) instead of hanging.
    let r = run_with_deadline(Duration::from_millis(50), |_| {
        std::thread::sleep(Duration::from_millis(500));
        Ok(())
    })
    .await;
    assert!(matches!(r, Err(AppError::Connection(_))));
}

#[tokio::test]
async fn run_with_deadline_starts_nothing_after_the_timeout() {
    // The work reaches its start only past the deadline: it must not start, and the
    // command has already answered with the timeout.
    let started = Arc::new(Mutex::new(None));
    let seen = Arc::clone(&started);
    let r = run_with_deadline(Duration::from_millis(50), move |deadline| {
        std::thread::sleep(Duration::from_millis(200));
        *seen.lock().unwrap() = Some(deadline.start().is_ok());
        Ok(())
    })
    .await;
    assert!(matches!(r, Err(AppError::Connection(_))));
    std::thread::sleep(Duration::from_millis(400));
    assert_eq!(*started.lock().unwrap(), Some(false), "the late start ran");
}

#[tokio::test]
async fn run_with_deadline_waits_for_work_that_started_in_time() {
    // Started before the deadline, finished after it: its outcome counts, not a timeout.
    // A second leaves a loaded runner time to start the blocking thread before it.
    let r: Result<(), AppError> = run_with_deadline(Duration::from_secs(1), |deadline| {
        deadline.start()?;
        std::thread::sleep(Duration::from_millis(1500));
        Err(AppError::Connection("the started work's own error".into()))
    })
    .await;
    match r {
        Err(AppError::Connection(message)) => {
            assert_eq!(message, "the started work's own error")
        }
        other => panic!("{other:?}"),
    }
}

#[tokio::test]
async fn run_with_deadline_passes_through_work_errors() {
    let r: Result<(), AppError> = run_with_deadline(Duration::from_secs(30), |_| {
        Err(AppError::Connection("boom".into()))
    })
    .await;
    assert!(matches!(r, Err(AppError::Connection(_))));
}

/// `127.0.0.1`:`port` over SSH.
fn loopback(port: u16) -> Connection {
    Connection {
        id: "c1".to_string(),
        name: "Test".to_string(),
        kind: ConnectionKind::Ssh,
        host: Some("127.0.0.1".to_string()),
        port: Some(port),
        username: None,
        domain: None,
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

/// The launcher in `base`.
fn launcher(base: &Path) -> AppContext {
    AppContext::for_test(base, None)
}

/// The process of the workspace `id` in `base` with the keyring `keyring`.
fn opened(base: &Path, id: &str, keyring: &MemoryKeyring) -> AppContext {
    let workspace = workspace::Workspace::for_test(id);
    AppContext::with_secrets(base, Some(workspace), keyring.clone())
}

/// The process of a workspace, for commands that touch none of its files.
fn standard() -> AppContext {
    AppContext::of(Path::new(""), "standard")
}

#[test]
fn foreign_port_check_reads_the_port_map_as_the_workspace_of_this_process() {
    let scratch = Scratch::new("foreign-port");
    let dir = scratch.0.clone();
    PortRegistry::new(&dir).seed("w-0000000b", &[("db-visitor", 6000, 23005)]);

    // The launcher has no workspace and so opens nothing.
    let no_workspace = launcher(&dir).workspace().unwrap_err().to_string();
    let refused = reject_foreign_port(&launcher(&dir), &loopback(23005), &[]);
    assert_eq!(refused.unwrap_err().to_string(), no_workspace);
    {
        let ctx = &AppContext::of(&dir, "w-0000000a");
        let refused = reject_foreign_port(ctx, &loopback(23005), &[]).unwrap_err();
        assert!(
            refused
                .to_string()
                .starts_with("port 23005 on this machine"),
            "{refused}"
        );
        assert!(reject_foreign_port(ctx, &loopback(23006), &[]).is_ok());
    }
    {
        let ctx = &AppContext::of(&dir, "w-0000000b");
        assert!(reject_foreign_port(ctx, &loopback(23005), &[]).is_ok());
    }
}

#[test]
fn foreign_port_check_refuses_this_machine_while_the_port_map_does_not_parse() {
    let scratch = Scratch::new("broken-map");
    let dir = scratch.0.clone();
    let map = dir.join("port-registry.json");
    std::fs::write(&map, b"{\"entries\": [").unwrap();
    let ctx = &AppContext::of(&dir, "w-0000000a");

    let refused = reject_foreign_port(ctx, &loopback(23005), &[]).unwrap_err();
    assert_eq!(refused.code(), "ERR_CONNECTION");
    assert!(
        refused
            .to_string()
            .starts_with("the port map of the tunnels"),
        "{refused}"
    );
    let elsewhere = Connection {
        host: Some("192.0.2.10".to_string()),
        ..loopback(23005)
    };
    assert!(reject_foreign_port(ctx, &elsewhere, &[]).is_ok());
    // The check leaves the file to the reconciliation of the tunnel.
    assert_eq!(std::fs::read(&map).unwrap(), b"{\"entries\": [");

    PortRegistry::new(&dir)
        .assign("w-0000000b", &[("db-visitor".to_string(), 23005)], false)
        .unwrap();
    assert!(reject_foreign_port(ctx, &loopback(23006), &[]).is_ok());
}

#[test]
fn ansible_targets_to_a_foreign_tunnel_port_are_refused() {
    let scratch = Scratch::new("ansible-port");
    let dir = scratch.0.clone();
    PortRegistry::new(&dir).seed("w-0000000b", &[("db-visitor", 6000, 23005)]);
    let target = |connection: Option<Connection>| AnsibleTarget {
        hostname: "db01".to_string(),
        groups: Vec::new(),
        connection,
    };
    {
        let ctx = &AppContext::of(&dir, "w-0000000a");
        let refused = reject_foreign_targets(
            ctx,
            &[target(Some(loopback(23006))), target(Some(loopback(23005)))],
            &[],
        )
        .unwrap_err();
        assert!(
            refused
                .to_string()
                .starts_with("port 23005 on this machine"),
            "{refused}"
        );
        assert!(reject_foreign_targets(ctx, &[target(Some(loopback(23006)))], &[]).is_ok());
        assert!(reject_foreign_targets(ctx, &[target(None)], &[]).is_ok());
    }
}

// ── Workspaces: which process a command runs in ──

/// A directory of its own for one test case under the system temp dir, gone with the guard.
struct Scratch(PathBuf);

impl Scratch {
    fn new(case: &str) -> Self {
        let dir = std::env::temp_dir().join(format!("ah-commands-{case}-{}", std::process::id()));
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

/// A program that runs on and holds no lock.
struct Running;

impl Spawned for Running {
    fn try_wait(&mut self) -> io::Result<Option<ExitStatus>> {
        Ok(None)
    }
}

/// Notes the arguments of every start.
#[derive(Default)]
struct Starts(RefCell<Vec<Vec<String>>>);

impl Spawner for Starts {
    type Child = Running;

    fn spawn(&self, args: &[&str]) -> io::Result<Running> {
        self.0
            .borrow_mut()
            .push(args.iter().map(|arg| arg.to_string()).collect());
        Ok(Running)
    }
}

/// Lays out `base` with the closed server workspace `w-0a1b2c3d`, as the launcher lists it.
fn one_workspace(base: &Path) {
    Meta {
        kind: SyncMode::Server,
        name: "Kunde A".to_string(),
        color: PALETTE[0].to_string(),
        url: Some("https://ah.example.com".to_string()),
        interval_minutes: 1,
        allow_self_signed_certs: false,
        last_username: None,
        legacy_keys: false,
        favorite_connections: Vec::new(),
        open_sessions: Vec::new(),
        snippets: None,
        probe_reachability: true,
    }
    .store(&base.join("workspaces").join("w-0a1b2c3d"))
    .unwrap();
    Registry {
        workspaces: vec![RegistryEntry {
            id: workspace::WorkspaceId::parse("w-0a1b2c3d").unwrap(),
        }],
        last_used: None,
        migrated_notice: false,
        unreadable_settings: None,
    }
    .store(base)
    .unwrap();
}

fn new_draft() -> WorkspaceDraft {
    WorkspaceDraft {
        id: None,
        kind: SyncMode::Local,
        name: "Lokal".to_string(),
        color: PALETTE[1].to_string(),
        url: None,
    }
}

/// The names in `base/workspaces`, sorted.
fn workspace_dirs(base: &Path) -> Vec<String> {
    let mut names: Vec<String> = fs::read_dir(base.join("workspaces"))
        .unwrap()
        .map(|entry| entry.unwrap().file_name().to_string_lossy().into_owned())
        .collect();
    names.sort();
    names
}

fn assert_refused<T: std::fmt::Debug>(result: Result<T, AppError>, says: &str, case: &str) {
    assert!(
        matches!(&result, Err(AppError::Validation(msg)) if msg.contains(says)),
        "{case}: {result:?}"
    );
}

#[test]
fn the_commands_of_the_launcher_refuse_to_run_in_a_workspace() {
    let scratch = Scratch::new("launcher-only");
    let base = &scratch.0;
    one_workspace(base);
    let registry = fs::read(base.join("workspaces.json")).unwrap();
    let starts = Starts::default();
    {
        let ctx = &AppContext::of(base, "standard");
        let only = "only the launcher";
        assert_refused(list_workspaces_in(ctx), only, "list");
        assert_refused(save_workspace_in(ctx, &new_draft()), only, "save");
        assert_refused(
            delete_workspace_in(ctx, "w-0a1b2c3d", &starts),
            only,
            "delete",
        );
        assert_refused(open_workspace_in(ctx, "w-0a1b2c3d", &starts), only, "open");
    }
    assert_eq!(
        starts.0.borrow().len(),
        0,
        "a refused command started a process"
    );
    assert_eq!(fs::read(base.join("workspaces.json")).unwrap(), registry);
    assert_eq!(workspace_dirs(base), ["w-0a1b2c3d"]);

    // The same commands in the launcher.
    let list = list_workspaces_in(&launcher(base)).unwrap();
    assert_eq!(list.workspaces.len(), 1);
    assert_eq!(list.workspaces[0].id.to_string(), "w-0a1b2c3d");
    let made = save_workspace_in(&launcher(base), &new_draft())
        .unwrap()
        .to_string();
    let mut dirs = vec![made, "w-0a1b2c3d".to_string()];
    dirs.sort();
    assert_eq!(workspace_dirs(base), dirs);
}

#[test]
fn open_launcher_refuses_to_run_in_the_launcher() {
    let starts = Starts::default();
    assert_refused(
        open_launcher_with(&launcher(Path::new("")), &starts),
        "only the process of a workspace",
        "open_launcher",
    );
    assert_eq!(
        starts.0.borrow().len(),
        0,
        "the launcher started a launcher"
    );
    open_launcher_with(&standard(), &starts).unwrap();
    assert_eq!(*starts.0.borrow(), [Vec::<String>::new()]);
}

/// The files of the ansible run directories (`adminhelper_ansible_…` in the temp dir) whose
/// name or content holds `marker`; each directory with such a file is removed by its full
/// path. Other tests write run directories at the same time; the marker tells this test's
/// apart.
fn remove_ansible_files_with(marker: &str) -> Vec<PathBuf> {
    let mut found = Vec::new();
    for entry in fs::read_dir(std::env::temp_dir()).unwrap().flatten() {
        let name = entry.file_name().to_string_lossy().into_owned();
        if !name.starts_with("adminhelper_ansible_") {
            continue;
        }
        let dir = entry.path();
        let Ok(files) = fs::read_dir(&dir) else {
            continue;
        };
        let marked: Vec<PathBuf> = files
            .flatten()
            .filter(|file| {
                file.file_name().to_string_lossy().contains(marker)
                    || fs::read_to_string(file.path()).is_ok_and(|text| text.contains(marker))
            })
            .map(|file| file.path())
            .collect();
        if !marked.is_empty() {
            let _ = fs::remove_dir_all(&dir);
            found.extend(marked);
        }
    }
    found
}

const PLAYBOOK_ID: &str = "0b6f2c1e-8a4d-4c3b-9e7f-1a2b3c4d5e6f";

/// The target `<marker>.example` in the group `web`: the inventory of a run holds `marker`.
fn marked_targets(marker: &str) -> Vec<AnsibleTarget> {
    vec![AnsibleTarget {
        hostname: format!("{marker}.example"),
        groups: vec!["web".to_string()],
        connection: None,
    }]
}

/// A playbook `site.yml` whose content holds `marker`.
fn marked_playbook(marker: &str) -> Playbook {
    Playbook {
        filename: "site.yml".to_string(),
        content: format!("# {marker}\n- hosts: all\n"),
    }
}

/// What every launch got: inventory path and content, playbook path and content.
type Launches = Arc<Mutex<Vec<[String; 4]>>>;

/// A launch that notes what it gets (see [`Launches`]), then answers `answer`.
fn noting_launch(
    answer: Result<(), AppError>,
) -> (
    Launches,
    impl FnOnce(&str, &str) -> Result<(), AppError> + Send + 'static,
) {
    let launches = Launches::default();
    let noted = Arc::clone(&launches);
    let launch = move |inventory: &str, playbook: &str| {
        let read = |path: &str| fs::read_to_string(path).unwrap_or_default();
        noted.lock().unwrap().push([
            inventory.to_string(),
            read(inventory),
            playbook.to_string(),
            read(playbook),
        ]);
        answer
    };
    (launches, launch)
}

#[tokio::test]
async fn ansible_run_launches_the_fetched_playbook_on_the_targets() {
    let marker = format!("run-fetched-{}", std::process::id());
    let ctx = &standard();
    let (launches, launch) = noting_launch(Ok(()));
    let asked = RefCell::new(Vec::new());

    let result = ansible_run_with(
        ctx,
        PLAYBOOK_ID,
        marked_targets(&marker),
        |_| Ok(()),
        |id| {
            asked.borrow_mut().push(id);
            async { Ok(marked_playbook(&marker)) }
        },
        launch,
    )
    .await;
    let mut written = remove_ansible_files_with(&marker);
    written.sort();

    assert!(result.is_ok(), "{result:?}");
    assert_eq!(*asked.borrow(), [PLAYBOOK_ID]);
    let launches = launches.lock().unwrap().clone();
    assert_eq!(launches.len(), 1, "{launches:?}");
    let [inventory, inventory_text, playbook, playbook_text] = &launches[0];
    assert_eq!(playbook_text, &marked_playbook(&marker).content);
    assert!(playbook.ends_with("_site.yml"), "{playbook}");
    let inventory_json: serde_json::Value = serde_json::from_str(inventory_text).unwrap();
    let host = format!("{marker}.example");
    assert!(
        inventory_json["all"]["hosts"].get(&host).is_some()
            && inventory_json["all"]["children"]["web"]["hosts"]
                .get(&host)
                .is_some(),
        "{inventory_text}"
    );
    // A launch that succeeded leaves both files to the run.
    let mut handed = vec![PathBuf::from(inventory), PathBuf::from(playbook)];
    handed.sort();
    assert_eq!(written, handed);
}

#[tokio::test]
async fn ansible_run_writes_no_file_when_the_fetch_fails() {
    let marker = format!("run-fetch-fails-{}", std::process::id());
    let ctx = &standard();
    let (launches, launch) = noting_launch(Ok(()));

    let result = ansible_run_with(
        ctx,
        PLAYBOOK_ID,
        marked_targets(&marker),
        |_| Ok(()),
        |_| async {
            Err::<Playbook, _>(AppError::Validation(
                "the playbook could not be loaded (404 Not Found)".to_string(),
            ))
        },
        launch,
    )
    .await;
    let written = remove_ansible_files_with(&marker);

    assert_refused(result, "could not be loaded", "fetch");
    assert_eq!(
        written,
        Vec::<PathBuf>::new(),
        "a failed fetch wrote a file"
    );
    assert_eq!(
        launches.lock().unwrap().len(),
        0,
        "launched without a playbook"
    );
}

#[tokio::test]
async fn ansible_run_asks_the_server_nothing_when_a_target_port_is_refused() {
    let marker = format!("run-port-refused-{}", std::process::id());
    let ctx = &standard();
    let (launches, launch) = noting_launch(Ok(()));
    let asked = RefCell::new(Vec::new());

    let result = ansible_run_with(
        ctx,
        PLAYBOOK_ID,
        marked_targets(&marker),
        |_| {
            Err(AppError::Connection(
                "port 23005 on this machine belongs to the tunnel of another workspace".to_string(),
            ))
        },
        |id| {
            asked.borrow_mut().push(id);
            async { Ok(marked_playbook(&marker)) }
        },
        launch,
    )
    .await;
    let written = remove_ansible_files_with(&marker);

    assert!(
        matches!(&result, Err(AppError::Connection(msg)) if msg.contains("port 23005")),
        "{result:?}"
    );
    assert!(asked.borrow().is_empty(), "fetched despite the refusal");
    assert_eq!(written, Vec::<PathBuf>::new());
    assert_eq!(launches.lock().unwrap().len(), 0);
}

#[tokio::test]
async fn ansible_run_removes_both_files_when_the_launch_fails() {
    let marker = format!("run-launch-fails-{}", std::process::id());
    let ctx = &standard();
    let (launches, launch) =
        noting_launch(Err(AppError::Connection("no terminal found".to_string())));

    let result = ansible_run_with(
        ctx,
        PLAYBOOK_ID,
        marked_targets(&marker),
        |_| Ok(()),
        |_| async { Ok(marked_playbook(&marker)) },
        launch,
    )
    .await;
    let written = remove_ansible_files_with(&marker);

    assert!(matches!(result, Err(AppError::Connection(_))), "{result:?}");
    let launches = launches.lock().unwrap().clone();
    assert_eq!(launches.len(), 1, "{launches:?}");
    let [inventory, _, playbook, playbook_text] = &launches[0];
    assert_eq!(playbook_text, &marked_playbook(&marker).content);
    assert_eq!(
        written,
        Vec::<PathBuf>::new(),
        "files left after a failed launch"
    );
    assert!(!Path::new(inventory).exists() && !Path::new(playbook).exists());
}

#[tokio::test]
async fn ansible_run_removes_the_inventory_when_the_playbook_cannot_be_written() {
    let marker = format!("run-write-fails-{}", std::process::id());
    let ctx = &standard();
    let (launches, launch) = noting_launch(Ok(()));

    // No file system takes a name of 300 bytes (ENAMETOOLONG).
    let result = ansible_run_with(
        ctx,
        PLAYBOOK_ID,
        marked_targets(&marker),
        |_| Ok(()),
        |_| async {
            Ok(Playbook {
                filename: "a".repeat(300),
                ..marked_playbook(&marker)
            })
        },
        launch,
    )
    .await;
    let written = remove_ansible_files_with(&marker);

    assert!(result.is_err(), "{result:?}");
    assert_eq!(written, Vec::<PathBuf>::new(), "the inventory was left");
    assert_eq!(
        launches.lock().unwrap().len(),
        0,
        "launched without a playbook"
    );
}

#[tokio::test]
async fn ansible_run_never_fetches_for_an_id_that_is_no_uuid() {
    let marker = format!("run-bad-id-{}", std::process::id());
    let ctx = &standard();
    let fetches = Cell::new(0);
    let path_behind = format!("{PLAYBOOK_ID}/content");
    let traversal = format!("../{PLAYBOOK_ID}");

    for id in [
        "",
        "pb1",
        &PLAYBOOK_ID[..35],
        &path_behind,
        &traversal,
        "0b6f2c1e-8a4d-4c3b-9e7f-1a2b3c4d5e6g",
    ] {
        let (launches, launch) = noting_launch(Ok(()));
        let result = ansible_run_with(
            ctx,
            id,
            marked_targets(&marker),
            |_| Ok(()),
            |_| {
                fetches.set(fetches.get() + 1);
                async { Ok(marked_playbook(&marker)) }
            },
            launch,
        )
        .await;
        assert_refused(result, "invalid playbook id", id);
        assert_eq!(launches.lock().unwrap().len(), 0, "{id}");
    }

    assert_eq!(fetches.get(), 0, "fetched for an id that is no UUID");
    assert_eq!(remove_ansible_files_with(&marker), Vec::<PathBuf>::new());
}

#[tokio::test]
async fn ansible_run_runs_only_in_a_workspace() {
    let marker = format!("run-only-in-a-workspace-{}", std::process::id());
    let fetches = Cell::new(0);
    let (launches, launch) = noting_launch(Ok(()));

    // The launcher has no workspace.
    let result = ansible_run_with(
        &launcher(Path::new("")),
        PLAYBOOK_ID,
        marked_targets(&marker),
        |_| Ok(()),
        |_| {
            fetches.set(fetches.get() + 1);
            async { Ok(marked_playbook(&marker)) }
        },
        launch,
    )
    .await;
    let written = remove_ansible_files_with(&marker);

    assert_refused(result, "only the process of a workspace", "ansible_run");
    assert_eq!(fetches.get(), 0, "the launcher fetched a playbook");
    assert_eq!(launches.lock().unwrap().len(), 0, "the launcher launched");
    assert_eq!(written, Vec::<PathBuf>::new(), "the launcher wrote a file");
}

#[test]
fn the_commands_of_the_launcher_refuse_a_bad_workspace_id_and_start_nothing() {
    let scratch = Scratch::new("bad-id");
    let base = &scratch.0;
    one_workspace(base);
    let registry = fs::read(base.join("workspaces.json")).unwrap();
    let starts = Starts::default();
    for id in ["", "../w-0a1b2c3d", "W-0A1B2C3D", "w-0a1b2c3d/..", "äöü"] {
        assert_refused(
            delete_workspace_in(&launcher(base), id, &starts),
            "invalid workspace id",
            id,
        );
        assert_refused(
            open_workspace_in(&launcher(base), id, &starts),
            "invalid workspace id",
            id,
        );
    }
    assert_eq!(starts.0.borrow().len(), 0);
    assert_eq!(fs::read(base.join("workspaces.json")).unwrap(), registry);
    assert_eq!(workspace_dirs(base), ["w-0a1b2c3d"]);
}

#[test]
fn a_workspace_draft_crosses_the_bridge_under_its_wire_names_and_with_a_valid_id_only() {
    let draft: WorkspaceDraft = serde_json::from_value(serde_json::json!({
        "kind": "server",
        "name": "Kunde A",
        "color": PALETTE[2],
        "url": "https://ah.example.com",
    }))
    .unwrap();
    assert!(draft.id.is_none());
    assert_eq!(draft.kind, SyncMode::Server);
    assert_eq!(draft.url.as_deref(), Some("https://ah.example.com"));

    let edit: WorkspaceDraft = serde_json::from_value(serde_json::json!({
        "id": "w-0a1b2c3d",
        "kind": "local",
        "name": "Lokal",
        "color": PALETTE[2],
        "url": null,
    }))
    .unwrap();
    assert_eq!(
        edit.id.map(|id| id.to_string()).as_deref(),
        Some("w-0a1b2c3d")
    );

    let bad = serde_json::from_value::<WorkspaceDraft>(serde_json::json!({
        "id": "../standard",
        "kind": "local",
        "name": "Lokal",
        "color": PALETTE[2],
    }));
    assert!(bad.is_err(), "{bad:?}");
}

// ── Where the workspace of this process signs in ──

/// Lays out `base` with the server workspaces `workspaces`: id, name, URL and the user it
/// last signed in as.
fn server_workspaces(base: &Path, workspaces: &[(&str, &str, Option<&str>, Option<&str>)]) {
    for (id, name, url, user) in workspaces {
        Meta {
            kind: SyncMode::Server,
            name: name.to_string(),
            color: PALETTE[0].to_string(),
            url: url.map(String::from),
            interval_minutes: 1,
            allow_self_signed_certs: false,
            last_username: user.map(String::from),
            legacy_keys: false,
            favorite_connections: Vec::new(),
            open_sessions: Vec::new(),
            snippets: None,
            probe_reachability: true,
        }
        .store(&base.join("workspaces").join(id))
        .unwrap();
    }
    Registry {
        workspaces: workspaces
            .iter()
            .map(|(id, ..)| RegistryEntry {
                id: workspace::WorkspaceId::parse(id).unwrap(),
            })
            .collect(),
        last_used: None,
        migrated_notice: false,
        unreadable_settings: None,
    }
    .store(base)
    .unwrap();
}

#[test]
fn login_binding_signs_in_at_the_server_of_the_workspace_once_per_user() {
    let scratch = Scratch::new("sign-in");
    let base = &scratch.0;
    server_workspaces(
        base,
        &[
            (
                "w-0000000a",
                "Kunde A",
                Some("https://ah.example.com"),
                Some("admin"),
            ),
            (
                "w-0000000b",
                "Kunde B",
                Some("https://ah.example.com/"),
                None,
            ),
            ("w-0000000c", "Neu", None, None),
        ],
    );

    // The launcher signs in nowhere.
    let no_workspace = launcher(base).workspace().unwrap_err().to_string();
    for username in [Some("ops"), None] {
        let refused =
            sign_in_target(&launcher(base), "https://ah.example.com", username).unwrap_err();
        assert_eq!(refused.to_string(), no_workspace);
    }
    {
        let ctx = &AppContext::of(base, "w-0000000b");
        // Its own server, at the URL it keeps.
        for username in [Some("ops"), None] {
            assert_eq!(
                sign_in_target(ctx, "https://AH.example.com:443", username).unwrap(),
                "https://ah.example.com/"
            );
        }
        // Another server, for a sign-in and an enrollment alike.
        for username in [Some("ops"), None] {
            assert_refused(
                sign_in_target(ctx, "https://other.example.com", username),
                "this workspace belongs to the server https://ah.example.com;",
                &format!("{username:?}"),
            );
        }
        // The user another workspace signs in to that server as: refused for a sign-in.
        assert_refused(
            sign_in_target(ctx, "https://ah.example.com", Some("Admin")),
            "the workspace \"Kunde A\" signs in to this server as this user",
            "same user",
        );
    }
    {
        let ctx = &AppContext::of(base, "w-0000000a");
        assert_eq!(
            sign_in_target(ctx, "https://ah.example.com", Some("admin")).unwrap(),
            "https://ah.example.com"
        );
    }
    {
        // Without a URL of its own, the one sent; but not as that user at that server.
        let ctx = &AppContext::of(base, "w-0000000c");
        assert_eq!(
            sign_in_target(ctx, " https://other.example.com ", Some("admin")).unwrap(),
            "https://other.example.com"
        );
        assert_refused(
            sign_in_target(ctx, "https://ah.example.com:443/", Some("admin")),
            "\"Kunde A\"",
            "first URL",
        );
    }
}

/// The URL in the `workspace.json` of `id` in `base`.
fn url_of(base: &Path, id: &str) -> Option<String> {
    Meta::load(&base.join("workspaces").join(id)).unwrap().url
}

/// The reset of a registration the workspace does not keep: none comes in these cases.
fn no_reset(url: String) -> std::future::Ready<Result<ResetOutcome, AppError>> {
    panic!("the registration at {url} was reset")
}

#[tokio::test]
async fn login_binding_a_registration_gives_a_workspace_without_a_url_the_one_it_went_to() {
    let scratch = Scratch::new("enroll-url");
    let base = &scratch.0;
    server_workspaces(
        base,
        &[
            (
                "w-0000000a",
                "Kunde A",
                Some("https://ah.example.com"),
                None,
            ),
            ("w-0000000c", "Neu", None, None),
            ("w-0000000d", "Neu 2", None, None),
        ],
    );
    let asked = RefCell::new(Vec::new());
    let succeeds = |url: String| {
        asked.borrow_mut().push(url);
        async { Ok::<bool, AppError>(true) }
    };

    // The launcher registers nowhere.
    let no_workspace = launcher(base).workspace().unwrap_err().to_string();
    let refused = enroll_with_token_in(
        &launcher(base),
        "https://ah.example.com",
        succeeds,
        no_reset,
    )
    .await
    .unwrap_err();
    assert_eq!(refused.to_string(), no_workspace);
    {
        // Without a URL: registered at the one sent, which the workspace keeps from then on.
        let ctx = &AppContext::of(base, "w-0000000c");
        let unreadable =
            enroll_with_token_in(ctx, " https://other.example.com/ ", succeeds, no_reset)
                .await
                .unwrap();
        assert!(unreadable, "what the enrollment says is passed on");
        assert_eq!(
            url_of(base, "w-0000000c").as_deref(),
            Some("https://other.example.com/")
        );
    }
    {
        // A registration that fails gives no URL.
        let ctx = &AppContext::of(base, "w-0000000d");
        let failed = enroll_with_token_in(
            ctx,
            "https://other.example.com",
            |url| {
                asked.borrow_mut().push(url);
                async { Err(AppError::Connection("unreachable".to_string())) }
            },
            no_reset,
        )
        .await;
        assert!(matches!(failed, Err(AppError::Connection(_))), "{failed:?}");
        assert_eq!(url_of(base, "w-0000000d"), None);
    }
    {
        // With a URL: registered there, and the URL stays as it is; another server is refused
        // before the token leaves.
        let ctx = &AppContext::of(base, "w-0000000a");
        enroll_with_token_in(ctx, "https://AH.example.com:443/", succeeds, no_reset)
            .await
            .unwrap();
        assert_refused(
            enroll_with_token_in(ctx, "https://other.example.com", succeeds, no_reset).await,
            "this workspace belongs to the server https://ah.example.com;",
            "other server",
        );
        assert_eq!(
            url_of(base, "w-0000000a").as_deref(),
            Some("https://ah.example.com")
        );
    }
    assert_eq!(
        *asked.borrow(),
        [
            "https://other.example.com/",
            "https://other.example.com",
            "https://ah.example.com"
        ]
    );
}

#[tokio::test]
async fn login_binding_a_registration_the_workspace_does_not_keep_is_revoked_at_once() {
    let keyring = MemoryKeyring::default();
    let scratch = Scratch::new("enroll-taken");
    let base = &scratch.0;
    server_workspaces(base, &[("w-0000000c", "Neu", None, None)]);
    // Held, not freed: nobody answers at the server the device registers at.
    let (_reserved, port) = crate::test_tls::refused_port();
    let registered_at = format!("https://127.0.0.1:{port}");
    let other = "https://other.example.com";
    let ctx = &opened(base, "w-0000000c", &keyring);
    let prefix = ctx.workspace().unwrap().keyring_prefix();
    let reset_at = RefCell::new(Vec::new());

    let result = enroll_with_token_in(
        ctx,
        &registered_at,
        |_| async {
            // While the registration waits for its server, a save of the settings gives the
            // workspace another first URL; then the identity arrives.
            let settings = Settings {
                server_url: Some(other.to_string()),
                ..Settings::default()
            };
            storage::save_settings_unseen(ctx, &settings)?;
            enrolled(&keyring, &prefix);
            Ok(false)
        },
        |url| {
            reset_at.borrow_mut().push(url.clone());
            async move { enrollment::reset_identity(ctx, &url).await }
        },
    )
    .await;

    let Err(AppError::Validation(msg)) = result else {
        panic!("taken: {result:?}");
    };
    for says in [
        "this workspace took the URL of another server while this device registered",
        "the new device identity is reset, register again",
    ] {
        assert!(msg.contains(says), "{says:?} missing in {msg:?}");
    }
    // Revoked where it was issued, and gone here; the workspace keeps the URL it took.
    assert_eq!(*reset_at.borrow(), [registered_at]);
    assert!(!enrollment::is_enrolled(ctx).unwrap());
    assert!(!enrollment::holds_identity(&keyring, &prefix).unwrap());
    assert_eq!(url_of(base, "w-0000000c").as_deref(), Some(other));
}

#[tokio::test]
async fn enroll_not_kept_whose_reset_fails_says_the_identity_stays() {
    let scratch = Scratch::new("enroll-taken-reset-fails");
    let base = &scratch.0;
    server_workspaces(base, &[("w-0000000d", "Neu", None, None)]);
    let ctx = &AppContext::of(base, "w-0000000d");

    let result = enroll_with_token_in(
        ctx,
        "https://ah.example.com",
        |_| async {
            let settings = Settings {
                server_url: Some("https://other.example.com".to_string()),
                ..Settings::default()
            };
            storage::save_settings_unseen(ctx, &settings)?;
            Ok(true)
        },
        |_| async { Err(AppError::Keyring("the keyring is locked".to_string())) },
    )
    .await;

    let Err(AppError::Validation(msg)) = result else {
        panic!("not refused as it should be: {result:?}");
    };
    for says in [
        "this workspace took the URL of another server while this device registered",
        "the device identity stays, reset it in the settings",
        "the keyring is locked",
        enrollment::OLD_LEAF_UNREADABLE,
    ] {
        assert!(msg.contains(says), "{says:?} missing in {msg:?}");
    }
    assert!(!msg.contains("is reset"), "{msg:?}");
}

// ── Reset and pins at the server of the workspace ──

/// An identity in `keyring` behind the prefix `prefix`, as an enrollment leaves it.
fn enrolled(keyring: &MemoryKeyring, prefix: &str) {
    use rcgen::{CertificateParams, KeyPair, PKCS_ECDSA_P256_SHA256};
    let key = KeyPair::generate_for(&PKCS_ECDSA_P256_SHA256).unwrap();
    let cert = CertificateParams::new(vec![])
        .unwrap()
        .self_signed(&key)
        .unwrap()
        .pem();
    for (entry, pem) in [
        ("enroll|key", key.serialize_pem()),
        ("enroll|cert", cert.clone()),
        ("enroll|ca", cert),
    ] {
        keyring.set(&format!("{prefix}{entry}"), &pem).unwrap();
    }
}

/// The keyring key of the pin of `host_port` (`tofu|cert|<host:port>`, one for the device).
fn pin(host_port: &str) -> String {
    format!("tofu|cert|{host_port}")
}

#[tokio::test]
async fn login_binding_a_reset_of_the_identity_goes_to_the_server_of_the_workspace() {
    let keyring = MemoryKeyring::default();
    let scratch = Scratch::new("reset-identity");
    let base = &scratch.0;
    // Held, not freed: nobody answers at the server of the workspace.
    let (_reserved, port) = crate::test_tls::refused_port();
    let kept = format!("https://127.0.0.1:{port}");
    server_workspaces(
        base,
        &[("w-0000000a", "Kunde A", Some(kept.as_str()), None)],
    );
    let own_pin = pin(&format!("127.0.0.1:{port}"));
    let other_pin = pin("other.example.com:443");
    for key in [&own_pin, &other_pin] {
        keyring.set(key, "pinned").unwrap();
    }

    // As the command forgets a pin.
    let forget_in = |ctx: &AppContext| {
        let ctx = ctx.clone();
        move |url: String| blocking(move || crate::tofu::forget_pin(&ctx, &url))
    };

    // The launcher has no identity to reset.
    let launcher = &AppContext::with_secrets(base, None, keyring.clone());
    let no_workspace = launcher.workspace().unwrap_err().to_string();
    let refused = reset_device_identity_in(launcher, &kept, forget_in(launcher))
        .await
        .unwrap_err();
    assert_eq!(refused.to_string(), no_workspace);

    let ctx = &opened(base, "w-0000000a", &keyring);
    enrolled(&keyring, &ctx.workspace().unwrap().keyring_prefix());
    // Another server: refused before a thing is revoked, deleted or forgotten.
    for other in [
        "https://other.example.com".to_string(),
        format!("http://127.0.0.1:{port}"),
    ] {
        assert_refused(
            reset_device_identity_in(ctx, &other, forget_in(ctx)).await,
            &format!("this workspace belongs to the server {kept};"),
            &other,
        );
        assert!(enrollment::is_enrolled(ctx).unwrap(), "{other}");
        for key in [&own_pin, &other_pin] {
            assert!(keyring.get(key).is_some(), "{other}: {key}");
        }
    }
    // Its own server, however the webview spells it.
    let outcome =
        reset_device_identity_in(ctx, &format!("https://127.0.0.1:{port}/x"), forget_in(ctx))
            .await
            .unwrap();
    assert_eq!(outcome, ResetOutcome::LocalOnly);
    assert!(!enrollment::is_enrolled(ctx).unwrap());
    assert_eq!(keyring.get(&own_pin), None);
    assert!(keyring.get(&other_pin).is_some());
}

#[tokio::test]
async fn a_reset_revoked_here_only_whose_pin_stays_names_both() {
    let keyring = MemoryKeyring::default();
    let scratch = Scratch::new("reset-identity-both");
    let base = &scratch.0;
    let (_reserved, port) = crate::test_tls::refused_port();
    let kept = format!("https://127.0.0.1:{port}");
    server_workspaces(
        base,
        &[("w-0000000a", "Kunde A", Some(kept.as_str()), None)],
    );
    let ctx = &opened(base, "w-0000000a", &keyring);
    enrolled(&keyring, &ctx.workspace().unwrap().keyring_prefix());

    let failed = reset_device_identity_in(ctx, &kept, |_| async {
        Err(AppError::Keyring("the pin stayed".to_string()))
    })
    .await
    .unwrap_err()
    .to_string();
    assert!(failed.contains("deleted on this device only"), "{failed}");
    assert!(failed.contains("the pin stayed"), "{failed}");
    assert!(!enrollment::is_enrolled(ctx).unwrap());
}

#[test]
fn login_binding_the_pin_reset_names_the_server_of_the_workspace() {
    let keyring = MemoryKeyring::default();
    let scratch = Scratch::new("reset-pin");
    let base = &scratch.0;
    server_workspaces(
        base,
        &[
            (
                "w-0000000a",
                "Kunde A",
                Some("https://ah.example.com"),
                None,
            ),
            ("w-0000000c", "Neu", None, None),
        ],
    );
    Meta {
        kind: SyncMode::Sync,
        name: "Sync".to_string(),
        color: PALETTE[0].to_string(),
        url: Some("https://sync.example.com/connections.json".to_string()),
        interval_minutes: 1,
        allow_self_signed_certs: false,
        last_username: None,
        legacy_keys: false,
        favorite_connections: Vec::new(),
        open_sessions: Vec::new(),
        snippets: None,
        probe_reachability: true,
    }
    .store(&base.join("workspaces").join("w-0000000d"))
    .unwrap();
    let [own, sync, other] = [
        "ah.example.com:443",
        "sync.example.com:443",
        "other.example.com:443",
    ]
    .map(pin);
    for key in [&own, &sync, &other] {
        keyring.set(key, "pinned").unwrap();
    }
    let pinned = || [&own, &sync, &other].map(|key| keyring.get(key).is_some());

    // The launcher forgets no pin.
    let launcher = &AppContext::with_secrets(base, None, keyring.clone());
    let no_workspace = launcher.workspace().unwrap_err().to_string();
    let refused = reset_server_cert_pin_in(launcher, "https://ah.example.com").unwrap_err();
    assert_eq!(refused.to_string(), no_workspace);
    assert_eq!(pinned(), [true, true, true]);
    {
        let ctx = &opened(base, "w-0000000a", &keyring);
        let says = "this workspace belongs to the server https://ah.example.com;";
        assert_refused(
            reset_server_cert_pin_in(ctx, "https://other.example.com"),
            says,
            "pin",
        );
        assert_eq!(pinned(), [true, true, true]);
        reset_server_cert_pin_in(ctx, "https://AH.example.com/").unwrap();
        assert_eq!(pinned(), [false, true, true]);
    }
    {
        // A sync workspace: the server of its source.
        let ctx = &opened(base, "w-0000000d", &keyring);
        assert_refused(
            reset_server_cert_pin_in(ctx, "https://other.example.com"),
            "this workspace belongs to the server https://sync.example.com;",
            "sync",
        );
        reset_server_cert_pin_in(ctx, "https://sync.example.com").unwrap();
        assert_eq!(pinned(), [false, false, true]);
    }
    {
        // Without a URL of its own, the one sent: the login screen before the first sign-in.
        let ctx = &opened(base, "w-0000000c", &keyring);
        reset_server_cert_pin_in(ctx, "https://other.example.com").unwrap();
        assert_eq!(pinned(), [false, false, false]);
    }
}

// R-0710: workspace and keyring as a command finds them, on the blocking pool of a runtime
// with several workers. While both hung on the thread of the test, this ran as the launcher.
#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn the_pin_commands_reach_workspace_and_keyring_on_the_blocking_pool() {
    let keyring = MemoryKeyring::default();
    let scratch = Scratch::new("pin-blocking");
    let url = "https://ah.example.com";
    server_workspaces(&scratch.0, &[("w-0000000a", "Kunde A", Some(url), None)]);
    let ctx = opened(&scratch.0, "w-0000000a", &keyring);
    let pinned = pin("ah.example.com:443");
    let fingerprint = "ab".repeat(32);

    let (pinning, sent) = (ctx.clone(), fingerprint.clone());
    blocking(move || pin_server_cert_in(&pinning, url, &sent))
        .await
        .unwrap();
    assert_eq!(keyring.get(&pinned), Some(fingerprint));

    blocking(move || reset_server_cert_pin_in(&ctx, url))
        .await
        .unwrap();
    assert_eq!(keyring.get(&pinned), None);
}

#[tokio::test]
async fn login_binding_a_pin_goes_to_the_server_of_the_workspace() {
    let keyring = MemoryKeyring::default();
    let scratch = Scratch::new("pin-cert");
    let base = &scratch.0;
    server_workspaces(
        base,
        &[
            (
                "w-0000000a",
                "Kunde A",
                Some("https://ah.example.com"),
                None,
            ),
            ("w-0000000c", "Neu", None, None),
        ],
    );
    let fingerprint = "ab".repeat(32);
    let pinned = || {
        ["ah.example.com:443", "other.example.com:443"]
            .map(|host_port| keyring.get(&pin(host_port)))
    };

    // The launcher pins nothing.
    let launcher = &AppContext::with_secrets(base, None, keyring.clone());
    let no_workspace = launcher.workspace().unwrap_err().to_string();
    let refused = pin_server_cert_in(launcher, "https://ah.example.com", &fingerprint).unwrap_err();
    assert_eq!(refused.to_string(), no_workspace);
    assert_eq!(pinned(), [None, None]);
    {
        let ctx = &opened(base, "w-0000000a", &keyring);
        assert_refused(
            pin_server_cert_in(ctx, "https://other.example.com", &fingerprint),
            "this workspace belongs to the server https://ah.example.com;",
            "foreign server",
        );
        assert_eq!(pinned(), [None, None]);
        pin_server_cert_in(ctx, "https://AH.example.com/", &fingerprint).unwrap();
        assert_eq!(pinned(), [Some(fingerprint.clone()), None]);
    }
    {
        // Without a URL of its own, the one sent: the login screen before the first sign-in.
        let ctx = &opened(base, "w-0000000c", &keyring);
        pin_server_cert_in(ctx, "https://other.example.com", &fingerprint).unwrap();
        assert_eq!(
            pinned(),
            [Some(fingerprint.clone()), Some(fingerprint.clone())]
        );
    }
}

// ── Where the sync of the workspace of this process loads from ──

/// The source of the sync workspace below; its query carries a key.
const SYNC_SOURCE: &str = "https://sync.example/c.json?api_key=k1";

/// Lays out `base` with a workspace of each kind: `w-0000000a` at the server
/// `https://ah.example`, `w-0000000b` syncing from [`SYNC_SOURCE`], `w-0000000c` syncing
/// without a source yet, `w-0000000e` local.
fn sync_workspaces(base: &Path) {
    for (id, kind, url) in [
        ("w-0000000a", SyncMode::Server, Some("https://ah.example")),
        ("w-0000000b", SyncMode::Sync, Some(SYNC_SOURCE)),
        ("w-0000000c", SyncMode::Sync, None),
        ("w-0000000e", SyncMode::Local, None),
    ] {
        Meta {
            kind,
            name: id.to_string(),
            color: PALETTE[0].to_string(),
            url: url.map(String::from),
            interval_minutes: 1,
            allow_self_signed_certs: false,
            last_username: None,
            legacy_keys: false,
            favorite_connections: Vec::new(),
            open_sessions: Vec::new(),
            snippets: None,
            probe_reachability: true,
        }
        .store(&base.join("workspaces").join(id))
        .unwrap();
    }
}

#[test]
fn sync_binding_loads_the_source_the_sync_workspace_keeps() {
    let scratch = Scratch::new("sync-source");
    let base = &scratch.0;
    sync_workspaces(base);
    let ctx = &AppContext::of(base, "w-0000000b");
    for sent in [SYNC_SOURCE, "  https://sync.example/c.json?api_key=k1 \n"] {
        assert_eq!(sync_source(ctx, sent).unwrap(), SYNC_SOURCE, "{sent:?}");
    }
}

#[test]
fn sync_binding_refuses_another_source_of_the_same_server_and_names_none() {
    let scratch = Scratch::new("sync-other-source");
    let base = &scratch.0;
    sync_workspaces(base);
    let ctx = &AppContext::of(base, "w-0000000b");
    for other in [
        "https://sync.example/d.json?api_key=k1",
        "https://sync.example/c.json?api_key=k2",
        "https://sync.example/c.json",
        "https://sync.example/c.json?api_key=k1&page=2",
    ] {
        let refused = sync_source(ctx, other).unwrap_err();
        assert!(
            matches!(&refused, AppError::Validation(_)),
            "{other}: {refused:?}"
        );
        let says = refused.to_string();
        assert!(
            says.contains("syncs only from the sync URL it keeps"),
            "{other}: {says}"
        );
        for secret in ["api_key", "k1", "c.json"] {
            assert!(!says.contains(secret), "{other}: {says}");
        }
    }
}

#[test]
fn sync_binding_syncs_only_in_a_sync_workspace_with_a_source() {
    let scratch = Scratch::new("sync-where");
    let base = &scratch.0;
    sync_workspaces(base);

    // The launcher syncs nothing.
    let no_workspace = launcher(base).workspace().unwrap_err().to_string();
    let refused = sync_source(&launcher(base), SYNC_SOURCE).unwrap_err();
    assert_eq!(refused.to_string(), no_workspace);
    {
        // A server workspace, not even from the URL of its own server.
        let ctx = &AppContext::of(base, "w-0000000a");
        for sent in ["https://ah.example", SYNC_SOURCE] {
            assert_refused(sync_source(ctx, sent), "only a sync workspace syncs", sent);
        }
    }
    {
        let ctx = &AppContext::of(base, "w-0000000e");
        assert_refused(
            sync_source(ctx, SYNC_SOURCE),
            "only a sync workspace syncs",
            "local",
        );
    }
    {
        let ctx = &AppContext::of(base, "w-0000000c");
        assert_refused(
            sync_source(ctx, SYNC_SOURCE),
            "this sync workspace has no sync URL yet",
            "no source",
        );
    }
}

/// The embedded terminal runs the `ssh` from `PATH` itself, with the argv the OS terminal
/// gets: no shell, so nothing in the connection is read as a command.
#[test]
fn the_embedded_terminal_runs_ssh_with_the_argv_of_the_os_terminal() {
    let ssh = std::env::temp_dir().join("ssh");
    let home = std::env::temp_dir().join("home");
    let mut connection = loopback(2222);
    connection.username = Some("admin".to_string());
    let spawn = ssh_spawn(&connection, Some(ssh.clone()), Some(home.clone()))
        .expect("an SSH connection opens");
    assert_eq!(spawn.program, ssh);
    assert_eq!(spawn.args, ["-p", "2222", "--", "admin@127.0.0.1"]);
    assert_eq!(
        spawn.args,
        crate::connection::ssh::build_ssh_args(&connection).unwrap()
    );
    assert_eq!(
        spawn.env,
        [("TERM".to_string(), "xterm-256color".to_string())]
    );
    assert_eq!(spawn.cwd, Some(home));
    assert!(spawn.broadcast, "an SSH session takes a broadcast");
    let without_home = ssh_spawn(&connection, Some(ssh), None).expect("it opens");
    assert_eq!(without_home.cwd, None);
}

#[test]
fn a_terminal_session_holds_its_connection_for_the_sftp_channel() {
    let ssh = Some(std::env::temp_dir().join("ssh"));
    let dir = std::env::temp_dir().join("ah-ssh-probe");
    let spawn = ssh_spawn(&loopback(2222), ssh, None).expect("it opens");
    assert_eq!(spawn.control_path, None);
    let spawn = with_control_master(spawn, dir.clone());
    let path = dir.join("c");
    let control = format!("ControlPath={}", path.display());
    assert_eq!(
        spawn.args,
        [
            "-o",
            "ControlMaster=yes",
            "-o",
            control.as_str(),
            "-o",
            "ControlPersist=no",
            "-p",
            "2222",
            "--",
            "127.0.0.1",
        ]
    );
    assert_eq!(
        spawn.cleanup,
        Some(dir),
        "the directory goes with the session"
    );
    assert_eq!(spawn.control_path, Some(path.clone()));

    // The SFTP channel goes over that socket, with the switches of the connection.
    let spawn = with_sftp(spawn, &loopback(2222)).expect("it opens");
    let sftp = spawn.sftp.expect("an SSH session has an SFTP channel");
    assert_eq!(
        sftp,
        crate::connection::ssh::build_sftp_args(&loopback(2222), Some(&path)).unwrap()
    );
    assert!(sftp.contains(&control), "{sftp:?}");
    assert!(sftp.ends_with(&["-s", "--", "127.0.0.1", "sftp"].map(String::from)));

    // Without a ControlMaster (Windows) it opens a connection of its own.
    let plain = ssh_spawn(
        &loopback(2222),
        Some(std::env::temp_dir().join("ssh")),
        None,
    )
    .and_then(|spawn| with_sftp(spawn, &loopback(2222)))
    .expect("it opens");
    assert_eq!(
        plain.sftp,
        Some(crate::connection::ssh::build_sftp_args(&loopback(2222), None).unwrap())
    );
}

#[cfg(unix)]
#[test]
fn the_control_master_directory_is_private_and_its_socket_path_short() {
    use std::os::unix::fs::PermissionsExt;
    let dir = control_dir().unwrap().expect("Unix holds a ControlMaster");
    let other = control_dir().unwrap().expect("a second one");
    let mode = std::fs::metadata(&dir).unwrap().permissions().mode();
    let socket = dir.join(crate::connection::ssh::CONTROL_SOCKET);
    std::fs::remove_dir(&dir).unwrap();
    std::fs::remove_dir(&other).unwrap();
    assert_eq!(mode & 0o777, 0o700);
    assert_ne!(dir, other, "each session has its own");
    let name = dir.file_name().unwrap().to_string_lossy().into_owned();
    assert!(name.starts_with("ah-ssh-"), "{name}");
    assert!(socket.as_os_str().len() <= 80, "{socket:?}");
}

#[cfg(windows)]
#[test]
fn windows_holds_no_control_master() {
    assert_eq!(control_dir().unwrap(), None);
}

#[test]
fn the_embedded_terminal_opens_ssh_connections_only() {
    let ssh = Some(std::env::temp_dir().join("ssh"));
    for kind in [ConnectionKind::Rdp, ConnectionKind::Web] {
        let mut connection = loopback(3389);
        connection.kind = kind;
        assert_refused(
            ssh_spawn(&connection, ssh.clone(), None).map(|_| ()),
            "SSH connections only",
            "not ssh",
        );
    }
}

/// A relative path would be looked up in the working directory of the app.
#[test]
fn the_embedded_terminal_needs_ssh_at_an_absolute_path() {
    for ssh in [None, Some(PathBuf::from("ssh"))] {
        let refused = ssh_spawn(&loopback(22), ssh.clone(), None).map(|_| ());
        assert!(
            matches!(&refused, Err(AppError::Connection(msg)) if msg == "ssh was not found in PATH"),
            "{ssh:?}: {refused:?}"
        );
    }
}

#[test]
fn the_embedded_terminal_validates_the_connection_first() {
    let ssh = Some(std::env::temp_dir().join("ssh"));
    let mut connection = loopback(22);
    connection.username = Some("admin\n-oProxyCommand=x".to_string());
    assert!(matches!(
        ssh_spawn(&connection, ssh.clone(), None),
        Err(AppError::Validation(_))
    ));
    let mut connection = loopback(22);
    connection.host = Some("-oProxyCommand=x".to_string());
    assert!(matches!(
        ssh_spawn(&connection, ssh, None),
        Err(AppError::Validation(_))
    ));
}

/// The credential terminal (R-1225) runs the fixed action of its ref only, and nothing but
/// the keyboard reaches the prompt: no broadcast, no SFTP channel.
#[test]
fn the_credential_terminal_runs_the_fixed_action_without_broadcast_or_sftp() {
    let ssh = std::env::temp_dir().join("ssh");
    let home = std::env::temp_dir().join("home");
    let mut connection = loopback(2222);
    connection.username = Some("admin".to_string());
    let spawn = ssh_credential_spawn(
        &connection,
        "mysql/root",
        Some(ssh.clone()),
        Some(home.clone()),
    )
    .expect("an SSH connection opens");
    assert_eq!(spawn.program, ssh);
    assert_eq!(
        spawn.args,
        [
            "-p",
            "2222",
            "-t",
            "--",
            "admin@127.0.0.1",
            "sudo",
            "adminhelper-agent",
            "monitor",
            "credential",
            "set",
            "mysql/root",
        ]
    );
    assert_eq!(
        spawn.env,
        [("TERM".to_string(), "xterm-256color".to_string())]
    );
    assert_eq!(spawn.cwd, Some(home));
    assert!(!spawn.broadcast, "a broadcast would land in the prompt");
    assert_eq!(spawn.sftp, None);
    assert_eq!(spawn.control_path, None);
    assert_eq!(spawn.cleanup, None);
}

#[test]
fn the_credential_terminal_checks_the_connection_and_the_ref_first() {
    let ssh = Some(std::env::temp_dir().join("ssh"));
    for kind in [ConnectionKind::Rdp, ConnectionKind::Web] {
        let mut connection = loopback(3389);
        connection.kind = kind;
        assert_refused(
            ssh_credential_spawn(&connection, "db", ssh.clone(), None).map(|_| ()),
            "SSH connections only",
            "not ssh",
        );
    }
    let mut connection = loopback(22);
    connection.host = Some("-oProxyCommand=x".to_string());
    assert!(matches!(
        ssh_credential_spawn(&connection, "db", ssh.clone(), None),
        Err(AppError::Validation(_))
    ));
    for bad in ["db;id", "$(id)", "-db", "db root", ""] {
        assert_refused(
            ssh_credential_spawn(&loopback(22), bad, ssh.clone(), None).map(|_| ()),
            "invalid credential ref",
            bad,
        );
    }
    let refused = ssh_credential_spawn(&loopback(22), "db", None, None).map(|_| ());
    assert!(
        matches!(&refused, Err(AppError::Connection(msg)) if msg == "ssh was not found in PATH"),
        "{refused:?}"
    );
}

/// The journal terminal (R-1226) runs the fixed action of its unit only, with no broadcast
/// and no SFTP channel.
#[test]
fn the_journal_terminal_runs_the_fixed_action_without_broadcast_or_sftp() {
    let ssh = std::env::temp_dir().join("ssh");
    let home = std::env::temp_dir().join("home");
    let mut connection = loopback(2222);
    connection.username = Some("admin".to_string());
    let spawn = ssh_journal_spawn(
        &connection,
        "nginx.service",
        LINUX,
        Some(ssh.clone()),
        Some(home.clone()),
    )
    .expect("an SSH connection opens");
    assert_eq!(spawn.program, ssh);
    assert_eq!(
        spawn.args,
        [
            "-p",
            "2222",
            "-t",
            "--",
            "admin@127.0.0.1",
            "journalctl",
            "--no-pager",
            "--unit='nginx.service'",
            "--lines=200",
        ]
    );
    assert_eq!(
        spawn.env,
        [("TERM".to_string(), "xterm-256color".to_string())]
    );
    assert_eq!(spawn.cwd, Some(home));
    assert!(!spawn.broadcast, "the snippet panel reaches no journal");
    assert_eq!(spawn.sftp, None);
    assert_eq!(spawn.control_path, None);
    assert_eq!(spawn.cleanup, None);
}

#[test]
fn the_journal_terminal_checks_the_connection_and_the_unit_first() {
    let ssh = Some(std::env::temp_dir().join("ssh"));
    for kind in [ConnectionKind::Rdp, ConnectionKind::Web] {
        let mut connection = loopback(3389);
        connection.kind = kind;
        assert_refused(
            ssh_journal_spawn(&connection, "nginx.service", LINUX, ssh.clone(), None).map(|_| ()),
            "SSH connections only",
            "not ssh",
        );
    }
    let mut connection = loopback(22);
    connection.host = Some("-oProxyCommand=x".to_string());
    assert!(matches!(
        ssh_journal_spawn(&connection, "nginx.service", LINUX, ssh.clone(), None),
        Err(AppError::Validation(_))
    ));
    for bad in ["a;id", "$(id)", "a'x", "-x", "a b", ""] {
        assert_refused(
            ssh_journal_spawn(&loopback(22), bad, LINUX, ssh.clone(), None).map(|_| ()),
            "invalid unit name",
            bad,
        );
    }
    let refused = ssh_journal_spawn(&loopback(22), "nginx.service", LINUX, None, None).map(|_| ());
    assert!(
        matches!(&refused, Err(AppError::Connection(msg)) if msg == "ssh was not found in PATH"),
        "{refused:?}"
    );
}

/// A synchronous command runs on the main thread: the window stands still while the
/// keyring or the settings lock keeps it waiting. These wait on either, so each is async
/// and does its work through `blocking`.
#[test]
fn commands_that_wait_run_on_a_blocking_thread() {
    // A Windows checkout carries CRLF line ends.
    let source = include_str!("../commands.rs").replace("\r\n", "\n");
    for name in [
        "reset_server_cert_pin",
        "reset_device_identity",
        "pinned_ca_fingerprint",
        "open_doc",
        "device_identity",
        "is_device_enrolled",
        "load_settings",
        "save_settings",
        "password_state",
        "save_password",
        "delete_password",
        "terminal_open_ssh",
        "terminal_open_ssh_credential",
        "terminal_open_ssh_journal",
        "terminal_write",
        "terminal_broadcast",
        "sftp_upload",
        "sftp_download",
        // Files on disk: a slow or network disk stalls the window as a lock does.
        "load_connections",
        "save_connections",
        "generate_diagnostics",
        "workspace_context",
        "open_launcher",
    ] {
        let head = format!("#[tauri::command]\npub async fn {name}(");
        let start = source
            .find(&head)
            .unwrap_or_else(|| panic!("{name} is not an async command"));
        let body = &source[start..];
        let body = &body[..body.find("\n}\n").expect("end of the command")];
        assert!(body.contains("blocking("), "{name} does not use blocking");
    }
}

const OWN_SESSION: [&str; 6] = [
    "terminal_ack",
    "terminal_attach",
    "terminal_write",
    "terminal_resize",
    "terminal_close",
    "terminal_dock",
];
const MAIN_ONLY: [&str; 12] = [
    "terminal_open_ansible",
    "terminal_open_ssh_credential",
    "terminal_open_ssh_journal",
    "terminal_detach",
    "terminal_broadcast",
    "terminal_set_broadcast",
    "sftp_list",
    "sftp_mkdir",
    "sftp_upload",
    "sftp_upload_dropped",
    "sftp_download",
    "sftp_cancel",
];

#[test]
fn typed_input_takes_the_raw_body_and_the_json_array_of_the_fallback() {
    let header = |id: &str| {
        let mut headers = HeaderMap::new();
        headers.insert("terminal-id", id.parse().expect("header value"));
        headers
    };
    let bytes = vec![3, 13, 255];
    for body in [
        InvokeBody::Raw(bytes.clone()),
        InvokeBody::Json(serde_json::json!([3, 13, 255])),
    ] {
        assert_eq!(
            typed_input(&header("7"), &body).unwrap(),
            (7, bytes.clone())
        );
        for headers in [HeaderMap::new(), header("seven"), header("-1")] {
            assert!(typed_input(&headers, &body).is_err(), "{headers:?}");
        }
    }
    for value in [
        serde_json::json!([256]),
        serde_json::json!("ls"),
        serde_json::json!({ "data": [1] }),
    ] {
        let body = InvokeBody::Json(value);
        assert!(typed_input(&header("7"), &body).is_err(), "{body:?}");
    }
}

/// The label check is the half of the window boundary the capability files do not carry;
/// a command that drops it would let a detached window reach any session.
#[test]
fn terminal_commands_check_the_window_that_calls_them() {
    let source = include_str!("../commands.rs").replace("\r\n", "\n");
    let body = |name: &str| -> String {
        let start = [
            format!("#[tauri::command]\npub fn {name}("),
            format!("#[tauri::command]\npub async fn {name}("),
        ]
        .iter()
        .find_map(|head| source.find(head.as_str()))
        .unwrap_or_else(|| panic!("{name} is not a command"));
        let body = &source[start..];
        body[..body.find("\n}\n").expect("end of the command")].to_string()
    };
    for name in OWN_SESSION {
        assert!(
            body(name).contains("may_reach(window.label(), id)?;"),
            "{name} does not check the calling window"
        );
    }
    for name in MAIN_ONLY {
        assert!(
            body(name).contains("if window.label() != pty::MAIN {"),
            "{name} does not check for main"
        );
    }
    assert!(
        body("terminal_open_ssh").contains("may_open_terminal(window.label())?;"),
        "terminal_open_ssh does not check the calling window"
    );
    // Every command of the two families is in one of the lists, or named here:
    // terminal_close_all ends what the calling window owns (from main the RDP sessions of
    // every window too), terminal_broadcast_state only tells whether broadcast is on.
    let listed: std::collections::BTreeSet<&str> = OWN_SESSION
        .into_iter()
        .chain(MAIN_ONLY)
        .chain([
            "terminal_open_ssh",
            "terminal_close_all",
            "terminal_broadcast_state",
        ])
        .collect();
    // With or without a window parameter: a command without one cannot check its caller.
    let family: std::collections::BTreeSet<&str> = source
        .split("#[tauri::command]\n")
        .skip(1)
        .filter_map(|command| {
            let signature = &command[..command.find(" {\n")?];
            let name = signature.split("fn ").nth(1)?.split(['(', '<']).next()?;
            (name.starts_with("terminal_") || name.starts_with("sftp_")).then_some(name)
        })
        .collect();
    assert_eq!(family, listed, "commands (left) and lists (right) differ");
    // close would report every dock and every sign-out as a close through the title bar.
    for name in ["terminal_dock", "logout"] {
        let body = body(name);
        assert!(
            body.contains(".destroy()"),
            "{name} does not destroy the window"
        );
        assert!(!body.contains(".close()"), "{name} closes the window");
    }
}

/// A terminal command checks the port of its connection as `open_connection` does: a
/// loopback port of another workspace's tunnel would reach a host of that workspace.
#[test]
fn terminal_commands_that_open_a_connection_check_its_port() {
    let source = include_str!("../commands.rs").replace("\r\n", "\n");
    for name in [
        "terminal_open_ssh",
        "terminal_open_ssh_credential",
        "terminal_open_ssh_journal",
    ] {
        let head = format!("#[tauri::command]\npub async fn {name}(");
        let start = source
            .find(&head)
            .unwrap_or_else(|| panic!("{name} is not an async command"));
        let body = &source[start..];
        let body = &body[..body.find("\n}\n").expect("end of the command")];
        assert!(
            body.contains("reject_foreign_port(&ctx, &connection, &bindings)?;"),
            "{name} does not check the port"
        );
    }
}

#[test]
fn a_detached_window_reaches_its_own_session_only() {
    assert_eq!(detached_label(7), "terminal-7");
    assert_eq!(detached_id("terminal-7"), Some(7));
    for label in [
        "main",
        "terminal-",
        "terminal-+7",
        "terminal-7x",
        "terminalx-7",
        "launcher",
    ] {
        assert_eq!(detached_id(label), None, "{label}");
    }
    assert!(may_reach("main", 7).is_ok());
    assert!(may_reach("main", 8).is_ok());
    assert!(may_reach("terminal-7", 7).is_ok());
    assert!(may_reach("terminal-7", 8).is_err());
    assert!(may_reach("terminal-+7", 7).is_err());
    assert!(may_reach("launcher", 7).is_err());
    assert!(may_open_terminal("main").is_ok());
    for label in [
        "terminal-7",
        "launcher",
        "rdp-7",
        "terminal-",
        "terminal-+7",
        "settings",
    ] {
        assert!(may_open_terminal(label).is_err(), "{label}");
    }
}
