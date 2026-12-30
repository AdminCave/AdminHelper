// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

use crate::context::AppContext;
#[cfg(target_os = "windows")]
use crate::credman::windows_delete_credential;
use crate::error::AppError;
use crate::keyring_store::SecretStore;
use crate::models::{Connection, ConnectionKind, PasswordState};
use crate::validation::required;
use crate::workspace::Workspace;

mod index;
#[cfg_attr(not(target_os = "windows"), allow(dead_code))]
mod termsrv;
#[cfg(target_os = "windows")]
mod termsrv_windows;

pub(crate) use index::{
    forget_handed_over_keys, hand_over_keys, handed_over_keys, indexed_keys, remove_index,
    unindexed_keys,
};
#[cfg(target_os = "windows")]
pub use termsrv_windows::{load_password_for_mstsc, remove_pending_termsrv, start_mstsc};

use index::update_index;
#[cfg(target_os = "windows")]
use termsrv::legacy_termsrv;
#[cfg(target_os = "windows")]
use termsrv_windows::legacy_termsrv_stored;

fn normalized(value: &Option<String>) -> String {
    value.as_deref().unwrap_or("").trim().to_string()
}

pub fn rdp_port(connection: &Connection) -> u16 {
    connection.port.unwrap_or(3389)
}

/// How a start reaches the host besides host and port: the RD gateway and NLA off, empty
/// when neither is set. Part of the password's key, so a password stored for one route is
/// never sent along another (to a gateway, or without NLA); a start's options come from the
/// opened connection, which `check_credential_connection` holds to the same route.
pub fn rdp_route(connection: &Connection) -> String {
    let own = connection.options.as_ref().and_then(|o| o.rdp.as_ref());
    let mut route = String::new();
    if let Some(gateway) = own
        .and_then(|o| o.gateway.as_deref())
        .map(str::trim)
        .filter(|g| !g.is_empty())
    {
        route.push_str("|gw=");
        route.push_str(&gateway.to_lowercase());
    }
    if own.is_some_and(|o| o.nla == Some(false)) {
        route.push_str("|nla=off");
    }
    route
}

/// Host, port, user and domain of an RDP password's key, then its route ([`rdp_route`]).
fn rdp_target(connection: &Connection) -> Option<String> {
    let host = normalized(&connection.host);
    let username = normalized(&connection.username);
    if host.is_empty() || username.is_empty() {
        return None;
    }
    let domain = normalized(&connection.domain);
    let port = rdp_port(connection);
    Some(format!(
        "{}|{}|{}|{}{}",
        host.to_lowercase(),
        port,
        username.to_lowercase(),
        domain.to_lowercase(),
        rdp_route(connection)
    ))
}

/// The key of the connection's RDP password, `rdp|<id>|<host>|<port>|<user>|<domain>` and
/// the route if any (`|gw=<gateway>`, `|nla=off`),
/// in the keyring behind the prefix of the workspace. An empty id, or one with the
/// separator, names no single connection and gets none.
pub fn rdp_storage_key(connection: &Connection) -> Option<String> {
    let id = &connection.id;
    if id.is_empty() || id.contains('|') {
        return None;
    }
    Some(format!("rdp|{id}|{}", rdp_target(connection)?))
}

pub fn rdp_storage_key_required(connection: &Connection) -> Result<String, AppError> {
    required(&connection.host, "Host")?;
    required(&connection.username, "Benutzer")?;
    rdp_storage_key(connection)
        .ok_or_else(|| AppError::Validation("connection id is empty or contains '|'".to_string()))
}

/// The connection's key in the keyring of `workspace`, behind its prefix (R-0431),
/// and the key without the id that RDP passwords were stored under before, shared
/// by all connections to the same target, user and domain. Only a migrated
/// workspace (`legacy_keys`) has such an entry; a new one never reads or deletes
/// it, as it belongs to the migrated ones. Callers take `workspace` from
/// [`AppContext::workspace`], which fails in the launcher: no RDP key there, never
/// one without a prefix.
fn rdp_storage_keys(
    workspace: &Workspace,
    connection: &Connection,
) -> Option<(String, Option<String>)> {
    let key = format!(
        "{}{}",
        workspace.keyring_prefix(),
        rdp_storage_key(connection)?
    );
    let legacy = if workspace.legacy_keys {
        Some(format!("rdp|{}", rdp_target(connection)?))
    } else {
        None
    };
    Some((key, legacy))
}

/// Whether the connection's target is this machine: `localhost` or a name under
/// `.localhost`, or a loopback or unspecified address, also with a trailing dot,
/// in brackets or IPv4-mapped. Short and hex forms such as `127.1` are not
/// recognized.
fn targets_this_machine(connection: &Connection) -> bool {
    let host = normalized(&connection.host).to_lowercase();
    let host = host.strip_suffix('.').unwrap_or(&host);
    let host = host
        .strip_prefix('[')
        .and_then(|h| h.strip_suffix(']'))
        .unwrap_or(host);
    host == "localhost"
        || host.ends_with(".localhost")
        || host.parse::<std::net::IpAddr>().is_ok_and(|ip| {
            let ip = ip.to_canonical();
            ip.is_loopback() || ip.is_unspecified()
        })
}

/// The password under the legacy key, read for no target on this machine:
/// connections of different servers can name the same one, e.g. 127.0.0.1 and
/// the same port, so such an entry may belong to any of them.
fn legacy_password(
    secrets: &dyn SecretStore,
    connection: &Connection,
    legacy: &str,
) -> Result<Option<String>, AppError> {
    if targets_this_machine(connection) {
        return Ok(None);
    }
    secrets.try_get(legacy)
}

