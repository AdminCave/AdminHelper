// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

use std::fs::{self, File};
use std::io::{self, Write};
use std::path::{Path, PathBuf};
use std::sync::{Mutex, MutexGuard, PoisonError};
use std::time::{Duration, SystemTime};

use serde::de::DeserializeOwned;
use serde::{Deserialize, Serialize};
use tauri::Manager;

use crate::context::AppContext;
use crate::enrollment;
use crate::error::AppError;
use crate::models::{
    Connection, RdpClient, RdpPerformanceProfile, RdpScalingMode, RdpWindowMode, Settings,
    SshConsole, SyncMode, TerminalPrefs,
};
use crate::validation::{validate_https_url, validate_server_url_secure, validate_snippets};
use crate::workspace::{self, Meta};

pub(crate) fn app_data_dir(app: &tauri::AppHandle) -> Result<PathBuf, AppError> {
    app.path()
        .app_data_dir()
        .map_err(|err: tauri::Error| AppError::Io(std::io::Error::other(err.to_string())))
}

/// connections.json in the workspace dir — the transient cache of a server/sync workspace. It
/// is overwritten on every fetch/sync and is NOT the local store.
pub fn data_path(ctx: &AppContext) -> Result<PathBuf, AppError> {
    Ok(ctx.workspace_dir()?.join("connections.json"))
}

/// The connections file backing a given mode: local mode has its own store,
/// server and sync share the cache file.
pub(crate) fn connections_file_name(mode: &SyncMode) -> &'static str {
    match mode {
        SyncMode::Local => "connections.local.json",
        SyncMode::Server | SyncMode::Sync => "connections.json",
    }
}

/// The kind of the workspace of this process; the launcher has none.
fn current_mode(ctx: &AppContext) -> Result<SyncMode, AppError> {
    Ok(Meta::load(&ctx.workspace_dir()?)?.kind)
}

/// The connections file of the workspace of this process: the local store of a local
/// workspace, the server/sync cache otherwise.
fn connections_path(ctx: &AppContext) -> Result<PathBuf, AppError> {
    Ok(ctx
        .workspace_dir()?
        .join(connections_file_name(&current_mode(ctx)?)))
}

fn ensure_parent(path: &Path) -> Result<(), AppError> {
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent)?;
    }
    Ok(())
}

pub(crate) fn write_json_pretty<T: Serialize + ?Sized>(
    path: &Path,
    value: &T,
) -> Result<(), AppError> {
    ensure_parent(path)?;
    let serialized = serde_json::to_string_pretty(value)?;
    #[cfg(unix)]
    {
        // Atomic write: fill a temp file, harden it, then rename over the target. A crash mid-
        // write can never leave truncated JSON that then bricks load_settings — which nearly
        // every command calls — nor lose every local connection in connections.local.json (4.30);
        // and the target is never briefly world-readable. rename is atomic within the same
        // directory, and harden is a cheap chmod on Unix, so it runs on every write.
        let tmp = path.with_extension("json.tmp");
        fs::write(&tmp, &serialized)?;
        harden_permissions(&tmp);
        fs::rename(&tmp, path)?;
    }
    #[cfg(not(unix))]
    {
        // Windows keeps the in-place write: a temp+rename would drop the file's hardened ACLs
        // (std can't clone them across the rename) and re-hardening the temp would spawn an
        // icacls process on every sync (2.87). fs::write preserves the existing ACLs (it only
        // truncates content); harden only a freshly-created file. (Atomic write on Windows would
        // need the winapi to copy the ACLs onto the temp — a follow-up.)
        let existed = path.exists();
        fs::write(path, &serialized)?;
        if !existed {
            harden_permissions(path);
        }
    }
    Ok(())
}

/// Replaces the file at `path` at once on every platform: a reader sees the old file or the new
/// one, never part of either, and a crash leaves one of the two. The new one is on the disk
/// before it takes the name, so a power cut leaves no empty file either. For the files other
/// processes read while this one writes them (`prefs.json`, `workspaces.json`, a
/// `workspace.json` the launcher lists). Unlike [`write_json_pretty`] it hardens the temp on
/// Windows as well, an icacls run per call: for files written on a user's action, not on every
/// sync (2.87). The pid in the temp name keeps two processes off each other's temp.
pub(crate) fn write_json_atomic<T: Serialize + ?Sized>(
    path: &Path,
    value: &T,
) -> Result<(), AppError> {
    ensure_parent(path)?;
    remove_stale_temps(path);
    let serialized = serde_json::to_vec_pretty(value)?;
    let mut tmp = path.as_os_str().to_owned();
    tmp.push(format!(".{}.tmp", std::process::id()));
    let tmp = PathBuf::from(tmp);
    let replaced = fill_private(&tmp, &serialized).and_then(|()| {
        harden_permissions(&tmp);
        fs::rename(&tmp, path)
    });
    if replaced.is_err() {
        let _ = fs::remove_file(&tmp);
    }
    replaced.map_err(AppError::from)
}

/// The schema of the object files `prefs.json` and `workspace.json` (R-2046), written as
/// `schemaVersion`. A file a newer version wrote keeps its higher number.
pub(crate) const SCHEMA_VERSION: u64 = 1;
const SCHEMA_KEY: &str = "schemaVersion";

