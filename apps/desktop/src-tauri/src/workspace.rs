// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//! The workspace of this process (R-0431): how the process was started (launcher, workspace,
//! purge), the id it was started with, and what follows from the workspace — its data dir,
//! keyring prefix, log and window names. A process serves one workspace for its whole life;
//! the launcher serves none. Also the lock that keeps a workspace in one process and the two
//! files that say which workspaces exist (`workspaces.json`) and what each one is
//! (`workspace.json`), what the start of a process comes to ([`startup`]), which process a
//! command is for ([`check_side`]), which server its window means ([`own_url`]), and where a
//! workspace signs in ([`sign_in_url`], [`check_sign_in_once`]).

use std::ffi::OsString;
use std::fmt;
use std::fs::{self, File};
use std::io;
use std::path::{Path, PathBuf};
use std::thread;
use std::time::{Duration, Instant};

use serde::de::DeserializeOwned;
use serde::{Deserialize, Serialize};
use url::{Origin, Url};

use crate::context::AppContext;
use crate::error::AppError;
use crate::models::{Snippet, SyncMode, WorkspaceContext, WorkspaceInfo};
use crate::storage::{write_json_atomic, write_json_keeping};

/// Every character an id may hold (`^[a-z0-9-]{1,32}$`), spelled out rather than as ranges, so
/// no reader has to wonder whether a locale widens them.
const ID_CHARS: &[u8] = b"abcdefghijklmnopqrstuvwxyz0123456789-";
const ID_MAX_LEN: usize = 32;

const USAGE: &str = "usage: adminhelper [--workspace <id> [--purge]]";

/// Exit code of a process whose start failed: the migration, or a file or the lock of its
/// workspace.
pub const EXIT_FAILED: i32 = 1;
/// Exit code of a start for a workspace there is none of, or with arguments that name none.
pub const EXIT_UNKNOWN: i32 = 2;
/// Exit code of a start for a workspace another process holds.
pub const EXIT_TAKEN: i32 = 3;

/// Title of the launcher window; a workspace window puts its name in front.
pub const LAUNCHER_TITLE: &str = "AdminHelper";

/// Log file name (without extension) of the launcher; a workspace process appends `-<id>`.
const LAUNCHER_LOG_NAME: &str = "adminhelper";

/// How long [`acquire`] keeps trying. The picker probes the lock of every workspace it lists
/// ([`is_open`]); a process that starts during a probe must not give up on it.
const ACQUIRE_TIMEOUT: Duration = Duration::from_secs(2);
const ACQUIRE_RETRY: Duration = Duration::from_millis(50);

/// In the app data dir: which workspaces exist ([`Registry`]).
pub(crate) const REGISTRY_FILE: &str = "workspaces.json";
/// In the data dir of a workspace: what it is ([`Meta`]).
pub(crate) const META_FILE: &str = "workspace.json";

/// The colours a workspace can take, as CSS hex: mid tones that read on the dark and the light
/// theme alike. The UI keeps the same list.
pub const PALETTE: &[&str] = &[
    "#3b82f6", // blue
    "#22c55e", // green
    "#f59e0b", // amber
    "#ef4444", // red
    "#8b5cf6", // violet
    "#ec4899", // pink
    "#06b6d4", // cyan
    "#64748b", // slate
];

/// A workspace id that passed [`WorkspaceId::parse`], so it is safe as a path segment and inside
/// a keyring key. Read from a file, it passes the same check.
///
/// `pub(crate)`: a `pub` serde type would have to cross the bridge (`types.parity.test.ts`).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(try_from = "String", into = "String")]
pub(crate) struct WorkspaceId(String);

impl WorkspaceId {
    pub fn parse(id: &str) -> Result<Self, AppError> {
        if (1..=ID_MAX_LEN).contains(&id.len()) && id.bytes().all(|b| ID_CHARS.contains(&b)) {
            Ok(Self(id.to_string()))
        } else {
            Err(AppError::Validation(format!(
                "invalid workspace id {id:?}: 1 to {ID_MAX_LEN} characters of a-z, 0-9 and -"
            )))
        }
    }
}

