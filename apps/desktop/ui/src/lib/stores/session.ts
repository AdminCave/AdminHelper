// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// Session store for desktop auth.
//
// The desktop has three modes (Settings.mode):
//   - 'local':  no server connection, no auth needed
//   - 'sync':   JSON sync via URL only, no auth needed
//   - 'server': AdminHelper server with login required
//
// The session itself (server URL, access and refresh token, certificate choice)
// lives only in the Rust process; this store holds who signed in where
// (AuthSession), never a token. Nothing survives the app: server mode requires
// a fresh password login each time the app is opened (see hydrate). The mode is
// the kind of the workspace this window serves; the launcher never signs in.

import { writable, derived, get } from 'svelte/store';
import * as bridge from '$lib/bridge';
import { setLanguage, tNow } from '$lib/i18n';
import { errMsg } from '$lib/utils/errors';
import type { AuthSession, Settings, Snippet } from '$lib/bridge/types';
import { reportError } from './statusBar';
import { context, loadContext, reloadContextForUrl } from './workspace';

interface SessionState {
  settings: Settings | null;
  session: AuthSession | null;
  ready: boolean;
  /** Why the settings did not load at start (R-2064); the app shows it instead of going on. */
  loadError: string | null;
}

// The session store must not import ./connections: that module imports
// sessionStore back, and the cycle only held together because both sides
// deferred the import into function bodies (a derived store referencing
// reloadForMode at module-eval time would break with `undefined`). Instead the
// connections store's reload/clear are wired in at app start (see main.ts).
interface ConnectionsSync {
  reload: (settings: Settings | null, session: AuthSession | null) => Promise<void>;
  clear: () => void;
}
let connectionsSync: ConnectionsSync = { reload: async () => {}, clear: () => {} };
export function registerConnectionsSync(hooks: ConnectionsSync): void {
  connectionsSync = hooks;
}

const initial: SessionState = { settings: null, session: null, ready: false, loadError: null };
const _state = writable<SessionState>(initial);

export const sessionStore = { subscribe: _state.subscribe };

export const settings = derived(_state, ($s) => $s.settings);

// Rust writes the settings whole, so every writer reads them, changes its fields and saves the lot.
// Two writers that overlap (a star set while the open tabs are saved) would read the same settings,
// and the later save would drop the change of the earlier one (R-2058). Every write runs through
// this chain instead and reads the settings only when its turn has come.
let settingsWrites: Promise<unknown> = Promise.resolve();

/** Runs `write` after every settings write queued before it; `write` reads the settings it changes
 * itself. A failed write rejects its own call only, the next one goes ahead. */
export function queueSettingsWrite<T>(write: () => Promise<T>): Promise<T> {
  const run = settingsWrites.then(write);
  settingsWrites = run.catch(() => undefined);
  return run;
}

/** Saves `change` applied to the settings as its turn finds them, then puts them in the store.
 * Before the settings have loaded there is nothing to change. */
function updateSettings(change: (current: Settings) => Settings): Promise<void> {
  return queueSettingsWrite(async () => {
    const current = get(_state).settings;
    if (!current) return;
    const next = change(current);
    await bridge.saveSettings(next);
    _state.update((s) => ({ ...s, settings: next }));
  });
}
export const session = derived(_state, ($s) => $s.session);

/** The current auth session, or null. Not a `require` — callers still guard with
 * `if (!session) return`; the name says what it does (2.98). */
export function currentSession(): AuthSession | null {
  return get(_state).session;
}
export const ready = derived(_state, ($s) => $s.ready);
export const loadError = derived(_state, ($s) => $s.loadError);

/** Returns true if the current mode requires auth AND a session exists. */
export const isAuthenticated = derived(_state, ($s) => {
  if (!$s.settings) return false;
  if ($s.settings.mode !== 'server') return true;
  return $s.session !== null;
});

/** Returns true in a workspace whose mode requires auth while no session exists. A window
 * without a context (it failed to load) counts as a workspace: it still asks for the login. */