/// [`write_json_atomic`] for a file a newer or older version may have written as well: what this
/// version did not change in the file on disk stays as it is there (R-2046) — fields it does not
/// know, at any depth, and values it read only leniently (an enum value it does not know). The
/// file on disk, read into `T` and written again, is what this version saw; a field whose new
/// value is still that keeps the value on disk. An object gets [`SCHEMA_VERSION`].
pub(crate) fn write_json_keeping<T: Serialize + DeserializeOwned>(
    path: &Path,
    value: &T,
) -> Result<(), AppError> {
    let mut new = serde_json::to_value(value)?;
    let old = match fs::read(path) {
        Ok(bytes) => serde_json::from_slice::<serde_json::Value>(&bytes).ok(),
        Err(e) if e.kind() == io::ErrorKind::NotFound => None,
        Err(e) => return Err(e.into()),
    };
    if let Some(old) = old {
        if let Ok(seen) = serde_json::from_value::<T>(old.clone()) {
            new = keep_unchanged(&old, &serde_json::to_value(&seen)?, new);
        }
    }
    if let serde_json::Value::Object(map) = &mut new {
        let kept = map.get(SCHEMA_KEY).and_then(serde_json::Value::as_u64);
        map.insert(
            SCHEMA_KEY.to_string(),
            SCHEMA_VERSION.max(kept.unwrap_or(0)).into(),
        );
    }
    write_json_atomic(path, &new)
}

/// `new` written over `old` (on disk), where `seen` is `old` as this version read it: where
/// `new` is still what was seen, `old` stays; a key this version dropped (in `seen`, not in
/// `new`) stays dropped; a key only `old` has (unknown here) stays.
pub(crate) fn keep_unchanged(
    old: &serde_json::Value,
    seen: &serde_json::Value,
    new: serde_json::Value,
) -> serde_json::Value {
    use serde_json::Value;
    match (old, seen, new) {
        (Value::Object(old), Value::Object(seen), Value::Object(mut new)) => {
            for (key, old_value) in old {
                let kept = match (seen.get(key), new.remove(key)) {
                    (None, None) => Some(old_value.clone()),
                    (Some(_), None) => None,
                    (None, Some(value)) => Some(value),
                    (Some(seen_value), Some(value)) => {
                        Some(keep_unchanged(old_value, seen_value, value))
                    }
                };
                if let Some(kept) = kept {
                    new.insert(key.clone(), kept);
                }
            }
            Value::Object(new)
        }
        (old, seen, new) if new == *seen => old.clone(),
        (_, _, new) => new,
    }
}

/// How old the temp of an earlier [`write_json_atomic`] must be before the next write of the
/// same file removes it. A write takes milliseconds to seconds; a temp this old was left by a
/// process that ended between creating it and the rename.
const STALE_TEMP_AGE: Duration = Duration::from_secs(10 * 60);

/// Removes the temps earlier writes of `path` left (`<name>.<pid>.tmp` beside it) once they are
/// [`STALE_TEMP_AGE`] old. In doubt it keeps: a younger temp may be another process's write in
/// flight, and an unreadable or future modification time says nothing about its age. A failed
/// removal (on Windows a file another process holds open) is left for a later write.
fn remove_stale_temps(path: &Path) {
    let (Some(dir), Some(name)) = (
        path.parent(),
        path.file_name().and_then(|name| name.to_str()),
    ) else {
        return;
    };
    let Ok(entries) = fs::read_dir(dir) else {
        return;
    };
    let now = SystemTime::now();
    for entry in entries.flatten() {
        let file_name = entry.file_name();
        let is_temp = file_name
            .to_str()
            .and_then(|file_name| file_name.strip_prefix(name)?.strip_prefix('.'))
            .and_then(|rest| rest.strip_suffix(".tmp"))
            .is_some_and(|pid| !pid.is_empty() && pid.bytes().all(|byte| byte.is_ascii_digit()));
        if !is_temp {
            continue;
        }
        let stale = entry
            .metadata()
            .and_then(|meta| meta.modified())
            .ok()
            .and_then(|modified| now.duration_since(modified).ok())
            .is_some_and(|age| age >= STALE_TEMP_AGE);
        if stale {
            let _ = fs::remove_file(entry.path());
        }
    }
}

/// Writes `bytes` to a new or emptied file at `path`, created 0600 on Unix, and waits until they
/// are on the disk.
pub(crate) fn fill_private(path: &Path, bytes: &[u8]) -> io::Result<()> {
    let mut options = fs::OpenOptions::new();
    options.write(true).create(true).truncate(true);
    #[cfg(unix)]
    std::os::unix::fs::OpenOptionsExt::mode(&mut options, 0o600);
    let mut file = options.open(path)?;
    file.write_all(bytes)?;
    file.sync_all()
}

pub(crate) fn read_json_or_default<T: DeserializeOwned + Default>(
    path: &Path,
) -> Result<T, AppError> {
    if !path.exists() {
        return Ok(T::default());
    }
    let data = fs::read_to_string(path)?;
    let value = serde_json::from_str(&data)?;
    Ok(value)
}

/// Writes the server/sync cache (connections.json). Used by the JWT fetch and
/// the sync abruf — never for the local-mode store.
pub fn write_connections(ctx: &AppContext, connections: &[Connection]) -> Result<(), AppError> {
    let path = data_path(ctx)?;
    write_json_pretty(&path, connections)
}

/// Reads the connections of the workspace of this process: the local store of a local
/// workspace, the server/sync cache otherwise.
pub fn load_connections(ctx: &AppContext) -> Result<Vec<Connection>, AppError> {
    Ok(load_connections_counted(ctx)?.0)
}

/// [`load_connections`], and how many entries of the file this version does not read.
pub(crate) fn load_connections_counted(
    ctx: &AppContext,
) -> Result<(Vec<Connection>, usize), AppError> {
    let entries = read_json_or_default::<Vec<serde_json::Value>>(&connections_path(ctx)?)?;
    let (read, _, unreadable) = readable_connections(entries);
    Ok((read, unreadable.len()))
}

