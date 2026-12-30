// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//! The generic credentials of the Windows Credential Manager, one entry per call. `keyring_store`
//! keeps the secrets of the app there, `password` the `TERMSRV/…` entry of a start of mstsc.

use crate::error::AppError;

pub(crate) fn to_utf16_null(value: &str) -> Vec<u16> {
    use std::os::windows::prelude::OsStrExt;
    let mut utf16: Vec<u16> = std::ffi::OsStr::new(value).encode_wide().collect();
    utf16.push(0);
    utf16
}

pub(crate) fn utf16_bytes(value: &str) -> Vec<u8> {
    let mut bytes = Vec::with_capacity(value.encode_utf16().count() * 2);
    for unit in value.encode_utf16() {
        bytes.extend_from_slice(&unit.to_le_bytes());
    }
    bytes
}

/// The comment and the user of the generic credential `target`, `None` if there is none. A
/// value that is no valid UTF-16 reads as empty, so it is never the marker.
pub(crate) fn windows_generic_entry(target: &str) -> Result<Option<(String, String)>, AppError> {
    windows_generic_read(target, |credential| {
        (
            windows_text(credential.Comment),
            windows_text(credential.UserName),
        )
    })
}

/// A text field of a credential; none, or one that is no valid UTF-16, reads as empty.
pub(crate) fn windows_text(value: windows::core::PWSTR) -> String {
    if value.is_null() {
        String::new()
    } else {
        unsafe { value.to_string() }.unwrap_or_default()
    }
}

/// The secret of a credential, decoded as [`utf16_bytes`] encodes it.
pub(crate) fn windows_secret(
    credential: &windows::Win32::Security::Credentials::CREDENTIALW,
) -> String {
    let size = credential.CredentialBlobSize as usize;
    if size == 0 || credential.CredentialBlob.is_null() {
        return String::new();
    }
    let bytes = unsafe { std::slice::from_raw_parts(credential.CredentialBlob, size) };
    let units: Vec<u16> = bytes
        .as_chunks::<2>()
        .0
        .iter()
        .map(|c| u16::from_le_bytes(*c))
        .collect();
    String::from_utf16_lossy(&units)
}

/// What `read` takes from the generic credential `target`, all from one `CredReadW`; `None` if
/// there is none.
pub(crate) fn windows_generic_read<T>(
    target: &str,
    read: impl FnOnce(&windows::Win32::Security::Credentials::CREDENTIALW) -> T,
) -> Result<Option<T>, AppError> {
    use std::ptr::null_mut;
    use windows::core::PCWSTR;
    use windows::Win32::Foundation::GetLastError;
    use windows::Win32::Security::Credentials::{
        CredFree, CredReadW, CREDENTIALW, CRED_TYPE_GENERIC,
    };

    #[cfg(test)]
    if let Some(err) = FAILING_CRED_READ.get() {
        return windows_generic_read_failed(err);
    }
    let target_w = to_utf16_null(target);
    let mut credential_ptr: *mut CREDENTIALW = null_mut();
    let ok = unsafe {
        CredReadW(
            PCWSTR(target_w.as_ptr()),
            CRED_TYPE_GENERIC,
            Some(0),
            &mut credential_ptr,
        )
    }
    .is_ok();
    if !ok {
        return windows_generic_read_failed(unsafe { GetLastError() });
    }
    let found = read(unsafe { &*credential_ptr });
    unsafe { CredFree(credential_ptr as *const _) };
    Ok(Some(found))
}

/// What [`windows_generic_read`] answers for a `CredReadW` that failed with `err`: no entry for
/// `ERROR_NOT_FOUND`, an error for any other code.
pub(crate) fn windows_generic_read_failed<T>(
    err: windows::Win32::Foundation::WIN32_ERROR,
) -> Result<Option<T>, AppError> {
    if err == windows::Win32::Foundation::ERROR_NOT_FOUND {
        return Ok(None);
    }
    Err(AppError::Keyring(format!(
        "Credential Manager error: {}",
        err.0
    )))
}

/// While the guard lives, [`windows_generic_read`] on this thread answers as if `CredReadW` had
/// failed with `code`, without calling it: on a test machine the Credential Manager fails a read
/// only with `ERROR_NOT_FOUND`, so no other code can be had for real.
#[cfg(test)]
pub(crate) fn fail_cred_read(code: windows::Win32::Foundation::WIN32_ERROR) -> FailingCredRead {
    FAILING_CRED_READ.set(Some(code));
    FailingCredRead(())
}

