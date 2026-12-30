// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//! The launcher (R-0431): the workspaces the picker lists, the making, editing, opening and
//! deleting of a workspace, the purge a delete starts, the start of the launcher from a
//! workspace, and the port map entries no workspace owns any more. Once the migration made
//! `workspaces.json`, only the launcher writes it, and it never makes one: without it the
//! migration has not run, and a registry made here would keep the old data out of the
//! workspaces for good.

use std::collections::BTreeSet;
use std::fs;
use std::io;
use std::path::{Path, PathBuf};
use std::process::{Command, ExitStatus, Stdio};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{mpsc, Condvar, Mutex, MutexGuard, PoisonError};
use std::thread;
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

use sha2::{Digest, Sha256};
use url::Origin;

use crate::context::AppContext;
use crate::enrollment::{self, ResetOutcome};
use crate::error::AppError;
use crate::migration;
use crate::models::{Connection, Settings, SyncMode, WorkspaceDraft, WorkspaceList};
use crate::password;
use crate::port_registry::PortRegistry;
use crate::storage;
use crate::validation::{validate_https_url, validate_server_url_secure};
use crate::workspace::{
    self, acquire, failure, is_open, server_origin, Meta, Registry, RegistryEntry, Workspace,
    WorkspaceId, PALETTE, REGISTRY_FILE,
};

/// The longest name of a workspace, in characters.
const NAME_MAX_CHARS: usize = 40;

/// How long [`open`] waits for the workspace it started to hold its lock, and how often it looks.
const OPEN_TIMEOUT: Duration = Duration::from_secs(10);
const OPEN_PROBE: Duration = Duration::from_millis(200);

/// How long [`delete`] waits for the purge it started: the purge asks the server (connect and
/// read time out after 10 and 45 s) and the keyring, which can hang on a D-Bus that does.
const PURGE_TIMEOUT: Duration = Duration::from_secs(120);

/// The exit codes of a purge that deleted its workspace, one for each outcome of its revoke.
/// None of them is a code of a start that fails (`workspace::EXIT_*`), 0 (an app that ended as
/// apps do) or 101 (a panic): no other end of the purge reads as a delete.
const EXIT_REVOKED: i32 = 10;
const EXIT_LOCAL_ONLY: i32 = 11;
const EXIT_NOT_ENROLLED: i32 = 12;
const EXIT_UNREADABLE: i32 = 13;

/// Held for every read, change and write of `workspaces.json`. One launcher runs per device (the
/// single-instance plugin), but its commands run side by side: without the guard, a listing that
/// clears the migration note would write back a registry that lacks the workspace a save just
/// added.
static REGISTRY_GUARD: Mutex<()> = Mutex::new(());

fn registry_guard() -> MutexGuard<'static, ()> {
    // It guards no data in memory: a panic under it leaves nothing half changed.
    REGISTRY_GUARD
        .lock()
        .unwrap_or_else(PoisonError::into_inner)
}

/// Whether a purge runs, held for every [`delete`] through a [`Deleting`], so the purges of one
/// launcher run one after the other. The purge of a migrated workspace leaves the keys without a
/// prefix to another migrated workspace while there is one; two such purges side by side would
/// each see the other, and the keys, the device identity among them, would stay with no
/// workspace and never be revoked. The file of the RDP keys handed over has one writer this way,
/// too. Not a `MutexGuard`: a purge past its time goes on in a thread of its own, and the right
/// to delete goes with it.
static DELETING: Mutex<bool> = Mutex::new(false);
static DELETING_ENDED: Condvar = Condvar::new();

/// The right to delete ([`DELETING`]); dropping it gives it back.
struct Deleting;

impl Deleting {
    /// Waits until no purge runs.
    fn take() -> Self {
        let mut busy = DELETING.lock().unwrap_or_else(PoisonError::into_inner);
        while *busy {
            busy = DELETING_ENDED
                .wait(busy)
                .unwrap_or_else(PoisonError::into_inner);
        }
        *busy = true;
        Deleting
    }
}

impl Drop for Deleting {
    fn drop(&mut self) {
        *DELETING.lock().unwrap_or_else(PoisonError::into_inner) = false;
        DELETING_ENDED.notify_one();
    }
}