/// Splits the entries of a connections file into those this version reads, each with the
/// entry as it stands in the file, and those it does not (an unknown kind, say, written by a
/// newer version): one such entry no longer hides the others, and a save keeps it (R-2046).
fn readable_connections(
    entries: Vec<serde_json::Value>,
) -> (
    Vec<Connection>,
    Vec<serde_json::Value>,
    Vec<serde_json::Value>,
) {
    let mut read = Vec::new();
    let mut as_stored = Vec::new();
    let mut unreadable = Vec::new();
    for (index, entry) in entries.into_iter().enumerate() {
        match serde_json::from_value::<Connection>(entry.clone()) {
            Ok(connection) => {
                read.push(connection);
                as_stored.push(entry);
            }
            Err(e) => {
                // Only the class of the error: serde quotes the value it rejects (a host, a note).
                log::warn!(
                    "connections: entry {index} is kept as it is, this version does not read it ({:?} error)",
                    e.classify()
                );
                unreadable.push(entry);
            }
        }
    }
    (read, as_stored, unreadable)
}

/// Held around every save of the connections: the command runs them on the blocking pool,
/// where two saves could otherwise interleave (the set-aside, the temp file, the rename).
static SAVING_CONNECTIONS: Mutex<()> = Mutex::new(());

/// Persists connections to the file of the workspace of this process. In a server workspace
/// the connections are owned by the server (written through the API), so this is hit only for
/// a local workspace (the local store) and a sync workspace (the cache).
pub fn save_connections(ctx: &AppContext, connections: &[Connection]) -> Result<(), AppError> {
    let _saving = SAVING_CONNECTIONS
        .lock()
        .unwrap_or_else(PoisonError::into_inner);
    let dir = ctx.workspace_dir()?;
    let mode = current_mode(ctx)?;
    let path = dir.join(connections_file_name(&mode));
    if matches!(mode, SyncMode::Local) {
        set_aside_if_unreadable(&dir, &path)?;
    }
    let on_disk = match fs::read(&path) {
        Ok(data) => serde_json::from_slice::<Vec<serde_json::Value>>(&data).unwrap_or_default(),
        Err(e) if e.kind() == io::ErrorKind::NotFound => Vec::new(),
        Err(e) => return Err(e.into()),
    };
    let (seen, as_stored, unreadable) = readable_connections(on_disk);
    let mut entries = Vec::with_capacity(connections.len() + unreadable.len());
    for connection in connections {
        let new = serde_json::to_value(connection)?;
        let before = seen.iter().position(|old| old.id == connection.id);
        entries.push(match before {
            Some(i) => keep_unchanged(&as_stored[i], &serde_json::to_value(&seen[i])?, new),
            None => new,
        });
    }
    entries.extend(unreadable);
    write_json_pretty(&path, &entries)
}

/// The local store is the only copy of its connections: one that is no JSON array (the list then
/// shows the load error) is renamed, as it is, to `connections.local.json.unreadable-<now>` before
/// a save replaces it. An entry this version does not read stays in the file instead (R-2046).
/// The sync cache is refetched, so it is simply overwritten.
fn set_aside_if_unreadable(dir: &Path, path: &Path) -> Result<(), AppError> {
    let data = match fs::read(path) {
        Ok(data) => data,
        Err(e) if e.kind() == io::ErrorKind::NotFound => return Ok(()),
        Err(e) => return Err(e.into()),
    };
    if serde_json::from_slice::<Vec<serde_json::Value>>(&data).is_ok() {
        return Ok(());
    }
    let now = chrono::Utc::now().format("%Y%m%dT%H%M%SZ").to_string();
    let prefix = format!("{}.unreadable-", connections_file_name(&SyncMode::Local));
    let name = crate::migration::free_name(dir, &prefix, &now)?;
    log::warn!("connections: the local store does not parse, set aside as {name}");
    fs::rename(path, dir.join(name))?;
    Ok(())
}

// Copies the legacy store to the local store ONLY when: mode is Local, the local target does not yet
// exist (never overwrite user data), and the legacy source exists. A sign flip in any of the three
// guards would silently overwrite the single local connection store or skip the migration (6.34).
pub(crate) fn migrate_between(
    legacy: &Path,
    local: &Path,
    mode: &SyncMode,
) -> Result<(), AppError> {
    if !matches!(mode, SyncMode::Local) {
        return Ok(());
    }
    if local.exists() {
        return Ok(());
    }
    if !legacy.exists() {
        return Ok(());
    }
    let data = fs::read_to_string(legacy)?;
    ensure_parent(local)?;
    fs::write(local, data)?;
    harden_permissions(local);
    Ok(())
}

/// The [`Settings`] the webview knows, put together from the [`Prefs`] of the device and the
/// workspace of this process (`mode` is its kind); the launcher gets the prefs and the defaults.
/// For Rust's own reads: the webview never sees what this returns, so the base of its next save
/// stays as it is.
pub fn load_settings(ctx: &AppContext) -> Result<Settings, AppError> {
    load_settings_in(ctx, None)
}

/// [`load_settings`] for the webview of the window `label`: what the main window gets is the
/// base against which [`save_settings`] tells what the webview changed.
pub fn load_settings_for_window(ctx: &AppContext, label: &str) -> Result<Settings, AppError> {
    load_settings_in(ctx, base_for(label, &SEEN_PREFS))
}

/// `webview`: the base this read sets, if it is for the webview.
fn load_settings_in(ctx: &AppContext, webview: Option<&SeenPrefs>) -> Result<Settings, AppError> {
    let base = ctx.base();
    let meta = ctx
        .workspace()
        .ok()
        .map(|ws| Meta::load(&ws.data_dir(base)))
        .transpose()?;
    // Held across the read, so no save of this process comes between the read and its base.
    let mut seen = webview.map(SeenPrefs::lock);
    let prefs: Prefs = {
        let _lock = PrefsLock::shared(base)?;
        read_json_or_default(&base.join(PREFS_FILE))?
    };
    if let Some(seen) = seen.as_mut() {
        **seen = Some(prefs.clone());
    }
    Ok(settings_of(prefs, meta.as_ref()))
}

