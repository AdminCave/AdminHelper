// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//! The runtime files of the tunnel: the config, the identity it names, and their directory.

use std::path::{Path, PathBuf};

use crate::context::AppContext;
use crate::error::AppError;

use super::config::{frpc_config, parse_error, LocalHead, NO_IDENTITY_HINT};
use super::process::{head_left_behind, stop_left_behind};

/// Writes data only the user of this process can read: 0600 on Unix, a protected DACL with
/// the user alone on Windows; a file there from before gets the same. A symbolic link at
/// `path` is an error, the file it points to stays as it is.
pub(super) fn write_secret(path: &Path, content: &[u8]) -> std::io::Result<()> {
    #[cfg(unix)]
    {
        use std::io::Write;
        use std::os::unix::fs::{OpenOptionsExt, PermissionsExt};
        let mut f = std::fs::OpenOptions::new()
            .write(true)
            .create(true)
            .truncate(true)
            .mode(0o600)
            .custom_flags(libc::O_NOFOLLOW)
            .open(path)?;
        // The mode of open applies to a new file only.
        f.set_permissions(std::fs::Permissions::from_mode(0o600))?;
        f.write_all(content)
    }
    #[cfg(windows)]
    {
        use std::io::Write;
        if std::fs::symlink_metadata(path).is_ok_and(|meta| meta.file_type().is_symlink()) {
            return Err(std::io::Error::new(
                std::io::ErrorKind::InvalidInput,
                format!("{} is a symbolic link", path.display()),
            ));
        }
        // Empty and the user's alone before the secret goes in.
        std::fs::File::create(path)?;
        only_for_current_user(path)?;
        std::fs::OpenOptions::new()
            .write(true)
            .open(path)?
            .write_all(content)
    }
}

/// The `TOKEN_USER` of this process, in a buffer aligned for it.
#[cfg(windows)]
pub(super) fn current_user() -> std::io::Result<Vec<u64>> {
    use windows::Win32::Foundation::{CloseHandle, HANDLE};
    use windows::Win32::Security::{GetTokenInformation, TokenUser, TOKEN_QUERY};
    use windows::Win32::System::Threading::{GetCurrentProcess, OpenProcessToken};

    // SAFETY: the token handle is closed before return; the buffer has the length the first
    // call asked for.
    unsafe {
        let mut token = HANDLE::default();
        OpenProcessToken(GetCurrentProcess(), TOKEN_QUERY, &mut token)?;
        let mut len = 0u32;
        // Fails with ERROR_INSUFFICIENT_BUFFER by design and reports the size.
        let _ = GetTokenInformation(token, TokenUser, None, 0, &mut len);
        let mut buffer = vec![0u64; (len as usize).div_ceil(8)];
        let read = GetTokenInformation(
            token,
            TokenUser,
            Some(buffer.as_mut_ptr().cast()),
            len,
            &mut len,
        );
        let _ = CloseHandle(token);
        read?;
        Ok(buffer)
    }
}

