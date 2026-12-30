// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

use std::collections::BTreeSet;
use std::fs::{self, File};
use std::io;
use std::path::{Path, PathBuf};
use std::sync::{Mutex, PoisonError};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use serde::{Deserialize, Serialize};

use crate::context::AppContext;
use crate::error::AppError;
use crate::keyring_store::SecretStore;
use crate::models::{Connection, ConnectionKind, PasswordState};
use crate::validation::required;
use crate::workspace::Workspace;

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

/// In the data dir of a workspace: the names of its RDP keys in the keyring, never
/// a secret (R-0431). The keyring cannot list its entries, so deleting a workspace
/// deletes the keys named here ([`indexed_keys`]). A migrated workspace names a key
/// from before workspaces once it loads it ([`load_password_keyring`]); those it never
/// loads, its purge finds through its connections ([`unindexed_keys`]). The names of a
/// migrated workspace carry no
/// prefix, as the keys of every migrated workspace: while another migrated workspace
/// is there that may use them too, its purge hands them over ([`HANDED_OVER_FILE`]),
/// and the purge of the last migrated workspace deletes them.
const SECRETS_FILE: &str = "secrets.json";

/// In the app data dir: the names of RDP keys without a prefix whose migrated
/// workspace was deleted while another migrated workspace was there; the purge of the
/// last migrated workspace deletes these keys with its own, then this file. Only the
/// purge writes it, and one purge runs at a time (`launcher::delete`).
const HANDED_OVER_FILE: &str = "legacy-secrets.json";

/// How every RDP key begins behind the keyring prefix of its workspace
/// ([`rdp_storage_key`]).
const RDP_KEY_HEAD: &str = "rdp|";

/// What [`SECRETS_FILE`] and [`HANDED_OVER_FILE`] hold.
#[derive(Default, Serialize, Deserialize)]
struct SecretIndex {
    keys: BTreeSet<String>,
}

/// The index at `path`; empty if there is none. A file that does not parse is an
/// error: written over, it would lose the names in it, and a purge would leave the
/// keys it names behind.
fn read_index(path: &Path) -> Result<SecretIndex, AppError> {
    match std::fs::read(path) {
        Ok(bytes) => Ok(serde_json::from_slice(&bytes)?),
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(SecretIndex::default()),
        Err(e) => Err(e.into()),
    }
}

/// The names in the index `file` in `dir` for a purge, each an RDP key behind
/// `prefix`. Any other name is an error, so the purge stops before it deletes a key of
/// another workspace, the identity or a pin. So is a file that does not parse; its
/// error names the file and where it breaks, never a value from it.
fn purge_keys(dir: &Path, file: &str, prefix: &str) -> Result<BTreeSet<String>, AppError> {
    let keys = match read_index(&dir.join(file)) {
        Ok(index) => index.keys,
        Err(e @ AppError::Json(_)) => {
            return Err(AppError::Validation(format!(
                "{file} does not load ({})",
                crate::workspace::failure(&e)
            )))
        }
        Err(e) => return Err(e),
    };
    let own = format!("{prefix}{RDP_KEY_HEAD}");
    if keys.iter().any(|key| !key.starts_with(&own)) {
        return Err(AppError::Validation(format!(
            "{file} names a key that is no RDP password of this workspace"
        )));
    }
    Ok(keys)
}

/// The RDP keys the index in `dir` names, `dir` being the data dir of the workspace
/// whose keyring prefix is `prefix`: what the purge of that workspace deletes.
pub(crate) fn indexed_keys(dir: &Path, prefix: &str) -> Result<BTreeSet<String>, AppError> {
    purge_keys(dir, SECRETS_FILE, prefix)
}

/// The RDP keys without a prefix that purges of migrated workspaces handed over in
/// `base`, the app data dir: what the purge of the last migrated workspace deletes
/// with its own.
pub(crate) fn handed_over_keys(base: &Path) -> Result<BTreeSet<String>, AppError> {
    purge_keys(base, HANDED_OVER_FILE, "")
}

/// The keys from before workspaces that the RDP passwords of `connections`, those of the
/// migrated workspace `workspace`, may stand under with no index naming them: the key with
/// the connection id that versions before R-0431 stored, and the legacy key without it,
/// derived as a load derives them ([`rdp_storage_keys`]). For the purge of the workspace,
/// which hands them over with its indexed keys while another migrated workspace is there;
/// the purge of the last one deletes them. No workspace is left then to read a key without
/// a prefix, so this names the legacy key of a target on this machine too, which no load
/// takes over. A key no connection names stays. None for a workspace made after the
/// migration: its index names each of its keys.
pub(crate) fn unindexed_keys(
    workspace: &Workspace,
    connections: &[Connection],
) -> BTreeSet<String> {
    connections
        .iter()
        .filter(|connection| connection.kind == ConnectionKind::Rdp)
        .filter_map(|connection| rdp_storage_keys(workspace, connection))
        .filter_map(|(key, legacy)| legacy.map(|legacy| [key, legacy]))
        .flatten()
        .collect()
}

