// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//! Making and editing a workspace.

use std::fs;
use std::path::Path;
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{SystemTime, UNIX_EPOCH};

use sha2::{Digest, Sha256};

use crate::context::AppContext;
use crate::enrollment;
use crate::error::AppError;
use crate::models::{Settings, SyncMode, WorkspaceDraft};
use crate::validation::{validate_https_url, validate_server_url_secure};
use crate::workspace::{
    self, acquire, server_origin, Meta, Registry, RegistryEntry, Workspace, WorkspaceId, PALETTE,
};

use super::{load_registry, make_private_dir, partial, paths_of, registry_guard};

/// The longest name of a workspace, in characters.
const NAME_MAX_CHARS: usize = 40;

/// Makes the workspace `draft` describes, or edits the one it names, and gives its id. A new
/// workspace has keyring keys of its own (`legacyKeys: false`). An edit takes the name, colour
/// and URL, only while the workspace is closed, never another kind, and no URL of another server
/// while the workspace has a device identity. The draft is checked here, without a network call.
pub fn save(ctx: &AppContext, draft: &WorkspaceDraft) -> Result<WorkspaceId, AppError> {
    let base = ctx.base();
    let (name, url) = checked(draft)?;
    let _guard = registry_guard();
    let mut registry = load_registry(base)?;
    let Some(id) = &draft.id else {
        let defaults = Settings::default();
        let meta = Meta {
            kind: draft.kind.clone(),
            name,
            color: draft.color.clone(),
            url,
            interval_minutes: defaults.interval_minutes,
            allow_self_signed_certs: defaults.allow_self_signed_certs,
            last_username: None,
            legacy_keys: false,
            favorite_connections: Vec::new(),
            open_sessions: Vec::new(),
            snippets: None,
            probe_reachability: defaults.probe_reachability,
        };
        return create(base, &mut registry, &meta);
    };
    edit(ctx, &registry, id, draft, name, url)
}

/// The name and URL of `draft` as a workspace keeps them: trimmed, a blank URL none. An error
/// for a name, colour or URL the workspace cannot take.
fn checked(draft: &WorkspaceDraft) -> Result<(String, Option<String>), AppError> {
    if draft.name.chars().any(char::is_control) {
        return Err(AppError::Validation(
            "a workspace name holds no control characters".to_string(),
        ));
    }
    let name = draft.name.trim();
    if !(1..=NAME_MAX_CHARS).contains(&name.chars().count()) {
        return Err(AppError::Validation(format!(
            "a workspace name has 1 to {NAME_MAX_CHARS} characters"
        )));
    }
    if !PALETTE.contains(&draft.color.as_str()) {
        return Err(AppError::Validation(
            "a workspace takes one of the colours of the palette".to_string(),
        ));
    }
    let url = draft
        .url
        .as_deref()
        .map(str::trim)
        .filter(|url| !url.is_empty());
    match (&draft.kind, url) {
        (_, None) => {}
        (SyncMode::Server, Some(url)) => validate_server_url_secure(url)?,
        (SyncMode::Sync, Some(url)) => validate_https_url(url)?,
        (SyncMode::Local, Some(_)) => {
            return Err(AppError::Validation(
                "a local workspace has no URL".to_string(),
            ))
        }
    }
    Ok((name.to_string(), url.map(String::from)))
}

/// Builds the new workspace `meta` describes in a directory of its own, names it and adds it to
/// `registry`. Until the registry names it, no process opens it, and a build that fails leaves
/// nothing behind.
pub(super) fn create(
    base: &Path,
    registry: &mut Registry,
    meta: &Meta,
) -> Result<WorkspaceId, AppError> {
    let id = new_id(|id| is_taken(base, registry, id))?;
    let dir = paths_of(&id).data_dir(base);
    let partial = partial(&dir);
    make_private_dir(&partial)?;
    let placed = meta
        .store(&partial)
        .and_then(|()| fs::rename(&partial, &dir).map_err(AppError::from));
    if placed.is_err() {
        let _ = fs::remove_dir_all(&partial);
    }
    placed?;
    registry.workspaces.push(RegistryEntry { id: id.clone() });
    if let Err(e) = registry.store(base) {
        let _ = fs::remove_dir_all(&dir);
        return Err(e);
    }
    Ok(id)
}

