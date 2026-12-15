// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// Server-mode write path of the connections store: upsert/remove must go through
// the server API (connectionsApi) and re-pull from the server, never the file.

import { describe, it, expect, vi, beforeEach } from 'vitest';
import type { Connection } from '$lib/bridge/types';

// vi.mock is hoisted above the module body, so the mock fns must be created in a
// vi.hoisted block to be referenceable from the factories.
const h = vi.hoisted(() => ({
  create: vi.fn(async (..._a: unknown[]) => ({})),
  update: vi.fn(async (..._a: unknown[]) => ({})),
  remove: vi.fn(async (..._a: unknown[]) => {}),
  fetchJwt: vi.fn(async (..._a: unknown[]) => [] as unknown[]),
  saveConnections: vi.fn(async (..._a: unknown[]) => {}),
}));

vi.mock('$lib/bridge', () => ({
  saveConnections: h.saveConnections,
  loadConnections: vi.fn(async () => []),
  fetchConnectionsJwt: h.fetchJwt,
  syncConnections: vi.fn(async () => []),
}));
vi.mock('$lib/api/connections', () => ({
  connectionsApi: { create: h.create, update: h.update, remove: h.remove },
}));
vi.mock('$lib/stores/session', async () => {
  const { writable } = await import('svelte/store');
  return {
    sessionStore: writable({
      settings: { mode: 'server', allowSelfSignedCerts: false },
      session: {
        serverUrl: 'https://srv',
        username: 'admin',
        isAdmin: true,
      },
    }),
  };
});

import { upsert, upsertMany, remove, removeMany, saveAll } from './connections';

const conn = (over: Partial<Connection>): Connection => ({
  id: 'id',
  name: 'n',
  kind: 'ssh',
  host: null,
  port: null,
  username: null,
  domain: null,
  keyPath: null,
  url: null,
  notes: null,
  tags: [],
  trustCert: false,
  lastUsed: null,
  serverId: null,
  ...over,
});

describe('connections store — server mode', () => {
  beforeEach(() => {
    h.create.mockClear();
    h.update.mockClear();
    h.remove.mockClear();
    h.fetchJwt.mockClear();
    h.saveConnections.mockClear();
  });

  it('creates a brand-new connection server-side without sending the client id', async () => {
    await saveAll([]); // empty list -> id not found -> create
    h.saveConnections.mockClear();
    await upsert(conn({ id: 'client-tmp', name: 'web', host: 'h', serverId: 's1' }));
    expect(h.create).toHaveBeenCalledOnce();
    expect(h.update).not.toHaveBeenCalled();
    const payload = h.create.mock.calls[0][1] as Record<string, unknown>;
    expect(payload).not.toHaveProperty('id');
    expect(payload.serverId).toBe('s1');
    expect(h.fetchJwt).toHaveBeenCalledWith(); // re-pulled from server
  });

  it('updates an existing connection server-side by id', async () => {
    await saveAll([conn({ id: 'srv-1', name: 'old' })]);
    await upsert(conn({ id: 'srv-1', name: 'new' }));
    expect(h.update).toHaveBeenCalledOnce();
    expect(h.update.mock.calls[0][1]).toBe('srv-1');
    expect((h.update.mock.calls[0][2] as Record<string, unknown>).name).toBe('new');
    expect(h.create).not.toHaveBeenCalled();
  });

  it('sends the options as a whole and null when there are none', async () => {
    // PUT replaces the options; null clears them, a missing field would keep the old ones.
    const options = { ssh: { jumpHost: 'bastion', compression: true } };
    await saveAll([conn({ id: 'srv-1' })]);
    await upsert(conn({ id: 'srv-1', options }));
    // The upsert re-pulls the list from the server; seed it again for the second edit.
    await saveAll([conn({ id: 'srv-1', options })]);
    await upsert(conn({ id: 'srv-1' }));
    expect((h.update.mock.calls[0][2] as Record<string, unknown>).options).toEqual(options);
    expect((h.update.mock.calls[1][2] as Record<string, unknown>).options).toBeNull();
  });

  it('removes a connection server-side', async () => {
    await saveAll([conn({ id: 'srv-1' })]);
    await remove('srv-1');
    expect(h.remove).toHaveBeenCalledOnce();
    expect(h.remove.mock.calls[0][1]).toBe('srv-1');
  });

  it('writes five connections with five requests and one reload', async () => {
    await saveAll([conn({ id: 'a' }), conn({ id: 'b' })]);
    h.fetchJwt.mockClear();
    const ids = ['a', 'b', 'n1', 'n2', 'n3'];
    await upsertMany(ids.map((id) => conn({ id })));
    expect(h.update).toHaveBeenCalledTimes(2);
    expect(h.create).toHaveBeenCalledTimes(3);
    expect(h.fetchJwt).toHaveBeenCalledTimes(1);
  });

  it('removes five connections with five requests and one reload', async () => {
    await saveAll([]);
    h.fetchJwt.mockClear();
    await removeMany(['a', 'b', 'c', 'd', 'e']);
    expect(h.remove).toHaveBeenCalledTimes(5);
    expect(h.fetchJwt).toHaveBeenCalledTimes(1);
  });

  it('still reloads once when a request in the middle fails, and reports the error', async () => {
    await saveAll([]);
    h.fetchJwt.mockClear();
    h.remove.mockResolvedValueOnce().mockRejectedValueOnce(new Error('boom'));
    await expect(removeMany(['a', 'b', 'c'])).rejects.toThrow('boom');
    expect(h.remove).toHaveBeenCalledTimes(2);
    expect(h.fetchJwt).toHaveBeenCalledTimes(1);
  });

  it('does not write the local file on a server-mode write', async () => {
    await saveAll([conn({ id: 'srv-1' })]);
    h.saveConnections.mockClear();
    await remove('srv-1');
    expect(h.saveConnections).not.toHaveBeenCalled();
  });
});
