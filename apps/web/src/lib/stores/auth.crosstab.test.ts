// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// A session ended in one tab ends in every tab (R-1978). Each tab here is its own instance of the
// auth store and client.ts (vi.resetModules), as in the browser; BroadcastChannel connects the
// instances like the tabs of one origin. The other tabs only clear what they hold: a logout or
// refresh of theirs would send the cookie the first logout blocks (R-0649).

import { describe, it, expect, afterEach, vi } from 'vitest';
import { get } from 'svelte/store';

type ClientModule = typeof import('$lib/api/client');
type StoreModule = typeof import('./auth');

const USER = { id: 1, username: 'admin', is_admin: true };

// Every request in the order sent. Login, refresh, /me and logout answer at once, except the one
// path held until its gate opens.
function stubServer(held?: { path: string; gate: Promise<void> }): { sent: string[] } {
  const sent: string[] = [];
  vi.stubGlobal('fetch', async (input: string) => {
    sent.push(input);
    if (held && input === held.path) await held.gate;
    const body =
      input === '/api/auth/login' || input === '/api/auth/refresh'
        ? { access_token: `access-${sent.length}` }
        : input === '/api/auth/me'
          ? USER
          : { detail: 'Abgemeldet' };
    return new Response(JSON.stringify(body), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    });
  });
  return { sent };
}

async function openTab(): Promise<{ client: ClientModule; store: StoreModule }> {
  vi.resetModules();
  const client = await import('$lib/api/client');
  return { client, store: await import('./auth') };
}

async function loggedInTab(): Promise<{ client: ClientModule; store: StoreModule }> {
  const tab = await openTab();
  await tab.store.auth.login('admin', 'pw');
  return tab;
}

// How often the store of a tab was cleared: once per logout it carried out, its own or signalled.
function countClears(store: StoreModule): () => number {
  let clears = 0;
  store.auth.subscribe((s) => {
    if (s.ready && s.user === null) clears += 1;
  });
  return () => clears;
}

function gate(): { gate: Promise<void>; open: () => void } {
  let open!: () => void;
  return { gate: new Promise<void>((r) => (open = r)), open };
}

// A BroadcastChannel delivers in a later task, in the order sent: a valid signal after the ones a
// tab must ignore is the barrier that shows they arrived.
function signal(...messages: unknown[]): void {
  const sender = new BroadcastChannel('adminhelper-auth');
  for (const m of [...messages, { type: 'session-ended', at: Date.now() }]) sender.postMessage(m);
  sender.close();
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
  localStorage.clear();
});