/// Hands `keys`, RDP keys without a prefix, over to the purge of the last migrated
/// workspace in `base`, the app data dir, which `handed_over` were handed over to
/// before ([`handed_over_keys`], read before the purge changed a thing).
pub(crate) fn hand_over_keys(
    base: &Path,
    mut handed_over: BTreeSet<String>,
    keys: &BTreeSet<String>,
) -> Result<(), AppError> {
    if keys.iter().any(|key| !key.starts_with(RDP_KEY_HEAD)) {
        return Err(AppError::Validation(
            "only RDP keys without a prefix are handed over".to_string(),
        ));
    }
    if !keys.is_subset(&handed_over) {
        handed_over.extend(keys.iter().cloned());
        crate::storage::write_json_atomic(
            &base.join(HANDED_OVER_FILE),
            &SecretIndex { keys: handed_over },
        )?;
    }
    Ok(())
}

/// Removes the file of the handed over keys in `base`, once they are deleted.
pub(crate) fn forget_handed_over_keys(base: &Path) -> Result<(), AppError> {
    remove_file_if_there(&base.join(HANDED_OVER_FILE))
}

/// Removes the index in `dir`, the data dir of a workspace, once the keys it names
/// are deleted or handed over.
pub(crate) fn remove_index(dir: &Path) -> Result<(), AppError> {
    remove_file_if_there(&dir.join(SECRETS_FILE))
}

fn remove_file_if_there(path: &Path) -> Result<(), AppError> {
    match std::fs::remove_file(path) {
        Err(e) if e.kind() != std::io::ErrorKind::NotFound => Err(e.into()),
        _ => Ok(()),
    }
}

/// Held while an index changes, so two saves in one process keep each other's name;
/// the workspace lock keeps every other process off the file.
static INDEX_LOCK: Mutex<()> = Mutex::new(());

/// Apply `change` to the index in `dir`, the data dir of a workspace, and write it
/// back if `change` says it changed.
fn update_index(
    dir: &Path,
    change: impl FnOnce(&mut BTreeSet<String>) -> bool,
) -> Result<(), AppError> {
    let _held = INDEX_LOCK.lock().unwrap_or_else(PoisonError::into_inner);
    let path = dir.join(SECRETS_FILE);
    let mut index = read_index(&path)?;
    if change(&mut index.keys) {
        crate::storage::write_json_atomic(&path, &index)?;
    }
    Ok(())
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

/// How long the `TERMSRV/…` entry of a start of mstsc holds the stored password (R-0431).
/// A fixed time, not the end of mstsc: the global name serves only the start, and mstsc
/// may ask about the publisher or the certificate before it reads the entry. Deleted too
/// early, mstsc asks for the password. See "Windows-RDP: Ergebnis des Spikes" in
/// `docs/features/desktop-workspaces.md`.
#[cfg_attr(not(target_os = "windows"), allow(dead_code))]
pub const TERMSRV_HOLD: Duration = Duration::from_secs(60);

/// In the comment of every `TERMSRV/…` entry a start writes: `CredWriteW` replaces a generic
/// entry of the same name, so a start writes over no entry without it, and a `Remove` deletes
/// none (Kevin 2026-10-20).
#[cfg_attr(not(target_os = "windows"), allow(dead_code))]
pub const TERMSRV_MARKER: &str = "com.admincave.adminhelper: for one start of mstsc";

/// A step of a start of mstsc on Windows, by [`termsrv_plan`].
#[cfg_attr(not(target_os = "windows"), allow(dead_code))]
#[derive(Debug, PartialEq, Eq)]
pub enum TermsrvStep {
    /// Delete the entry under this name, the generic one and the domain password mstsc
    /// saves itself, with or without the marker.
    Clear(String),
    /// Delete the generic entry under this name if it carries the marker, whichever user it
    /// holds: the rest of an earlier start, which mstsc would take for a start without a stored
    /// password (T39).
    Discard(String),
    /// A generic entry without the marker stays under this name, and mstsc takes it instead of
    /// the stored password; the log says so.
    Keep(String),
    /// Write the stored password under this name: generic, with the marker, for this logon
    /// session only.
    Write(String),
    /// Start mstsc.
    Launch,
    /// Delete the written entry once `after` has passed since the start, and give up the hold of
    /// the start; at once if the start fails.
    Remove { target: String, after: Duration },
}

/// What the generic entry under the `TERMSRV/…` name of a start holds before it starts.
#[cfg_attr(not(target_os = "windows"), allow(dead_code))]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum TermsrvEntry {
    /// No entry.
    Missing,
    /// One with the marker, left by a start that could not remove it, e.g. after a crash.
    Own,
    /// One without the marker: the user's own (`cmdkey`), or the stored password of a version
    /// before R-0431.
    Foreign,
}

#[cfg_attr(not(target_os = "windows"), allow(dead_code))]
impl TermsrvEntry {
    /// The entry whose comment is `comment`; `None` is no entry.
    fn of(comment: Option<&str>) -> Self {
        match comment {
            None => Self::Missing,
            Some(TERMSRV_MARKER) => Self::Own,
            Some(_) => Self::Foreign,
        }
    }
}

/// The `TERMSRV/…` name of the address `host:port`, as this app has always named it: without
/// the port for 3389.
#[cfg_attr(not(target_os = "windows"), allow(dead_code))]
pub fn termsrv_name(host: &str, port: u16) -> String {
    if port == 3389 {
        format!("TERMSRV/{host}")
    } else {
        format!("TERMSRV/{host}:{port}")
    }
}