/// The guard of [`fail_cred_read`].
#[cfg(test)]
#[must_use = "CredReadW fails as long as its guard lives"]
pub(crate) struct FailingCredRead(());

#[cfg(test)]
impl Drop for FailingCredRead {
    fn drop(&mut self) {
        FAILING_CRED_READ.set(None);
    }
}

#[cfg(test)]
thread_local! {
    /// The code of [`fail_cred_read`] on this thread, `None` without a guard.
    static FAILING_CRED_READ: std::cell::Cell<Option<windows::Win32::Foundation::WIN32_ERROR>> =
        const { std::cell::Cell::new(None) };
}

/// The secret stored under `target` by `windows_store_credential`, `None` if there is none
/// (`ERROR_NOT_FOUND`); any other failure of `CredReadW` is an error.
pub(crate) fn windows_try_read_credential(target: &str) -> Result<Option<String>, AppError> {
    windows_generic_read(target, windows_secret)
}

pub(crate) fn windows_store_credential(
    target: &str,
    username: &str,
    password: &str,
) -> Result<(), AppError> {
    use windows::Win32::Security::Credentials::CRED_PERSIST_LOCAL_MACHINE;

    windows_write_credential(target, username, password, CRED_PERSIST_LOCAL_MACHINE, None)
}

/// Writes `password` as the generic credential `target` of `username`, kept as long as
/// `persist` says, with `comment` if there is one. Afterwards it zeroes the UTF-16 copy it
/// made for the write; the `password` string it got stays in memory as it is.
pub(crate) fn windows_write_credential(
    target: &str,
    username: &str,
    password: &str,
    persist: windows::Win32::Security::Credentials::CRED_PERSIST,
    comment: Option<&str>,
) -> Result<(), AppError> {
    use windows::core::PWSTR;
    use windows::Win32::Foundation::GetLastError;
    use windows::Win32::Security::Credentials::{CredWriteW, CREDENTIALW, CRED_TYPE_GENERIC};
    use zeroize::Zeroize;

    let target_w = to_utf16_null(target);
    let username_w = to_utf16_null(username);
    let comment_w = comment.map(to_utf16_null);
    let mut secret_bytes = utf16_bytes(password);

    let mut credential = CREDENTIALW {
        Type: CRED_TYPE_GENERIC,
        TargetName: PWSTR(target_w.as_ptr() as *mut _),
        UserName: PWSTR(username_w.as_ptr() as *mut _),
        ..Default::default()
    };
    if let Some(comment_w) = &comment_w {
        credential.Comment = PWSTR(comment_w.as_ptr() as *mut _);
    }
    credential.CredentialBlobSize = secret_bytes.len() as u32;
    credential.CredentialBlob = secret_bytes.as_mut_ptr();
    credential.Persist = persist;

    let ok = unsafe { CredWriteW(&credential, 0) }.is_ok();
    secret_bytes.zeroize();
    if ok {
        Ok(())
    } else {
        let err = unsafe { GetLastError() };
        Err(AppError::Keyring(format!(
            "Credential Manager Fehler: {}",
            err.0
        )))
    }
}

pub(crate) fn windows_delete_credential(target: &str) -> Result<(), AppError> {
    use windows::Win32::Security::Credentials::CRED_TYPE_GENERIC;

    windows_delete_credential_of(target, CRED_TYPE_GENERIC)
}

/// Deletes the credential `target` of the type `kind`; a missing one is no error.
pub(crate) fn windows_delete_credential_of(
    target: &str,
    kind: windows::Win32::Security::Credentials::CRED_TYPE,
) -> Result<(), AppError> {
    use windows::core::PCWSTR;
    use windows::Win32::Foundation::{GetLastError, ERROR_NOT_FOUND};
    use windows::Win32::Security::Credentials::CredDeleteW;

    let target_w = to_utf16_null(target);
    let ok = unsafe { CredDeleteW(PCWSTR(target_w.as_ptr()), kind, Some(0)) }.is_ok();
    if ok {
        return Ok(());
    }
    let err = unsafe { GetLastError() };
    if err == ERROR_NOT_FOUND {
        return Ok(());
    }
    Err(AppError::Keyring(format!(
        "Credential Manager Fehler: {}",
        err.0
    )))
}