/// Saves what the webview changed: the fields of the workspace to its `workspace.json`, the
/// prefs to `prefs.json`. Never the kind of the workspace, nor a URL other than the one it has.
/// The launcher has no workspace and saves the prefs alone.
pub fn save_settings(ctx: &AppContext, settings: &Settings) -> Result<(), AppError> {
    save_settings_in(ctx, &SEEN_PREFS, settings)
}

/// `seen`: what the webview last got of the prefs.
fn save_settings_in(
    ctx: &AppContext,
    seen: &SeenPrefs,
    settings: &Settings,
) -> Result<(), AppError> {
    let base = ctx.base();
    if let Some(snippets) = &settings.snippets {
        validate_snippets(snippets)?;
    }
    if let Ok(ws) = ctx.workspace() {
        let _meta = meta_lock();
        let dir = ws.data_dir(base);
        let meta = Meta::load(&dir)?;
        let updated = meta_with(&meta, settings, || {
            enrollment::holds_identity(ctx.secrets().as_ref(), &ws.keyring_prefix())
        })?;
        if updated != meta {
            updated.store(&dir)?;
        }
    }
    let mut seen = seen.lock();
    let mine = Prefs::from(settings);
    {
        let _lock = PrefsLock::exclusive(base)?;
        let path = base.join(PREFS_FILE);
        let on_disk: Prefs = read_json_or_default(&path)?;
        let merged = on_disk.clone().merged(seen.as_ref(), &mine);
        if merged != on_disk {
            write_json_keeping(&path, &merged)?;
        }
    }
    *seen = Some(mine);
    Ok(())
}

/// [`save_settings`] of a webview that saw no prefs yet, for the tests of other modules: they
/// share no [`SEEN_PREFS`].
#[cfg(test)]
pub(crate) fn save_settings_unseen(ctx: &AppContext, settings: &Settings) -> Result<(), AppError> {
    save_settings_in(ctx, &SeenPrefs::new(), settings)
}

/// Held while this process reads and rewrites the `workspace.json` of its workspace
/// ([`save_settings`], [`keep_enrolled_url`]): a save then either gives the workspace its first
/// URL before a registration keeps one, which the registration sees, or finds the URL kept.
static META_LOCK: Mutex<()> = Mutex::new(());

fn meta_lock() -> MutexGuard<'static, ()> {
    // Nothing lives under the guard; the file it guards is written whole (`write_json_atomic`).
    META_LOCK.lock().unwrap_or_else(PoisonError::into_inner)
}

/// Why [`keep_enrolled_url`] fails for a workspace that took another server meanwhile.
const URL_TAKEN: &str =
    "this workspace took the URL of another server while this device registered";

/// Makes `url`, where a registration of this device just succeeded, the URL of the workspace of
/// this process, if it has none yet: the identity is that server's,
/// and the purge revokes it there. The sign-in that follows finds it kept ([`meta_with`] takes
/// no first URL beside an identity). The registration checked the URL as every call to a server
/// does (`http_client`). A workspace with a URL of that server keeps it: the registration went
/// there ([`workspace::sign_in_url`]). One that took another server meanwhile (a save of the
/// settings while the registration waited for the server) is an error: the identity would be
/// revoked at the wrong server, and the caller resets it.
pub(crate) fn keep_enrolled_url(ctx: &AppContext, url: &str) -> Result<(), AppError> {
    let _meta = meta_lock();
    let dir = ctx.workspace_dir()?;
    let meta = Meta::load(&dir)?;
    match &meta.url {
        None => Meta {
            url: Some(url.to_string()),
            ..meta
        }
        .store(&dir),
        Some(kept) if workspace::same_server(kept, url) => Ok(()),
        Some(_) => Err(AppError::Validation(URL_TAKEN.to_string())),
    }
}

/// The [`Settings`] of `prefs` and, in a workspace, of its `meta`; the launcher has the
/// defaults for the fields of a workspace.
fn settings_of(prefs: Prefs, meta: Option<&Meta>) -> Settings {
    let defaults = Settings::default();
    let url_of = |kind: SyncMode| {
        // As the workspace list shows it: user, password, query values and fragment masked.
        meta.filter(|meta| meta.kind == kind)
            .and_then(|meta| meta.url.as_deref())
            .and_then(workspace::shown_url)
    };
    // Each field by name: a field added to either half does not compile until it is placed.
    let Prefs {
        language,
        store_passwords,
        rdp_scaling_mode,
        rdp_window_mode,
        rdp_custom_size,
        rdp_performance_profile,
        os_notifications,
        ssh_console,
        ansible_console,
        rdp_client,
        rdp_h264,
        terminal,
        restore_sessions,
    } = prefs;
    Settings {
        mode: meta.map_or(defaults.mode, |meta| meta.kind.clone()),
        sync_url: url_of(SyncMode::Sync),
        interval_minutes: meta.map_or(defaults.interval_minutes, |meta| meta.interval_minutes),
        language,
        store_passwords,
        rdp_scaling_mode,
        rdp_window_mode,
        rdp_custom_size,
        rdp_performance_profile,
        allow_self_signed_certs: meta.map_or(defaults.allow_self_signed_certs, |meta| {
            meta.allow_self_signed_certs
        }),
        server_url: url_of(SyncMode::Server),
        last_username: meta.and_then(|meta| meta.last_username.clone()),
        os_notifications,
        favorite_connections: meta.map_or_else(Vec::new, |meta| meta.favorite_connections.clone()),
        ssh_console,
        ansible_console,
        rdp_client,
        rdp_h264,
        terminal,
        restore_sessions,
        open_sessions: meta.map_or_else(Vec::new, |meta| meta.open_sessions.clone()),
        snippets: meta.and_then(|meta| meta.snippets.clone()),
        probe_reachability: meta
            .map_or(defaults.probe_reachability, |meta| meta.probe_reachability),
    }
}