impl fmt::Display for WorkspaceId {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(&self.0)
    }
}

impl TryFrom<String> for WorkspaceId {
    type Error = AppError;

    fn try_from(id: String) -> Result<Self, AppError> {
        Self::parse(&id)
    }
}

impl From<WorkspaceId> for String {
    fn from(id: WorkspaceId) -> Self {
        id.0
    }
}

fn workspace_log_name(id: &WorkspaceId) -> String {
    format!("{LAUNCHER_LOG_NAME}-{id}")
}

/// How this process was started.
#[derive(Debug, PartialEq, Eq)]
pub enum Mode {
    /// `adminhelper`: the picker, no workspace.
    Launcher,
    /// `adminhelper --workspace <id>`: the window of one workspace.
    Workspace(WorkspaceId),
    /// `adminhelper --workspace <id> --purge`: deletes the workspace without a window; only the
    /// launcher starts it.
    Purge(WorkspaceId),
}

impl Mode {
    /// The mode from the arguments after the program name. Anything but the two flags is an
    /// error with the usage line, so a mistyped start never opens the launcher instead.
    pub fn from_args(args: impl IntoIterator<Item = OsString>) -> Result<Self, AppError> {
        let mut id = None;
        let mut purge = false;
        let mut args = args.into_iter();
        while let Some(arg) = args.next() {
            match arg.to_str() {
                Some("--workspace") if id.is_none() => {
                    let value = args
                        .next()
                        .ok_or_else(|| usage_error("--workspace needs an id"))?;
                    let parsed = value
                        .to_str()
                        .ok_or_else(|| format!("invalid workspace id {value:?}"))
                        .and_then(|value| WorkspaceId::parse(value).map_err(|e| e.to_string()));
                    id = Some(parsed.map_err(|reason| usage_error(&reason))?);
                }
                Some("--purge") if !purge => purge = true,
                _ => return Err(usage_error(&format!("unexpected argument {arg:?}"))),
            }
        }
        match (id, purge) {
            (None, false) => Ok(Mode::Launcher),
            (Some(id), false) => Ok(Mode::Workspace(id)),
            (Some(id), true) => Ok(Mode::Purge(id)),
            (None, true) => Err(usage_error("--purge needs --workspace <id>")),
        }
    }

    /// Log file name (without extension) of a process in this mode. The purge child writes the
    /// log of its workspace: one log file never has two writing processes, as the workspace
    /// lock keeps each id in one process.
    pub fn log_name(&self) -> String {
        match self {
            Mode::Launcher => LAUNCHER_LOG_NAME.to_string(),
            Mode::Workspace(id) | Mode::Purge(id) => workspace_log_name(id),
        }
    }
}

fn usage_error(reason: &str) -> AppError {
    AppError::Validation(format!("{reason}; {USAGE}"))
}

/// The workspace a process serves.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Workspace {
    pub id: WorkspaceId,
    pub name: String,
    /// Keyring keys without a prefix, as before workspaces existed: every migrated workspace.
    pub legacy_keys: bool,
}

/// `<base>/workspaces`, `base` being the app data dir: the data dirs of all workspaces.
pub(crate) fn workspaces_dir(base: &Path) -> PathBuf {
    base.join("workspaces")
}

impl Workspace {
    /// `<base>/workspaces/<id>`, `base` being the app data dir.
    pub fn data_dir(&self, base: &Path) -> PathBuf {
        workspaces_dir(base).join(&self.id.0)
    }

    /// Runtime files of the tunnel, present only while it runs.
    pub fn run_dir(&self, base: &Path) -> PathBuf {
        self.data_dir(base).join("run")
    }

    /// The lock that keeps the workspace in one process.
    pub fn lock_path(&self, base: &Path) -> PathBuf {
        self.data_dir(base).join("instance.lock")
    }