/// The stored RDP password of `connection` in the workspace of this process. A migrated
/// workspace may find a key from before workspaces, which no index names, or take over the
/// legacy entry: either way the key goes in its index ([`SECRETS_FILE`]), so the purge of the
/// last migrated workspace deletes it. An index that does not load is an error, as on a save,
/// and nothing is taken over then.
pub fn load_password_keyring(
    ctx: &AppContext,
    connection: &Connection,
) -> Result<Option<String>, AppError> {
    let (workspace, secrets) = (ctx.workspace()?, ctx.secrets());
    let Some((key, legacy)) = rdp_storage_keys(workspace, connection) else {
        return Ok(None);
    };
    let name_key = || {
        update_index(&workspace.data_dir(ctx.base()), |keys| {
            keys.insert(key.clone())
        })
    };
    if let Some(password) = secrets.try_get(&key)? {
        // A workspace made after the migration names each of its keys on the save.
        if workspace.legacy_keys {
            name_key()?;
        }
        return Ok(Some(password));
    }
    let Some(legacy) = legacy else {
        return Ok(None);
    };
    // The first connection that loads a legacy entry takes it over, so it stops
    // answering for the other connections to the same target.
    let Some(password) = legacy_password(&**secrets, connection, &legacy)? else {
        return Ok(None);
    };
    // The name goes in first, as on a save.
    name_key()?;
    secrets.set(&key, &password)?;
    secrets.delete(&legacy)?;
    Ok(Some(password))
}

/// Whether a password is stored for the connection, under its key or the legacy
/// one. Reads only: the legacy entry moves when it is loaded.
fn password_stored_keyring(ctx: &AppContext, connection: &Connection) -> Result<bool, AppError> {
    let Some((key, legacy)) = rdp_storage_keys(ctx.workspace()?, connection) else {
        return Ok(false);
    };
    if ctx.secrets().try_get(&key)?.is_some() {
        return Ok(true);
    }
    match legacy {
        Some(legacy) => Ok(legacy_password(&**ctx.secrets(), connection, &legacy)?.is_some()),
        None => Ok(false),
    }
}

/// Store the password under the connection's key in the workspace of this process.
pub fn save_password_keyring(
    ctx: &AppContext,
    connection: &Connection,
    password: &str,
) -> Result<(), AppError> {
    let workspace = ctx.workspace()?;
    let key = format!(
        "{}{}",
        workspace.keyring_prefix(),
        rdp_storage_key_required(connection)?
    );
    // The name goes in first: a key the index does not name would outlive its workspace.
    update_index(&workspace.data_dir(ctx.base()), |keys| {
        keys.insert(key.clone())
    })?;
    ctx.secrets().set(&key, password)
}

pub fn delete_password_keyring(ctx: &AppContext, connection: &Connection) -> Result<(), AppError> {
    let (workspace, secrets) = (ctx.workspace()?, ctx.secrets());
    let Some((key, legacy)) = rdp_storage_keys(workspace, connection) else {
        return Ok(());
    };
    secrets.delete(&key)?;
    if let Some(legacy) = legacy {
        secrets.delete(&legacy)?;
    }
    // The name goes last: while the key may still be there, the index names it.
    update_index(&workspace.data_dir(ctx.base()), |keys| keys.remove(&key))
}

pub fn password_state(
    ctx: &AppContext,
    connection: &Connection,
) -> Result<PasswordState, AppError> {
    if connection.kind != ConnectionKind::Rdp {
        return Ok(PasswordState {
            stored: false,
            can_store: false,
        });
    }

    #[cfg(target_os = "windows")]
    {
        Ok(PasswordState {
            stored: password_stored_keyring(ctx, connection)?
                || legacy_termsrv_stored(ctx, connection)?,
            can_store: true,
        })
    }

    #[cfg(unix)]
    {
        Ok(PasswordState {
            stored: password_stored_keyring(ctx, connection)?,
            can_store: true,
        })
    }

    #[cfg(not(any(target_os = "windows", unix)))]
    {
        let _ = ctx;
        return Ok(PasswordState {
            stored: false,
            can_store: false,
        });
    }
}

/// Store the RDP password of `connection`. On Windows, too, it goes to the keyring of the
/// app, never to a `TERMSRV/…` entry, which only a start writes (R-0431).
pub fn save_password(
    ctx: &AppContext,
    connection: &Connection,
    password: &str,
) -> Result<(), AppError> {
    if connection.kind != ConnectionKind::Rdp {
        return Ok(());
    }

    #[cfg(any(target_os = "windows", unix))]
    {
        save_password_keyring(ctx, connection, password)
    }

    #[cfg(not(any(target_os = "windows", unix)))]
    {
        let _ = (ctx, password);
        return Ok(());
    }
}

/// Delete the RDP password of `connection`.
pub fn delete_password(ctx: &AppContext, connection: &Connection) -> Result<(), AppError> {
    if connection.kind != ConnectionKind::Rdp {
        return Ok(());
    }

    #[cfg(target_os = "windows")]
    {
        delete_password_keyring(ctx, connection)?;
        match legacy_termsrv(ctx.workspace()?, connection) {
            Some(target) => windows_delete_credential(&target),
            None => Ok(()),
        }
    }

    #[cfg(unix)]
    {
        delete_password_keyring(ctx, connection)
    }

    #[cfg(not(any(target_os = "windows", unix)))]
    {
        let _ = ctx;
        return Ok(());
    }
}

#[cfg(test)]
mod tests;