/// Why [`save_settings`] refuses a URL: the window of a workspace never changes it.
const URL_KEPT: &str =
    "this workspace keeps its URL; change it in the workspace list while the workspace is closed";

/// Why [`save_settings`] refuses the first URL of a server workspace that holds a device
/// identity.
const IDENTITY_WITHOUT_URL: &str = "this workspace holds a device identity but no URL of its \
     server; reset the device identity before it takes one";

/// `meta` with the fields of the workspace `settings` holds. The kind stays (`mode` is never
/// written), and so does a URL the workspace has: another one would be another installation
/// under the sign-in and device identity of this one. A server URL is the same one when it names
/// the same server ([`workspace::same_server`]), as the sign-in takes it, so the save after a
/// sign-in under another spelling goes through; a sync source is the same one only as it is
/// spelled, another path being another source. Until it has one, it takes the first, checked as
/// the workspace list checks it; the URL field of the other kind has no place in it.
///
/// A server workspace whose keyring holds a device identity (`holds_identity`, asked only then)
/// takes no first URL: the purge revokes the identity at the URL the workspace has, and only
/// the server that issued it may be that one. A registration gives a workspace without a URL
/// the one it went to at once ([`keep_enrolled_url`]).
fn meta_with(
    meta: &Meta,
    settings: &Settings,
    holds_identity: impl FnOnce() -> Result<bool, AppError>,
) -> Result<Meta, AppError> {
    let sent = match meta.kind {
        SyncMode::Server => settings.server_url.as_deref(),
        SyncMode::Sync => settings.sync_url.as_deref(),
        SyncMode::Local => None,
    }
    .map(str::trim)
    .filter(|url| !url.is_empty());
    let same = |kept: &str, url: &str| match meta.kind {
        SyncMode::Server => workspace::same_server(kept, url),
        SyncMode::Sync | SyncMode::Local => kept.trim() == url,
    };
    let url = match (&meta.url, sent) {
        (kept, None) => kept.clone(),
        (None, Some(first)) => {
            match meta.kind {
                SyncMode::Server => validate_server_url_secure(first)?,
                SyncMode::Sync | SyncMode::Local => validate_https_url(first)?,
            }
            if meta.kind == SyncMode::Server && holds_identity()? {
                return Err(AppError::Validation(IDENTITY_WITHOUT_URL.to_string()));
            }
            Some(first.to_string())
        }
        // The webview got the URL masked (`settings_of`) and sends it back so when left alone.
        (Some(kept), Some(url))
            if same(kept, url) || workspace::shown_url(kept).as_deref() == Some(url) =>
        {
            Some(kept.clone())
        }
        (Some(_), Some(_)) => return Err(AppError::Validation(URL_KEPT.to_string())),
    };
    Ok(Meta {
        url,
        interval_minutes: settings.interval_minutes,
        allow_self_signed_certs: settings.allow_self_signed_certs,
        last_username: settings.last_username.clone(),
        favorite_connections: settings.favorite_connections.clone(),
        open_sessions: settings.open_sessions.clone(),
        snippets: settings.snippets.clone(),
        probe_reachability: settings.probe_reachability,
        ..meta.clone()
    })
}

/// The prefs this process last handed the webview ([`load_settings_for_window`]) or took from
/// it: the base against which [`save_settings`] tells which fields the webview changed. Another
/// process of the device may have saved the others since; they stay as it left them. Without a
/// base a save takes every pref.
struct SeenPrefs(Mutex<Option<Prefs>>);

impl SeenPrefs {
    const fn new() -> Self {
        Self(Mutex::new(None))
    }

    fn lock(&self) -> MutexGuard<'_, Option<Prefs>> {
        // A panic under the guard leaves a base that is at worst stale: the next save then
        // writes a field or two the webview did not change, as every save did before R-0431.
        self.0.lock().unwrap_or_else(PoisonError::into_inner)
    }
}

/// The base a read of the settings for the window `label` sets: only the main window saves
/// them (no other capability grants `save_settings`), and the base is one for the process, so
/// a detached window that read the prefs later would make the main window take a change of
/// another process for its own and undo it.
fn base_for<'a>(label: &str, seen: &'a SeenPrefs) -> Option<&'a SeenPrefs> {
    (label == crate::pty::MAIN).then_some(seen)
}

/// The [`SeenPrefs`] of this process.
static SEEN_PREFS: SeenPrefs = SeenPrefs::new();

/// In the app data dir: the lock around every read and write of [`PREFS_FILE`], which every
/// process of the device writes. A file of its own: on Windows a lock can bar every other
/// handle from the bytes it covers.
const PREFS_LOCK: &str = "prefs.lock";

/// Holds [`PREFS_LOCK`] until it drops: shared to read the prefs, exclusive to replace them.
struct PrefsLock(File);

impl PrefsLock {
    fn shared(base: &Path) -> Result<Self, AppError> {
        let file = Self::open(base)?;
        file.lock_shared()?;
        Ok(Self(file))
    }

    fn exclusive(base: &Path) -> Result<Self, AppError> {
        let file = Self::open(base)?;
        file.lock()?;
        Ok(Self(file))
    }

    /// Opened to read and write: `LockFileEx` wants a handle with either.
    fn open(base: &Path) -> io::Result<File> {
        fs::create_dir_all(base)?;
        let mut options = fs::OpenOptions::new();
        options.read(true).write(true).create(true).truncate(false);
        #[cfg(unix)]
        std::os::unix::fs::OpenOptionsExt::mode(&mut options, 0o600);
        options.open(base.join(PREFS_LOCK))
    }
}

impl Drop for PrefsLock {
    fn drop(&mut self) {
        // Windows frees the lock of a closed handle when it gets round to it; the next reader
        // need not wait for that.
        let _ = self.0.unlock();
    }
}