/// Whether `host`, as the `.rdp` file of a start names it, may be this machine: a loopback or
/// unspecified address or `localhost` ([`crate::tunnel::host_is_loopback`]), also with a port in
/// the host (`host:port`, `[IPv6 address]:port`). A host the check cannot read counts as this
/// machine: deleting its entries costs a password prompt at most, keeping them may hand a
/// password to whatever listens here now.
#[cfg_attr(not(target_os = "windows"), allow(dead_code))]
pub fn termsrv_this_machine(host: &str) -> bool {
    use crate::tunnel::{host_is_loopback, rdp_host_port};

    match host_is_loopback(host) {
        Some(this_machine) => this_machine,
        None => rdp_host_port(host)
            .and_then(|(host, _port)| host_is_loopback(host))
            .unwrap_or(true),
    }
}

/// What a start of mstsc does in the Credential Manager for the address `host:port` it connects
/// to, `loopback` if that may be this machine ([`termsrv_this_machine`]), `entry` being what the
/// generic entry under its name holds (it counts only for another target).
///
/// An entry for this machine goes first, in both types, under every name mstsc may look up and
/// whoever wrote it: a port here may lead to another server by now, and mstsc would send it the
/// password. Those names are both forms of the address in the `.rdp` file and, for a host that
/// carries a port (`host:port`, `[IPv6 address]:port`), those of the host part at either port and
/// without one. An entry for another target stays, it may be the user's own: while one without
/// the marker is there, the start writes nothing and mstsc takes that one; one with the marker is
/// the rest of an earlier start, written over by a start with a stored password and deleted
/// before one without. A stored password is there only for the start.
#[cfg_attr(not(target_os = "windows"), allow(dead_code))]
pub fn termsrv_plan(
    host: &str,
    port: u16,
    loopback: bool,
    entry: TermsrvEntry,
    stored_password: bool,
) -> Vec<TermsrvStep> {
    let target = termsrv_name(host, port);
    let mut steps = Vec::new();
    if loopback {
        // Which name mstsc looks up is not verified (spike, point 4), nor which of the two ports
        // it takes from `full address:s:<host>:<port>:<port>` (T8), so the names of the host part
        // carry either port, 3389 as well.
        let mut names = vec![format!("TERMSRV/{host}:{port}"), format!("TERMSRV/{host}")];
        if let Some((inner, in_host)) = crate::tunnel::rdp_host_port(host) {
            names.extend([
                format!("TERMSRV/{inner}:{in_host}"),
                format!("TERMSRV/{inner}:{port}"),
                format!("TERMSRV/{inner}"),
            ]);
        }
        for name in names {
            let clear = TermsrvStep::Clear(name);
            if !steps.contains(&clear) {
                steps.push(clear);
            }
        }
    } else if !stored_password && entry == TermsrvEntry::Own {
        steps.push(TermsrvStep::Discard(target.clone()));
    }
    let write = stored_password && (loopback || entry != TermsrvEntry::Foreign);
    if stored_password && !write {
        steps.push(TermsrvStep::Keep(target.clone()));
    }
    if write {
        steps.push(TermsrvStep::Write(target.clone()));
    }
    steps.push(TermsrvStep::Launch);
    if write {
        steps.push(TermsrvStep::Remove {
            target,
            after: TERMSRV_HOLD,
        });
    }
    steps
}

/// The Credential Manager as a start of mstsc changes it ([`run_termsrv_plan`]).
#[cfg_attr(not(target_os = "windows"), allow(dead_code))]
pub trait TermsrvStore {
    /// Delete the generic entry and the domain password under `target`, whoever wrote them.
    fn clear(&mut self, target: &str) -> Result<(), AppError>;
    /// Delete the generic entry under `target` if it carries the marker, for whichever user.
    fn discard(&mut self, target: &str) -> Result<(), AppError>;
    /// Write the stored password under `target`: generic, with the marker, for this logon
    /// session only.
    fn write(&mut self, target: &str) -> Result<(), AppError>;
    /// Delete the entry under `target` if it is still the one this start wrote, and give up the
    /// hold of the start ([`hold_termsrv`]).
    fn remove(&mut self, target: &str) -> Result<(), AppError>;
    /// [`Self::remove`] once `after` has passed, or when the process ends before.
    fn remove_after(&mut self, target: &str, after: Duration);
}

/// Runs `steps` against `store`, `launch` starting mstsc. A step that fails, the start of mstsc
/// included, ends the start, and its `Remove` steps run at once: the entry and the hold of a start
/// that did not run go with it, unless the removal fails too.
#[cfg_attr(not(target_os = "windows"), allow(dead_code))]
pub fn run_termsrv_plan(
    steps: &[TermsrvStep],
    store: &mut impl TermsrvStore,
    launch: impl FnOnce() -> Result<(), AppError>,
) -> Result<(), AppError> {
    let mut launch = Some(launch);
    for step in steps {
        let done = match step {
            TermsrvStep::Clear(target) => store.clear(target),
            TermsrvStep::Discard(target) => store.discard(target),
            TermsrvStep::Keep(target) => {
                log::info!(
                    "{target} holds an entry this app did not write; mstsc takes it, the stored \
                     password stays unused"
                );
                Ok(())
            }
            TermsrvStep::Write(target) => store.write(target),
            TermsrvStep::Launch => launch.take().map_or(Ok(()), |launch| launch()),
            TermsrvStep::Remove { target, after } => {
                store.remove_after(target, *after);
                Ok(())
            }
        };
        if let Err(e) = done {
            for step in steps {
                if let TermsrvStep::Remove { target, .. } = step {
                    if let Err(e) = store.remove(target) {
                        log::warn!("{target} stays until the logon session ends: {e}");
                    }
                }
            }
            return Err(e);
        }
    }
    Ok(())
}

