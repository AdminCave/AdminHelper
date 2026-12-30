// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//! The move of the data from before workspaces (R-0431) into the workspace layout, once per app
//! data dir. The settings, connections and port map of the one workspace an older version knew
//! become the workspace "Standard" in its mode; local connections, a sync URL and a server URL
//! that mode left unused become "Lokal", "Sync" and "Server" beside it. All of them keep the
//! keyring keys without a prefix, so stored passwords and an enrolled identity stay in use.
//!
//! The old files stay as they are: each run reads them, and an older version reads them again
//! after a downgrade. Only a `settings.json` that does not load is set aside under a name of its
//! own, and "Standard" is built as if there were none. A run builds each workspace in
//! `<id>.partial/` and renames it, writes `prefs.json`, hands over the port map and writes
//! `workspaces.json` last, at once. Until that file is there, the next run builds everything
//! anew from the old files.

use std::fs::{self, File};
use std::io;
use std::path::{Path, PathBuf};

use crate::error::AppError;
use crate::models::{Settings, SyncMode};
use crate::port_registry::{PortRegistry, DEFAULT_OWNER};
use crate::storage::{
    connections_file_name, harden_permissions, migrate_between, write_json_keeping, Prefs,
    PREFS_FILE,
};
use crate::workspace::{
    workspaces_dir, Meta, Registry, RegistryEntry, Workspace, WorkspaceId, META_FILE, PALETTE,
    REGISTRY_FILE,
};

/// In the app data dir: the lock every migration takes.
const LOCK_FILE: &str = "migrate.lock";

/// In the app data dir while a run builds the workspaces: what lies in the directories of the
/// templates is then the leftover of an aborted run, not a workspace of a finished one.
const STARTED_FILE: &str = "migrate.started";

/// In the app data dir: the settings of the one workspace before R-0431, as older versions named
/// them.
const LEGACY_SETTINGS: &str = "settings.json";

/// In the app data dir: how the name of [`LEGACY_SETTINGS`] set aside begins; the UTC time of
/// the run follows.
const SET_ASIDE_PREFIX: &str = "settings.json.unreadable-";

/// A workspace the migration can make. The ids are fixed, so a run after an abort finds what the
/// run before it left.
#[derive(Clone, Copy)]
struct Template {
    id: &'static str,
    name: &'static str,
    color: &'static str,
}

const STANDARD: Template = Template {
    id: "standard",
    name: "Standard",
    color: PALETTE[0],
};
const LOCAL: Template = Template {
    id: "lokal",
    name: "Lokal",
    color: PALETTE[1],
};
const SYNC: Template = Template {
    id: "sync",
    name: "Sync",
    color: PALETTE[2],
};
const SERVER: Template = Template {
    id: "server",
    name: "Server",
    color: PALETTE[4],
};

/// Every workspace a run may have left; nothing but the migration makes these ids.
const TEMPLATES: [Template; 4] = [STANDARD, LOCAL, SYNC, SERVER];

/// Whether `id` is one the migration makes. Nothing else makes these ids, and every workspace
/// the migration makes keeps its keyring keys without a prefix (`legacyKeys`): for a workspace
/// whose `workspace.json` does not say so any more.
pub(crate) fn is_migration_id(id: &WorkspaceId) -> bool {
    let id = id.to_string();
    TEMPLATES.iter().any(|template| template.id == id)
}

/// A workspace this run makes.
struct Planned {
    id: WorkspaceId,
    meta: Meta,
    /// Takes over the connections in the app data dir, those of the mode they were written in.
    connections: bool,
}

impl Planned {
    fn new(
        template: Template,
        kind: SyncMode,
        settings: &Settings,
        connections: bool,
    ) -> Result<Self, AppError> {
        // Each kind takes its own address; the login name belongs to the server.
        let (url, last_username) = match kind {
            SyncMode::Local => (None, None),
            SyncMode::Sync => (filled(settings.sync_url.as_deref()), None),
            SyncMode::Server => (
                filled(settings.server_url.as_deref()),
                filled(settings.last_username.as_deref()),
            ),
        };
        Ok(Self {
            id: WorkspaceId::parse(template.id)?,
            meta: Meta {
                kind,
                name: template.name.to_string(),
                color: template.color.to_string(),
                url,
                interval_minutes: settings.interval_minutes,
                allow_self_signed_certs: settings.allow_self_signed_certs,
                last_username,
                legacy_keys: true,
                favorite_connections: Vec::new(),
                open_sessions: Vec::new(),
                snippets: None,
                probe_reachability: true,
            },
            connections,
        })
    }
}