/// In the app data dir: the [`Prefs`] of the device (R-0431).
pub(crate) const PREFS_FILE: &str = "prefs.json";

/// The part of [`Settings`] every workspace on the device shares; the rest belongs to a
/// workspace (`workspace::Meta`).
///
/// `pub(crate)`: a `pub` serde type would have to cross the bridge (`types.parity.test.ts`).
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub(crate) struct Prefs {
    pub language: Option<String>,
    pub store_passwords: bool,
    // The choices read leniently: a later version may know more values (R-2046).
    #[serde(deserialize_with = "crate::models::lenient")]
    pub rdp_scaling_mode: RdpScalingMode,
    #[serde(deserialize_with = "crate::models::lenient")]
    pub rdp_window_mode: RdpWindowMode,
    pub rdp_custom_size: Option<String>,
    #[serde(deserialize_with = "crate::models::lenient")]
    pub rdp_performance_profile: RdpPerformanceProfile,
    pub os_notifications: bool,
    // Absent in a prefs.json of 0.46 and before.
    #[serde(default, deserialize_with = "crate::models::lenient")]
    pub ssh_console: SshConsole,
    // Absent in a prefs.json of 0.48 and before: Ansible then runs where SSH opens.
    #[serde(default, deserialize_with = "crate::models::lenient")]
    pub ansible_console: Option<SshConsole>,
    // Absent in a prefs.json of 0.46 and before.
    #[serde(default, deserialize_with = "crate::models::lenient")]
    pub rdp_client: RdpClient,
    // Absent in a prefs.json of 0.46 and before.
    #[serde(default = "crate::models::default_true")]
    pub rdp_h264: bool,
    #[serde(default)]
    pub terminal: TerminalPrefs,
    // Absent in a prefs.json of 0.46 and before.
    #[serde(default)]
    pub restore_sessions: bool,
}

impl From<&Settings> for Prefs {
    fn from(settings: &Settings) -> Self {
        Self {
            language: settings.language.clone(),
            store_passwords: settings.store_passwords,
            rdp_scaling_mode: settings.rdp_scaling_mode,
            rdp_window_mode: settings.rdp_window_mode,
            rdp_custom_size: settings.rdp_custom_size.clone(),
            rdp_performance_profile: settings.rdp_performance_profile,
            os_notifications: settings.os_notifications,
            ssh_console: settings.ssh_console,
            ansible_console: settings.ansible_console,
            rdp_client: settings.rdp_client,
            rdp_h264: settings.rdp_h264,
            terminal: settings.terminal,
            restore_sessions: settings.restore_sessions,
        }
    }
}

/// What a device without `prefs.json` has.
impl Default for Prefs {
    fn default() -> Self {
        Self::from(&Settings::default())
    }
}

impl Prefs {
    /// `self`, the prefs on disk, with each field that `mine` changed against `seen` taken from
    /// `mine`; with nothing seen, all of `mine`. A field the webview left alone keeps what
    /// another process saved meanwhile.
    fn merged(mut self, seen: Option<&Prefs>, mine: &Prefs) -> Self {
        let Some(seen) = seen else {
            return mine.clone();
        };
        // Each field by name: a field added to Prefs does not compile until it is merged here.
        let Prefs {
            language,
            store_passwords,
            rdp_scaling_mode,
            rdp_window_mode,
            rdp_custom_size,
            rdp_performance_profile,
            os_notifications,
            ssh_console,
            ansible_console,
            rdp_client,
            rdp_h264,
            terminal,
            restore_sessions,
        } = mine;
        take_changed(&mut self.language, &seen.language, language);
        take_changed(
            &mut self.store_passwords,
            &seen.store_passwords,
            store_passwords,
        );
        take_changed(
            &mut self.rdp_scaling_mode,
            &seen.rdp_scaling_mode,
            rdp_scaling_mode,
        );
        take_changed(
            &mut self.rdp_window_mode,
            &seen.rdp_window_mode,
            rdp_window_mode,
        );
        take_changed(
            &mut self.rdp_custom_size,
            &seen.rdp_custom_size,
            rdp_custom_size,
        );
        take_changed(
            &mut self.rdp_performance_profile,
            &seen.rdp_performance_profile,
            rdp_performance_profile,
        );
        take_changed(
            &mut self.os_notifications,
            &seen.os_notifications,
            os_notifications,
        );
        take_changed(&mut self.ssh_console, &seen.ssh_console, ssh_console);
        take_changed(
            &mut self.ansible_console,
            &seen.ansible_console,
            ansible_console,
        );
        take_changed(&mut self.rdp_client, &seen.rdp_client, rdp_client);
        take_changed(&mut self.rdp_h264, &seen.rdp_h264, rdp_h264);
        // As a whole: two windows changing different options at once, the last one wins.
        take_changed(&mut self.terminal, &seen.terminal, terminal);
        take_changed(
            &mut self.restore_sessions,
            &seen.restore_sessions,
            restore_sessions,
        );
        self
    }
}

/// `mine` into `on_disk`, if it is not what was `seen`.
fn take_changed<T: PartialEq + Clone>(on_disk: &mut T, seen: &T, mine: &T) {
    if mine != seen {
        on_disk.clone_from(mine);
    }
}

/// Writes the exported browser PKCS12 (.p12) to `path`, where the user saved it in the save
/// dialog, and returns that path. The blob holds a private key: on Unix the file is 0600 before
/// the first byte goes in, a file it replaces included, though the blob is password-encrypted.
pub fn write_browser_p12(path: &Path, der: &[u8]) -> Result<String, AppError> {
    ensure_parent(path)?;
    let mut options = fs::OpenOptions::new();
    options.write(true).create(true).truncate(true);
    #[cfg(unix)]
    std::os::unix::fs::OpenOptionsExt::mode(&mut options, 0o600);
    let mut file = options.open(path)?;
    // The mode above applies to a new file only; one the user replaces keeps its own.
    #[cfg(unix)]
    file.set_permissions(std::os::unix::fs::PermissionsExt::from_mode(0o600))?;
    #[cfg(not(unix))]
    harden_permissions(path);
    file.write_all(der)?;
    file.sync_all()?;
    Ok(path.to_string_lossy().to_string())
}

