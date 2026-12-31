// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//! Files for the user of this process alone: opening them, filling them, and replacing one so that
//! no reader and no crash sees half of it. `frpc` (no symbolic link, a DACL of its own on Windows)
//! and `ansible` (a new file each time) ask for more and open theirs themselves.

use std::fs::{self, File, OpenOptions};
use std::io::{self, Write};
use std::path::{Path, PathBuf};
use std::time::{Duration, SystemTime};

/// Options that create a file 0600 on Unix; on Windows the user's ACLs of the app data dir apply.
/// The mode counts for a new file only, one that is there keeps its own.
pub(crate) fn private_options() -> OpenOptions {
    #[cfg_attr(not(unix), allow(unused_mut))]
    let mut options = OpenOptions::new();
    #[cfg(unix)]
    std::os::unix::fs::OpenOptionsExt::mode(&mut options, 0o600);
    options
}

/// Opens the lock file at `path`, made if there is none, to read and write: `LockFileEx` wants a
/// handle with either.
pub(crate) fn open_lock(path: &Path) -> io::Result<File> {
    private_options()
        .read(true)
        .write(true)
        .create(true)
        .truncate(false)
        .open(path)
}

/// Writes `bytes` to a new or emptied file at `path`, created 0600 on Unix, and waits until they
/// are on the disk.
pub(crate) fn fill_private(path: &Path, bytes: &[u8]) -> io::Result<()> {
    let mut file = private_options()
        .write(true)
        .create(true)
        .truncate(true)
        .open(path)?;
    file.write_all(bytes)?;
    file.sync_all()
}

/// Replaces the file at `path` at once on every platform: a reader sees the old file or the new
/// one, never part of either, and a crash leaves one of the two. The new one is on the disk
/// before it takes the name, so a power cut leaves no empty file either. On Windows it hardens
/// the temp, an icacls run per call. The pid in the temp name keeps two processes off each
/// other's temp.
pub(crate) fn write_atomic(path: &Path, bytes: &[u8]) -> io::Result<()> {
    remove_stale_temps(path);
    let mut tmp = path.as_os_str().to_owned();
    tmp.push(format!(".{}.tmp", std::process::id()));
    let tmp = PathBuf::from(tmp);
    let replaced = fill_private(&tmp, bytes).and_then(|()| {
        harden_permissions(&tmp);
        fs::rename(&tmp, path)
    });
    if replaced.is_err() {
        let _ = fs::remove_file(&tmp);
    }
    replaced
}

/// How old the temp of an earlier [`write_atomic`] must be before the next write of the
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

/// Gives the file at `path` to its owner alone, as far as that works: a failure is no error.
#[cfg(unix)]
pub(crate) fn harden_permissions(path: &Path) {
    use std::os::unix::fs::PermissionsExt;
    if let Ok(metadata) = fs::metadata(path) {
        let mut permissions = metadata.permissions();
        permissions.set_mode(0o600);
        let _ = fs::set_permissions(path, permissions);
    }
}

#[cfg(target_os = "windows")]
pub(crate) fn harden_permissions(path: &Path) {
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
pub(crate) fn harden_permissions(_path: &Path) {}

#[cfg(test)]
mod tests {
    use super::*;

    struct Scratch(PathBuf);

    impl Scratch {
        fn new(name: &str) -> Self {
            let dir = std::env::temp_dir().join(format!("ah-fsutil-{name}-{}", std::process::id()));
            let _ = fs::remove_dir_all(&dir);
            fs::create_dir_all(&dir).unwrap();
            Self(dir)
        }

        fn names(&self) -> Vec<String> {
            let mut names: Vec<String> = fs::read_dir(&self.0)
                .unwrap()
                .map(|entry| entry.unwrap().file_name().into_string().unwrap())
                .collect();
            names.sort();
            names
        }
    }

    impl Drop for Scratch {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.0);
        }
    }

    #[cfg(unix)]
    fn mode(path: &Path) -> u32 {
        use std::os::unix::fs::PermissionsExt;
        fs::metadata(path).unwrap().permissions().mode() & 0o777
    }

    #[test]
    fn write_atomic_replaces_the_file_and_leaves_no_temp() {
        let dir = Scratch::new("replace");
        let path = dir.0.join("state.json");
        fs::write(&path, "a longer old content").unwrap();

        write_atomic(&path, b"new").unwrap();

        assert_eq!(fs::read(&path).unwrap(), b"new");
        assert_eq!(dir.names(), ["state.json"]);
        #[cfg(unix)]
        assert_eq!(mode(&path), 0o600);
    }

    #[test]
    fn write_atomic_that_fails_leaves_the_target_and_no_temp() {
        let dir = Scratch::new("fails");
        let path = dir.0.join("state.json");
        // A directory with an entry in it: no rename replaces it.
        fs::create_dir(&path).unwrap();
        fs::write(path.join("inside"), "kept").unwrap();

        assert!(write_atomic(&path, b"new").is_err());

        assert_eq!(fs::read(path.join("inside")).unwrap(), b"kept");
        assert_eq!(dir.names(), ["state.json"]);
    }

    #[test]
    fn open_lock_makes_the_file_and_keeps_what_is_in_it() {
        let dir = Scratch::new("lock");
        let path = dir.0.join("state.lock");

        open_lock(&path).unwrap().write_all(b"held").unwrap();
        drop(open_lock(&path).unwrap());

        assert_eq!(fs::read(&path).unwrap(), b"held");
        #[cfg(unix)]
        assert_eq!(mode(&path), 0o600);
    }
}
