// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//! What belongs to this process and the workspace it serves ([`AppContext`], R-0710): the
//! workspace, the directories its data lies in and the keyring its secrets lie in. Built once
//! at start (`main.rs`), kept as managed state and passed down as a parameter, so a signature
//! says what a function depends on, and a test hands in a context of its own, whatever thread
//! the code runs on.

use std::path::{Path, PathBuf};
use std::sync::Arc;

use crate::enrollment::IdentityCell;
use crate::error::AppError;
use crate::http_client::ClientCache;
use crate::keyring_store::SecretStore;
use crate::tofu::Pins;
use crate::workspace::Workspace;

/// Cheap to clone (one `Arc`): a command hands a clone to the blocking pool.
#[derive(Clone)]
pub struct AppContext(Arc<Inner>);

struct Inner {
    /// None in the launcher.
    workspace: Option<Workspace>,
    base: PathBuf,
    local_base: PathBuf,
    secrets: Arc<dyn SecretStore>,
    pins: Arc<Pins>,
    identity: IdentityCell,
    clients: ClientCache,
}

impl AppContext {
    /// `workspace` is the one this process holds, none in the launcher; `base` the app data
    /// dir, `local_base` the local one (on Windows the one that does not roam with the profile,
    /// elsewhere the same).
    pub fn new(
        workspace: Option<Workspace>,
        base: PathBuf,
        local_base: PathBuf,
        secrets: Arc<dyn SecretStore>,
    ) -> Self {
        Self(Arc::new(Inner {
            workspace,
            base,
            local_base,
            secrets,
            pins: Arc::default(),
            identity: IdentityCell::default(),
            clients: ClientCache::default(),
        }))
    }

    /// The workspace of this process. The launcher has none, and whatever hangs on a workspace
    /// (data paths, keyring prefixes) fails closed on this error.
    pub fn workspace(&self) -> Result<&Workspace, AppError> {
        self.0.workspace.as_ref().ok_or_else(|| {
            AppError::Validation("no workspace in this process (launcher)".to_string())
        })
    }

    /// The data dir of the workspace of this process. The launcher has none: an error, so
    /// nothing a workspace keeps lands in the app data dir.
    pub fn workspace_dir(&self) -> Result<PathBuf, AppError> {
        Ok(self.workspace()?.data_dir(self.base()))
    }

    /// The app data dir, which every process of the device shares.
    pub fn base(&self) -> &Path {
        &self.0.base
    }

    /// The local app data dir.
    pub fn local_base(&self) -> &Path {
        &self.0.local_base
    }

    /// Where the secrets lie: the OS keyring.
    pub fn secrets(&self) -> &Arc<dyn SecretStore> {
        &self.0.secrets
    }

    /// The certificate pins this process knows.
    pub fn pins(&self) -> &Arc<Pins> {
        &self.0.pins
    }

    /// The device identity as read from the keyring.
    pub fn identity(&self) -> &IdentityCell {
        &self.0.identity
    }

    /// The HTTP client this process keeps between requests.
    pub fn clients(&self) -> &ClientCache {
        &self.0.clients
    }
}

#[cfg(test)]
impl AppContext {
    /// The process of `workspace` (none: the launcher) on `base`, without a keyring.
    pub fn for_test(base: &Path, workspace: Option<Workspace>) -> Self {
        Self::with_secrets(base, workspace, crate::keyring_store::NoKeyring)
    }

    /// The process of a workspace `id` made after the migration, on `base`, without a keyring.
    pub fn of(base: &Path, id: &str) -> Self {
        Self::for_test(base, Some(Workspace::for_test(id)))
    }

    /// A workspace without a keyring, for requests that keep nothing: a file written to its
    /// data dir fails.
    pub fn blank() -> Self {
        Self::of(Path::new("/nonexistent"), "w-0a1b2c3d")
    }

    /// [`AppContext::for_test`] with the keyring `secrets`.
    pub fn with_secrets(
        base: &Path,
        workspace: Option<Workspace>,
        secrets: impl SecretStore + 'static,
    ) -> Self {
        Self::new(
            workspace,
            base.to_path_buf(),
            base.to_path_buf(),
            Arc::new(secrets),
        )
    }
}

#[cfg(test)]
mod tests {
    use std::path::Path;

    use super::AppContext;
    use crate::error::AppError;
    use crate::keyring_store::MemoryKeyring;
    use crate::workspace::Workspace;

    #[test]
    fn the_launcher_has_no_workspace_and_no_workspace_dir() {
        let launcher = AppContext::for_test(Path::new("/data"), None);
        assert!(matches!(
            launcher.workspace(),
            Err(AppError::Validation(message)) if message == "no workspace in this process (launcher)"
        ));
        assert!(launcher.workspace_dir().is_err());
        assert_eq!(launcher.base(), Path::new("/data"));
    }

    // Before R-0710 a test saw its workspace and its keyring on its own thread only: this very
    // code found the launcher and no keyring here.
    #[tokio::test(flavor = "multi_thread", worker_threads = 2)]
    async fn the_context_is_the_same_on_every_thread() {
        let keyring = MemoryKeyring::default();
        let ctx = AppContext::with_secrets(
            Path::new("/data"),
            Some(Workspace::for_test("w-0000000a")),
            keyring.clone(),
        );
        let work = |ctx: AppContext, key: &'static str| {
            move || {
                ctx.secrets().set(key, "secret").unwrap();
                ctx.workspace_dir().unwrap()
            }
        };
        let dir = Path::new("/data").join("workspaces").join("w-0000000a");
        let blocking = tokio::task::spawn_blocking(work(ctx.clone(), "blocking"));
        assert_eq!(blocking.await.unwrap(), dir);
        let on_worker = work(ctx.clone(), "worker");
        assert_eq!(tokio::spawn(async move { on_worker() }).await.unwrap(), dir);
        for key in ["blocking", "worker"] {
            assert_eq!(keyring.get(key).as_deref(), Some("secret"), "{key}");
        }
    }

    #[test]
    fn two_contexts_share_no_workspace_and_no_secret() {
        let context = |id: &str| {
            AppContext::with_secrets(
                Path::new("/data"),
                Some(Workspace::for_test(id)),
                MemoryKeyring::default(),
            )
        };
        let (a, b) = (context("a"), context("b"));
        a.secrets().set("key", "of a").unwrap();
        assert_eq!(b.secrets().try_get("key").unwrap(), None);
        assert_ne!(a.workspace_dir().unwrap(), b.workspace_dir().unwrap());
    }
}