/// Writes a CSV export (the monitoring history, the connections) to `path`, where the user saved
/// it in the save dialog, and returns that path. Only a `.csv` file is written: the dialog
/// takes any name.
pub fn write_export_csv(path: &Path, content: &str) -> Result<String, AppError> {
    let is_csv = path
        .extension()
        .is_some_and(|ext| ext.eq_ignore_ascii_case("csv"));
    if !is_csv {
        return Err(AppError::Validation(
            "export file must end in .csv".to_string(),
        ));
    }
    ensure_parent(path)?;
    fs::write(path, content)?;
    Ok(path.to_string_lossy().to_string())
}

#[cfg(test)]
mod export_csv_tests {
    #[cfg(unix)]
    use super::write_browser_p12;
    use super::write_export_csv;

    fn scratch(name: &str) -> std::path::PathBuf {
        std::env::temp_dir().join(format!("ah-export-csv-{name}-{}", std::process::id()))
    }

    #[test]
    fn writes_the_csv_and_creates_the_parent() {
        let dir = scratch("write");
        let dest = dir.join("sub").join("history.CSV");
        let written = write_export_csv(&dest, "time,cpu\n1,2\n").unwrap();
        assert_eq!(written, dest.to_string_lossy());
        assert_eq!(std::fs::read_to_string(&dest).unwrap(), "time,cpu\n1,2\n");
        std::fs::remove_dir_all(&dir).unwrap();
    }

    #[cfg(unix)]
    #[test]
    fn the_p12_is_only_the_owners_also_where_it_replaces_a_file() {
        use std::os::unix::fs::PermissionsExt;
        let dir = scratch("p12");
        let fresh = dir.join("new.p12");
        let replaced = dir.join("old.p12");
        std::fs::create_dir_all(&dir).unwrap();
        std::fs::write(&replaced, "an older export").unwrap();
        std::fs::set_permissions(&replaced, std::fs::Permissions::from_mode(0o644)).unwrap();

        for dest in [&fresh, &replaced] {
            let written = write_browser_p12(dest, b"pkcs12").unwrap();
            assert_eq!(written, dest.to_string_lossy());
            assert_eq!(std::fs::read(dest).unwrap(), b"pkcs12");
            let mode = std::fs::metadata(dest).unwrap().permissions().mode() & 0o777;
            assert_eq!(mode, 0o600, "{}", dest.display());
        }
        std::fs::remove_dir_all(&dir).unwrap();
    }

    #[test]
    fn refuses_a_path_without_the_csv_extension() {
        let dir = scratch("refuse");
        for name in ["history.txt", "history", "history.csv.sh", ".bashrc"] {
            let dest = dir.join(name);
            let err = write_export_csv(&dest, "x").unwrap_err();
            assert!(
                matches!(err, crate::error::AppError::Validation(_)),
                "{name}: {err:?}"
            );
            assert!(!dest.exists(), "{name} was written");
        }
        assert!(!dir.exists());
    }
}

#[cfg(unix)]
pub fn harden_permissions(path: &Path) {
    use std::os::unix::fs::PermissionsExt;
    if let Ok(metadata) = fs::metadata(path) {
        let mut permissions = metadata.permissions();
        permissions.set_mode(0o600);
        let _ = fs::set_permissions(path, permissions);
    }
}

#[cfg(target_os = "windows")]
pub fn harden_permissions(path: &Path) {
    use std::process::Command;
    if let Ok(user) = std::env::var("USERNAME") {
        let path_str = path.to_string_lossy();
        // A silent failure here would leave the .p12 with inherited ACLs (broader
        // than the owner) — log it so it does not stay invisible. The blob is also
        // password-encrypted, so this stays best-effort, not fatal.
        let mut command = Command::new("icacls");
        command
            .args([
                path_str.as_ref(),
                "/inheritance:r",
                "/grant:r",
                &format!("{user}:F"),
            ])
            .stdout(std::process::Stdio::null())
            .stderr(std::process::Stdio::null());
        // CREATE_NO_WINDOW: the desktop has no console, so icacls would open one of its own.
        std::os::windows::process::CommandExt::creation_flags(&mut command, 0x0800_0000);
        match command.status() {
            Ok(status) if !status.success() => {
                log::warn!("icacls konnte {path_str} nicht haerten: Status {status}");
            }
            Err(e) => {
                log::warn!("icacls fuer {path_str} nicht ausfuehrbar: {e}");
            }
            Ok(_) => {}
        }
    }
}

#[cfg(not(any(unix, target_os = "windows")))]
pub fn harden_permissions(_path: &Path) {}

#[cfg(test)]
mod tests {
    use super::{connections_file_name, read_json_or_default, write_json_pretty};
    use crate::models::SyncMode;

