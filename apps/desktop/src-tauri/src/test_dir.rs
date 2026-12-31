// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//! A test's directory in the temp dir, removed when the test ends, also by a failed assert.

use std::path::{Path, PathBuf};

pub struct RemovedDir(pub PathBuf);

impl std::ops::Deref for RemovedDir {
    type Target = Path;
    fn deref(&self) -> &Path {
        &self.0
    }
}

impl AsRef<Path> for RemovedDir {
    fn as_ref(&self) -> &Path {
        &self.0
    }
}

impl Drop for RemovedDir {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}