/// The workspaces in the app data dir `base` with whether each is open, which one was used last,
/// and the notes on the migration that are due (that it happened, and the name of an unreadable
/// `settings.json` it set aside); each comes once, and the listing clears it. A registry entry
/// whose directory is gone (a delete that did not reach the registry), or whose `workspace.json`
/// does not load, is left out with a log line: one broken workspace must not leave the picker
/// empty. The latter stays a workspace all the same (its id stays taken, its ports stay).
pub fn list(base: &Path) -> Result<WorkspaceList, AppError> {
    let _guard = registry_guard();
    let mut registry = load_registry(base)?;
    let mut workspaces = Vec::with_capacity(registry.workspaces.len());
    for entry in &registry.workspaces {
        let ws = paths_of(&entry.id);
        let dir = ws.data_dir(base);
        if !dir.try_exists()? {
            log::warn!(
                "{REGISTRY_FILE} names the workspace {}, which has no directory; not listed",
                entry.id
            );
            continue;
        }
        let meta = match Meta::load(&dir) {
            Ok(meta) => meta,
            Err(e) => {
                log::warn!(
                    "the workspace.json of the workspace {} does not load ({}); not listed",
                    entry.id,
                    failure(&e)
                );
                continue;
            }
        };
        let open = is_open(&ws.lock_path(base))?;
        workspaces.push(meta.info(entry.id.clone(), open));
    }
    let migrated_notice = registry.migrated_notice;
    let unreadable_settings = registry.unreadable_settings.take();
    if migrated_notice || unreadable_settings.is_some() {
        registry.migrated_notice = false;
        registry.store(base)?;
    }
    let last_used = registry
        .last_used
        .filter(|id| workspaces.iter().any(|ws| ws.id == *id));
    Ok(WorkspaceList {
        workspaces,
        last_used,
        migrated_notice,
        unreadable_settings,
    })
}

/// Makes the workspace `draft` describes, or edits the one it names, and gives its id. A new
/// workspace has keyring keys of its own (`legacyKeys: false`). An edit takes the name, colour
/// and URL, only while the workspace is closed, never another kind, and no URL of another server
/// while the workspace has a device identity. The draft is checked here, without a network call.
pub fn save(ctx: &AppContext, draft: &WorkspaceDraft) -> Result<WorkspaceId, AppError> {
    let base = ctx.base();
    let (name, url) = checked(draft)?;
    let _guard = registry_guard();
    let mut registry = load_registry(base)?;
    let Some(id) = &draft.id else {
        let defaults = Settings::default();
        let meta = Meta {
            kind: draft.kind.clone(),
            name,
            color: draft.color.clone(),
            url,
            interval_minutes: defaults.interval_minutes,
            allow_self_signed_certs: defaults.allow_self_signed_certs,
            last_username: None,
            legacy_keys: false,
            favorite_connections: Vec::new(),
            open_sessions: Vec::new(),
            snippets: None,
            probe_reachability: defaults.probe_reachability,
        };
        return create(base, &mut registry, &meta);
    };
    edit(ctx, &registry, id, draft, name, url)
}

/// Drops from the registry of the app data dir `base` every workspace whose directory is gone,
/// and from the port map the entries of every owner that is no workspace: one whose delete did
/// not reach them (a purge that ended after its launcher, [`delete`]), or what an older version
/// wrote after a downgrade. For the start of the launcher, after the migration handed over the
/// entries from before workspaces; without a registry it is an error and drops nothing.
pub fn drop_orphans(base: &Path) -> Result<(), AppError> {
    // Held throughout, so no workspace this launcher makes meanwhile loses its entries. A
    // registry entry without its directory is no workspace in the making: `create` names it only
    // once the directory is in place, and only the launcher, one at a time, writes the registry.
    let _guard = registry_guard();
    let mut registry = load_registry(base)?;
    let mut owners = Vec::with_capacity(registry.workspaces.len());
    for entry in &registry.workspaces {
        if paths_of(&entry.id).data_dir(base).try_exists()? {
            owners.push(entry.id.clone());
        }
    }
    if owners.len() < registry.workspaces.len() {
        registry
            .workspaces
            .retain(|entry| owners.contains(&entry.id));
        if registry
            .last_used
            .as_ref()
            .is_some_and(|id| !owners.contains(id))
        {
            registry.last_used = None;
        }
        registry.store(base)?;
    }
    let owners: Vec<String> = owners.iter().map(ToString::to_string).collect();
    let owners: Vec<&str> = owners.iter().map(String::as_str).collect();
    PortRegistry::new(base).retain_owners(&owners)
}

/// Opens the workspace `id` of the app data dir `base` in a process of its own, which `spawner`
/// starts with `--workspace <id>`, and returns once that process holds the workspace's lock, so
/// the launcher can end without leaving the user with nothing. Blocks for up to
/// [`OPEN_TIMEOUT`]. An error, with nothing started, for a workspace that is open or that the
/// registry, its directory or its `workspace.json` does not make whole. Before the start the
/// registry names it as last used, so the picker selects it again whether it opens or not. An
/// error, too, if the process ends before it holds the lock or still holds none at the
/// deadline; such a process is left to run.
pub fn open(base: &Path, id: &WorkspaceId, spawner: &impl Spawner) -> Result<(), AppError> {
    open_within(base, id, spawner, OPEN_TIMEOUT, OPEN_PROBE)
}

