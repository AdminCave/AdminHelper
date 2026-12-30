// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//! The `TERMSRV/…` entry of a start of mstsc: which names it takes, how long it holds them against
//! the starts of other connections, and when the entry goes. Only Windows uses it
//! (`termsrv_windows`); the logic is platform-independent so every platform tests it.

use std::collections::BTreeSet;
use std::fs::{self, File};
use std::io;
use std::path::{Path, PathBuf};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use serde::{Deserialize, Serialize};

use crate::error::AppError;
use crate::fsutil::open_lock;
use crate::models::Connection;
use crate::workspace::Workspace;

use super::{normalized, rdp_port, rdp_route, rdp_storage_keys};

/// How long the `TERMSRV/…` entry of a start of mstsc holds the stored password (R-0431).
/// A fixed time, not the end of mstsc: the global name serves only the start, and mstsc
/// may ask about the publisher or the certificate before it reads the entry. Deleted too
/// early, mstsc asks for the password. See "Windows-RDP: Ergebnis des Spikes" in
/// `docs/features/desktop-workspaces.md`.
pub(super) const TERMSRV_HOLD: Duration = Duration::from_secs(60);

/// In the comment of every `TERMSRV/…` entry a start writes: `CredWriteW` replaces a generic
/// entry of the same name, so a start writes over no entry without it, and a `Remove` deletes
/// none (Kevin 2026-10-20).
pub(super) const TERMSRV_MARKER: &str = "com.admincave.adminhelper: for one start of mstsc";

