// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//! Central OS-keyring backend shared by every security module (auth session,
//! enrollment identity, TOFU pins). It collapses the per-module `#[cfg(unix)]` /
//! `#[cfg(windows)]` dispatch and the duplicated service constant into one place,
//! so a change to error handling, the service name, or the Windows persist flag
//! happens once instead of drifting across four copies.
//!
//! On Unix this is the `keyring` crate; on Windows it delegates to the Windows
//! Credential Manager wrappers in [`crate::password`] (the platform storage
//! layer). The RDP passwords live here on Windows as well (R-0431); only for a
//! start of `mstsc.exe` does `password` write a `TERMSRV/` entry of its own,
//! which mstsc reads, and removes it after the start (`password::termsrv_plan`).
//!
//! Code reaches a store as a [`SecretStore`]: the one of its
//! [`AppContext`](crate::context::AppContext) (R-0710), or through the free functions here,
//! which modules without a context still call. A test hands in a [`MemoryKeyring`]; for the free
//! functions [`memory`] switches this thread's keyring to an empty map for as long as its guard
//! lives (R-0294). Without the guard a test build answers like a platform without a store
//! ([`NoKeyring`]), so no test reaches the OS store (R-0327).

use crate::error::AppError;

/// Credential-store service/collection every app secret lives under.
pub const SERVICE: &str = "com.admincave.adminhelper";

/// Run the keyring call `f` from synchronous code that may sit on a worker of the async
/// runtime (the TLS handshake, the first read of the identity): a keyring call blocks its
/// thread (D-Bus under Linux), so on a multi-thread runtime the worker hands its tasks on
/// first (`block_in_place`, R-2042). A current-thread runtime cannot do that and no runtime
/// needs it: there `f` runs directly. Async code uses `spawn_blocking` instead.
pub fn blocking<T>(f: impl FnOnce() -> T) -> T {
    use tokio::runtime::{Handle, RuntimeFlavor};
    match Handle::try_current().map(|handle| handle.runtime_flavor()) {
        Ok(RuntimeFlavor::MultiThread) => tokio::task::block_in_place(f),
        _ => f(),
    }
}

/// Where the secrets of the app lie: the keyring of the OS ([`OsKeyring`]); in a test a map in
/// memory ([`MemoryKeyring`]) or nothing at all ([`NoKeyring`]). An
/// [`AppContext`](crate::context::AppContext) carries it.
pub trait SecretStore: Send + Sync {
    /// Store `value` under `key`.
    fn set(&self, key: &str, value: &str) -> Result<(), AppError>;
    /// Read a stored secret: `Ok(None)` is "no entry", a real read failure an `Err`. A security
    /// check that fails open on `None` (the TOFU pin capture, 3.60) must not take one for the
    /// other.
    fn try_get(&self, key: &str) -> Result<Option<String>, AppError>;
    /// Delete a stored secret; a missing entry is success, a real store error is not.
    fn delete(&self, key: &str) -> Result<(), AppError>;
}

/// The keyring of the OS. `main` makes the one of the context, the free functions here use it
/// outside of tests: no test reaches the store of the user who runs it (R-0327).
pub struct OsKeyring;

impl SecretStore for OsKeyring {
    fn set(&self, key: &str, value: &str) -> Result<(), AppError> {
        os_set(key, value)
    }

    fn try_get(&self, key: &str) -> Result<Option<String>, AppError> {
        os_try_get(key)
    }

    fn delete(&self, key: &str) -> Result<(), AppError> {
        os_delete(key)
    }
}

/// Store a secret under `key`.
pub fn set(key: &str, value: &str) -> Result<(), AppError> {
    #[cfg(test)]
    return thread_keyring::current().set(key, value);
    #[cfg(not(test))]
    OsKeyring.set(key, value)
}

/// What the in-memory keyring of a test holds, also while it is locked.
#[cfg(test)]
pub fn get(key: &str) -> Option<String> {
    thread_keyring::memory()?.get(key)
}

/// Read a stored secret; a real read failure is an `Err`, not `None` (see [`os_try_get`]).
pub fn try_get(key: &str) -> Result<Option<String>, AppError> {
    #[cfg(test)]
    return thread_keyring::current().try_get(key);
    #[cfg(not(test))]
    OsKeyring.try_get(key)
}

/// Delete a stored secret; a missing entry is success (see [`os_delete`]).
pub fn delete(key: &str) -> Result<(), AppError> {
    #[cfg(test)]
    return thread_keyring::current().delete(key);
    #[cfg(not(test))]
    OsKeyring.delete(key)
}