    /// Put in front of every keyring key of the workspace. The `|` ends the id, so no key of one
    /// workspace starts with the prefix of another.
    pub fn keyring_prefix(&self) -> String {
        if self.legacy_keys {
            String::new()
        } else if cfg!(windows) {
            // A Windows credential has no service field: its target name is the whole key, in
            // one namespace with every other program of the user, so the app's name goes first.
            format!("{}/ws:{}|", crate::keyring_store::SERVICE, self.id)
        } else {
            format!("ws:{}|", self.id)
        }
    }

    pub fn log_name(&self) -> String {
        workspace_log_name(&self.id)
    }

    pub fn window_title(&self) -> String {
        format!("{} — {LAUNCHER_TITLE}", self.name)
    }
}

/// Keeps a workspace in this process until it drops. The lock sits on a file of its own, never
/// on a data file: on Windows it is `LockFileEx`, which can be mandatory and would bar every
/// other handle, the holder's own included, from the locked bytes.
#[derive(Debug)]
pub struct InstanceLock {
    file: File,
}

impl Drop for InstanceLock {
    fn drop(&mut self) {
        // Windows frees the lock of a closed handle when it gets round to it; the picker's next
        // probe and the next start need not wait for that.
        let _ = self.file.unlock();
    }
}

/// Takes the lock at `path` ([`Workspace::lock_path`]), trying for up to [`ACQUIRE_TIMEOUT`];
/// `None` if another holder keeps it that long. The directory must exist: a lock never brings
/// back a workspace whose directory is gone.
pub fn acquire(path: &Path) -> Result<Option<InstanceLock>, AppError> {
    acquire_within(path, ACQUIRE_TIMEOUT)
}

fn acquire_within(path: &Path, timeout: Duration) -> Result<Option<InstanceLock>, AppError> {
    let file = open_lock_file(path, true)?;
    let deadline = Instant::now() + timeout;
    loop {
        match file.try_lock() {
            Ok(()) => return Ok(Some(InstanceLock { file })),
            Err(fs::TryLockError::WouldBlock) if Instant::now() < deadline => {
                thread::sleep(ACQUIRE_RETRY)
            }
            Err(fs::TryLockError::WouldBlock) => return Ok(None),
            Err(fs::TryLockError::Error(e)) => return Err(e.into()),
        }
    }
}

/// Whether a process holds the lock at `path` right now. The probe takes the lock if it can and
/// gives it back at once; a workspace that never ran has no lock file, and the probe makes none.
pub fn is_open(path: &Path) -> Result<bool, AppError> {
    let file = match open_lock_file(path, false) {
        Ok(file) => file,
        Err(e) if e.kind() == io::ErrorKind::NotFound => return Ok(false),
        Err(e) => return Err(e.into()),
    };
    match file.try_lock() {
        Ok(()) => {
            // Given back at once, not when Windows gets round to the closed handle: a start
            // right after the probe must find the lock free.
            let _ = file.unlock();
            Ok(false)
        }
        Err(fs::TryLockError::WouldBlock) => Ok(true),
        Err(fs::TryLockError::Error(e)) => Err(e.into()),
    }
}

/// Opens the lock file to read and write (`LockFileEx` wants a handle with either), created 0600
/// on Unix; on Windows the user's ACLs of the app data dir apply.
fn open_lock_file(path: &Path, create: bool) -> io::Result<File> {
    let mut options = fs::OpenOptions::new();
    options
        .read(true)
        .write(true)
        .create(create)
        .truncate(false);
    #[cfg(unix)]
    std::os::unix::fs::OpenOptionsExt::mode(&mut options, 0o600);
    options.open(path)
}

/// The JSON in `path`; `None` if there is no such file. A file that does not parse is an error,
/// never a default: whoever reads it would act on an empty list.
fn read_json<T: DeserializeOwned>(path: &Path) -> Result<Option<T>, AppError> {
    match fs::read(path) {
        Ok(bytes) => Ok(Some(serde_json::from_slice(&bytes)?)),
        Err(e) if e.kind() == io::ErrorKind::NotFound => Ok(None),
        Err(e) => Err(e.into()),
    }
}