/// Gives `path` a protected DACL (nothing inherited) with one entry: full access for the user
/// of this process.
#[cfg(windows)]
fn only_for_current_user(path: &Path) -> std::io::Result<()> {
    use std::os::windows::ffi::OsStrExt;
    use windows::core::{PCWSTR, PWSTR};
    use windows::Win32::Foundation::{LocalFree, HLOCAL};
    use windows::Win32::Security::Authorization::{
        SetEntriesInAclW, SetNamedSecurityInfoW, EXPLICIT_ACCESS_W, SET_ACCESS, SE_FILE_OBJECT,
        TRUSTEE_IS_SID, TRUSTEE_IS_USER, TRUSTEE_W,
    };
    use windows::Win32::Security::{
        ACL, DACL_SECURITY_INFORMATION, NO_INHERITANCE, PROTECTED_DACL_SECURITY_INFORMATION,
        TOKEN_USER,
    };
    use windows::Win32::Storage::FileSystem::FILE_ALL_ACCESS;

    let user = current_user()?;
    let wide: Vec<u16> = path.as_os_str().encode_wide().chain([0]).collect();
    // SAFETY: `user` holds a TOKEN_USER and outlives the SID pointer; the ACL from
    // SetEntriesInAclW is freed with LocalFree, as its documentation asks.
    unsafe {
        let sid = (*user.as_ptr().cast::<TOKEN_USER>()).User.Sid;
        let entry = EXPLICIT_ACCESS_W {
            grfAccessPermissions: FILE_ALL_ACCESS.0,
            grfAccessMode: SET_ACCESS,
            grfInheritance: NO_INHERITANCE,
            Trustee: TRUSTEE_W {
                TrusteeForm: TRUSTEE_IS_SID,
                TrusteeType: TRUSTEE_IS_USER,
                ptstrName: PWSTR(sid.0.cast()),
                ..Default::default()
            },
        };
        let mut acl: *mut ACL = std::ptr::null_mut();
        SetEntriesInAclW(Some(&[entry]), None, &mut acl).ok()?;
        let set = SetNamedSecurityInfoW(
            PCWSTR(wide.as_ptr()),
            SE_FILE_OBJECT,
            DACL_SECURITY_INFORMATION | PROTECTED_DACL_SECURITY_INFORMATION,
            None,
            None,
            Some(acl),
            None,
        );
        let _ = LocalFree(Some(HLOCAL(acl.cast())));
        set.ok()?;
    }
    Ok(())
}

/// Export the enrolled identity (key 0600 + cert + CA) into `identity_dir` so the
/// frpc sidecar can read it as files. The visitor presents the desktop's own
/// access cert (F2); the server no longer mints one.
fn export_identity(ctx: &AppContext, identity_dir: &Path) -> Result<(), AppError> {
    let (key_pem, cert_pem, ca_pem) = crate::enrollment::load_identity(ctx)?
        .ok_or_else(|| AppError::Validation(NO_IDENTITY_HINT.to_string()))?;
    std::fs::create_dir_all(identity_dir)?;
    write_secret(&identity_dir.join("key.pem"), key_pem.as_bytes())?;
    std::fs::write(identity_dir.join("cert.pem"), cert_pem.as_bytes())?;
    std::fs::write(identity_dir.join("ca.crt"), ca_pem.as_bytes())?;
    Ok(())
}

/// The file frpc reads its config from, in the run dir of the workspace.
pub(crate) const VISITOR_CONFIG: &str = "visitor.toml";

/// Where the runtime files of the tunnel lie in the local app data dir: `run/` of the workspace
/// of this process. Local, because a roaming profile would copy the frp token and the private key
/// in them to the profile server. The launcher has none and starts no tunnel.
pub(super) fn runtime_dir(ctx: &AppContext) -> Result<PathBuf, AppError> {
    Ok(ctx.workspace()?.run_dir(ctx.local_base()))
}

/// Makes `run_dir` and any parent it lacks, 0700 on Unix: what goes into it is the frp token,
/// the admin API password and the private key.
fn make_run_dir(run_dir: &Path) -> std::io::Result<()> {
    let mut builder = std::fs::DirBuilder::new();
    #[cfg(unix)]
    std::os::unix::fs::DirBuilderExt::mode(&mut builder, 0o700);
    builder.recursive(true).create(run_dir)
}