/// Gives the workspace `id` the `name` and `url` checked from `draft`, and its colour. A `url`
/// that is the URL of the workspace as the webview got it (`workspace::shown_url`, none for a
/// URL that does not parse) keeps the URL it has. Its lock is held until the edit is written: no
/// process opens the workspace in between.
pub(super) fn edit(
    ctx: &AppContext,
    registry: &Registry,
    id: &WorkspaceId,
    draft: &WorkspaceDraft,
    name: String,
    url: Option<String>,
) -> Result<WorkspaceId, AppError> {
    let (ws, base) = (paths_of(id), ctx.base());
    let dir = ws.data_dir(base);
    if !registry.workspaces.iter().any(|entry| entry.id == *id) || !dir.try_exists()? {
        return Err(AppError::Validation(format!("there is no workspace {id}")));
    }
    let Some(_lock) = acquire(&ws.lock_path(base))? else {
        return Err(AppError::Validation(format!(
            "the workspace {id} is open; close it to edit it"
        )));
    };
    let meta = workspace::load_meta(id, &dir)?;
    if meta.kind != draft.kind {
        return Err(AppError::Validation(
            "the kind of a workspace stays as it was made".to_string(),
        ));
    }
    // The editor sends the URL back as it got it when the user left it alone; taken as it is,
    // the user, the query and the fragment the webview never saw would be lost.
    let url = if url == meta.url.as_deref().and_then(workspace::shown_url) {
        meta.url.clone()
    } else {
        url
    };
    let edited = Meta {
        name,
        color: draft.color.clone(),
        url,
        ..meta.clone()
    };
    // A purge revokes the identity at the URL the workspace has then: another server would be
    // asked to revoke what it never issued, and its yes would read as a revoke.
    if edited.url != meta.url && server_origin(&edited) != server_origin(&meta) {
        let ws = Workspace {
            id: id.clone(),
            name: meta.name.clone(),
            legacy_keys: meta.legacy_keys,
        };
        if enrollment::holds_identity(ctx.secrets().as_ref(), &ws.keyring_prefix())? {
            return Err(AppError::Validation(format!(
                "the workspace {id} has a device identity of its server; reset the identity in \
                 the workspace before its URL names another server, or make a new workspace"
            )));
        }
    }
    if edited != meta {
        edited.store(&dir)?;
    }
    Ok(id.clone())
}

/// Whether `id` is in use in `base`: named by `registry`, or with a directory, finished or not,
/// that a failed run may have left.
pub(super) fn is_taken(
    base: &Path,
    registry: &Registry,
    id: &WorkspaceId,
) -> Result<bool, AppError> {
    let dir = paths_of(id).data_dir(base);
    Ok(registry.workspaces.iter().any(|entry| entry.id == *id)
        || dir.try_exists()?
        || partial(&dir).try_exists()?)
}

/// Feeds every candidate id: no two in one process hash the same input.
static ID_SEQUENCE: AtomicU64 = AtomicU64::new(0);

/// The first id `w-<8 hex>` that `taken` lets pass.
pub(super) fn new_id(
    taken: impl Fn(&WorkspaceId) -> Result<bool, AppError>,
) -> Result<WorkspaceId, AppError> {
    loop {
        let id = id_candidate()?;
        if !taken(&id)? {
            return Ok(id);
        }
    }
}

/// `w-` and the first 8 hex digits of a hash of the time, the pid and a sequence. Two launchers,
/// or two calls of one, hash different input; 32 bits can still collide, which [`new_id`]
/// catches.
fn id_candidate() -> Result<WorkspaceId, AppError> {
    let nanos = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_or(0, |since| since.as_nanos());
    let mut hash = Sha256::new();
    hash.update(nanos.to_le_bytes());
    hash.update(std::process::id().to_le_bytes());
    hash.update(ID_SEQUENCE.fetch_add(1, Ordering::Relaxed).to_le_bytes());
    let digest = hash.finalize();
    let head = u32::from_be_bytes([digest[0], digest[1], digest[2], digest[3]]);
    WorkspaceId::parse(&format!("w-{head:08x}"))
}
