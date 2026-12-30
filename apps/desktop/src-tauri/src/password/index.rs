// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//! The names of the RDP keys in the keyring, never a secret: which keys the purge of a workspace
//! deletes.

use std::collections::BTreeSet;
use std::fs;
use std::io;
use std::path::Path;
use std::sync::{Mutex, PoisonError};

use serde::{Deserialize, Serialize};

use crate::error::AppError;
use crate::models::{Connection, ConnectionKind};
use crate::workspace::Workspace;

use super::rdp_storage_keys;

/// In the data dir of a workspace: the names of its RDP keys in the keyring, never
/// a secret (R-0431). The keyring cannot list its entries, so deleting a workspace
/// deletes the keys named here ([`indexed_keys`]). A migrated workspace names a key
/// from before workspaces once it loads it ([`load_password_keyring`]); those it never
/// loads, its purge finds through its connections ([`unindexed_keys`]). The names of a
/// migrated workspace carry no
/// prefix, as the keys of every migrated workspace: while another migrated workspace
/// is there that may use them too, its purge hands them over ([`HANDED_OVER_FILE`]),
/// and the purge of the last migrated workspace deletes them.
pub(super) const SECRETS_FILE: &str = "secrets.json";

/// In the app data dir: the names of RDP keys without a prefix whose migrated
/// workspace was deleted while another migrated workspace was there; the purge of the
/// last migrated workspace deletes these keys with its own, then this file. Only the
/// purge writes it, and one purge runs at a time (`launcher::delete`).
pub(super) const HANDED_OVER_FILE: &str = "legacy-secrets.json";

/// How every RDP key begins behind the keyring prefix of its workspace
/// ([`rdp_storage_key`]).
pub(super) const RDP_KEY_HEAD: &str = "rdp|";

/// What [`SECRETS_FILE`] and [`HANDED_OVER_FILE`] hold.
#[derive(Default, Serialize, Deserialize)]
pub(super) struct SecretIndex {
    pub(super) keys: BTreeSet<String>,
}

/// The index at `path`; empty if there is none. A file that does not parse is an
/// error: written over, it would lose the names in it, and a purge would leave the
/// keys it names behind.
pub(super) fn read_index(path: &Path) -> Result<SecretIndex, AppError> {
    match fs::read(path) {
        Ok(bytes) => Ok(serde_json::from_slice(&bytes)?),
        Err(e) if e.kind() == io::ErrorKind::NotFound => Ok(SecretIndex::default()),
        Err(e) => Err(e.into()),
    }
}

/// The names in the index `file` in `dir` for a purge, each an RDP key behind
/// `prefix`. Any other name is an error, so the purge stops before it deletes a key of
/// another workspace, the identity or a pin. So is a file that does not parse; its
/// error names the file and where it breaks, never a value from it.
pub(super) fn purge_keys(
    dir: &Path,
    file: &str,
    prefix: &str,
) -> Result<BTreeSet<String>, AppError> {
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

pub(super) fn remove_file_if_there(path: &Path) -> Result<(), AppError> {
    match fs::remove_file(path) {
        Err(e) if e.kind() != io::ErrorKind::NotFound => Err(e.into()),
        _ => Ok(()),
    }
}

/// Held while an index changes, so two saves in one process keep each other's name;
/// the workspace lock keeps every other process off the file.
pub(super) static INDEX_LOCK: Mutex<()> = Mutex::new(());

/// Apply `change` to the index in `dir`, the data dir of a workspace, and write it
/// back if `change` says it changed.
pub(super) fn update_index(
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