/// `workspaces.json` in the app data dir: which workspaces exist, which one the picker selects
/// first, and whether the picker still owes the notes on the migration. Written by the migration
/// and the launcher; its arrival ends the migration.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub(crate) struct Registry {
    pub workspaces: Vec<RegistryEntry>,
    pub last_used: Option<WorkspaceId>,
    pub migrated_notice: bool,
    /// The name (no path) the migration set an unreadable `settings.json` aside under, while the
    /// picker still owes the note on it.
    pub unreadable_settings: Option<String>,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub(crate) struct RegistryEntry {
    pub id: WorkspaceId,
}

impl Registry {
    /// The registry in the app data dir `base`; `None` while there is none (before the
    /// migration).
    pub fn load(base: &Path) -> Result<Option<Self>, AppError> {
        read_json(&base.join(REGISTRY_FILE))
    }

    /// At once on every platform: launchers and starting workspace processes read it while
    /// another process writes it, and a torn one would not load.
    pub fn store(&self, base: &Path) -> Result<(), AppError> {
        write_json_atomic(&base.join(REGISTRY_FILE), self)
    }
}

/// `workspace.json` in the data dir of a workspace: what it is and the settings it keeps for
/// itself. Written only by the holder of its lock, or by whoever builds it in a directory no
/// workspace uses yet.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub(crate) struct Meta {
    /// Fixed for the life of the workspace; it replaces the mode switch.
    pub kind: SyncMode,
    pub name: String,
    /// One of [`PALETTE`].
    pub color: String,
    /// The server of a server workspace, the source of a sync workspace; none for local.
    pub url: Option<String>,
    pub interval_minutes: u32,
    pub allow_self_signed_certs: bool,
    pub last_username: Option<String>,
    /// Keyring keys without a prefix ([`Workspace::keyring_prefix`]).
    pub legacy_keys: bool,
    /// Ids of the starred connections (R-1065); a meta written before has none.
    #[serde(default)]
    pub favorite_connections: Vec<String>,
    /// Ids of the connections whose SSH tabs were open (R-1070); a meta written before has none.
    #[serde(default)]
    pub open_sessions: Vec<String>,
    /// The snippets of the terminal (R-1071); `None` until the workspace changes them.
    #[serde(default)]
    pub snippets: Option<Vec<Snippet>>,
    /// Whether the connection list probes its hosts (R-1710); a meta written before probes.
    #[serde(default = "crate::models::default_true")]
    pub probe_reachability: bool,
}

impl Meta {
    /// The meta in `dir`, the data dir of a workspace. A workspace without one is broken: an
    /// error, like a file that does not parse.
    pub fn load(dir: &Path) -> Result<Self, AppError> {
        read_json(&dir.join(META_FILE))?.ok_or_else(|| {
            AppError::Io(io::Error::new(
                io::ErrorKind::NotFound,
                format!("no {META_FILE} in {}", dir.display()),
            ))
        })
    }

    /// At once on every platform: the launcher lists it while the workspace saves its settings.
    pub fn store(&self, dir: &Path) -> Result<(), AppError> {
        write_json_keeping(&dir.join(META_FILE), self)
    }

    /// The workspace `id` this describes, as the picker lists it and its window knows itself;
    /// `open` whether a process holds its lock.
    pub fn info(self, id: WorkspaceId, open: bool) -> WorkspaceInfo {
        WorkspaceInfo {
            url: self.url.as_deref().and_then(shown_url),
            host: self.url.as_deref().and_then(host_of),
            id,
            name: self.name,
            color: self.color,
            kind: self.kind,
            open,
        }
    }
}

fn host_of(url: &str) -> Option<String> {
    Url::parse(url).ok()?.host_str().map(String::from)
}