/// Who holds `TERMSRV/…` names for the time of a start (T39): the connection of a workspace.
#[cfg_attr(not(target_os = "windows"), allow(dead_code))]
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
struct TermsrvHolder {
    workspace: String,
    connection: String,
}

/// The hold of a start of mstsc on `TERMSRV/…` names, as [`TERMSRV_HOLDS_FILE`] keeps it: for
/// `holder` until `until`, in milliseconds since the Unix epoch, the clock every process of the
/// user reads. The names are in lower case, as host names compare.
#[cfg_attr(not(target_os = "windows"), allow(dead_code))]
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
struct TermsrvHold {
    #[serde(flatten)]
    holder: TermsrvHolder,
    /// Every name mstsc of the start may look up ([`termsrv_names`]).
    lookup: BTreeSet<String>,
    /// The names the start writes.
    write: BTreeSet<String>,
    until: u64,
}

/// How much longer than [`TERMSRV_HOLD`] a hold lasts. It begins before the start deletes and
/// writes the entries and spawns mstsc, the timer of its `Remove` only after that, and the spawn
/// can take seconds (a virus scan of mstsc, a busy machine); the timer may wake late as well. Ten
/// seconds outlast that by far; another connection waits that much longer at most.
#[cfg_attr(not(target_os = "windows"), allow(dead_code))]
const TERMSRV_HOLD_MARGIN: Duration = Duration::from_secs(10);

/// The longest a hold lasts, in milliseconds: [`TERMSRV_HOLD`] and [`TERMSRV_HOLD_MARGIN`].
#[cfg_attr(not(target_os = "windows"), allow(dead_code))]
fn termsrv_hold_millis() -> u64 {
    (TERMSRV_HOLD + TERMSRV_HOLD_MARGIN).as_millis() as u64
}

/// The names of a start with `steps` to `host:port`: every one its mstsc may look up, and those it
/// writes. Which name mstsc looks up at a port other than 3389 is not verified (spike, point 4),
/// so the name of the host without the port counts with that of the address, and so does every
/// name the start deletes. Nor is it verified which of the two ports mstsc takes from a host with
/// a port (`host:port`, `[IPv6 address]:port`, T8), so the names of the host part at either port
/// and without one count as well, for another target as for this machine.
#[cfg_attr(not(target_os = "windows"), allow(dead_code))]
fn termsrv_names(host: &str, port: u16, steps: &[TermsrvStep]) -> (Vec<String>, Vec<String>) {
    let mut lookup = vec![termsrv_name(host, port), format!("TERMSRV/{host}")];
    if let Some((inner, in_host)) = crate::tunnel::rdp_host_port(host) {
        lookup.extend([
            format!("TERMSRV/{inner}:{in_host}"),
            format!("TERMSRV/{inner}:{port}"),
            format!("TERMSRV/{inner}"),
        ]);
    }
    let mut write = Vec::new();
    for step in steps {
        match step {
            TermsrvStep::Clear(name) | TermsrvStep::Discard(name) | TermsrvStep::Keep(name) => {
                lookup.push(name.clone())
            }
            TermsrvStep::Write(name) => {
                lookup.push(name.clone());
                write.push(name.clone());
            }
            TermsrvStep::Launch | TermsrvStep::Remove { .. } => {}
        }
    }
    (lookup, write)
}

/// Whether the hold `held` still stands at `now`: its time is not up, else a start that crashed
/// left it, and no more of it is left than a fresh hold has, with [`TERMSRV_HOLD_MARGIN`] once
/// more for a clock that went back a little since; more, and the clock went back further.
#[cfg_attr(not(target_os = "windows"), allow(dead_code))]
fn termsrv_hold_stands(held: &TermsrvHold, now: u64) -> bool {
    let slack = TERMSRV_HOLD_MARGIN.as_millis() as u64;
    held.until > now && held.until - now <= termsrv_hold_millis() + slack
}

/// What of the hold `held` at `now` stands in the way of a start of `holder` whose mstsc may look
/// up the names `lookup` and which writes `write`: the first name of the start it takes and the
/// time left, or `None`. A hold of `holder` itself never does, the start extends it, nor one that
/// no longer stands ([`termsrv_hold_stands`]). Two starts conflict where one writes a name the
/// mstsc of the other may look up: that mstsc would take the password of the other, or the
/// start would delete the entry of the other. Two starts that only look up a name, two tunnels
/// to this machine at different ports or two starts without a password, do not.
#[cfg_attr(not(target_os = "windows"), allow(dead_code))]
fn termsrv_hold_left<'a, S: AsRef<str>>(
    held: &TermsrvHold,
    now: u64,
    holder: &TermsrvHolder,
    lookup: &'a [S],
    write: &'a [S],
) -> Option<(&'a str, Duration)> {
    if held.holder == *holder || !termsrv_hold_stands(held, now) {
        return None;
    }
    let held_in =
        |names: &BTreeSet<String>, name: &S| names.contains(&name.as_ref().to_lowercase());
    let name = write
        .iter()
        .find(|name| held_in(&held.lookup, name))
        .or_else(|| lookup.iter().find(|name| held_in(&held.write, name)))?;
    Some((name.as_ref(), Duration::from_millis(held.until - now)))
}