/// While the guard lives, this thread's keyring is a map in memory, empty at the
/// start; dropping the guard throws it away and switches back to no store. One
/// thread, one map: each `#[test]` and each current-thread `#[tokio::test]` has its
/// own, so tests share nothing.
#[cfg(test)]
pub fn memory() -> ThreadKeyring {
    let keyring = MemoryKeyring::default();
    thread_keyring::switch(Some(keyring.clone()));
    ThreadKeyring(keyring)
}

/// Stored in the in-memory keyring, an entry that is there but cannot be read, as one of the
/// Credential Manager with a missing part: a read fails, setting and deleting it work.
#[cfg(test)]
pub const DAMAGED: &str = "\0damaged";

/// Like [`DAMAGED`], but the read fails as any other does, while the other entries can be read.
#[cfg(test)]
pub const REFUSED: &str = "\0refused";

/// A platform without a store: `set` fails, `try_get` finds nothing, `delete` succeeds.
#[cfg(test)]
pub struct NoKeyring;

#[cfg(test)]
impl SecretStore for NoKeyring {
    fn set(&self, _key: &str, _value: &str) -> Result<(), AppError> {
        Err(AppError::Keyring(
            "no keyring in this test: take a MemoryKeyring".to_string(),
        ))
    }

    fn try_get(&self, _key: &str) -> Result<Option<String>, AppError> {
        Ok(None)
    }

    fn delete(&self, _key: &str) -> Result<(), AppError> {
        Ok(())
    }
}

/// A keyring in memory for one test, empty at the start. Its clones share the entries: the test
/// keeps one and hands the other to the code under test, on whatever thread that runs.
#[cfg(test)]
#[derive(Clone, Default)]
pub struct MemoryKeyring(std::sync::Arc<MemoryEntries>);

#[cfg(test)]
#[derive(Default)]
struct MemoryEntries {
    entries: std::sync::Mutex<std::collections::HashMap<String, String>>,
    locked: std::sync::atomic::AtomicBool,
}

#[cfg(test)]
impl MemoryKeyring {
    /// From now on every read fails, as with a locked keyring.
    pub fn lock(&self) {
        self.0
            .locked
            .store(true, std::sync::atomic::Ordering::SeqCst);
    }

    /// What the keyring holds under `key`, also while it is locked.
    pub fn get(&self, key: &str) -> Option<String> {
        self.entries().get(key).cloned()
    }

    fn entries(&self) -> std::sync::MutexGuard<'_, std::collections::HashMap<String, String>> {
        self.0.entries.lock().unwrap_or_else(|e| e.into_inner())
    }
}

#[cfg(test)]
impl SecretStore for MemoryKeyring {
    fn set(&self, key: &str, value: &str) -> Result<(), AppError> {
        self.entries().insert(key.to_string(), value.to_string());
        Ok(())
    }

    fn try_get(&self, key: &str) -> Result<Option<String>, AppError> {
        if self.0.locked.load(std::sync::atomic::Ordering::SeqCst) {
            return Err(AppError::Keyring("locked".to_string()));
        }
        match self.get(key).as_deref() {
            Some(DAMAGED) => Err(AppError::KeyringDamaged("damaged entry".to_string())),
            Some(REFUSED) => Err(AppError::Keyring("refused entry".to_string())),
            value => Ok(value.map(String::from)),
        }
    }

    fn delete(&self, key: &str) -> Result<(), AppError> {
        self.entries().remove(key);
        Ok(())
    }
}

/// The guard of [`memory`].
#[cfg(test)]
#[must_use = "the in-memory keyring lasts as long as its guard"]
pub struct ThreadKeyring(MemoryKeyring);

#[cfg(test)]
impl std::ops::Deref for ThreadKeyring {
    type Target = MemoryKeyring;

    fn deref(&self) -> &MemoryKeyring {
        &self.0
    }
}

#[cfg(test)]
impl Drop for ThreadKeyring {
    fn drop(&mut self) {
        thread_keyring::switch(None);
    }
}

#[cfg(test)]
mod thread_keyring {
    use std::cell::{Cell, RefCell};

    use super::{MemoryKeyring, NoKeyring, SecretStore};

    thread_local! {
        static KEYRING: RefCell<Option<MemoryKeyring>> = const { RefCell::new(None) };
        static EPOCH: Cell<u64> = const { Cell::new(0) };
    }