/// Removes everything in `run_dir` and keeps the dir; a missing one holds nothing. A `run_dir`
/// that is no directory itself, a symlink or a junction, is an error: emptying it would empty
/// whatever it points to.
pub(super) fn empty_run_dir(run_dir: &Path) -> Result<(), AppError> {
    let not_removed = |e: std::io::Error| {
        AppError::Io(std::io::Error::new(
            e.kind(),
            format!(
                "the runtime files of the tunnel in {} were not removed: {e}",
                run_dir.display()
            ),
        ))
    };
    match std::fs::symlink_metadata(run_dir) {
        Ok(meta) if meta.is_dir() => {}
        Ok(_) => {
            return Err(not_removed(std::io::Error::other(
                "it is a symlink, a junction or a file, not a directory",
            )))
        }
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => return Ok(()),
        Err(e) => return Err(not_removed(e)),
    }
    for entry in std::fs::read_dir(run_dir).map_err(not_removed)? {
        let entry = entry.map_err(not_removed)?;
        let removed = if entry.file_type().map_err(not_removed)?.is_dir() {
            std::fs::remove_dir_all(entry.path())
        } else {
            std::fs::remove_file(entry.path())
        };
        removed.map_err(not_removed)?;
    }
    Ok(())
}

/// Removes the runtime files versions before workspaces kept in the app data dir `data_dir`
/// (`visitor.toml`, `identity/`): nothing writes or removes them there any more. One that is
/// gone already is fine, also when another workspace process removed it first; one that cannot
/// go is logged, and the tunnel starts all the same. Such a version writes both again at its
/// next tunnel start, the identity coming from the keyring.
pub(super) fn remove_legacy_runtime_files(data_dir: &Path) {
    let config = data_dir.join(VISITOR_CONFIG);
    log_unless_gone(&config, std::fs::remove_file(&config));
    // A symlink here goes itself; remove_dir_all does not follow it.
    let identity = data_dir.join("identity");
    log_unless_gone(&identity, std::fs::remove_dir_all(&identity));
}

/// Logs the failed removal of `path` unless `path` is gone all the same.
fn log_unless_gone(path: &Path, removed: std::io::Result<()>) {
    let Err(e) = removed else {
        return;
    };
    let gone = std::fs::symlink_metadata(path)
        .is_err_and(|missing| missing.kind() == std::io::ErrorKind::NotFound);
    if !gone {
        log::warn!(
            "[frpc] runtime files of an earlier version at {} were not removed: {e}",
            path.display()
        );
    }
}

/// Write the config frpc runs to `run_dir` and export the enrolled identity it
/// references (F2). The server ships only the TOML; the desktop supplies its own
/// mTLS identity for the visitor.
pub(super) fn write_visitor_config(
    ctx: &AppContext,
    run_dir: &Path,
    server_toml: &str,
    head: &LocalHead,
) -> Result<(), AppError> {
    make_run_dir(run_dir)?;

    // Reject a server-supplied config that isn't a plain STCP visitor before writing
    // and executing it (3.59).
    let identity_dir = run_dir.join("identity");
    let config = frpc_config(server_toml, &identity_dir.to_string_lossy(), head)?;
    // The checked table decides, not the text: TOML may write the TLS table as a header, in
    // dotted keys or inline.
    let checked: toml::Value =
        toml::from_str(&config).map_err(|e| parse_error("frpc config", &config, &e))?;
    if checked
        .get("transport")
        .and_then(|transport| transport.get("tls"))
        .is_some()
    {
        export_identity(ctx, &identity_dir)?;
    }

    // visitor.toml contains the frp auth token and the admin API password -> 0600 on Unix.
    write_secret(&run_dir.join(VISITOR_CONFIG), config.as_bytes())?;
    Ok(())
}

/// Removes `run/` of the workspace in the roaming app data dir, where versions before this one
/// kept the runtime files on Windows; `run_dir` is the one in use now. Nothing to do where both
/// are the same, as on Linux and macOS. A failure is logged only.
pub(super) async fn remove_roaming_run_dir(ctx: &AppContext, run_dir: &Path) {
    let Ok(workspace) = ctx.workspace() else {
        return;
    };
    let old = workspace.run_dir(ctx.base());
    if old != run_dir {
        // Its frpc first: without the config in it nothing finds that frpc's admin port any more.
        if let Some(head) = head_left_behind(&old) {
            stop_left_behind(&head).await;
        }
        // A symlink here goes itself; remove_dir_all does not follow it.
        log_unless_gone(&old, std::fs::remove_dir_all(&old));
    }
}