    #[test]
    fn write_json_pretty_round_trips_without_orphan_temp() {
        // 4.30: the write must round-trip, leave no .tmp orphan behind, and (Unix) land a 0600
        // target — the atomic temp+rename path.
        // Per-process dir so two concurrent `cargo test` runs don't share it and the teardown
        // can't delete the other run's data.
        let dir =
            std::env::temp_dir().join(format!("ah-write-json-pretty-test-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let path = dir.join("settings.json");
        write_json_pretty(&path, &serde_json::json!({"a": 1})).unwrap();

        assert!(path.exists());
        assert!(
            !path.with_extension("json.tmp").exists(),
            "no orphan temp file"
        );
        let v: serde_json::Value = read_json_or_default(&path).unwrap();
        assert_eq!(v["a"], 1);
        // Overwrite an existing file — still round-trips, still no orphan.
        write_json_pretty(&path, &serde_json::json!({"a": 2})).unwrap();
        let v: serde_json::Value = read_json_or_default(&path).unwrap();
        assert_eq!(v["a"], 2);
        assert!(!path.with_extension("json.tmp").exists());
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            let mode = std::fs::metadata(&path).unwrap().permissions().mode() & 0o777;
            assert_eq!(mode, 0o600, "target hardened to 0600");
        }
        std::fs::remove_dir_all(&dir).ok();
    }

    #[test]
    fn local_mode_has_its_own_connections_file() {
        let local = connections_file_name(&SyncMode::Local);
        // The split's invariant: local mode must NOT share a file with the
        // server/sync cache, or a fetch/sync would overwrite the local store.
        assert_eq!(local, "connections.local.json");
        assert_eq!(connections_file_name(&SyncMode::Server), "connections.json");
        assert_eq!(connections_file_name(&SyncMode::Sync), "connections.json");
        assert_ne!(local, connections_file_name(&SyncMode::Server));
        assert_ne!(local, connections_file_name(&SyncMode::Sync));
    }
}

#[cfg(test)]
mod migration_tests {
    use super::{migrate_between, read_json_or_default};
    use crate::models::SyncMode;

    fn scratch(tag: &str) -> std::path::PathBuf {
        let dir = std::env::temp_dir().join(format!("ah-{tag}-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        dir
    }

    #[test]
    fn migration_never_overwrites_an_existing_local_store() {
        let dir = scratch("mig-overwrite");
        let (legacy, local) = (
            dir.join("connections.json"),
            dir.join("connections.local.json"),
        );
        std::fs::write(&legacy, "[]").unwrap();
        std::fs::write(&local, r#"[{"id":"keep"}]"#).unwrap();

        migrate_between(&legacy, &local, &SyncMode::Local).unwrap();

        // The existing local store must be untouched — the guard exists to prevent data loss.
        assert_eq!(
            std::fs::read_to_string(&local).unwrap(),
            r#"[{"id":"keep"}]"#
        );
        std::fs::remove_dir_all(&dir).ok();
    }

    #[test]
    fn migration_copies_legacy_when_local_absent() {
        let dir = scratch("mig-copy");
        let (legacy, local) = (
            dir.join("connections.json"),
            dir.join("connections.local.json"),
        );
        std::fs::write(&legacy, r#"[{"id":"old"}]"#).unwrap();

        migrate_between(&legacy, &local, &SyncMode::Local).unwrap();

        assert_eq!(
            std::fs::read_to_string(&local).unwrap(),
            r#"[{"id":"old"}]"#
        );
        std::fs::remove_dir_all(&dir).ok();
    }

    #[test]
    fn migration_skipped_when_not_local_mode() {
        let dir = scratch("mig-mode");
        let (legacy, local) = (
            dir.join("connections.json"),
            dir.join("connections.local.json"),
        );
        std::fs::write(&legacy, "[]").unwrap();

        migrate_between(&legacy, &local, &SyncMode::Server).unwrap();

        assert!(!local.exists(), "non-Local mode must not migrate");
        std::fs::remove_dir_all(&dir).ok();
    }

    #[test]
    fn migration_skipped_without_legacy_source() {
        let dir = scratch("mig-nolegacy");
        let (legacy, local) = (
            dir.join("connections.json"),
            dir.join("connections.local.json"),
        );

        migrate_between(&legacy, &local, &SyncMode::Local).unwrap();

        assert!(!local.exists(), "no legacy source -> nothing to migrate");
        std::fs::remove_dir_all(&dir).ok();
    }

    #[test]
    fn read_json_or_default_handles_missing_valid_and_corrupt() {
        let dir = scratch("readjson");

        // Missing -> default.
        let missing: Vec<i32> = read_json_or_default(&dir.join("missing.json")).unwrap();
        assert_eq!(missing, Vec::<i32>::new());

        // Valid -> parsed.
        let valid_path = dir.join("valid.json");
        std::fs::write(&valid_path, "[1,2,3]").unwrap();
        let valid: Vec<i32> = read_json_or_default(&valid_path).unwrap();
        assert_eq!(valid, vec![1, 2, 3]);

        // Corrupt -> Err, so the caller surfaces the error instead of a silent default.
        let corrupt_path = dir.join("corrupt.json");
        std::fs::write(&corrupt_path, "{not json").unwrap();
        let corrupt: Result<Vec<i32>, _> = read_json_or_default(&corrupt_path);
        assert!(corrupt.is_err(), "corrupt JSON must be an error");

        std::fs::remove_dir_all(&dir).ok();
    }
}

#[cfg(test)]
mod settings_tests {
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
        Connection, RdpClient, RdpScalingMode, RdpWindowMode, Settings, Snippet, SshConsole,
        SyncMode, TerminalCursor, TerminalPrefs, TerminalTheme,
    };
    use crate::workspace::{self, Meta, Workspace, PALETTE};

    /// A directory of its own for one test case under the system temp dir, gone with the guard.
    struct Scratch(PathBuf);

    impl Scratch {
        fn new(case: &str) -> Self {
            let dir =
                std::env::temp_dir().join(format!("ah-storage-{case}-{}", std::process::id()));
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
        let reading = {
            let ctx = ctx.clone();
            thread::spawn(move || load_settings_in(&ctx, None).map(|_| ()))
        };
        let saving = {
            let changed = Settings {
                language: Some("en".to_string()),
                ..Settings::default()
            };
            thread::spawn(move || save_settings_in(&ctx, &SeenPrefs::new(), &changed))
        };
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
}