    pub(super) fn memory() -> Option<MemoryKeyring> {
        KEYRING.with(|keyring| keyring.borrow().clone())
    }

    /// The keyring of this thread: the one of its guard, else none.
    pub(super) fn current() -> Box<dyn SecretStore> {
        match memory() {
            Some(keyring) => Box::new(keyring),
            None => Box::new(NoKeyring),
        }
    }

    pub(super) fn switch(keyring: Option<MemoryKeyring>) {
        KEYRING.with(|current| *current.borrow_mut() = keyring);
        EPOCH.with(|epoch| epoch.set(epoch.get() + 1));
    }

    pub(super) fn epoch() -> u64 {
        EPOCH.with(|epoch| epoch.get())
    }
}

/// Which in-memory keyring this thread has: it changes with every [`memory`] guard, so a
/// cache of keyring contents (the held device identity) can tell a test's keyring from the
/// one of an earlier test on the same thread.
#[cfg(test)]
pub fn memory_epoch() -> u64 {
    thread_keyring::epoch()
}

/// The keyring entry for `key`, in a store built for this call: a store holds one Secret
/// Service connection, and one kept for the process would stay broken once the daemon restarts.
#[cfg(unix)]
fn os_entry(key: &str) -> keyring_core::Result<keyring_core::Entry> {
    use keyring_core::api::CredentialStoreApi;
    #[cfg(target_os = "macos")]
    let store = apple_native_keyring_store::keychain::Store::new()?;
    #[cfg(not(target_os = "macos"))]
    let store = zbus_secret_service_keyring_store::Store::new()?;
    store.build(SERVICE, key, None)
}

#[cfg(unix)]
fn os_set(key: &str, value: &str) -> Result<(), AppError> {
    os_entry(key)
        .and_then(|entry| entry.set_password(value))
        .map_err(|e| AppError::Keyring(e.to_string()))
}

#[cfg(target_os = "windows")]
fn os_set(key: &str, value: &str) -> Result<(), AppError> {
    parted::set(&parted::CredentialManager, key, value)
}

#[cfg(not(any(unix, target_os = "windows")))]
fn os_set(_key: &str, _value: &str) -> Result<(), AppError> {
    Err(AppError::Keyring("Plattform nicht unterstützt".to_string()))
}

/// Read a stored secret, distinguishing a genuine "no entry" (`Ok(None)`, first use)
/// from a real read failure (`Err`) — a locked/unavailable store (locked login
/// keyring, D-Bus hang) must NOT masquerade as "no value" to a security check that
/// fails open on `None` (the TOFU pin capture, 3.60).
#[cfg(unix)]
fn os_try_get(key: &str) -> Result<Option<String>, AppError> {
    use keyring_core::Error as KeyringError;
    let entry = os_entry(key).map_err(|e| AppError::Keyring(e.to_string()))?;
    match entry.get_password() {
        Ok(v) => Ok(Some(v)),
        Err(KeyringError::NoEntry) => Ok(None),
        Err(e) => Err(AppError::Keyring(e.to_string())),
    }
}

#[cfg(target_os = "windows")]
fn os_try_get(key: &str) -> Result<Option<String>, AppError> {
    // CredReadW reports a missing entry as ERROR_NOT_FOUND, which is "no entry"; any
    // other failure is an `Err`. An empty value counts as no entry.
    Ok(parted::get(&parted::CredentialManager, key)?.filter(|v| !v.is_empty()))
}

#[cfg(not(any(unix, target_os = "windows")))]
fn os_try_get(_key: &str) -> Result<Option<String>, AppError> {
    Ok(None)
}

/// Delete a stored secret. A missing entry is success; a real store error
/// propagates so callers that care (session logout) can surface it.
#[cfg(unix)]
fn os_delete(key: &str) -> Result<(), AppError> {
    use keyring_core::Error as KeyringError;
    match os_entry(key) {
        Ok(entry) => match entry.delete_credential() {
            Ok(_) | Err(KeyringError::NoEntry) => Ok(()),
            Err(e) => Err(AppError::Keyring(e.to_string())),
        },
        Err(e) => Err(AppError::Keyring(e.to_string())),
    }
}

#[cfg(target_os = "windows")]
fn os_delete(key: &str) -> Result<(), AppError> {
    parted::delete(&parted::CredentialManager, key)
}

#[cfg(not(any(unix, target_os = "windows")))]
fn os_delete(_key: &str) -> Result<(), AppError> {
    Ok(())
}

