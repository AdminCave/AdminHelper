// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

import { writable, derived, get } from 'svelte/store';
import { ApiError, type User } from '$lib/api/types';
import { restoreSession, registerAuthFailureHandler, clearTokens } from '$lib/api/client';
import * as authApi from '$lib/api/auth';
import { users } from './users';
import { hooks } from './hooks';
import { apikeys } from './apikeys';
import { frpConfig } from './frp';
import { showToast } from './notifications';
import { tNow } from '$lib/i18n';
import { storageGet, storageRemove, storageSet } from '$lib/utils/storage';

interface AuthState {
  user: User | null;
  ready: boolean;
}

const initial: AuthState = { user: null, ready: false };
const _auth = writable<AuthState>(initial);

// authApi.logout() clears the access token only once the server answered, and that answer's
// Set-Cookie deletes the refresh cookie. Landing after a new login, it would end the new session;
// so login() waits for the logout still in flight.
let pendingLogout: Promise<void> | null = null;

// Set while a logout the server never confirmed is owed: the refresh cookie may still be valid, and
// a reload would restore the session through it. In localStorage, so every tab and every later
// load sees it; a login clears it.
const LOGOUT_PENDING_KEY = 'adminhelper_logout_pending';

// All tabs of the origin share the refresh cookie, but each holds its own access token in memory:
// a session ended in one tab is ended in every tab (R-1978). The other tabs only clear what they
// hold: this logout has ended the session on the server for every token of it, and a refresh of
// theirs would only get a 401. BroadcastChannel reaches the other tabs, never the sender; without it a
// storage event does, which fires only on a changed value (hence the random part).
const SESSION_CHANNEL = 'adminhelper-auth';
const SESSION_ENDED_KEY = 'adminhelper_session_ended';
const channel =
  typeof BroadcastChannel === 'function' ? new BroadcastChannel(SESSION_CHANNEL) : null;

// When this tab's session began (the start of its login or restore). An end signalled before it
// belongs to an older session: a late signal must not end the one begun since. One signalled after
// it, while login or restore still wait for the server, ends that session too (endedElsewhere).
let sessionStartedAt = 0;
let endedElsewhere = 0;

function announceSessionEnd(): void {
  const at = Date.now();
  if (channel) channel.postMessage({ type: 'session-ended', at });
  else storageSet(SESSION_ENDED_KEY, `${at}:${Math.random()}`);
}

function onSessionEndedElsewhere(at: number): void {
  if (!Number.isFinite(at) || at < sessionStartedAt) return;
  endedElsewhere += 1;
  clearSession();
  clearTokens();
}

channel?.addEventListener('message', (e: MessageEvent<unknown>) => {
  const data = e.data as { type?: unknown; at?: unknown } | null;
  if (data?.type === 'session-ended' && typeof data.at === 'number')
    onSessionEndedElsewhere(data.at);
});
if (!channel && typeof window !== 'undefined') {
  window.addEventListener('storage', (e) => {
    if (e.key === SESSION_ENDED_KEY && e.newValue)
      onSessionEndedElsewhere(Number(e.newValue.split(':')[0]));
  });
}

// Logged out at once, the old session's data gone.
function clearSession(): void {
  _auth.set({ user: null, ready: true });
  users.reset();
  hooks.reset();
  apikeys.reset();
  frpConfig.reset();
}

// Every way out of a session: cleared here and in every other tab, the server told. Without
// announce only here: the other tabs have ended it already.
function endSession(announce = true): Promise<void> {
  clearSession();
  if (announce) announceSessionEnd();
  const earlier = pendingLogout;
  const done = (async () => {
    if (await authApi.logout()) {
      storageRemove(LOGOUT_PENDING_KEY);
    } else {
      storageSet(LOGOUT_PENDING_KEY, '1');
      showToast(tNow('toast.logout.unconfirmed'), 'error', 0);
    }
    // An earlier logout may still be in flight; its answer would clear a new session just the same.
    await earlier;
  })();
  pendingLogout = done;
  return done.then(() => {
    if (pendingLogout === done) pendingLogout = null;
  });
}

// A login or the first admin's setup: both start a session the same way.
async function beginSession(start: () => Promise<User>): Promise<void> {
  // A loop, not an if: a stale request of the old session can fire the auth-failure handler, and
  // so start another logout, while this login waits.
  while (pendingLogout) await pendingLogout;
  sessionStartedAt = Date.now();
  const ended = endedElsewhere;
  const user = await start();
  // A logout in another tab while this login was under way ends the session it began. That
  // logout can have reached the server before this login's answer set a new cookie, so this tab
  // sends its own: the cookie it holds now is the one to block.
  if (endedElsewhere !== ended) {
    await endSession(false);
    return;
  }
  // The new session replaces the cookie the owed logout was for.
  storageRemove(LOGOUT_PENDING_KEY);
  _auth.set({ user, ready: true });
}

export const auth = {
  subscribe: _auth.subscribe,

  async hydrate(): Promise<void> {
    // The owed logout goes first, and the app starts logged out even if it fails again.
    if (storageGet(LOGOUT_PENDING_KEY) !== null) {
      await endSession();
      return;
    }
    // The access token lives only in memory, so a page reload starts without
    // one; restore it from the HttpOnly refresh cookie before fetching /me.
    sessionStartedAt = Date.now();
    const ended = endedElsewhere;
    if (!(await restoreSession())) {
      _auth.set({ user: null, ready: true });
      return;
    }
    try {
      const user = await authApi.me();
      // Another tab ended the session while this one restored it: logged out like that tab.
      if (endedElsewhere !== ended) {
        clearTokens();
        return;
      }
      _auth.set({ user, ready: true });
    } catch (err) {
      // Only a real auth failure (401/403) should end the session server-side. A transient /me
      // error (a 500 or a network blip right after a successful restoreSession) must NOT log out
      // and invalidate the still-valid refresh cookie — fall back to logged-out locally and let
      // the next reload retry (4.77).
      if (err instanceof ApiError && (err.status === 401 || err.status === 403)) {
        void endSession();
        return;
      }
      _auth.set({ user: null, ready: true });
    }
  },

  login(username: string, password: string): Promise<void> {
    return beginSession(() => authApi.login(username, password));
  },

  bootstrap(token: string, username: string, password: string): Promise<void> {
    return beginSession(() => authApi.bootstrap(token, username, password));
  },

  logout(): Promise<void> {
    return endSession();
  },

  // The answer to an admin's PUT on a user. On the signed-in user it is the session's truth too:
  // a self-demotion hides the admin pages at once instead of ending every action in a 403.
  applySelfUpdate(updated: User): void {
    const { user } = get(_auth);
    if (!user || user.id !== updated.id) return;
    _auth.update((state) => ({
      ...state,
      user: { ...user, id: updated.id, username: updated.username, is_admin: updated.is_admin },
    }));
  },
};

export const currentUser = derived(_auth, ($a) => $a.user);
export const isAuthenticated = derived(_auth, ($a) => $a.user !== null);
export const isAdmin = derived(_auth, ($a) => $a.user?.is_admin ?? false);

registerAuthFailureHandler(() => {
  void endSession();
});
