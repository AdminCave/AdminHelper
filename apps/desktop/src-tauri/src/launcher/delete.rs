// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//! Deleting a workspace, and the purge of its secrets in a process of its own.

use std::collections::BTreeSet;
use std::fs;
use std::io;
use std::path::Path;
use std::sync::{Condvar, Mutex, PoisonError};
use std::thread;
use std::time::{Duration, Instant};

use url::Origin;

use crate::context::AppContext;
use crate::enrollment::{self, ResetOutcome};
use crate::error::AppError;
use crate::migration;
use crate::models::{Connection, SyncMode};
use crate::password;
use crate::port_registry::PortRegistry;
use crate::storage;
use crate::workspace::{failure, is_open, server_origin, Meta, WorkspaceId, REGISTRY_FILE};

use super::spawn::{Spawned, Spawner, OPEN_PROBE};
use super::{load_registry, paths_of, registry_guard};

/// How long [`delete`] waits for the purge it started: the purge asks the server (connect and
/// read time out after 10 and 45 s) and the keyring, which can hang on a D-Bus that does.
const PURGE_TIMEOUT: Duration = Duration::from_secs(120);

/// The exit codes of a purge that deleted its workspace, one for each outcome of its revoke.
/// None of them is a code of a start that fails (`workspace::EXIT_*`), 0 (an app that ended as
/// apps do) or 101 (a panic): no other end of the purge reads as a delete.
const EXIT_REVOKED: i32 = 10;

pub(super) const EXIT_LOCAL_ONLY: i32 = 11;

const EXIT_NOT_ENROLLED: i32 = 12;

const EXIT_UNREADABLE: i32 = 13;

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
pub(super) fn delete_within<S>(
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
pub(super) fn purge_outcome(code: i32) -> Option<ResetOutcome> {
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
pub(super) fn remove_dir(dir: &Path) -> Result<(), AppError> {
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
pub(super) fn shares_identity(own: Option<&Origin>, other: Option<&Meta>) -> bool {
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
pub(super) fn unreadable(file: &str, e: AppError) -> AppError {
    match e {
        AppError::Json(_) => {
            AppError::Validation(format!("{file} does not load ({})", failure(&e)))
        }
        e => e,
    }
}