/// [`open`], waiting up to `timeout` and looking every `probe`.
fn open_within(
    base: &Path,
    id: &WorkspaceId,
    spawner: &impl Spawner,
    timeout: Duration,
    probe: Duration,
) -> Result<(), AppError> {
    let lock = mark_opening(base, id)?;
    let mut child = spawner
        .spawn(&["--workspace", &id.to_string()])
        .map_err(|e| {
            AppError::Io(io::Error::new(
                e.kind(),
                format!("the workspace {id} did not start: {e}"),
            ))
        })?;
    let deadline = Instant::now() + timeout;
    loop {
        if is_open(&lock)? {
            return Ok(());
        }
        if let Some(status) = child.try_wait()? {
            return Err(AppError::Io(io::Error::other(format!(
                "the workspace {id} ended before it opened ({status})"
            ))));
        }
        let left = deadline.saturating_duration_since(Instant::now());
        if left.is_zero() {
            return Err(AppError::Io(io::Error::new(
                io::ErrorKind::TimedOut,
                format!("the workspace {id} did not open within {timeout:?}"),
            )));
        }
        thread::sleep(probe.min(left));
    }
}

/// Checks that the workspace `id` in `base` can be opened, names it as last used and gives the
/// path of its lock.
fn mark_opening(base: &Path, id: &WorkspaceId) -> Result<PathBuf, AppError> {
    let _guard = registry_guard();
    let mut registry = load_registry(base)?;
    let ws = paths_of(id);
    let dir = ws.data_dir(base);
    if !registry.workspaces.iter().any(|entry| entry.id == *id) || !dir.try_exists()? {
        return Err(AppError::Validation(format!("there is no workspace {id}")));
    }
    // The process would not start it either.
    if let Err(e) = Meta::load(&dir) {
        return Err(AppError::Validation(format!(
            "the workspace.json of the workspace {id} does not load ({}); it does not open",
            failure(&e)
        )));
    }
    let lock = ws.lock_path(base);
    if is_open(&lock)? {
        return Err(AppError::Validation(format!(
            "the workspace {id} is open already"
        )));
    }
    if registry.last_used.as_ref() != Some(id) {
        registry.last_used = Some(id.clone());
        registry.store(base)?;
    }
    Ok(lock)
}

/// Deletes the workspace `id` of the app data dir `base` and gives how its device identity
/// went. `spawner` starts the purge (`--workspace <id> --purge`, [`purge`]), a process of the
/// workspace's own: the keys and the identity hang on its keyring prefix, which the launcher
/// never takes. Blocks until the purge ends, for up to [`PURGE_TIMEOUT`]. Only the registry
/// entry is required: a workspace without its directory or with a `workspace.json` that does
/// not load is deleted all the same. An error, with nothing started, for a workspace that is
/// open or that the registry does not name; an error, too, for a purge that ends with no
/// outcome or not in time. The registry drops the workspace only after its purge: a purge that
/// fails leaves it there to delete again. A purge past its time is not left alone: a thread
/// waits for its end, drops the workspace from the registry when it succeeded, and only then
/// lets the next delete start.
pub fn delete<S>(base: &Path, id: &WorkspaceId, spawner: &S) -> Result<ResetOutcome, AppError>
where
    S: Spawner,
    S::Child: Send + 'static,
{
    delete_within(base, id, spawner, PURGE_TIMEOUT, OPEN_PROBE)
}

/// [`delete`], waiting up to `timeout` and looking every `probe`.
fn delete_within<S>(
    base: &Path,
    id: &WorkspaceId,
    spawner: &S,
    timeout: Duration,
    probe: Duration,
) -> Result<ResetOutcome, AppError>
where
    S: Spawner,
    S::Child: Send + 'static,
{
    let deleting = Deleting::take();
    check_deletable(base, id)?;
    let mut child = spawner
        .spawn(&["--workspace", &id.to_string(), "--purge"])
        .map_err(|e| {
            AppError::Io(io::Error::new(
                e.kind(),
                format!("the workspace {id} was not deleted: its purge did not start: {e}"),
            ))
        })?;
    let deadline = Instant::now() + timeout;
    let status = loop {
        if let Some(status) = child.try_wait()? {
            break status;
        }
        let left = deadline.saturating_duration_since(Instant::now());
        if left.is_zero() {
            let (base, id_late) = (base.to_path_buf(), id.clone());
            thread::spawn(move || finish_late_purge(&base, &id_late, child, probe, deleting));
            return Err(AppError::Io(io::Error::new(
                io::ErrorKind::TimedOut,
                format!(
                    "the workspace {id} was not deleted within {timeout:?}; its purge goes on \
                     and drops it from the list when it succeeds"
                ),
            )));
        }
        thread::sleep(probe.min(left));
    };
    let outcome = status.code().and_then(purge_outcome).ok_or_else(|| {
        AppError::Io(io::Error::other(format!(
            "the workspace {id} was not deleted ({status})"
        )))
    })?;
    unregister(base, id)?;
    Ok(outcome)
}