export const needsLogin = derived([_state, context], ([$s, $ctx]) => {
  return (
    $s.ready && $ctx?.launcher !== true && $s.settings?.mode === 'server' && $s.session === null
  );
});

/** Loads the workspace context and the settings at app start. */
export async function hydrate(): Promise<void> {
  try {
    // Before `ready`: the launcher must never show the login, not even for a frame.
    await loadContext();
  } catch (err) {
    console.error('workspace context failed', err);
  }
  try {
    const s = await bridge.loadSettings();
    setLanguage(s.language);
    // Security: never silently restore a server session on startup. Server mode
    // requires a fresh password login every time the app is opened (the login
    // screen pre-fills server URL + username). The enrolled mTLS device cert
    // stays in the keyring; the session is renewed in Rust while the app runs.
    _state.set({ settings: s, session: null, ready: true, loadError: null });
  } catch (err) {
    console.error('hydrate failed', err);
    _state.set({ settings: null, session: null, ready: true, loadError: errMsg(err) });
  }
}

export async function login(serverUrl: string, username: string, password: string): Promise<void> {
  const current = get(_state);
  const allowSelfSigned = current.settings?.allowSelfSignedCerts ?? false;
  const sess = await bridge.login(serverUrl, username, password, allowSelfSigned);

  // Persist the server Rust signed in at and the username (never the password): the
  // workspace takes that server as its URL if it has none yet, the next start pre-fills the
  // username, and no other workspace signs in to this server as this user. The URL sent may be
  // the one the window shows, masked; the session names the one the workspace keeps. A failed
  // save must not block an otherwise successful login, but the user learns of it.
  if (current.settings) {
    try {
      await updateSettings((s) => ({
        ...s,
        serverUrl: sess.serverUrl,
        lastUsername: username.trim(),
      }));
      // A workspace without a URL took the one of this sign-in with the save.
      await reloadContextForUrl();
    } catch (err) {
      reportError(tNow('login.notSaved', { message: errMsg(err) }));
    }
  }

  // Fetch connections fresh from the new server — prevents the old
  // connections.json file cache from staying visible after a server switch.
  const next = get(_state).settings;
  _state.update((s) => ({ ...s, session: sess }));
  if (next) {
    await connectionsSync.reload(next, sess);
  }
}

export async function logout(): Promise<void> {
  try {
    await bridge.logout();
  } finally {
    // Drop the in-memory list first (server/sync connections are held only as a
    // transient cache in connections.json), then null the session — otherwise
    // subscribers briefly see the old data in the already-logged-out state.
    // Crucially this does NOT touch connections.json: in local mode that file is
    // the persistent store and overwriting it here would erase the user's saved
    // connections.
    connectionsSync.clear();
    _state.update((s) => ({ ...s, session: null }));
  }
}

/** Persist "allow self-signed certificates". Used by the login screen's trust
 * dialog (ERR_TLS_UNKNOWN_ISSUER): before the first login/enrollment the
 * settings modal is unreachable, so the dialog is the only way to opt in to
 * the TOFU pin against a server running the standard own-PKI gateway. */
export async function setAllowSelfSignedCerts(allow: boolean): Promise<void> {
  await updateSettings((s) => ({ ...s, allowSelfSignedCerts: allow }));
}

/** Persist the starred connections of this workspace. The whole list goes out every time:
 * a save without it would clear them. */
export async function setFavoriteConnections(ids: string[]): Promise<void> {
  await updateSettings((s) => ({ ...s, favoriteConnections: ids }));
}

/** Saves the snippets of this workspace (R-1071), the whole list: an empty one stays empty. */
export async function setSnippets(snippets: Snippet[]): Promise<void> {
  await updateSettings((s) => ({ ...s, snippets }));
}

/** Keeps the ids of the open SSH tabs (R-1070) for the next sign-in. */
export async function setOpenSessions(ids: string[]): Promise<void> {
  await updateSettings((s) => ({ ...s, openSessions: ids }));
}

export async function refreshSettings(): Promise<void> {
  const s = await bridge.loadSettings();
  _state.update((st) => ({ ...st, settings: s }));
}