/// A step of a start of mstsc on Windows, by [`termsrv_plan`].
#[derive(Debug, PartialEq, Eq)]
pub(super) enum TermsrvStep {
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
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(super) enum TermsrvEntry {
    /// No entry.
    Missing,
    /// One with the marker, left by a start that could not remove it, e.g. after a crash.
    Own,
    /// One without the marker: the user's own (`cmdkey`), or the stored password of a version
    /// before R-0431.
    Foreign,
}

impl TermsrvEntry {
    /// The entry whose comment is `comment`; `None` is no entry.
    pub(super) fn of(comment: Option<&str>) -> Self {
        match comment {
            None => Self::Missing,
            Some(TERMSRV_MARKER) => Self::Own,
            Some(_) => Self::Foreign,
        }
    }
}

/// The `TERMSRV/…` name of the address `host:port`, as this app has always named it: without
/// the port for 3389.
pub(super) fn termsrv_name(host: &str, port: u16) -> String {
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
pub(super) fn termsrv_this_machine(host: &str) -> bool {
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
pub(super) fn termsrv_plan(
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
pub(super) trait TermsrvStore {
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
pub(super) fn run_termsrv_plan(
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
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub(super) struct TermsrvHolder {
    pub(super) workspace: String,
    pub(super) connection: String,
}

/// The hold of a start of mstsc on `TERMSRV/…` names, as [`TERMSRV_HOLDS_FILE`] keeps it: for
/// `holder` until `until`, in milliseconds since the Unix epoch, the clock every process of the
/// user reads. The names are in lower case, as host names compare.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub(super) struct TermsrvHold {
    #[serde(flatten)]
    pub(super) holder: TermsrvHolder,
    /// Every name mstsc of the start may look up ([`termsrv_names`]).
    pub(super) lookup: BTreeSet<String>,
    /// The names the start writes.
    pub(super) write: BTreeSet<String>,
    pub(super) until: u64,
}

/// How much longer than [`TERMSRV_HOLD`] a hold lasts. It begins before the start deletes and
/// writes the entries and spawns mstsc, the timer of its `Remove` only after that, and the spawn
/// can take seconds (a virus scan of mstsc, a busy machine); the timer may wake late as well. Ten
/// seconds outlast that by far; another connection waits that much longer at most.
pub(super) const TERMSRV_HOLD_MARGIN: Duration = Duration::from_secs(10);

/// The longest a hold lasts, in milliseconds: [`TERMSRV_HOLD`] and [`TERMSRV_HOLD_MARGIN`].
pub(super) fn termsrv_hold_millis() -> u64 {
    (TERMSRV_HOLD + TERMSRV_HOLD_MARGIN).as_millis() as u64
}

/// The names of a start with `steps` to `host:port`: every one its mstsc may look up, and those it
/// writes. Which name mstsc looks up at a port other than 3389 is not verified (spike, point 4),
/// so the name of the host without the port counts with that of the address, and so does every
/// name the start deletes. Nor is it verified which of the two ports mstsc takes from a host with
/// a port (`host:port`, `[IPv6 address]:port`, T8), so the names of the host part at either port
/// and without one count as well, for another target as for this machine.
pub(super) fn termsrv_names(
    host: &str,
    port: u16,
    steps: &[TermsrvStep],
) -> (Vec<String>, Vec<String>) {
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
pub(super) fn termsrv_hold_stands(held: &TermsrvHold, now: u64) -> bool {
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
pub(super) fn termsrv_hold_left<'a, S: AsRef<str>>(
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
pub(super) fn termsrv_held(name: &str, left: Duration) -> AppError {
    let seconds = left.as_millis().div_ceil(1000);
    AppError::Connection(format!(
        "another RDP connection holds the Windows credential {name} for its start; try again in \
         {seconds} s"
    ))
}

/// In the app data dir, not in a workspace: the holds of every workspace process of the user on
/// `TERMSRV/…` names, read and written under [`TERMSRV_HOLDS_LOCK`].
pub(super) const TERMSRV_HOLDS_FILE: &str = "termsrv-holds.json";

/// In the app data dir: the lock around every check and change of [`TERMSRV_HOLDS_FILE`].
pub(super) const TERMSRV_HOLDS_LOCK: &str = "termsrv-holds.lock";

/// What [`TERMSRV_HOLDS_FILE`] holds.
#[derive(Debug, Default, Serialize, Deserialize)]
pub(super) struct TermsrvHolds {
    pub(super) holds: Vec<TermsrvHold>,
}

/// Holds the lock of the holds in an app data dir until it drops. A file of its own: on Windows a
/// lock can bar every other handle from the bytes it covers.
pub(super) struct TermsrvHoldsLock(File);

impl TermsrvHoldsLock {
    pub(super) fn take(base: &Path) -> Result<Self, AppError> {
        fs::create_dir_all(base)?;
        let file = open_lock(&base.join(TERMSRV_HOLDS_LOCK))?;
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
pub(super) fn read_termsrv_holds(base: &Path) -> Result<TermsrvHolds, AppError> {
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
pub(super) fn store_termsrv_holds(base: &Path, holds: &TermsrvHolds) -> Result<(), AppError> {
    crate::storage::write_json_atomic(&base.join(TERMSRV_HOLDS_FILE), holds)
}

/// A hold a start took ([`hold_termsrv`]) in the app data dir `base`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub(super) struct TakenHold {
    pub(super) base: PathBuf,
    pub(super) hold: TermsrvHold,
}

impl TakenHold {
    /// Gives up this hold; every other stays, a later one of the same connection as well.
    pub(super) fn release(&self) -> Result<(), AppError> {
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
pub(super) fn hold_termsrv(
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
pub(super) fn unix_millis() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_or(0, |since| since.as_millis() as u64)
}

/// An entry a start wrote: its name and the user it holds, which a `Remove` checks first, and the
/// hold the start took ([`hold_termsrv`]).
#[derive(Debug, Clone, PartialEq, Eq)]
pub(super) struct WrittenTermsrv {
    pub(super) target: String,
    pub(super) username: String,
    pub(super) hold: Option<TakenHold>,
}

impl WrittenTermsrv {
    /// Whether the generic entry under its name, with `comment` and `username`, may still be
    /// the one written: with the marker and for the same user. Any other is not this app's to
    /// delete.
    pub(super) fn is(&self, comment: &str, username: &str) -> bool {
        TermsrvEntry::of(Some(comment)) == TermsrvEntry::Own && username == self.username
    }

    /// Gives up the hold of the start, once the entry is gone. If that fails, the hold lasts until
    /// its time is up, and only the log says so: the entry is gone all the same.
    pub(super) fn release(&self) {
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
pub(super) struct PendingRemoves {
    pub(super) next: u64,
    pub(super) open: Vec<(u64, WrittenTermsrv)>,
}

impl PendingRemoves {
    pub(super) const fn new() -> Self {
        Self {
            next: 0,
            open: Vec::new(),
        }
    }

    /// Holds `written` until [`Self::take`] with the id this returns, or [`Self::take_all`]. One
    /// open for the same name goes: the start wrote over its entry, and a start of the same
    /// connection extends the time of the entry, which an earlier timer would cut short (T39).
    pub(super) fn add(&mut self, written: WrittenTermsrv) -> u64 {
        let id = self.next;
        self.next += 1;
        self.open.retain(|(_, open)| open.target != written.target);
        self.open.push((id, written));
        id
    }

    /// The entry held under `id`, unless it was taken before.
    pub(super) fn take(&mut self, id: u64) -> Option<WrittenTermsrv> {
        let at = self.open.iter().position(|(open, _)| *open == id)?;
        Some(self.open.remove(at).1)
    }

    pub(super) fn take_all(&mut self) -> Vec<WrittenTermsrv> {
        self.open.drain(..).map(|(_, written)| written).collect()
    }
}

/// The generic `TERMSRV/<address>` of the connection as listed, under which versions before
/// R-0431 stored its RDP password on Windows. As with the key without the id
/// ([`rdp_storage_keys`]), only a migrated workspace has such an entry, and only a connection
/// with a key reads or deletes it.
pub(super) fn legacy_termsrv(workspace: &Workspace, connection: &Connection) -> Option<String> {
    let (_, legacy) = rdp_storage_keys(workspace, connection)?;
    legacy.map(|_| termsrv_name(&normalized(&connection.host), rdp_port(connection)))
}

/// [`legacy_termsrv`] where it counts as a stored password: not for an address on this machine,
/// whose entries a start deletes before mstsc runs, nor for a connection with a route
/// ([`rdp_route`]).
pub(super) fn readable_legacy_termsrv(
    workspace: &Workspace,
    connection: &Connection,
) -> Option<String> {
    // The entry names host and port only, and its password was stored for the direct route:
    // a connection through a gateway or without NLA must not take it over.
    legacy_termsrv(workspace, connection)
        .filter(|_| !termsrv_this_machine(&normalized(&connection.host)))
        .filter(|_| rdp_route(connection).is_empty())
}

/// What a start of mstsc does with the entry [`readable_legacy_termsrv`] names, by
/// [`legacy_termsrv_takeover`].
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(super) enum LegacyTakeover {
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
pub(super) fn legacy_termsrv_takeover(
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