/// The error of a start that finds `name` in the hold of another connection for `left`.
#[cfg_attr(not(target_os = "windows"), allow(dead_code))]
fn termsrv_held(name: &str, left: Duration) -> AppError {
    let seconds = left.as_millis().div_ceil(1000);
    AppError::Connection(format!(
        "another RDP connection holds the Windows credential {name} for its start; try again in \
         {seconds} s"
    ))
}

/// In the app data dir, not in a workspace: the holds of every workspace process of the user on
/// `TERMSRV/…` names, read and written under [`TERMSRV_HOLDS_LOCK`].
#[cfg_attr(not(target_os = "windows"), allow(dead_code))]
const TERMSRV_HOLDS_FILE: &str = "termsrv-holds.json";

/// In the app data dir: the lock around every check and change of [`TERMSRV_HOLDS_FILE`].
#[cfg_attr(not(target_os = "windows"), allow(dead_code))]
const TERMSRV_HOLDS_LOCK: &str = "termsrv-holds.lock";

/// What [`TERMSRV_HOLDS_FILE`] holds.
#[cfg_attr(not(target_os = "windows"), allow(dead_code))]
#[derive(Debug, Default, Serialize, Deserialize)]
struct TermsrvHolds {
    holds: Vec<TermsrvHold>,
}

/// Holds the lock of the holds in an app data dir until it drops. A file of its own: on Windows a
/// lock can bar every other handle from the bytes it covers.
#[cfg_attr(not(target_os = "windows"), allow(dead_code))]
struct TermsrvHoldsLock(File);

#[cfg_attr(not(target_os = "windows"), allow(dead_code))]
impl TermsrvHoldsLock {
    /// Opened to read and write (`LockFileEx` wants a handle with either), created 0600 on Unix.
    fn take(base: &Path) -> Result<Self, AppError> {
        fs::create_dir_all(base)?;
        let mut options = fs::OpenOptions::new();
        options.read(true).write(true).create(true).truncate(false);
        #[cfg(unix)]
        std::os::unix::fs::OpenOptionsExt::mode(&mut options, 0o600);
        let file = options.open(base.join(TERMSRV_HOLDS_LOCK))?;
        file.lock()?;
        Ok(Self(file))
    }
}

impl Drop for TermsrvHoldsLock {
    fn drop(&mut self) {
        // Windows frees the lock of a closed handle when it gets round to it; the next start
        // need not wait for that.
        let _ = self.0.unlock();
    }
}

/// The holds in the app data dir `base`, under the lock only; none if there is no file, or it
/// does not parse: only processes of the same user write it, and a file no start can read must
/// not bar a name for good. The log names where it breaks, never a value from it.
#[cfg_attr(not(target_os = "windows"), allow(dead_code))]
fn read_termsrv_holds(base: &Path) -> Result<TermsrvHolds, AppError> {
    let path = base.join(TERMSRV_HOLDS_FILE);
    let bytes = match fs::read(&path) {
        Ok(bytes) => bytes,
        Err(e) if e.kind() == io::ErrorKind::NotFound => return Ok(TermsrvHolds::default()),
        Err(e) => return Err(e.into()),
    };
    match serde_json::from_slice(&bytes) {
        Ok(holds) => Ok(holds),
        Err(e) => {
            log::warn!(
                "{TERMSRV_HOLDS_FILE} does not parse (line {}, column {}) and holds nothing",
                e.line(),
                e.column()
            );
            Ok(TermsrvHolds::default())
        }
    }
}

/// Replaces the holds in the app data dir `base` at once, under the lock only.
#[cfg_attr(not(target_os = "windows"), allow(dead_code))]
fn store_termsrv_holds(base: &Path, holds: &TermsrvHolds) -> Result<(), AppError> {
    crate::storage::write_json_atomic(&base.join(TERMSRV_HOLDS_FILE), holds)
}

/// A hold a start took ([`hold_termsrv`]) in the app data dir `base`.
#[cfg_attr(not(target_os = "windows"), allow(dead_code))]
#[derive(Debug, Clone, PartialEq, Eq)]
struct TakenHold {
    base: PathBuf,
    hold: TermsrvHold,
}

#[cfg_attr(not(target_os = "windows"), allow(dead_code))]
impl TakenHold {
    /// Gives up this hold; every other stays, a later one of the same connection as well.
    fn release(&self) -> Result<(), AppError> {
        let _lock = TermsrvHoldsLock::take(&self.base)?;
        let mut holds = read_termsrv_holds(&self.base)?;
        if let Some(at) = holds.holds.iter().position(|held| *held == self.hold) {
            holds.holds.remove(at);
            store_termsrv_holds(&self.base, &holds)?;
        }
        Ok(())
    }
}