/// `url` as the webview gets it: a user and a password masked as one (`***@`), each value of its
/// query and its fragment masked (`?token=***`, `#***`; the keys of the query stay), in the
/// parser's spelling; a URL with nothing to mask as kept. A part of the query without a value
/// may be a token itself and is masked whole (`?***`). None for a URL that does not parse: where
/// the parser finds no URL, it finds nothing to mask either, and the webview would get it all.
/// What it gives comes out of it again unchanged, so `launcher::edit` can tell a URL the webview
/// sends back as it got it.
pub(crate) fn shown_url(url: &str) -> Option<String> {
    let mut parsed = Url::parse(url).ok()?;
    let user = !parsed.username().is_empty() || parsed.password().is_some();
    let pairs: Vec<(String, String)> = parsed.query_pairs().into_owned().collect();
    let fragment = parsed
        .fragment()
        .is_some_and(|fragment| !fragment.is_empty());
    if !user && pairs.is_empty() && !fragment {
        return Some(url.to_string());
    }
    if user {
        parsed.set_username("***").ok()?;
        parsed.set_password(None).ok()?;
    }
    if !pairs.is_empty() {
        let mut query = parsed.query_pairs_mut();
        query.clear();
        for (key, value) in &pairs {
            if value.is_empty() {
                query.append_key_only("***");
            } else {
                query.append_pair(key, "***");
            }
        }
    }
    if fragment {
        parsed.set_fragment(Some("***"));
    }
    Some(parsed.into())
}

/// The origin of the server of a server workspace: scheme, host and port, the default port
/// filled in, so two URLs of one installation compare equal. None for a workspace without a
/// server, which never has an identity.
pub(crate) fn server_origin(meta: &Meta) -> Option<Origin> {
    if meta.kind != SyncMode::Server {
        return None;
    }
    Some(Url::parse(meta.url.as_deref()?).ok()?.origin())
}

/// What went wrong with a file, and where, but nothing from inside it: serde quotes the values
/// it rejects.
pub(crate) fn failure(e: &AppError) -> String {
    match e {
        AppError::Json(e) => format!(
            "{:?} error at line {}, column {}",
            e.classify(),
            e.line(),
            e.column()
        ),
        AppError::Io(e) => format!("{:?}", e.kind()),
        _ => "error".to_string(),
    }
}

/// [`Meta::load`] of the workspace `id` from its data dir `dir`, with an error the webview may
/// show: the file and where it breaks, never a value from it ([`failure`]).
pub(crate) fn load_meta(id: &WorkspaceId, dir: &Path) -> Result<Meta, AppError> {
    Meta::load(dir).map_err(|e| {
        AppError::Validation(format!(
            "the {META_FILE} of the workspace {id} does not load ({})",
            failure(&e)
        ))
    })
}

/// A workspace whose lock this process holds, for as long as this lives. Only [`startup`] makes
/// one, after the lock: no process serves a workspace ([`AppContext::new`]) it does not hold.
/// The one exception has no lock to take: the purge of a workspace whose directory is gone.
#[derive(Debug)]
pub struct Held {
    pub workspace: Workspace,
    /// None only for that purge: no process starts a workspace without its directory, and there
    /// is no data dir to keep to oneself.
    lock: Option<InstanceLock>,
}

#[cfg(test)]
impl Held {
    /// `workspace` for a test in which no other process opens it.
    pub fn without_lock(workspace: Workspace) -> Self {
        Self {
            workspace,
            lock: None,
        }
    }
}

/// What the start of a process comes to ([`startup`]).
#[derive(Debug)]
pub enum Plan {
    /// The picker.
    Launcher,
    /// The window of the workspace held.
    Workspace(Held),
    /// The purge of the workspace held, without a window, with its `workspace.json`; none if
    /// that does not load or the directory is gone, and the purge goes by the id alone.
    Purge(Held, Option<Meta>),
    /// No start: the process says `line` and ends with `code`.
    Exit { code: i32, line: String },
}