/// Waits, looking every `probe`, for the purge `child` of the workspace `id` that [`delete`]
/// gave up on, and takes the workspace out of the registry in `base` when it succeeded. Holds
/// `_deleting` until then. A purge that fails leaves the workspace there to delete again, as in
/// [`delete`]; nobody waits for the outcome any more, so it goes to the log.
fn finish_late_purge(
    base: &Path,
    id: &WorkspaceId,
    mut child: impl Spawned,
    probe: Duration,
    _deleting: Deleting,
) {
    let status = loop {
        match child.try_wait() {
            Ok(Some(status)) => break status,
            Ok(None) => thread::sleep(probe),
            Err(e) => {
                log::warn!("the purge of the workspace {id} is out of sight: {e}");
                return;
            }
        }
    };
    if status.code().and_then(purge_outcome).is_none() {
        log::warn!("the late purge of the workspace {id} failed ({status})");
        return;
    }
    match unregister(base, id) {
        Ok(()) => log::info!("the late purge of the workspace {id} ended; it is deleted"),
        Err(e) => log::warn!("the workspace {id} was purged, but stays listed: {e}"),
    }
}

/// Checks that the registry in `base` names the workspace `id` and that it is closed.
fn check_deletable(base: &Path, id: &WorkspaceId) -> Result<(), AppError> {
    let _guard = registry_guard();
    let registry = load_registry(base)?;
    if !registry.workspaces.iter().any(|entry| entry.id == *id) {
        return Err(AppError::Validation(format!("there is no workspace {id}")));
    }
    if is_open(&paths_of(id).lock_path(base))? {
        return Err(AppError::Validation(format!(
            "the workspace {id} is open; close it to delete it"
        )));
    }
    Ok(())
}

/// Takes the workspace `id` out of the registry in `base`, and out of last used.
fn unregister(base: &Path, id: &WorkspaceId) -> Result<(), AppError> {
    let _guard = registry_guard();
    let mut registry = load_registry(base)?;
    registry.workspaces.retain(|entry| entry.id != *id);
    if registry.last_used.as_ref() == Some(id) {
        registry.last_used = None;
    }
    registry.store(base)
}

/// The exit code of a purge that deleted its workspace with `outcome`.
pub fn purge_exit_code(outcome: ResetOutcome) -> i32 {
    match outcome {
        ResetOutcome::Revoked => EXIT_REVOKED,
        ResetOutcome::LocalOnly => EXIT_LOCAL_ONLY,
        ResetOutcome::NotEnrolled => EXIT_NOT_ENROLLED,
        ResetOutcome::Unreadable => EXIT_UNREADABLE,
    }
}

/// The outcome a purge that ended with `code` deleted its workspace with; none if it did not.
fn purge_outcome(code: i32) -> Option<ResetOutcome> {
    match code {
        EXIT_REVOKED => Some(ResetOutcome::Revoked),
        EXIT_LOCAL_ONLY => Some(ResetOutcome::LocalOnly),
        EXIT_NOT_ENROLLED => Some(ResetOutcome::NotEnrolled),
        EXIT_UNREADABLE => Some(ResetOutcome::Unreadable),
        _ => None,
    }
}

