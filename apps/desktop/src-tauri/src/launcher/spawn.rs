// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//! Opening a workspace and the launcher, each in a process of its own.

use std::io;
use std::path::{Path, PathBuf};
use std::process::{Command, ExitStatus, Stdio};
use std::sync::mpsc;
use std::thread;
use std::time::{Duration, Instant};

use crate::error::AppError;
use crate::workspace::{failure, is_open, Meta, WorkspaceId};

use super::{load_registry, paths_of, registry_guard};

/// How long [`open`] waits for the workspace it started to hold its lock, and how often it looks.
const OPEN_TIMEOUT: Duration = Duration::from_secs(10);

pub(super) const OPEN_PROBE: Duration = Duration::from_millis(200);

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
pub(super) fn open_within(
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
    pub(super) program: PathBuf,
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
pub(super) fn program_after_update(program: PathBuf, exists: impl Fn(&Path) -> bool) -> PathBuf {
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