impl Plan {
    /// The log file (without extension) the process of this plan writes; none for a process
    /// that does not start, whose line goes to stderr alone. Until it holds a workspace, the log
    /// of that workspace may be another process's, and the log plugin rotates the file it opens;
    /// so the purge of a workspace without a directory, which holds no lock, writes none either.
    /// The launcher's log is its own whatever its plan: the single-instance plugin lets one
    /// launcher run, so it opens that log before its start.
    pub fn log_name(&self) -> Option<String> {
        match self {
            Plan::Launcher => Some(Mode::Launcher.log_name()),
            Plan::Workspace(held) | Plan::Purge(held, _) => {
                held.lock.is_some().then(|| held.workspace.log_name())
            }
            Plan::Exit { .. } => None,
        }
    }
}

/// What the start of a process in `mode` comes to, in the app data dir `base`. First the data
/// from before workspaces moves into them ([`crate::migration::migrate`]); if that fails, no
/// process starts, as a launcher would later make a registry that keeps the old data out for
/// good. A workspace process then needs its workspace in the registry, with its directory, and
/// its lock, which `lock` takes ([`acquire`] at a real start); only once it holds the lock does
/// it read the workspace. A purge needs the workspace in the registry alone: it goes by the id
/// when the directory is gone or the `workspace.json` does not load, so a broken workspace can
/// still be deleted.
pub fn startup(
    mode: Mode,
    base: &Path,
    lock: impl FnOnce(&Path) -> Result<Option<InstanceLock>, AppError>,
) -> Plan {
    let exit = |code, line| Plan::Exit { code, line };
    if let Err(e) = crate::migration::migrate(base) {
        // Its errors name the file and where it breaks, never a value from it.
        return exit(
            EXIT_FAILED,
            format!("the data was not moved into workspaces: {e}"),
        );
    }
    let (id, purge) = match mode {
        Mode::Launcher => return Plan::Launcher,
        Mode::Workspace(id) => (id, false),
        Mode::Purge(id) => (id, true),
    };
    let registry = match Registry::load(base) {
        Ok(registry) => registry,
        Err(e) => {
            return exit(
                EXIT_FAILED,
                format!("{REGISTRY_FILE} does not load ({})", failure(&e)),
            )
        }
    };
    // Its paths hang on the id alone, and so does what a purge knows of it without its
    // workspace.json: the workspaces the migration made keep their keys without a prefix.
    let paths = Workspace {
        id: id.clone(),
        name: String::new(),
        legacy_keys: crate::migration::is_migration_id(&id),
    };
    let dir = paths.data_dir(base);
    let listed = registry.is_some_and(|registry| registry.workspaces.iter().any(|e| e.id == id));
    match dir.try_exists() {
        Ok(true) if listed => {}
        // A purge that removed the directory and did not reach the registry. Nothing to lock:
        // a start never brings back the directory of a workspace.
        Ok(false) if listed && purge => {
            let held = Held {
                workspace: paths,
                lock: None,
            };
            return Plan::Purge(held, None);
        }
        Ok(_) => return exit(EXIT_UNKNOWN, format!("there is no workspace {id}")),
        Err(e) => {
            return exit(
                EXIT_FAILED,
                format!(
                    "the directory of the workspace {id} is out of reach ({:?})",
                    e.kind()
                ),
            )
        }
    }
    let lock = match lock(&paths.lock_path(base)) {
        Ok(Some(lock)) => lock,
        Ok(None) => {
            return exit(
                EXIT_TAKEN,
                format!("the workspace {id} is open in another process"),
            )
        }
        Err(e) => {
            return exit(
                EXIT_FAILED,
                format!(
                    "the lock of the workspace {id} was not taken ({})",
                    failure(&e)
                ),
            )
        }
    };
    let meta = match Meta::load(&dir) {
        Ok(meta) => meta,
        // The purge goes by the id, its keyring prefix too ([`Workspace::keyring_prefix`]).
        Err(_) if purge => {
            let held = Held {
                workspace: paths,
                lock: Some(lock),
            };
            return Plan::Purge(held, None);
        }
        Err(e) => {
            return exit(
                EXIT_FAILED,
                format!(
                    "the {META_FILE} of the workspace {id} does not load ({})",
                    failure(&e)
                ),
            )
        }
    };
    let held = Held {
        workspace: Workspace {
            id,
            name: meta.name.clone(),
            legacy_keys: meta.legacy_keys,
        },
        lock: Some(lock),
    };
    if purge {
        Plan::Purge(held, Some(meta))
    } else {
        Plan::Workspace(held)
    }
}