/// Deletes the workspace of `ctx`, the one of this process, the purge child ([`delete`]); its
/// local app data dir is another directory on Windows, which holds the runtime files of the
/// tunnel, elsewhere the same; `meta` is its `workspace.json`, none if that does not load or the
/// directory is gone. A server workspace with a URL revokes its device first: `revoke` gets the
/// URL and gives how that went (`enrollment::reset_identity` at a real purge); without a server to
/// ask, an identity goes here only (`LocalOnly`, or `Unreadable` with a damaged entry). A `revoke`
/// that fails stops the purge before anything else goes, so it runs again. Then its identity, its
/// RDP keys, the index, its port map entries and its directory go. The index goes on its own, once
/// its keys are deleted or handed over, and the directory last, after the one in the local app data
/// dir: a purge that stopped on the way runs again. What names keys to delete or hand over is read
/// before anything changes: a name that is no RDP key of this workspace, or a file of names that
/// does not load, stops the purge before it revokes or deletes a thing.
///
/// A migrated workspace keeps its keys without a prefix, as every migrated one does. Its
/// identity is that of a server: another migrated workspace of the same installation shares
/// it, and then the purge revokes nothing and leaves it be (`NotEnrolled`: no identity of its
/// own). Its RDP keys may be any migrated workspace's: while another one is there, the purge
/// hands them over, and the purge of the last migrated workspace deletes them with its own.
/// Its keys are those its index names and those from before workspaces that no index names
/// but its connections do (`password::unindexed_keys`); a connections file that does not load
/// stops the purge, too.
pub fn purge(
    ctx: &AppContext,
    meta: Option<&Meta>,
    revoke: impl FnOnce(&str) -> Result<ResetOutcome, AppError>,
) -> Result<ResetOutcome, AppError> {
    let (ws, base) = (ctx.workspace()?, ctx.base());
    let dir = ws.data_dir(base);
    let mut rdp_keys = password::indexed_keys(&dir, &ws.keyring_prefix())?;
    if ws.legacy_keys {
        rdp_keys.extend(password::unindexed_keys(ws, &connections_in(&dir, meta)?));
    }
    let (identity_shared, keys_shared) = if ws.legacy_keys {
        let others = other_migrated(base, &ws.id)?;
        let own = meta.and_then(server_origin);
        let identity_shared = others
            .iter()
            .any(|other| shares_identity(own.as_ref(), other.as_ref()));
        (identity_shared, !others.is_empty())
    } else {
        (false, false)
    };
    // The keys handed over before: the last migrated workspace deletes them, any other adds its
    // own. Read here with the rest, so a file that does not load stops the purge before the
    // revoke; a purge that hands over no key leaves the file unread.
    let handed_over = if ws.legacy_keys && !(keys_shared && rdp_keys.is_empty()) {
        password::handed_over_keys(base)?
    } else {
        BTreeSet::new()
    };

    let outcome = if identity_shared {
        ResetOutcome::NotEnrolled
    } else {
        let outcome = match meta {
            Some(Meta {
                kind: SyncMode::Server,
                url: Some(url),
                ..
            }) => revoke(url)?,
            _ => match enrollment::is_enrolled(ctx) {
                Ok(true) => ResetOutcome::LocalOnly,
                Ok(false) => ResetOutcome::NotEnrolled,
                // It stays damaged: an error would keep the workspace for good (R-2634).
                Err(AppError::KeyringDamaged(_)) => ResetOutcome::Unreadable,
                Err(error) => return Err(error),
            },
        };
        // After the revoke, which remembers a leaf it could not revoke for an enrollment
        // that does not come now.
        enrollment::purge_identity(ctx)?;
        outcome
    };
    if keys_shared {
        password::hand_over_keys(base, handed_over, &rdp_keys)?;
    } else {
        for key in rdp_keys.iter().chain(&handed_over) {
            ctx.secrets().delete(key)?;
        }
        if ws.legacy_keys {
            password::forget_handed_over_keys(base)?;
        }
    }
    password::remove_index(&dir)?;
    PortRegistry::new(base).release(&ws.id.to_string())?;
    let local_dir = ws.data_dir(ctx.local_base());
    if local_dir != dir {
        remove_dir(&local_dir)?;
    }
    remove_dir(&dir)?;
    Ok(outcome)
}

/// Removes `dir` and all in it, a link only itself; one that is gone is fine.
fn remove_dir(dir: &Path) -> Result<(), AppError> {
    match fs::remove_dir_all(dir) {
        Err(e) if e.kind() != io::ErrorKind::NotFound => Err(e.into()),
        _ => Ok(()),
    }
}

/// The migrated workspaces in `base` other than `id`, each with its `workspace.json`; none for
/// one whose `workspace.json` does not load, which counts as migrated by its id. A workspace
/// whose directory is gone counts no more: its purge has run.
fn other_migrated(base: &Path, id: &WorkspaceId) -> Result<Vec<Option<Meta>>, AppError> {
    let registry = load_registry(base).map_err(|e| unreadable(REGISTRY_FILE, e))?;
    let mut others = Vec::new();
    for entry in registry.workspaces.iter().filter(|entry| entry.id != *id) {
        let dir = paths_of(&entry.id).data_dir(base);
        if !dir.try_exists()? {
            continue;
        }
        match Meta::load(&dir) {
            Ok(meta) if meta.legacy_keys => others.push(Some(meta)),
            Ok(_) => {}
            Err(_) if migration::is_migration_id(&entry.id) => others.push(None),
            Err(_) => {}
        }
    }
    Ok(others)
}

