// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//! A start of mstsc against the Credential Manager of this logon session, by the plan of
//! `termsrv`, and the passwords versions before R-0431 left there.

use std::sync::{Mutex, PoisonError};
use std::time::Duration;

use crate::context::AppContext;
use crate::credman::{
    windows_delete_credential, windows_delete_credential_of, windows_generic_entry,
    windows_generic_read, windows_secret, windows_text, windows_write_credential,
};
use crate::error::AppError;
use crate::models::Connection;
use crate::validation::required;

use super::termsrv::{
    hold_termsrv, legacy_termsrv_takeover, readable_legacy_termsrv, run_termsrv_plan, termsrv_name,
    termsrv_plan, termsrv_this_machine, unix_millis, LegacyTakeover, PendingRemoves, TakenHold,
    TermsrvEntry, TermsrvHolder, TermsrvStore, WrittenTermsrv, TERMSRV_MARKER,
};
use super::{load_password_keyring, normalized, save_password_keyring};

pub(super) fn rdp_windows_username(connection: &Connection) -> Result<String, AppError> {
    let username = required(&connection.username, "Benutzer")?;
    let domain = normalized(&connection.domain);
    if domain.is_empty() {
        Ok(username)
    } else {
        Ok(format!("{domain}\\{username}"))
    }
}

/// What the generic entry under the `TERMSRV/…` name `target` is to a start.
pub(super) fn windows_termsrv_entry(target: &str) -> Result<TermsrvEntry, AppError> {
    let found = windows_generic_entry(target)?;
    Ok(TermsrvEntry::of(
        found.as_ref().map(|(comment, _)| comment.as_str()),
    ))
}

/// Deletes the entry a start wrote, if the generic entry under its name is still that one
/// ([`WrittenTermsrv::is`]); another one, or none, stays as it is. Then the hold of the start
/// goes; an error is the entry's alone.
pub(super) fn windows_remove_termsrv(written: &WrittenTermsrv) -> Result<(), AppError> {
    if let Some((comment, username)) = windows_generic_entry(&written.target)? {
        if written.is(&comment, &username) {
            windows_delete_credential(&written.target)?;
        }
    }
    written.release();
    Ok(())
}

pub(super) static PENDING_REMOVES: Mutex<PendingRemoves> = Mutex::new(PendingRemoves::new());

/// Runs the `Remove` steps that are not due yet at once, as the process ends
/// (`RunEvent::Exit`) and their timers with it.
pub fn remove_pending_termsrv() {
    let open = PENDING_REMOVES
        .lock()
        .unwrap_or_else(PoisonError::into_inner)
        .take_all();
    for written in open {
        if let Err(e) = windows_remove_termsrv(&written) {
            log::warn!("{} stays until the logon session ends: {e}", written.target);
        }
    }
}

/// The Credential Manager of this logon session for a start of mstsc as `username`, with the
/// stored `password` and the `hold` the start took on the name it writes.
pub(super) struct WindowsTermsrv<'a> {
    pub(super) username: String,
    pub(super) password: &'a str,
    pub(super) hold: Option<TakenHold>,
}

impl WindowsTermsrv<'_> {
    pub(super) fn written(&self, target: &str) -> WrittenTermsrv {
        WrittenTermsrv {
            target: target.to_string(),
            username: self.username.clone(),
            hold: self.hold.clone(),
        }
    }
}

impl TermsrvStore for WindowsTermsrv<'_> {
    fn clear(&mut self, target: &str) -> Result<(), AppError> {
        use windows::Win32::Security::Credentials::{CRED_TYPE_DOMAIN_PASSWORD, CRED_TYPE_GENERIC};

        windows_delete_credential_of(target, CRED_TYPE_GENERIC)?;
        windows_delete_credential_of(target, CRED_TYPE_DOMAIN_PASSWORD)
    }

    fn discard(&mut self, target: &str) -> Result<(), AppError> {
        if windows_termsrv_entry(target)? == TermsrvEntry::Own {
            windows_delete_credential(target)?;
        }
        Ok(())
    }

    fn write(&mut self, target: &str) -> Result<(), AppError> {
        use windows::Win32::Security::Credentials::CRED_PERSIST_SESSION;

        windows_write_credential(
            target,
            &self.username,
            self.password,
            CRED_PERSIST_SESSION,
            Some(TERMSRV_MARKER),
        )
    }

    fn remove(&mut self, target: &str) -> Result<(), AppError> {
        windows_remove_termsrv(&self.written(target))
    }

    fn remove_after(&mut self, target: &str, after: Duration) {
        let id = PENDING_REMOVES
            .lock()
            .unwrap_or_else(PoisonError::into_inner)
            .add(self.written(target));
        std::thread::spawn(move || {
            std::thread::sleep(after);
            let due = PENDING_REMOVES
                .lock()
                .unwrap_or_else(PoisonError::into_inner)
                .take(id);
            if let Some(written) = due {
                if let Err(e) = windows_remove_termsrv(&written) {
                    log::warn!("{} stays until the logon session ends: {e}", written.target);
                }
            }
        });
    }
}