/// What the webview learns of its process: the launcher, or the workspace this process serves,
/// open as this process holds it.
pub fn context(ctx: &AppContext) -> Result<WorkspaceContext, AppError> {
    let Ok(ws) = ctx.workspace() else {
        return Ok(WorkspaceContext {
            launcher: true,
            workspace: None,
        });
    };
    let meta = load_meta(&ws.id, &ws.data_dir(ctx.base()))?;
    Ok(WorkspaceContext {
        launcher: false,
        workspace: Some(meta.info(ws.id.clone(), true)),
    })
}

/// The process a command is for.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Side {
    /// The picker: it lists, makes, edits, opens and deletes workspaces.
    Launcher,
    /// The window of one workspace.
    Workspace,
}

/// Whether a command for `side` runs in a process whose workspace is `current`, none in the
/// launcher. Every process has every command; this keeps the launcher out of a workspace, and
/// a workspace from managing the others.
pub fn check_side(side: Side, current: Option<&Workspace>) -> Result<(), AppError> {
    match (side, current) {
        (Side::Launcher, None) | (Side::Workspace, Some(_)) => Ok(()),
        (Side::Launcher, Some(ws)) => Err(AppError::Validation(format!(
            "only the launcher does this, not the process of the workspace {}",
            ws.id
        ))),
        (Side::Workspace, None) => Err(AppError::Validation(
            "only the process of a workspace does this, not the launcher".to_string(),
        )),
    }
}

/// Whether the URLs `a` and `b` name one server: the same origin (scheme, host regardless of
/// case, port with the default filled in, so `https://H` and `https://h:443/` are one). A URL
/// that does not parse names none.
pub(crate) fn same_server(a: &str, b: &str) -> bool {
    match (Url::parse(a), Url::parse(b)) {
        (Ok(a), Ok(b)) => a.origin() == b.origin(),
        _ => false,
    }
}

/// The server of `url` as an error names it: its origin, never the URL, which may carry a user
/// and a password.
fn named_server(url: &str) -> String {
    match Url::parse(url).map(|url| url.origin()) {
        Ok(origin) if origin.is_tuple() => origin.ascii_serialization(),
        _ => "its URL names".to_string(),
    }
}

/// The URL of the workspace `meta` that `sent`, the URL its window names, stands for: the one it
/// keeps, trimmed, of which `sent` must name the server ([`same_server`]); until it has one,
/// `sent`. Another server would be another installation under the sign-in, the device identity
/// or the pins of this workspace. A local workspace has no server.
pub fn own_url(meta: &Meta, sent: &str) -> Result<String, AppError> {
    if meta.kind == SyncMode::Local {
        return Err(AppError::Validation(
            "a local workspace has no server".to_string(),
        ));
    }
    let sent = sent.trim();
    match meta.url.as_deref().map(str::trim) {
        None => Ok(sent.to_string()),
        Some(kept) if same_server(kept, sent) => Ok(kept.to_string()),
        Some(kept) => Err(AppError::Validation(format!(
            "this workspace belongs to the server {}; another server is another workspace",
            named_server(kept)
        ))),
    }
}

/// The URL a sign-in, an enrollment or a reset of the device identity of the workspace `meta`
/// goes to, `sent` being the one the webview names ([`own_url`]); until the workspace has one,
/// `sent`, which a registration that succeeds there (`storage::keep_enrolled_url`), or else the
/// save after the sign-in (`storage::save_settings`), makes its own. Only a server workspace
/// signs in or has a device identity: a sync or local one has no server, and no purge would
/// revoke an identity it took.
pub fn sign_in_url(meta: &Meta, sent: &str) -> Result<String, AppError> {
    if meta.kind != SyncMode::Server {
        return Err(AppError::Validation(
            "only a server workspace signs in, registers this device or resets its identity"
                .to_string(),
        ));
    }
    own_url(meta, sent)
}