/// Whether the identity without a prefix may be that of `other`, a migrated workspace beside
/// the one purged, whose server origin is `own`: `other` is a server workspace of the same
/// installation, or of any while `own` is not known, or one whose `workspace.json` does not
/// load.
fn shares_identity(own: Option<&Origin>, other: Option<&Meta>) -> bool {
    let Some(other) = other else {
        return true;
    };
    server_origin(other).is_some_and(|theirs| own.is_none_or(|own| *own == theirs))
}

/// The connections in `dir`, the data dir of the workspace purged, whose `workspace.json` is
/// `meta`: those in the file of its kind, as the workspace reads them, or in either file while
/// its kind is not known; none without the file. A file that does not load is an error.
fn connections_in(dir: &Path, meta: Option<&Meta>) -> Result<Vec<Connection>, AppError> {
    let files = match meta {
        Some(meta) => vec![storage::connections_file_name(&meta.kind)],
        None => vec![
            storage::connections_file_name(&SyncMode::Local),
            storage::connections_file_name(&SyncMode::Server),
        ],
    };
    let mut connections = Vec::new();
    for file in files {
        match fs::read(dir.join(file)) {
            Ok(bytes) => connections.extend(
                serde_json::from_slice::<Vec<Connection>>(&bytes)
                    .map_err(|e| unreadable(file, e.into()))?,
            ),
            Err(e) if e.kind() == io::ErrorKind::NotFound => {}
            Err(e) => return Err(e.into()),
        }
    }
    Ok(connections)
}

/// `e` from loading `file`, as a log line may say it: the file and where it breaks, never a
/// value from it (serde quotes the values it rejects).
fn unreadable(file: &str, e: AppError) -> AppError {
    match e {
        AppError::Json(_) => {
            AppError::Validation(format!("{file} does not load ({})", failure(&e)))
        }
        e => e,
    }
}

/// Starts the launcher, for "Workspaces…" in a workspace process: `spawner` starts this program
/// without arguments. If a launcher runs already, the new one hands over to it and ends (the
/// single-instance plugin), so nothing here waits for it.
pub fn open_launcher(spawner: &impl Spawner) -> Result<(), AppError> {
    spawner.spawn(&[]).map_err(|e| {
        AppError::Io(io::Error::new(
            e.kind(),
            format!("the launcher did not start: {e}"),
        ))
    })?;
    Ok(())
}

/// Starts this program anew with the arguments it is given, detached from this process. A
/// trait, so [`open`] and [`open_launcher`] run in tests without a process.
pub trait Spawner {
    type Child: Spawned;

    fn spawn(&self, args: &[&str]) -> io::Result<Self::Child>;
}

/// A program a [`Spawner`] started.
pub trait Spawned {
    /// How it ended, if it has; never waits.
    fn try_wait(&mut self) -> io::Result<Option<ExitStatus>>;
}

/// The real one: `program`, detached.
pub struct AppSpawner {
    program: PathBuf,
}

impl AppSpawner {
    /// The spawner of this program ([`std::env::current_exe`]).
    pub fn new() -> io::Result<Self> {
        let program = std::env::current_exe()?;
        #[cfg(target_os = "linux")]
        let program = program_after_update(program, |path| path.exists());
        Ok(Self { program })
    }
}

/// The program a package update put at the path of this one. Linux reads `current_exe` from
/// `/proc/self/exe`, which names a replaced file with the suffix ` (deleted)`; that path does not
/// exist, and every start would fail. The path without the suffix is taken when it exists, else
/// the one given: the update may have moved the program, and the error then names the old path.
#[cfg(any(target_os = "linux", test))]
fn program_after_update(program: PathBuf, exists: impl Fn(&Path) -> bool) -> PathBuf {
    const DELETED: &str = " (deleted)";
    let Some(stripped) = program.to_str().and_then(|path| path.strip_suffix(DELETED)) else {
        return program;
    };
    let stripped = PathBuf::from(stripped);
    if exists(&stripped) {
        stripped
    } else {
        program
    }
}

/// The process creation flags `DETACHED_PROCESS` and `CREATE_NEW_PROCESS_GROUP`
/// (`Win32::System::Threading`), spelled out as plain `u32`s for `CommandExt::creation_flags`.
#[cfg(windows)]
const DETACHED_PROCESS: u32 = 0x0000_0008;
#[cfg(windows)]
const CREATE_NEW_PROCESS_GROUP: u32 = 0x0000_0200;

impl Spawner for AppSpawner {
    type Child = DetachedChild;