/// Moves the data in the app data dir `base` into the workspace layout, unless `workspaces.json`
/// says that happened. Processes that call it at once take turns under `migrate.lock`; all but
/// the first find it done.
pub fn migrate(base: &Path) -> Result<(), AppError> {
    let now = chrono::Utc::now().format("%Y%m%dT%H%M%SZ").to_string();
    migrate_with(base, &now, &mut |_| Ok(()))
}

/// [`migrate`] at the UTC time `now`, calling `step` with the name of each step once it is done;
/// an error from `step` ends the run there, as a crash would.
fn migrate_with(
    base: &Path,
    now: &str,
    step: &mut dyn FnMut(&str) -> Result<(), AppError>,
) -> Result<(), AppError> {
    fs::create_dir_all(base)?;
    let _lock = MigrateLock::take(&base.join(LOCK_FILE))?;
    // Whether the registry parses is for its readers: a run here would build over the
    // workspaces it names.
    if base.join(REGISTRY_FILE).try_exists()? {
        // A run that ended between its registry and this.
        remove_file(&base.join(STARTED_FILE))?;
        return Ok(());
    }
    // Before the settings are set aside: a run that stops here changes nothing.
    refuse_link(&workspaces_dir(base))?;
    // A finished workspace whose registry is gone holds data no run here could build again.
    if !base.join(STARTED_FILE).try_exists()? {
        for template in TEMPLATES {
            let dir = data_dir(base, &WorkspaceId::parse(template.id)?);
            if dir.join(META_FILE).try_exists()? {
                return Err(AppError::Io(io::Error::other(format!(
                    "{} holds a workspace, but {REGISTRY_FILE} is missing; nothing was moved or \
                     deleted",
                    dir.display()
                ))));
            }
        }
    }
    let (settings, set_aside) = legacy_settings(base, now)?;
    let name = set_aside.clone();
    build_all(base, &settings, set_aside, step).map_err(|e| match name {
        // The error is all the user sees of this run: the file they miss is not lost.
        Some(name) => {
            let hint = format!("{LEGACY_SETTINGS} did not load and is now {name}");
            AppError::Io(match e {
                AppError::Io(e) => io::Error::new(e.kind(), format!("{e}; {hint}")),
                e => io::Error::other(format!("{e}; {hint}")),
            })
        }
        None => e,
    })
}

/// The part of [`migrate_with`] that builds: every workspace `settings` makes, then the registry
/// with `set_aside`, the name of settings that did not load.
fn build_all(
    base: &Path,
    settings: &Settings,
    set_aside: Option<String>,
    step: &mut dyn FnMut(&str) -> Result<(), AppError>,
) -> Result<(), AppError> {
    if set_aside.is_some() {
        step("set aside")?;
    }
    let planned = plan(base, settings)?;

    fs::write(base.join(STARTED_FILE), "")?;
    // What an aborted run left. No process opens a workspace the registry does not name.
    for template in TEMPLATES {
        let dir = data_dir(base, &WorkspaceId::parse(template.id)?);
        remove_dir(&partial(&dir))?;
        remove_dir(&dir)?;
    }
    // Temps with a fixed name an aborted run may have left (those of `workspaces.json` and
    // `prefs.json` before they were written at once). `write_json_atomic` names its temp after
    // the pid and would leave them lying.
    for name in [PREFS_FILE, REGISTRY_FILE] {
        remove_file(&base.join(format!("{name}.tmp")))?;
    }
    step("cleared")?;
    for ws in &planned {
        let dir = data_dir(base, &ws.id);
        let partial = partial(&dir);
        build(base, &partial, ws, &settings.mode)?;
        step(&format!("built {}", ws.id))?;
        fs::rename(&partial, &dir)?;
        step(&format!("placed {}", ws.id))?;
    }
    write_json_keeping(&base.join(PREFS_FILE), &Prefs::from(settings))?;
    step("prefs")?;
    let ports = PortRegistry::new(base);
    match planned.iter().find(|ws| ws.meta.kind == SyncMode::Server) {
        Some(server) => ports.rename_owner(DEFAULT_OWNER, &server.id.to_string())?,
        None => ports.release(DEFAULT_OWNER)?,
    }
    step("ports")?;
    // Last, at once on every platform: a crash leaves no registry or the whole one. A torn one
    // would neither load nor let the next run start over.
    Registry {
        workspaces: planned
            .iter()
            .map(|ws| RegistryEntry { id: ws.id.clone() })
            .collect(),
        last_used: Some(WorkspaceId::parse(STANDARD.id)?),
        migrated_notice: true,
        unreadable_settings: set_aside,
    }
    .store(base)?;
    remove_file(&base.join(STARTED_FILE))?;
    let ids: Vec<String> = planned.iter().map(|ws| ws.id.to_string()).collect();
    log::info!("moved the data into the workspaces {}", ids.join(", "));
    Ok(())
}