/// Values too large for one Credential Manager entry, stored in parts (R-1948). An entry holds
/// at most `CRED_MAX_CREDENTIAL_BLOB_SIZE` = 2560 bytes, and a value goes in as UTF-16: 1280
/// units. The certificate chains of the device identity are larger (two or three PEM
/// certificates). A larger value goes into the entries `<key>|part|<generation>|<i>`, and the
/// entry `<key>` itself holds a head naming generation and count, written after the parts, so a
/// reader sees the old value or the new one, never a mix. Only the Windows store uses it; the
/// logic is platform-independent so every platform tests it.
#[cfg_attr(not(target_os = "windows"), allow(dead_code))]
mod parted {
    use crate::error::AppError;

    /// UTF-16 units one entry holds.
    pub(super) const MAX_UNITS: usize = 2560 / 2;
    /// The most parts of one value, some 80,000 characters; the largest one, a certificate chain,
    /// takes a handful. A damaged head must not have a caller read or remove billions of entries.
    pub(super) const MAX_PARTS: usize = 64;
    /// Starts the head of a parted value. A NUL starts no stored secret: the app writes PEM,
    /// tokens, fingerprints and passwords typed into a form.
    const HEAD: &str = "\u{0}adminhelper-parts:";

    /// The store underneath: one entry per key.
    pub(super) trait Entries {
        fn write(&self, key: &str, value: &str) -> Result<(), AppError>;
        /// `Ok(None)` for no entry, `Err` for a failed read.
        fn read(&self, key: &str) -> Result<Option<String>, AppError>;
        /// A missing entry is no error.
        fn remove(&self, key: &str) -> Result<(), AppError>;
    }

    #[cfg(target_os = "windows")]
    pub(super) struct CredentialManager;

    #[cfg(target_os = "windows")]
    impl Entries for CredentialManager {
        fn write(&self, key: &str, value: &str) -> Result<(), AppError> {
            crate::password::windows_store_credential(key, "adminhelper", value)
        }
        fn read(&self, key: &str) -> Result<Option<String>, AppError> {
            crate::password::windows_try_read_credential(key)
        }
        fn remove(&self, key: &str) -> Result<(), AppError> {
            crate::password::windows_delete_credential(key)
        }
    }

    fn part_key(key: &str, generation: u64, index: usize) -> String {
        format!("{key}|part|{generation}|{index}")
    }

    /// `(generation, count)` of a head, `None` for a plain value.
    fn head_of(value: &str) -> Option<Result<(u64, usize), AppError>> {
        let rest = value.strip_prefix(HEAD)?;
        let parsed = rest
            .split_once(':')
            .and_then(|(generation, count)| Some((generation.parse().ok()?, count.parse().ok()?)))
            .filter(|(_, count)| *count <= MAX_PARTS);
        Some(
            parsed.ok_or_else(|| {
                AppError::KeyringDamaged("unreadable head of a parted value".into())
            }),
        )
    }

    /// `value` cut into pieces of at most [`MAX_UNITS`] UTF-16 units, never inside a character.
    fn pieces(value: &str) -> Vec<&str> {
        let mut pieces = Vec::new();
        let (mut start, mut units) = (0, 0);
        for (at, c) in value.char_indices() {
            if units + c.len_utf16() > MAX_UNITS {
                pieces.push(&value[start..at]);
                (start, units) = (at, 0);
            }
            units += c.len_utf16();
        }
        pieces.push(&value[start..]);
        pieces
    }

    pub(super) fn set(store: &impl Entries, key: &str, value: &str) -> Result<(), AppError> {
        // What the entry held before: its parts go once the new value stands. An unreadable
        // old entry leaves its parts behind, which costs space only; they may still be the
        // stored value, so the new parts go to a generation of their own.
        let (old, next) = match store.read(key).map(|old| old.as_deref().and_then(head_of)) {
            Ok(None) => (None, 0),
            Ok(Some(Ok(head))) => (Some(head), head.0.wrapping_add(1)),
            Ok(Some(Err(_))) | Err(_) => (None, unused_generation()),
        };
        if value.encode_utf16().count() <= MAX_UNITS {
            store.write(key, value)?;
        } else {
            let pieces = pieces(value);
            if pieces.len() > MAX_PARTS {
                return Err(AppError::Keyring("a value too large for the store".into()));
            }
            for (index, piece) in pieces.iter().enumerate() {
                store.write(&part_key(key, next, index), piece)?;
            }
            store.write(key, &format!("{HEAD}{next}:{}", pieces.len()))?;
        }
        // The new value stands: an old part that stays is no reason to report it as not stored.
        if let Some((generation, count)) = old {
            for index in 0..count {
                if let Err(error) = store.remove(&part_key(key, generation, index)) {
                    log::warn!("an old part of a stored value stays in the store: {error}");
                }
            }
        }
        Ok(())
    }