/// Checks a start of `holder` with `steps` to `host:port` against the holds in the app data dir
/// `base` at `now` (milliseconds since the Unix epoch) and takes a hold on its names until `now`
/// plus [`termsrv_hold_millis`]: both under one lock, so of two processes only one gets a name.
/// The start is turned away, with the time left, while a hold of another connection stands in its
/// way ([`termsrv_hold_left`]). Every start holds the names its mstsc may look up, so no other
/// start writes one of them while that mstsc may still read it; one without a password writes
/// nothing, and its hold ends with its time. The hold of a start that writes goes with its
/// `Remove` and is returned for that. A start of the same connection again adds a later hold.
/// Holds that no longer stand go (T39).
#[cfg_attr(not(target_os = "windows"), allow(dead_code))]
fn hold_termsrv(
    base: &Path,
    (host, port): (&str, u16),
    steps: &[TermsrvStep],
    holder: &TermsrvHolder,
    now: u64,
) -> Result<Option<TakenHold>, AppError> {
    let (lookup, write) = termsrv_names(host, port, steps);
    let _lock = TermsrvHoldsLock::take(base)?;
    let mut holds = read_termsrv_holds(base)?;
    holds.holds.retain(|held| termsrv_hold_stands(held, now));
    for held in &holds.holds {
        if let Some((name, left)) = termsrv_hold_left(held, now, holder, &lookup, &write) {
            return Err(termsrv_held(name, left));
        }
    }
    let lowered = |names: &[String]| names.iter().map(|name| name.to_lowercase()).collect();
    let hold = TermsrvHold {
        holder: holder.clone(),
        lookup: lowered(&lookup),
        write: lowered(&write),
        until: now.saturating_add(termsrv_hold_millis()),
    };
    holds.holds.push(hold.clone());
    store_termsrv_holds(base, &holds)?;
    Ok((!write.is_empty()).then(|| TakenHold {
        base: base.to_path_buf(),
        hold,
    }))
}

/// Now in milliseconds since the Unix epoch, the clock of the holds.
#[cfg_attr(not(target_os = "windows"), allow(dead_code))]
fn unix_millis() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_or(0, |since| since.as_millis() as u64)
}

/// An entry a start wrote: its name and the user it holds, which a `Remove` checks first, and the
/// hold the start took ([`hold_termsrv`]).
#[cfg_attr(not(target_os = "windows"), allow(dead_code))]
#[derive(Debug, Clone, PartialEq, Eq)]
struct WrittenTermsrv {
    target: String,
    username: String,
    hold: Option<TakenHold>,
}

#[cfg_attr(not(target_os = "windows"), allow(dead_code))]
impl WrittenTermsrv {
    /// Whether the generic entry under its name, with `comment` and `username`, may still be
    /// the one written: with the marker and for the same user. Any other is not this app's to
    /// delete.
    fn is(&self, comment: &str, username: &str) -> bool {
        TermsrvEntry::of(Some(comment)) == TermsrvEntry::Own && username == self.username
    }

    /// Gives up the hold of the start, once the entry is gone. If that fails, the hold lasts until
    /// its time is up, and only the log says so: the entry is gone all the same.
    fn release(&self) {
        let Some(hold) = &self.hold else {
            return;
        };
        if let Err(e) = hold.release() {
            log::warn!(
                "the hold on {} lasts until its time is up: {e}",
                self.target
            );
        }
    }
}

/// The `Remove` steps of this process that are not due yet: the timer of a start takes its own,
/// the end of the process those left.
#[cfg_attr(not(target_os = "windows"), allow(dead_code))]
struct PendingRemoves {
    next: u64,
    open: Vec<(u64, WrittenTermsrv)>,
}

#[cfg_attr(not(target_os = "windows"), allow(dead_code))]
impl PendingRemoves {
    const fn new() -> Self {
        Self {
            next: 0,
            open: Vec::new(),
        }
    }

    /// Holds `written` until [`Self::take`] with the id this returns, or [`Self::take_all`]. One
    /// open for the same name goes: the start wrote over its entry, and a start of the same
    /// connection extends the time of the entry, which an earlier timer would cut short (T39).
    fn add(&mut self, written: WrittenTermsrv) -> u64 {
        let id = self.next;
        self.next += 1;
        self.open.retain(|(_, open)| open.target != written.target);
        self.open.push((id, written));
        id
    }

    /// The entry held under `id`, unless it was taken before.
    fn take(&mut self, id: u64) -> Option<WrittenTermsrv> {
        let at = self.open.iter().position(|(open, _)| *open == id)?;
        Some(self.open.remove(at).1)
    }

    fn take_all(&mut self) -> Vec<WrittenTermsrv> {
        self.open.drain(..).map(|(_, written)| written).collect()
    }
}

/// The generic `TERMSRV/<address>` of the connection as listed, under which versions before
/// R-0431 stored its RDP password on Windows. As with the key without the id
/// ([`rdp_storage_keys`]), only a migrated workspace has such an entry, and only a connection
/// with a key reads or deletes it.
#[cfg_attr(not(target_os = "windows"), allow(dead_code))]
fn legacy_termsrv(workspace: &Workspace, connection: &Connection) -> Option<String> {
    let (_, legacy) = rdp_storage_keys(workspace, connection)?;
    legacy.map(|_| termsrv_name(&normalized(&connection.host), rdp_port(connection)))
}