/// Starts mstsc through `launch` for the address `host:port` that the `.rdp` file of
/// `connection` names, as [`termsrv_plan`] says, unless another connection holds a name the start
/// needs ([`hold_termsrv`], for all workspaces of the device); `password` is the one stored for
/// the connection (R-0431).
pub fn start_mstsc(
    ctx: &AppContext,
    host: &str,
    port: u16,
    connection: &Connection,
    password: Option<&str>,
    launch: impl FnOnce() -> Result<(), AppError>,
) -> Result<(), AppError> {
    let password = password.filter(|password| !password.is_empty());
    let loopback = termsrv_this_machine(host);
    let username = match password {
        Some(_) => rdp_windows_username(connection)?,
        None => String::new(),
    };
    let target = termsrv_name(host, port);
    let entry = if loopback {
        TermsrvEntry::Missing
    } else {
        windows_termsrv_entry(&target)?
    };
    let steps = termsrv_plan(host, port, loopback, entry, password.is_some());
    let holder = TermsrvHolder {
        workspace: ctx.workspace()?.id.to_string(),
        connection: connection.id.clone(),
    };
    let hold = hold_termsrv(ctx.base(), (host, port), &steps, &holder, unix_millis())?;
    let mut store = WindowsTermsrv {
        username,
        password: password.unwrap_or_default(),
        hold,
    };
    run_termsrv_plan(&steps, &mut store, launch)
}

/// Whether a migrated workspace holds the password of a version before R-0431 for the
/// connection as listed: a generic entry without the marker ([`readable_legacy_termsrv`]).
pub(super) fn legacy_termsrv_stored(
    ctx: &AppContext,
    connection: &Connection,
) -> Result<bool, AppError> {
    match readable_legacy_termsrv(ctx.workspace()?, connection) {
        Some(target) => Ok(windows_termsrv_entry(&target)? == TermsrvEntry::Foreign),
        None => Ok(false),
    }
}

/// The stored RDP password of `connection` (the connection as listed) for a start of mstsc;
/// `via_tunnel` says whether the start goes through a tunnel of the connection. While the app
/// namespace holds none, a migrated workspace takes over the password of a version before R-0431
/// for the user of the connection, and not for a connection with a tunnel
/// ([`legacy_termsrv_takeover`]): stored under the key and in the index as
/// [`save_password_keyring`] stores it, then the entry from before goes if it still holds no
/// marker and that user, and the start writes its own for the start only (T40). If storing fails,
/// the start fails and the entry from before stays; if only deleting it fails, the start goes on.
pub fn load_password_for_mstsc(
    ctx: &AppContext,
    connection: &Connection,
    via_tunnel: bool,
) -> Result<Option<String>, AppError> {
    let workspace = ctx.workspace()?;
    let stored = load_password_keyring(ctx, connection)?;
    let Some(target) = readable_legacy_termsrv(workspace, connection) else {
        return Ok(stored);
    };
    let user = rdp_windows_username(connection)?;
    // Comment, user and password from one read: an entry a start wrote in between holds the
    // password of that start, maybe of another connection.
    let found = windows_generic_read(&target, |credential| {
        let comment = windows_text(credential.Comment);
        let takeover = legacy_termsrv_takeover(
            workspace.legacy_keys,
            stored.is_some(),
            TermsrvEntry::of(Some(comment.as_str())),
            via_tunnel,
            &windows_text(credential.UserName),
            &user,
        );
        let password = (takeover == LegacyTakeover::Take).then(|| windows_secret(credential));
        (takeover, password)
    })?;
    let password = match found {
        Some((LegacyTakeover::Take, Some(password))) => password,
        Some((LegacyTakeover::Tunnel, _)) => {
            log::info!(
                "{target} holds a password from before R-0431; it stays, as this connection goes \
                 through a tunnel"
            );
            return Ok(stored);
        }
        Some((LegacyTakeover::OtherUser, _)) => {
            log::info!("{target} holds a password from before R-0431 for another user; it stays");
            return Ok(stored);
        }
        _ => return Ok(stored),
    };
    save_password_keyring(ctx, connection, &password)?;
    // The password is the app's now; an entry that stays serves the start just the same.
    if let Err(e) = windows_remove_legacy_termsrv(&target, &user) {
        log::warn!("{target} from before R-0431 stays: {e}");
    }
    log::info!("{target}: the RDP password from before R-0431 moved to the app keyring");
    Ok(Some(password))
}

/// Deletes the entry from before R-0431 under `target` once its password is in the app namespace,
/// if it still holds no marker and `user`; any other entry stays.
pub(super) fn windows_remove_legacy_termsrv(target: &str, user: &str) -> Result<(), AppError> {
    if let Some((comment, entry_user)) = windows_generic_entry(target)? {
        if TermsrvEntry::of(Some(comment.as_str())) == TermsrvEntry::Foreign && entry_user == user {
            windows_delete_credential(target)?;
        }
    }
    Ok(())
}