    /// Starts the program so that it outlives this process and shares nothing with it: its stdio
    /// goes to null, and it gets a process group of its own (on Windows no console either), so
    /// a Ctrl-C meant for this process does not end it.
    fn spawn(&self, args: &[&str]) -> io::Result<DetachedChild> {
        let mut command = Command::new(&self.program);
        command
            .args(args)
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null());
        #[cfg(unix)]
        std::os::unix::process::CommandExt::process_group(&mut command, 0);
        #[cfg(windows)]
        std::os::windows::process::CommandExt::creation_flags(
            &mut command,
            DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP,
        );
        let mut child = command.spawn()?;
        let (ended, end) = mpsc::channel();
        // Waited for on a thread of its own: one that ends while this process runs on (the
        // launcher a workspace started) leaves no zombie behind, whether anyone asks or not.
        thread::spawn(move || {
            let _ = ended.send(child.wait());
        });
        Ok(DetachedChild { end, status: None })
    }
}

/// A program [`AppSpawner`] started.
pub struct DetachedChild {
    end: mpsc::Receiver<io::Result<ExitStatus>>,
    status: Option<ExitStatus>,
}

impl Spawned for DetachedChild {
    fn try_wait(&mut self) -> io::Result<Option<ExitStatus>> {
        if self.status.is_none() {
            match self.end.try_recv() {
                Ok(ended) => self.status = Some(ended?),
                Err(mpsc::TryRecvError::Empty) => {}
                // The waiter is gone without a word: it panicked.
                Err(mpsc::TryRecvError::Disconnected) => {
                    return Err(io::Error::other("lost track of the started program"))
                }
            }
        }
        Ok(self.status)
    }
}

/// The registry in `base`. Without one the migration has not run; the launcher never makes it.
fn load_registry(base: &Path) -> Result<Registry, AppError> {
    Registry::load(base)?.ok_or_else(|| {
        AppError::Io(io::Error::new(
            io::ErrorKind::NotFound,
            format!(
                "no {REGISTRY_FILE} in {}: the data has not been moved into workspaces yet",
                base.display()
            ),
        ))
    })
}

/// The workspace `id` for its paths, which hang on the id alone.
fn paths_of(id: &WorkspaceId) -> Workspace {
    Workspace {
        id: id.clone(),
        name: String::new(),
        legacy_keys: false,
    }
}

/// Where the data dir `dir` is built before it gets its name; no workspace id holds a `.`.
fn partial(dir: &Path) -> PathBuf {
    let mut partial = dir.as_os_str().to_owned();
    partial.push(".partial");
    PathBuf::from(partial)
}

/// The name and URL of `draft` as a workspace keeps them: trimmed, a blank URL none. An error
/// for a name, colour or URL the workspace cannot take.
fn checked(draft: &WorkspaceDraft) -> Result<(String, Option<String>), AppError> {
    if draft.name.chars().any(char::is_control) {
        return Err(AppError::Validation(
            "a workspace name holds no control characters".to_string(),
        ));
    }
    let name = draft.name.trim();
    if !(1..=NAME_MAX_CHARS).contains(&name.chars().count()) {
        return Err(AppError::Validation(format!(
            "a workspace name has 1 to {NAME_MAX_CHARS} characters"
        )));
    }
    if !PALETTE.contains(&draft.color.as_str()) {
        return Err(AppError::Validation(
            "a workspace takes one of the colours of the palette".to_string(),
        ));
    }
    let url = draft
        .url
        .as_deref()
        .map(str::trim)
        .filter(|url| !url.is_empty());
    match (&draft.kind, url) {
        (_, None) => {}
        (SyncMode::Server, Some(url)) => validate_server_url_secure(url)?,
        (SyncMode::Sync, Some(url)) => validate_https_url(url)?,
        (SyncMode::Local, Some(_)) => {
            return Err(AppError::Validation(
                "a local workspace has no URL".to_string(),
            ))
        }
    }
    Ok((name.to_string(), url.map(String::from)))
}

/// Builds the new workspace `meta` describes in a directory of its own, names it and adds it to
/// `registry`. Until the registry names it, no process opens it, and a build that fails leaves
/// nothing behind.
fn create(base: &Path, registry: &mut Registry, meta: &Meta) -> Result<WorkspaceId, AppError> {
    let id = new_id(|id| is_taken(base, registry, id))?;
    let dir = paths_of(&id).data_dir(base);
    let partial = partial(&dir);
    make_private_dir(&partial)?;
    let placed = meta
        .store(&partial)
        .and_then(|()| fs::rename(&partial, &dir).map_err(AppError::from));
    if placed.is_err() {
        let _ = fs::remove_dir_all(&partial);
    }
    placed?;
    registry.workspaces.push(RegistryEntry { id: id.clone() });
    if let Err(e) = registry.store(base) {
        let _ = fs::remove_dir_all(&dir);
        return Err(e);
    }
    Ok(id)
}

