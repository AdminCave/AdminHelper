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
mod export_csv_tests;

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
mod tests;

#[cfg(test)]
mod migration_tests;

#[cfg(test)]
mod settings_tests;