describe('a session ends in every tab (R-1978)', () => {
  it('a logout in one tab logs out the other, which sends nothing itself', async () => {
    const server = stubServer();
    const tabA = await loggedInTab();
    const tabB = await loggedInTab();
    expect(tabB.client.getAccessToken()).not.toBeNull();
    server.sent.length = 0;

    await tabA.store.auth.logout();

    await vi.waitFor(() => expect(get(tabB.store.auth)).toEqual({ user: null, ready: true }), {
      timeout: 30_000,
    });
    expect(tabB.client.getAccessToken()).toBeNull();
    // Only the logout of the first tab: no logout, no refresh from the second.
    expect(server.sent).toEqual(['/api/auth/logout']);
  });

  it('the auth-failure path signals the other tabs too', async () => {
    stubServer();
    const tabA = await loggedInTab();
    const tabB = await loggedInTab();

    // An expired session in A: the client's handler ends it like the button.
    vi.stubGlobal(
      'fetch',
      async () => new Response(JSON.stringify({ detail: 'x' }), { status: 401 }),
    );
    await expect(tabA.client.http.get('/api/users')).rejects.toThrow();

    await vi.waitFor(() => expect(get(tabB.store.auth).user).toBeNull(), { timeout: 30_000 });
  });

  // Each ignored message, had it acted, would clear the store once more before the barrier does.
  it('a signal older than the login of a tab leaves its session alone', async () => {
    stubServer();
    const tabB = await loggedInTab();
    const clears = countClears(tabB.store);

    signal({ type: 'session-ended', at: Date.now() - 60_000 });

    await vi.waitFor(() => expect(clears()).toBeGreaterThan(0), { timeout: 30_000 });
    expect(clears()).toBe(1);
  });

  it('ignores a message of another shape', async () => {
    stubServer();
    const tabB = await loggedInTab();
    const clears = countClears(tabB.store);

    signal('logout', { type: 'session-ended', at: 'now' }, { type: 'other', at: Date.now() });

    await vi.waitFor(() => expect(clears()).toBeGreaterThan(0), { timeout: 30_000 });
    expect(clears()).toBe(1);
  });

  // The signal arrives while the server has not answered yet; its answer must not bring back the
  // session another tab ended. A login's answer can set a cookie newer than the one that tab's
  // logout blocked, so the login tab blocks it with its own logout; a restore holds no cookie the
  // logout of the other tab missed (the auth lock orders the two).
  it.each([
    ['a restore', '/api/auth/me', (s: StoreModule) => s.auth.hydrate(), false],
    ['a login', '/api/auth/login', (s: StoreModule) => s.auth.login('admin', 'pw'), true],
  ])('an end signalled during %s leaves the tab logged out', async (_, path, begin, ownLogout) => {
    const held = gate();
    const server = stubServer({ path, gate: held.gate });
    const tab = await openTab();
    const clears = countClears(tab.store);

    const pending = begin(tab.store);
    await vi.waitFor(() => expect(server.sent).toContain(path), { timeout: 30_000 });
    signal();
    await vi.waitFor(() => expect(clears()).toBe(1), { timeout: 30_000 });
    held.open();
    await pending;

    expect(get(tab.store.auth)).toEqual({ user: null, ready: true });
    expect(tab.client.getAccessToken()).toBeNull();
    expect(server.sent.includes('/api/auth/logout')).toBe(ownLogout);
  });
});

describe('without BroadcastChannel: the storage event', () => {
  it('a logout writes the signal, and a tab reading it logs out without a request', async () => {
    vi.stubGlobal('BroadcastChannel', undefined);
    const server = stubServer();
    const tabA = await loggedInTab();
    const tabB = await loggedInTab();
    server.sent.length = 0;

    await tabA.store.auth.logout();
    const signal = localStorage.getItem('adminhelper_session_ended');
    expect(signal).not.toBeNull();
    // The browser fires the event only in the other tabs; here it is dispatched by hand. Both
    // module instances listen on the one window, as two tabs would on theirs.
    window.dispatchEvent(
      new StorageEvent('storage', { key: 'adminhelper_session_ended', newValue: signal }),
    );

    expect(get(tabB.store.auth).user).toBeNull();
    expect(tabB.client.getAccessToken()).toBeNull();
    expect(server.sent).toEqual(['/api/auth/logout']);
  });

  it('a second logout in the same millisecond still changes the value', async () => {
    vi.stubGlobal('BroadcastChannel', undefined);
    vi.useFakeTimers({ toFake: ['Date'] });
    vi.setSystemTime(new Date('2026-12-10T12:00:00Z'));
    stubServer();
    const tab = await openTab();
    await tab.store.auth.logout();
    const first = localStorage.getItem('adminhelper_session_ended');
    await tab.store.auth.logout();
    expect(localStorage.getItem('adminhelper_session_ended')).not.toBe(first);
  });

  it('an old signal leaves a newer session alone', async () => {
    vi.stubGlobal('BroadcastChannel', undefined);
    stubServer();
    const tabB = await loggedInTab();
    window.dispatchEvent(
      new StorageEvent('storage', {
        key: 'adminhelper_session_ended',
        newValue: `${Date.now() - 60_000}:0.5`,
      }),
    );
    expect(get(tabB.store.auth).user).toEqual(USER);
  });
});