/// Gives the workspace `id` the `name` and `url` checked from `draft`, and its colour. A `url`
/// that is the URL of the workspace as the webview got it (`workspace::shown_url`, none for a
/// URL that does not parse) keeps the URL it has. Its lock is held until the edit is written: no
/// process opens the workspace in between.
fn edit(
    ctx: &AppContext,
    registry: &Registry,
    id: &WorkspaceId,
    draft: &WorkspaceDraft,
    name: String,
    url: Option<String>,
) -> Result<WorkspaceId, AppError> {
    let (ws, base) = (paths_of(id), ctx.base());
    let dir = ws.data_dir(base);
    if !registry.workspaces.iter().any(|entry| entry.id == *id) || !dir.try_exists()? {
        return Err(AppError::Validation(format!("there is no workspace {id}")));
    }
    let Some(_lock) = acquire(&ws.lock_path(base))? else {
        return Err(AppError::Validation(format!(
            "the workspace {id} is open; close it to edit it"
        )));
    };
    let meta = workspace::load_meta(id, &dir)?;
    if meta.kind != draft.kind {
        return Err(AppError::Validation(
            "the kind of a workspace stays as it was made".to_string(),
        ));
    }
    // The editor sends the URL back as it got it when the user left it alone; taken as it is,
    // the user, the query and the fragment the webview never saw would be lost.
    let url = if url == meta.url.as_deref().and_then(workspace::shown_url) {
        meta.url.clone()
    } else {
        url
    };
    let edited = Meta {
        name,
        color: draft.color.clone(),
        url,
        ..meta.clone()
    };
    // A purge revokes the identity at the URL the workspace has then: another server would be
    // asked to revoke what it never issued, and its yes would read as a revoke.
    if edited.url != meta.url && server_origin(&edited) != server_origin(&meta) {
        let ws = Workspace {
            id: id.clone(),
            name: meta.name.clone(),
            legacy_keys: meta.legacy_keys,
        };
        if enrollment::holds_identity(ctx.secrets().as_ref(), &ws.keyring_prefix())? {
            return Err(AppError::Validation(format!(
                "the workspace {id} has a device identity of its server; reset the identity in \
                 the workspace before its URL names another server, or make a new workspace"
            )));
        }
    }
    if edited != meta {
        edited.store(&dir)?;
    }
    Ok(id.clone())
}

/// Whether `id` is in use in `base`: named by `registry`, or with a directory, finished or not,
/// that a failed run may have left.
fn is_taken(base: &Path, registry: &Registry, id: &WorkspaceId) -> Result<bool, AppError> {
    let dir = paths_of(id).data_dir(base);
    Ok(registry.workspaces.iter().any(|entry| entry.id == *id)
        || dir.try_exists()?
        || partial(&dir).try_exists()?)
}

/// Feeds every candidate id: no two in one process hash the same input.
static ID_SEQUENCE: AtomicU64 = AtomicU64::new(0);

/// The first id `w-<8 hex>` that `taken` lets pass.
fn new_id(taken: impl Fn(&WorkspaceId) -> Result<bool, AppError>) -> Result<WorkspaceId, AppError> {
    loop {
        let id = id_candidate()?;
        if !taken(&id)? {
            return Ok(id);
        }
    }
}

/// `w-` and the first 8 hex digits of a hash of the time, the pid and a sequence. Two launchers,
/// or two calls of one, hash different input; 32 bits can still collide, which [`new_id`]
/// catches.
fn id_candidate() -> Result<WorkspaceId, AppError> {
    let nanos = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_or(0, |since| since.as_nanos());
    let mut hash = Sha256::new();
    hash.update(nanos.to_le_bytes());
    hash.update(std::process::id().to_le_bytes());
    hash.update(ID_SEQUENCE.fetch_add(1, Ordering::Relaxed).to_le_bytes());
    let digest = hash.finalize();
    let head = u32::from_be_bytes([digest[0], digest[1], digest[2], digest[3]]);
    WorkspaceId::parse(&format!("w-{head:08x}"))
}

/// Makes `dir`, which must not be there yet, and any parent it lacks; 0700 on Unix, as nothing
/// in a workspace is for other users.
fn make_private_dir(dir: &Path) -> io::Result<()> {
    let mut builder = fs::DirBuilder::new();
    #[cfg(unix)]
    std::os::unix::fs::DirBuilderExt::mode(&mut builder, 0o700);
    if let Some(parent) = dir.parent() {
        builder.recursive(true).create(parent)?;
    }
    builder.recursive(false).create(dir)
}

#[cfg(test)]
mod tests;