/// The source a sync of the workspace `meta` loads, `sent` being the one its window names: the
/// one it keeps, trimmed, which `sent`, trimmed, must spell the same. That is the rule by which
/// the save of the settings tells a sync source (`storage::meta_with`): another path or query
/// is another source, even of the same server. Only a sync workspace syncs, and only once it
/// has a source. An error names no URL: a sync source may carry credentials.
pub fn sync_url(meta: &Meta, sent: &str) -> Result<String, AppError> {
    if meta.kind != SyncMode::Sync {
        return Err(AppError::Validation(
            "only a sync workspace syncs".to_string(),
        ));
    }
    let Some(kept) = meta.url.as_deref().map(str::trim) else {
        return Err(AppError::Validation(
            "this sync workspace has no sync URL yet".to_string(),
        ));
    };
    // The webview got the source masked (`storage::settings_of`) and names it so.
    if sent.trim() != kept && shown_url(kept).as_deref() != Some(sent.trim()) {
        return Err(AppError::Validation(
            "this workspace syncs only from the sync URL it keeps".to_string(),
        ));
    }
    Ok(kept.to_string())
}

/// Refuses the sign-in of `username` at `url` in the workspace `own` while another of
/// `workspaces` (each with its `workspace.json`) signs in to the same server ([`server_origin`])
/// as the same user (its `lastUsername`, case aside): a user of an installation signs in in one
/// workspace. The error names that workspace.
pub fn check_sign_in_once(
    own: &WorkspaceId,
    url: &str,
    username: &str,
    workspaces: &[(WorkspaceId, Meta)],
) -> Result<(), AppError> {
    let origin = Url::parse(url)?.origin();
    let user = username.trim().to_lowercase();
    let taken = workspaces.iter().find(|(id, meta)| {
        id != own
            && meta
                .last_username
                .as_deref()
                .is_some_and(|theirs| theirs.trim().to_lowercase() == user)
            && server_origin(meta).is_some_and(|theirs| theirs == origin)
    });
    match taken {
        Some((_, meta)) => Err(AppError::Validation(format!(
            "the workspace \"{}\" signs in to this server as this user; one workspace per server and user",
            meta.name
        ))),
        None => Ok(()),
    }
}

/// Every workspace in the app data dir `base` with its `workspace.json`, for
/// [`check_sign_in_once`]. One whose directory is gone or whose `workspace.json` does not load is
/// left out: no process opens it ([`startup`]), so it signs in nowhere. A registry that is not
/// there or does not load is an error.
pub fn metas(base: &Path) -> Result<Vec<(WorkspaceId, Meta)>, AppError> {
    let registry = Registry::load(base)
        .map_err(|e| {
            AppError::Validation(format!("{REGISTRY_FILE} does not load ({})", failure(&e)))
        })?
        .ok_or_else(|| AppError::Validation(format!("there is no {REGISTRY_FILE}")))?;
    let mut metas = Vec::with_capacity(registry.workspaces.len());
    for entry in registry.workspaces {
        let ws = Workspace {
            id: entry.id,
            name: String::new(),
            legacy_keys: false,
        };
        if let Ok(meta) = Meta::load(&ws.data_dir(base)) {
            metas.push((ws.id, meta));
        }
    }
    Ok(metas)
}

#[cfg(test)]
impl Workspace {
    /// The workspace `id` as one made after the migration, named like its id.
    pub fn for_test(id: &str) -> Self {
        Self {
            id: WorkspaceId::parse(id).unwrap(),
            name: id.to_string(),
            legacy_keys: false,
        }
    }
}

#[cfg(test)]
mod tests;