/// [`legacy_termsrv`] where it counts as a stored password: not for an address on this machine,
/// whose entries a start deletes before mstsc runs, nor for a connection with a route
/// ([`rdp_route`]).
#[cfg_attr(not(target_os = "windows"), allow(dead_code))]
fn readable_legacy_termsrv(workspace: &Workspace, connection: &Connection) -> Option<String> {
    // The entry names host and port only, and its password was stored for the direct route:
    // a connection through a gateway or without NLA must not take it over.
    legacy_termsrv(workspace, connection)
        .filter(|_| !termsrv_this_machine(&normalized(&connection.host)))
        .filter(|_| rdp_route(connection).is_empty())
}

/// What a start of mstsc does with the entry [`readable_legacy_termsrv`] names, by
/// [`legacy_termsrv_takeover`].
#[cfg_attr(not(target_os = "windows"), allow(dead_code))]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum LegacyTakeover {
    /// Move its password into the app namespace of the workspace, then delete it.
    Take,
    /// Leave it: the connection goes through a tunnel; the log says so.
    Tunnel,
    /// Leave it: it holds the password of another user; the log says so.
    OtherUser,
    /// Leave it.
    Leave,
}

/// Whether a start of mstsc moves the password of a version before R-0431 from the entry
/// [`readable_legacy_termsrv`] names into the app namespace of its workspace, and deletes that
/// entry then (T40, Kevin 2026-10-20): only in a migrated workspace (`legacy_keys`), only while
/// the app namespace holds no password for the connection (`stored`), only from an entry without
/// the marker (`entry`), one with it being the password of a start, maybe of another connection,
/// only for a connection without a tunnel (`via_tunnel`), and only if the entry holds the user of
/// the connection (`entry_user` is `user`, both as a start writes them: `DOMAIN\user`, or `user`
/// without a domain). Versions before R-0431 kept one entry for an address, so it may hold the
/// password of another connection to it, and they never sent it through a tunnel: once in the
/// app namespace, a start would hand it to the endpoint the server of the workspace sets up.
#[cfg_attr(not(target_os = "windows"), allow(dead_code))]
fn legacy_termsrv_takeover(
    legacy_keys: bool,
    stored: bool,
    entry: TermsrvEntry,
    via_tunnel: bool,
    entry_user: &str,
    user: &str,
) -> LegacyTakeover {
    if !legacy_keys || stored || entry != TermsrvEntry::Foreign {
        LegacyTakeover::Leave
    } else if via_tunnel {
        LegacyTakeover::Tunnel
    } else if entry_user != user {
        LegacyTakeover::OtherUser
    } else {
        LegacyTakeover::Take
    }
}

#[cfg(target_os = "windows")]
pub fn rdp_windows_username(connection: &Connection) -> Result<String, AppError> {
    let username = required(&connection.username, "Benutzer")?;
    let domain = normalized(&connection.domain);
    if domain.is_empty() {
        Ok(username)
    } else {
        Ok(format!("{domain}\\{username}"))
    }
}

#[cfg(target_os = "windows")]
pub fn to_utf16_null(value: &str) -> Vec<u16> {
    use std::os::windows::prelude::OsStrExt;
    let mut utf16: Vec<u16> = std::ffi::OsStr::new(value).encode_wide().collect();
    utf16.push(0);
    utf16
}

#[cfg(target_os = "windows")]
pub fn utf16_bytes(value: &str) -> Vec<u8> {
    let mut bytes = Vec::with_capacity(value.encode_utf16().count() * 2);
    for unit in value.encode_utf16() {
        bytes.extend_from_slice(&unit.to_le_bytes());
    }
    bytes
}

/// The comment and the user of the generic credential `target`, `None` if there is none. A
/// value that is no valid UTF-16 reads as empty, so it is never the marker.
#[cfg(target_os = "windows")]
fn windows_generic_entry(target: &str) -> Result<Option<(String, String)>, AppError> {
    windows_generic_read(target, |credential| {
        (
            windows_text(credential.Comment),
            windows_text(credential.UserName),
        )
    })
}

/// A text field of a credential; none, or one that is no valid UTF-16, reads as empty.
#[cfg(target_os = "windows")]
fn windows_text(value: windows::core::PWSTR) -> String {
    if value.is_null() {
        String::new()
    } else {
        unsafe { value.to_string() }.unwrap_or_default()
    }
}