/// The settings an older version left in `base`, or their defaults (local mode) if it left none,
/// and the name of the file they were set aside in if they did not load. A file that does not
/// read or parse is renamed, as it is, to `settings.json.unreadable-<now>`, and the workspaces
/// are built from the defaults, as without one: else no workspace would start. A run after one
/// that set the file aside and stopped short finds the name again. Should the rename fail (on
/// Windows, while another process holds the file open), the migration stops. The errors and the
/// log line name the file and where it breaks, never a value from it: serde quotes the values it
/// rejects.
fn legacy_settings(base: &Path, now: &str) -> Result<(Settings, Option<String>), AppError> {
    let path = base.join(LEGACY_SETTINGS);
    let why = match fs::read(&path) {
        Ok(bytes) => match serde_json::from_slice(&bytes) {
            Ok(settings) => return Ok((settings, None)),
            Err(e) => format!(
                "does not parse ({:?} error at line {}, column {})",
                e.classify(),
                e.line(),
                e.column()
            ),
        },
        Err(e) if e.kind() == io::ErrorKind::NotFound => {
            return Ok((Settings::default(), set_aside_before(base)?))
        }
        Err(e) => format!("does not read ({:?})", e.kind()),
    };
    let name = free_name(base, SET_ASIDE_PREFIX, now)?;
    if let Err(e) = fs::rename(&path, base.join(&name)) {
        return Err(AppError::Io(io::Error::new(
            e.kind(),
            format!("{LEGACY_SETTINGS}: {why}, and it was not set aside as {name} ({e})"),
        )));
    }
    log::warn!(
        "{LEGACY_SETTINGS} {why}; set aside as {name}, the workspace Standard is built from the defaults"
    );
    Ok((Settings::default(), Some(name)))
}

/// The name a run before this one set [`LEGACY_SETTINGS`] aside under, the latest if there are
/// more; none if there is none. Only the migration makes these names, and only until the registry
/// is there: a run that finds no settings and such a file follows one that stopped short.
fn set_aside_before(base: &Path) -> Result<Option<String>, AppError> {
    let mut latest = None;
    for entry in fs::read_dir(base)? {
        let name = entry?.file_name().to_string_lossy().into_owned();
        if name.starts_with(SET_ASIDE_PREFIX) {
            latest = latest.max(Some(name));
        }
    }
    Ok(latest)
}

/// `<prefix><now>` in `base`, with `-2`, `-3`… after it while that name is taken: a rename
/// replaces what has the name it gives.
pub(crate) fn free_name(base: &Path, prefix: &str, now: &str) -> Result<String, AppError> {
    let mut name = format!("{prefix}{now}");
    for n in 2.. {
        match fs::symlink_metadata(base.join(&name)) {
            Err(e) if e.kind() == io::ErrorKind::NotFound => break,
            Err(e) => return Err(e.into()),
            Ok(_) => name = format!("{prefix}{now}-{n}"),
        }
    }
    Ok(name)
}

/// The workspaces the data in `base` makes: "Standard" in the mode of `settings`, and one beside
/// it for each kind of data that mode left unused.
fn plan(base: &Path, settings: &Settings) -> Result<Vec<Planned>, AppError> {
    let mut planned = vec![Planned::new(
        STANDARD,
        settings.mode.clone(),
        settings,
        true,
    )?];
    let local_store = base.join(connections_file_name(&SyncMode::Local));
    if settings.mode != SyncMode::Local && holds_connections(&local_store)? {
        planned.push(Planned::new(LOCAL, SyncMode::Local, settings, true)?);
    }
    if settings.mode != SyncMode::Sync && filled(settings.sync_url.as_deref()).is_some() {
        planned.push(Planned::new(SYNC, SyncMode::Sync, settings, false)?);
    }
    if settings.mode != SyncMode::Server && filled(settings.server_url.as_deref()).is_some() {
        planned.push(Planned::new(SERVER, SyncMode::Server, settings, false)?);
    }
    Ok(planned)
}

/// The value, unless there is none or it is blank: the settings dialog saves an empty field as
/// `""`.
fn filled(value: Option<&str>) -> Option<String> {
    value
        .filter(|value| !value.trim().is_empty())
        .map(String::from)
}

