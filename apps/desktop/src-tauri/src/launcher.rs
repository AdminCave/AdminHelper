// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//! The launcher (R-0431): the workspaces the picker lists, the making, editing, opening and
//! deleting of a workspace, the purge a delete starts, the start of the launcher from a
//! workspace, and the port map entries no workspace owns any more. Once the migration made
//! `workspaces.json`, only the launcher writes it, and it never makes one: without it the
//! migration has not run, and a registry made here would keep the old data out of the
//! workspaces for good.

use std::fs;
use std::io;
use std::path::{Path, PathBuf};
use std::sync::{Mutex, MutexGuard, PoisonError};

use crate::error::AppError;
use crate::models::WorkspaceList;
use crate::port_registry::PortRegistry;
use crate::workspace::{failure, is_open, Meta, Registry, Workspace, WorkspaceId, REGISTRY_FILE};

mod delete;
mod edit;
mod spawn;

pub use delete::{delete, purge, purge_exit_code};
pub use edit::save;
#[cfg(test)]
pub use spawn::Spawned;
pub use spawn::{open, open_launcher, AppSpawner, Spawner};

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