/// The secret of a credential, decoded as [`utf16_bytes`] encodes it.
#[cfg(target_os = "windows")]
fn windows_secret(credential: &windows::Win32::Security::Credentials::CREDENTIALW) -> String {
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
#[cfg(target_os = "windows")]
fn windows_generic_read<T>(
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
#[cfg(target_os = "windows")]
fn windows_generic_read_failed<T>(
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
#[cfg(all(test, target_os = "windows"))]
pub(crate) fn fail_cred_read(code: windows::Win32::Foundation::WIN32_ERROR) -> FailingCredRead {
    FAILING_CRED_READ.set(Some(code));
    FailingCredRead(())
}

/// The guard of [`fail_cred_read`].
#[cfg(all(test, target_os = "windows"))]
#[must_use = "CredReadW fails as long as its guard lives"]
pub(crate) struct FailingCredRead(());

#[cfg(all(test, target_os = "windows"))]
impl Drop for FailingCredRead {
    fn drop(&mut self) {
        FAILING_CRED_READ.set(None);
    }
}

#[cfg(all(test, target_os = "windows"))]
thread_local! {
    /// The code of [`fail_cred_read`] on this thread, `None` without a guard.
    static FAILING_CRED_READ: std::cell::Cell<Option<windows::Win32::Foundation::WIN32_ERROR>> =
        const { std::cell::Cell::new(None) };
}

/// The secret stored under `target` by `windows_store_credential`, `None` if there is none
/// (`ERROR_NOT_FOUND`); any other failure of `CredReadW` is an error.
#[cfg(target_os = "windows")]
pub(crate) fn windows_try_read_credential(target: &str) -> Result<Option<String>, AppError> {
    windows_generic_read(target, windows_secret)
}

/// Reads the secret stored under `target` by `windows_store_credential`. The
/// blob is the value encoded as UTF-16LE bytes (see `utf16_bytes`), so decode it
/// back the same way. Mirrors the `CredReadW`/`CredFree` pattern of
/// `windows_generic_read`. Only the tests read a single entry this way; the app reads through
/// `keyring_store`, which puts a large value back together from its parts.
#[cfg(all(target_os = "windows", test))]
pub fn windows_read_credential(target: &str) -> Result<String, AppError> {
    use std::ptr::null_mut;
    use windows::core::PCWSTR;
    use windows::Win32::Foundation::GetLastError;
    use windows::Win32::Security::Credentials::{
        CredFree, CredReadW, CREDENTIALW, CRED_TYPE_GENERIC,
    };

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
        let err = unsafe { GetLastError() };
        return Err(AppError::Keyring(format!(
            "Credential Manager Fehler: {}",
            err.0
        )));
    }

    // Copy the blob out before freeing the credential.
    let value = windows_secret(unsafe { &*credential_ptr });
    unsafe { CredFree(credential_ptr as *const _) };
    Ok(value)
}

#[cfg(target_os = "windows")]
pub fn windows_store_credential(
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
#[cfg(target_os = "windows")]
fn windows_write_credential(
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

#[cfg(target_os = "windows")]
pub fn windows_delete_credential(target: &str) -> Result<(), AppError> {
    use windows::Win32::Security::Credentials::CRED_TYPE_GENERIC;

    windows_delete_credential_of(target, CRED_TYPE_GENERIC)
}

/// Deletes the credential `target` of the type `kind`; a missing one is no error.
#[cfg(target_os = "windows")]
fn windows_delete_credential_of(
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

/// What the generic entry under the `TERMSRV/…` name `target` is to a start.
#[cfg(target_os = "windows")]
fn windows_termsrv_entry(target: &str) -> Result<TermsrvEntry, AppError> {
    let found = windows_generic_entry(target)?;
    Ok(TermsrvEntry::of(
        found.as_ref().map(|(comment, _)| comment.as_str()),
    ))
}

/// Deletes the entry a start wrote, if the generic entry under its name is still that one
/// ([`WrittenTermsrv::is`]); another one, or none, stays as it is. Then the hold of the start
/// goes; an error is the entry's alone.
#[cfg(target_os = "windows")]
fn windows_remove_termsrv(written: &WrittenTermsrv) -> Result<(), AppError> {
    if let Some((comment, username)) = windows_generic_entry(&written.target)? {
        if written.is(&comment, &username) {
            windows_delete_credential(&written.target)?;
        }
    }
    written.release();
    Ok(())
}

#[cfg(target_os = "windows")]
static PENDING_REMOVES: Mutex<PendingRemoves> = Mutex::new(PendingRemoves::new());

/// Runs the `Remove` steps that are not due yet at once, as the process ends
/// (`RunEvent::Exit`) and their timers with it.
#[cfg(target_os = "windows")]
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
#[cfg(target_os = "windows")]
struct WindowsTermsrv<'a> {
    username: String,
    password: &'a str,
    hold: Option<TakenHold>,
}

#[cfg(target_os = "windows")]
impl WindowsTermsrv<'_> {
    fn written(&self, target: &str) -> WrittenTermsrv {
        WrittenTermsrv {
            target: target.to_string(),
            username: self.username.clone(),
            hold: self.hold.clone(),
        }
    }
}

#[cfg(target_os = "windows")]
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
#[cfg(target_os = "windows")]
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
#[cfg(target_os = "windows")]
fn legacy_termsrv_stored(ctx: &AppContext, connection: &Connection) -> Result<bool, AppError> {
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
#[cfg(target_os = "windows")]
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
#[cfg(target_os = "windows")]
fn windows_remove_legacy_termsrv(target: &str, user: &str) -> Result<(), AppError> {
    if let Some((comment, entry_user)) = windows_generic_entry(target)? {
        if TermsrvEntry::of(Some(comment.as_str())) == TermsrvEntry::Foreign && entry_user == user {
            windows_delete_credential(target)?;
        }
    }
    Ok(())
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