/// Whether the connections file at `path` holds any. One that does not parse counts: it is the
/// user's data all the same, and the copy keeps it byte for byte.
fn holds_connections(path: &Path) -> Result<bool, AppError> {
    match fs::read(path) {
        Ok(bytes) => Ok(!serde_json::from_slice::<Vec<serde_json::Value>>(&bytes)
            .is_ok_and(|connections| connections.is_empty())),
        Err(e) if e.kind() == io::ErrorKind::NotFound => Ok(false),
        Err(e) => Err(e.into()),
    }
}

/// The data dir of the workspace `id` in `base`; it hangs on the id alone.
fn data_dir(base: &Path, id: &WorkspaceId) -> PathBuf {
    Workspace {
        id: id.clone(),
        name: String::new(),
        legacy_keys: true,
    }
    .data_dir(base)
}

/// Where the data dir `dir` is built before it gets its name; no workspace id holds a `.`.
fn partial(dir: &Path) -> PathBuf {
    let mut partial = dir.as_os_str().to_owned();
    partial.push(".partial");
    PathBuf::from(partial)
}

fn remove_dir(dir: &Path) -> Result<(), AppError> {
    match fs::remove_dir_all(dir) {
        Err(e) if e.kind() != io::ErrorKind::NotFound => Err(e.into()),
        _ => Ok(()),
    }
}

/// An error if `dir` is there but no directory of its own: a symlink or a junction, whose
/// cleanup would remove what it points to, or a file.
fn refuse_link(dir: &Path) -> Result<(), AppError> {
    match fs::symlink_metadata(dir) {
        Ok(meta) if meta.is_dir() => Ok(()),
        Ok(_) => Err(AppError::Io(io::Error::other(format!(
            "{} is a symlink, a junction or a file, not a directory; nothing was moved",
            dir.display()
        )))),
        Err(e) if e.kind() == io::ErrorKind::NotFound => Ok(()),
        Err(e) => Err(e.into()),
    }
}

fn remove_file(path: &Path) -> Result<(), AppError> {
    match fs::remove_file(path) {
        Err(e) if e.kind() != io::ErrorKind::NotFound => Err(e.into()),
        _ => Ok(()),
    }
}

/// Fills `dir`, the data dir of `ws` before it gets its name. `mode` is the mode the old files
/// were written in.
fn build(base: &Path, dir: &Path, ws: &Planned, mode: &SyncMode) -> Result<(), AppError> {
    make_private_dirs(dir)?;
    ws.meta.store(dir)?;
    if ws.connections {
        let name = connections_file_name(&ws.meta.kind);
        copy_if_present(&base.join(name), &dir.join(name))?;
        // Before the local store had a file of its own, local mode kept its connections in the
        // cache file. `migrate_between` takes them only in that mode and only if no store is
        // there.
        migrate_between(
            &base.join(connections_file_name(&SyncMode::Server)),
            &dir.join(connections_file_name(&SyncMode::Local)),
            mode,
        )?;
    }
    Ok(())
}

/// Makes `dir` and any parent it lacks, 0700 on Unix: nothing in a workspace is for other users.
fn make_private_dirs(dir: &Path) -> io::Result<()> {
    let mut builder = fs::DirBuilder::new();
    builder.recursive(true);
    #[cfg(unix)]
    std::os::unix::fs::DirBuilderExt::mode(&mut builder, 0o700);
    builder.create(dir)
}

fn copy_if_present(from: &Path, to: &Path) -> Result<(), AppError> {
    match fs::copy(from, to) {
        Ok(_) => {
            harden_permissions(to);
            Ok(())
        }
        Err(e) if e.kind() == io::ErrorKind::NotFound => Ok(()),
        Err(e) => Err(e.into()),
    }
}

/// Keeps every other migration of the app data dir waiting until it drops. The lock sits on a
/// file of its own: on Windows it can bar every other handle from the bytes it covers.
struct MigrateLock(File);

impl MigrateLock {
    fn take(path: &Path) -> Result<Self, AppError> {
        let mut options = fs::OpenOptions::new();
        options.read(true).write(true).create(true).truncate(false);
        #[cfg(unix)]
        std::os::unix::fs::OpenOptionsExt::mode(&mut options, 0o600);
        let file = options.open(path)?;
        file.lock()?;
        Ok(Self(file))
    }
}

impl Drop for MigrateLock {
    fn drop(&mut self) {
        // Windows frees the lock of a closed handle when it gets round to it; the next start
        // need not wait for that.
        let _ = self.0.unlock();
    }
}

#[cfg(test)]
mod tests;