    /// A generation no stored value has: they count up from 0 or from an earlier one of these.
    fn unused_generation() -> u64 {
        std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .map_or(u64::MAX / 2, |now| now.as_nanos() as u64)
    }

    /// The value of `key`; a part missing under a head is a failed read, not "no entry".
    pub(super) fn get(store: &impl Entries, key: &str) -> Result<Option<String>, AppError> {
        let Some(value) = store.read(key)? else {
            return Ok(None);
        };
        let Some(head) = head_of(&value) else {
            return Ok(Some(value));
        };
        let (generation, count) = head?;
        let mut whole = String::new();
        for index in 0..count {
            let Some(piece) = store.read(&part_key(key, generation, index))? else {
                let missing = format!("part {index} of {count} of a stored value is missing");
                // A write or delete meanwhile takes the old parts away after the head.
                return Err(if store.read(key)?.as_ref() == Some(&value) {
                    AppError::KeyringDamaged(missing)
                } else {
                    AppError::Keyring(missing)
                });
            };
            whole.push_str(&piece);
        }
        Ok(Some(whole))
    }

    /// Removes `key` first, so no reader finds a head without its parts, then the parts.
    /// Parts of an unreadable head stay behind, which costs space only.
    pub(super) fn delete(store: &impl Entries, key: &str) -> Result<(), AppError> {
        let old = match store.read(key) {
            Ok(Some(old)) => head_of(&old).and_then(Result::ok),
            _ => None,
        };
        store.remove(key)?;
        if let Some((generation, count)) = old {
            for index in 0..count {
                store.remove(&part_key(key, generation, index))?;
            }
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A store like the Credential Manager: an entry takes at most 2560 bytes of UTF-16.
    #[derive(Default)]
    struct LimitedStore(
        std::cell::RefCell<std::collections::BTreeMap<String, String>>,
        std::cell::Cell<Broken>,
    );

    /// What of a [`LimitedStore`] fails.
    #[derive(Clone, Copy, Default, PartialEq)]
    enum Broken {
        #[default]
        Nothing,
        /// Reading an entry that is no part.
        Heads,
        /// Removing a part.
        Removal,
        /// Reading a part: another write has put a new value and taken the old parts.
        Rewritten,
    }

    impl parted::Entries for LimitedStore {
        fn write(&self, key: &str, value: &str) -> Result<(), AppError> {
            if value.encode_utf16().count() * 2 > 2560 {
                return Err(AppError::Keyring(
                    "Credential Manager Fehler: too large".into(),
                ));
            }
            self.0.borrow_mut().insert(key.into(), value.into());
            Ok(())
        }
        fn read(&self, key: &str) -> Result<Option<String>, AppError> {
            if self.1.get() == Broken::Heads && !key.contains("|part|") {
                return Err(AppError::Keyring("locked".into()));
            }
            if self.1.get() == Broken::Rewritten && key.contains("|part|") {
                let head = "enroll|ca".to_string();
                self.0.borrow_mut().insert(head, "new".into());
                return Ok(None);
            }
            Ok(self.0.borrow().get(key).cloned())
        }
        fn remove(&self, key: &str) -> Result<(), AppError> {
            if self.1.get() == Broken::Removal && key.contains("|part|") {
                return Err(AppError::Keyring("locked".into()));
            }
            self.0.borrow_mut().remove(key);
            Ok(())
        }
    }

    impl LimitedStore {
        fn keys(&self) -> Vec<String> {
            self.0.borrow().keys().cloned().collect()
        }
    }

    /// A PEM bundle of `certs` certificates about the size the issuer hands out (one P-256
    /// certificate is some 650 to 800 characters).
    fn chain(certs: usize) -> String {
        let body = "MIIB".to_string() + &"q".repeat(60);
        let cert = format!(
            "-----BEGIN CERTIFICATE-----\n{}-----END CERTIFICATE-----\n",
            format!("{body}\n").repeat(11)
        );
        cert.repeat(certs)
    }

    #[test]
    fn a_certificate_chain_is_stored_read_and_deleted_in_parts() {
        let store = LimitedStore::default();
        for certs in [2, 3] {
            let value = chain(certs);
            assert!(
                value.encode_utf16().count() > parted::MAX_UNITS,
                "test value too small"
            );
            parted::set(&store, "enroll|ca", &value).expect("a chain fits in parts");
            assert_eq!(parted::get(&store, "enroll|ca").unwrap(), Some(value));
        }
        parted::delete(&store, "enroll|ca").unwrap();
        assert_eq!(store.keys(), Vec::<String>::new());
        assert_eq!(parted::get(&store, "enroll|ca").unwrap(), None);
    }

    #[test]
    fn a_small_value_stays_one_plain_entry() {
        let store = LimitedStore::default();
        parted::set(&store, "enroll|key", "secret").unwrap();
        assert_eq!(store.keys(), ["enroll|key"]);
        assert_eq!(store.0.borrow()["enroll|key"], "secret");
        assert_eq!(
            parted::get(&store, "enroll|key").unwrap(),
            Some("secret".into())
        );
    }

    #[test]
    fn overwriting_a_parted_value_leaves_no_parts_behind() {
        let store = LimitedStore::default();
        parted::set(&store, "enroll|cert", &chain(3)).unwrap();
        parted::set(&store, "enroll|cert", &chain(2)).unwrap();
        // The head and the two parts of the two-certificate value, none of the three before.
        assert_eq!(store.keys().len(), 3, "{:?}", store.keys());
        parted::set(&store, "enroll|cert", "short").unwrap();
        assert_eq!(store.keys(), ["enroll|cert"]);
    }

    #[test]
    fn a_missing_part_is_a_failed_read_not_no_entry() {
        let store = LimitedStore::default();
        parted::set(&store, "enroll|ca", &chain(2)).unwrap();
        let part = store
            .keys()
            .into_iter()
            .find(|k| k.contains("|part|"))
            .unwrap();
        store.0.borrow_mut().remove(&part);
        assert!(matches!(
            parted::get(&store, "enroll|ca"),
            Err(AppError::KeyringDamaged(_))
        ));
    }

    #[test]
    fn a_read_that_fails_or_overlaps_a_write_does_not_call_the_entry_damaged() {
        let store = LimitedStore::default();
        parted::set(&store, "enroll|ca", &chain(2)).unwrap();
        store.1.set(Broken::Heads);
        let read = parted::get(&store, "enroll|ca");
        assert!(matches!(read, Err(AppError::Keyring(_))), "{read:?}");
        store.1.set(Broken::Rewritten);
        let read = parted::get(&store, "enroll|ca");
        assert!(matches!(read, Err(AppError::Keyring(_))), "{read:?}");
    }

    #[test]
    fn a_new_value_is_written_beside_the_old_until_its_head_stands() {
        // The parts of the new value go under another generation, so a write that stops
        // before the head leaves the old value whole.
        let store = LimitedStore::default();
        let old = chain(2);
        parted::set(&store, "enroll|cert", &old).unwrap();
        let before: Vec<String> = store.keys();
        parted::set(&store, "enroll|cert", &chain(3)).unwrap();
        assert!(store
            .keys()
            .iter()
            .all(|k| !before.contains(k) || k == "enroll|cert"));
    }

    #[test]
    fn an_old_head_that_does_not_read_keeps_its_parts() {
        // The new value may stop before its head: the old one has to stay whole till then.
        let store = LimitedStore::default();
        parted::set(&store, "enroll|cert", &chain(2)).unwrap();
        let before = store.0.borrow().clone();
        store.1.set(Broken::Heads);
        parted::set(&store, "enroll|cert", &chain(3)).unwrap();
        for (key, part) in before.iter().filter(|(key, _)| key.contains("|part|")) {
            assert_eq!(store.0.borrow().get(key), Some(part), "{key}");
        }
        store.1.set(Broken::Nothing);
        assert_eq!(parted::get(&store, "enroll|cert").unwrap(), Some(chain(3)));
    }

    #[test]
    fn an_old_part_that_stays_does_not_fail_the_new_value() {
        let store = LimitedStore::default();
        parted::set(&store, "enroll|cert", &chain(2)).unwrap();
        store.1.set(Broken::Removal);
        parted::set(&store, "enroll|cert", &chain(3)).unwrap();
        assert_eq!(parted::get(&store, "enroll|cert").unwrap(), Some(chain(3)));
    }

    #[test]
    fn the_number_of_parts_is_bounded() {
        let store = LimitedStore::default();
        let largest = "q".repeat(parted::MAX_PARTS * parted::MAX_UNITS);
        parted::set(&store, "k", &largest).unwrap();
        assert_eq!(parted::get(&store, "k").unwrap(), Some(largest.clone()));
        assert!(parted::set(&store, "k", &(largest.clone() + "q")).is_err());
        assert_eq!(parted::get(&store, "k").unwrap(), Some(largest));

        // A head beyond the bound is unreadable: nobody goes through its parts.
        let head = store.0.borrow()["k"].clone();
        let (start, _) = head.rsplit_once(':').unwrap();
        let damaged = format!("{start}:{}", parted::MAX_PARTS + 1);
        store.0.borrow_mut().insert("k".into(), damaged);
        let error = parted::get(&store, "k").unwrap_err().to_string();
        assert!(error.contains("unreadable head"), "{error}");
    }

    #[test]
    fn blocking_runs_without_a_runtime() {
        assert_eq!(blocking(|| 7), 7);
    }

    #[tokio::test(flavor = "current_thread")]
    async fn blocking_runs_directly_on_a_current_thread_runtime() {
        assert_eq!(blocking(|| 7), 7);
    }

    #[tokio::test(flavor = "multi_thread", worker_threads = 2)]
    async fn blocking_on_a_multi_thread_worker_does_not_hold_up_another_task() {
        // The blocking call waits until the other task ran. Without block_in_place the
        // other task, spawned on this worker, would wait for the call: a deadlock.
        let (ran_tx, ran_rx) = std::sync::mpsc::channel();
        let outcome = tokio::spawn(async move {
            let other = tokio::spawn(async move { ran_tx.send(()).unwrap() });
            let waited = blocking(|| ran_rx.recv_timeout(std::time::Duration::from_secs(30)));
            other.await.unwrap();
            waited
        })
        .await
        .unwrap();
        assert!(
            outcome.is_ok(),
            "the other task did not run while the call blocked"
        );
    }

    #[test]
    fn pieces_never_split_a_character() {
        let store = LimitedStore::default();
        let value = "\u{1F512}".repeat(parted::MAX_UNITS);
        parted::set(&store, "k", &value).unwrap();
        assert_eq!(parted::get(&store, "k").unwrap(), Some(value));
    }

    #[test]
    fn the_memory_keyring_stores_reads_and_deletes() {
        let _keyring = memory();
        assert_eq!(get("a"), None);
        assert!(matches!(try_get("a"), Ok(None)));
        set("a", "1").unwrap();
        assert_eq!(get("a").as_deref(), Some("1"));
        assert_eq!(try_get("a").unwrap().as_deref(), Some("1"));
        delete("a").unwrap();
        assert_eq!(get("a"), None);
        // A missing entry is success, as in the OS store.
        delete("a").unwrap();
    }

    #[test]
    fn the_memory_keyring_is_empty_again_after_its_guard() {
        {
            let _keyring = memory();
            set("b", "2").unwrap();
        }
        // Dropping the guard switched back to no store.
        assert!(thread_keyring::memory().is_none());
        let _keyring = memory();
        assert_eq!(get("b"), None);
    }

    #[test]
    fn each_thread_has_its_own_memory_keyring() {
        let _keyring = memory();
        set("c", "main").unwrap();
        std::thread::spawn(|| {
            let _keyring = memory();
            assert_eq!(get("c"), None);
            set("c", "other").unwrap();
        })
        .join()
        .unwrap();
        assert_eq!(get("c").as_deref(), Some("main"));
    }

    #[test]
    fn without_a_guard_a_test_reaches_no_store() {
        assert!(set("d", "1").is_err());
        // The test build refuses, not a store that happens to be unreachable.
        assert!(
            matches!(set("d", "1"), Err(AppError::Keyring(m)) if m.starts_with("no keyring in this test"))
        );
        assert_eq!(get("d"), None);
        assert!(matches!(try_get("d"), Ok(None)));
        assert!(delete("d").is_ok());
    }

    /// A Secret Service that cannot be reached is a read error, not "no entry": the TOFU pin
    /// capture fails open on `Ok(None)` (3.60). The child process gets a bus address that
    /// leads nowhere, so the real keyring is never touched.
    #[cfg(target_os = "linux")]
    #[test]
    fn without_a_secret_service_reading_is_an_error_not_no_entry() {
        let out = std::process::Command::new(std::env::current_exe().unwrap())
            .args([
                "--exact",
                "keyring_store::tests::dead_bus_child",
                "--nocapture",
            ])
            .env("AH_DEAD_BUS_CHILD", "1")
            .env("DBUS_SESSION_BUS_ADDRESS", "unix:path=/proc/self/ah-no-bus")
            .output()
            .unwrap();
        let stdout = String::from_utf8_lossy(&out.stdout);
        assert!(
            out.status.success(),
            "{stdout}{}",
            String::from_utf8_lossy(&out.stderr)
        );
        // The filter matched and the child really ran its checks.
        assert!(stdout.contains("1 passed"), "{stdout}");
    }

    #[cfg(target_os = "linux")]
    #[test]
    fn dead_bus_child() {
        if std::env::var_os("AH_DEAD_BUS_CHILD").is_none() {
            return;
        }
        assert!(matches!(os_try_get("probe"), Err(AppError::Keyring(_))));
        assert!(os_set("probe", "x").is_err());
        assert!(os_delete("probe").is_err());
    }

    /// A credential name no one has, of this run and this call only.
    #[cfg(target_os = "windows")]
    fn probe_key() -> String {
        static CALLS: std::sync::atomic::AtomicU32 = std::sync::atomic::AtomicU32::new(0);
        let call = CALLS.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
        let nanos = std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .map(|elapsed| elapsed.as_nanos())
            .unwrap_or(0);
        format!(
            "adminhelper-keyring-probe-{}-{nanos}-{call}",
            std::process::id()
        )
    }

    /// Deletes the probe entry, also after a failed assertion.
    #[cfg(target_os = "windows")]
    struct ProbeEntry(String);

    #[cfg(target_os = "windows")]
    impl Drop for ProbeEntry {
        fn drop(&mut self) {
            let _ = crate::password::windows_delete_credential(&self.0);
        }
    }

    #[cfg(target_os = "windows")]
    #[test]
    fn on_windows_try_get_finds_no_entry_where_there_is_none() {
        assert!(matches!(os_try_get(&probe_key()), Ok(None)));
    }

    #[cfg(target_os = "windows")]
    #[test]
    fn on_windows_try_get_reads_a_stored_value() {
        let key = probe_key();
        let _entry = ProbeEntry(key.clone());
        crate::password::windows_store_credential(&key, "adminhelper", "pin ✓").unwrap();
        assert_eq!(os_try_get(&key).unwrap().as_deref(), Some("pin ✓"));
    }

    #[cfg(target_os = "windows")]
    #[test]
    fn on_windows_only_not_found_is_no_entry_any_other_read_failure_is_an_error() {
        use windows::Win32::Foundation::{ERROR_NOT_FOUND, ERROR_NO_SUCH_LOGON_SESSION};

        let key = probe_key();
        let _entry = ProbeEntry(key.clone());
        crate::password::windows_store_credential(&key, "adminhelper", "pin").unwrap();
        {
            let _failing = crate::password::fail_cred_read(ERROR_NO_SUCH_LOGON_SESSION);
            let code = ERROR_NO_SUCH_LOGON_SESSION.0.to_string();
            assert!(matches!(
                os_try_get(&key),
                Err(AppError::Keyring(m)) if m.ends_with(&code)
            ));
        }
        {
            let _failing = crate::password::fail_cred_read(ERROR_NOT_FOUND);
            assert!(matches!(os_try_get(&key), Ok(None)));
        }
        // Without a guard the read reaches the Credential Manager again.
        assert_eq!(os_try_get(&key).unwrap().as_deref(), Some("pin"));
    }

    #[cfg(target_os = "windows")]
    #[test]
    fn on_windows_a_value_of_chain_length_is_stored_read_and_deleted_in_parts() {
        /// Deletes the value with all its parts, also after a failed assertion.
        struct PartedEntry(String);
        impl Drop for PartedEntry {
            fn drop(&mut self) {
                let _ = os_delete(&self.0);
            }
        }

        let key = probe_key();
        let _entry = PartedEntry(key.clone());
        // é is one UTF-16 unit of two bytes: every piece but the last fills an entry to
        // the byte, about 10 KiB in all as a chain with a renewed root would be.
        let value = "\u{e9}".repeat(4 * parted::MAX_UNITS + 7);
        let first_part = format!("{key}|part|0|0");
        os_set(&key, &value).unwrap();
        assert_eq!(os_try_get(&key).unwrap().as_deref(), Some(value.as_str()));
        assert!(crate::password::windows_try_read_credential(&first_part)
            .unwrap()
            .is_some());
        os_delete(&key).unwrap();
        assert!(matches!(os_try_get(&key), Ok(None)));
        assert!(crate::password::windows_try_read_credential(&first_part)
            .unwrap()
            .is_none());
    }
}
