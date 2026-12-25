// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// arch-monitoring-neu-p2c T12 (R-1544): from the monitoring page of a server to its connections.
// The main part starts the one used last, or the only one; with several unused ones it opens the
// list. The list names the kind, the target and the tunnel. Without a connection an admin can
// create one for the server, everyone else sees nothing.

import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { render, screen, cleanup, fireEvent } from '@testing-library/svelte';
import type { Writable } from 'svelte/store';
import type { Connection, TunnelMapping } from '$lib/bridge/types';
import { setLanguage } from '$lib/i18n';
import ServerConnect from './ServerConnect.svelte';

const mocks = vi.hoisted(() => ({
  connect: vi.fn(),
  refresh: vi.fn(),
  modal: vi.fn(),
  session: { isAdmin: true },
  conns: null as unknown as Writable<{
    items: Connection[];
    loading: boolean;
    error: string | null;
  }>,
  tunnels: null as unknown as Writable<TunnelMapping[]>,
}));

vi.mock('$lib/stores/connectFlow', () => ({ initiateConnect: mocks.connect }));
vi.mock('$lib/stores/connections', async () => {
  const { writable } = await import('svelte/store');
  mocks.conns = writable({ items: [], loading: false, error: null });
  return { connectionsStore: mocks.conns, refreshFromServer: mocks.refresh };
});
vi.mock('$lib/stores/tunnel', async () => {
  const { writable } = await import('svelte/store');
  mocks.tunnels = writable([]);
  return { tunnelMappings: mocks.tunnels };
});
vi.mock('$lib/stores/session', () => ({ currentSession: () => mocks.session }));
vi.mock('../../infra/ServerConnectionModal.svelte', () => ({ default: mocks.modal }));

const SERVER = { id: 's1', name: 'web-01', hostname: 'web-01.example.org' };
const conn = (id: string, over: Partial<Connection> = {}): Connection =>
  ({
    id,
    name: `web-01 · ${id}`,
    kind: 'ssh',
    host: '192.0.2.10',
    username: 'root',
    tags: [],
    trustCert: false,
    serverId: 's1',
    lastUsed: null,
    ...over,
  }) as Connection;

const SSH = conn('SSH');
const RDP = conn('RDP', { kind: 'rdp', username: 'admin', lastUsed: '2026-11-20T08:00:00Z' });
const WEB = conn('Web', {
  kind: 'web',
  host: null,
  url: 'https://web-01.example.org',
  lastUsed: '2026-11-29T08:00:00Z',
});
const OTHER = conn('fremd', { serverId: 's2', lastUsed: '2026-11-30T08:00:00Z' });

const have = (...items: Connection[]) => mocks.conns.set({ items, loading: false, error: null });
const main = () => screen.getByRole('button', { name: 'Verbinden' });
const arrow = () => screen.getByRole('button', { name: 'Verbindung wählen' });
const entries = () => screen.getAllByRole('menuitem').map((i) => i.textContent?.trim());
const modalProps = () =>
  mocks.modal.mock.calls.at(-1)![1] as {
    open: boolean;
    target: unknown;
    server: unknown;
    onSaved: () => void;
  };

beforeEach(() => {
  setLanguage('de');
  mocks.connect.mockClear();
  mocks.refresh.mockClear();
  mocks.modal.mockClear();
  mocks.session = { isAdmin: true };
  mocks.tunnels.set([]);
  have();
});
afterEach(cleanup);

describe('ServerConnect', () => {
  it('starts the connection of this server that was used last', async () => {
    have(SSH, RDP, WEB, OTHER);
    render(ServerConnect, { server: SERVER });
    expect(main().getAttribute('title')).toBe('web-01 · Web · https://web-01.example.org');
    await fireEvent.click(main());
    expect(mocks.connect).toHaveBeenCalledExactlyOnceWith(WEB);
    expect(screen.queryByRole('menu')).toBeNull();
  });

  it('lists every connection of this server behind the arrow and starts the picked one', async () => {
    have(SSH, RDP, WEB, OTHER);
    render(ServerConnect, { server: SERVER });
    await fireEvent.click(arrow());
    expect(entries()).toEqual([
      expect.stringMatching(/^web-01 · Web\s*https:\/\/web-01\.example\.org$/),
      expect.stringMatching(/^web-01 · RDP\s*admin@192\.0\.2\.10:3389$/),
      expect.stringMatching(/^web-01 · SSH\s*root@192\.0\.2\.10:22$/),
    ]);
    await fireEvent.click(screen.getAllByRole('menuitem')[2]);
    expect(mocks.connect).toHaveBeenCalledExactlyOnceWith(SSH);
    expect(screen.queryByRole('menu')).toBeNull();
  });

  it('closes the open list when the main part starts the connection', async () => {
    have(SSH, RDP, WEB);
    render(ServerConnect, { server: SERVER });
    await fireEvent.click(arrow());
    expect(entries()).toHaveLength(3);
    await fireEvent.mouseDown(main());
    await fireEvent.click(main());
    expect(mocks.connect).toHaveBeenCalledExactlyOnceWith(WEB);
    expect(screen.queryByRole('menu')).toBeNull();
  });

  it('opens the list with the main part while none of several was used', async () => {
    have(SSH, conn('Zweite'));
    render(ServerConnect, { server: SERVER });
    await fireEvent.click(main());
    expect(mocks.connect).not.toHaveBeenCalled();
    expect(entries()).toHaveLength(2);
  });

  it('starts the only connection though it was never used', async () => {
    have(SSH, OTHER);
    render(ServerConnect, { server: SERVER });
    await fireEvent.click(main());
    expect(mocks.connect).toHaveBeenCalledExactlyOnceWith(SSH);
  });

  it('names the tunnel of an automatic web connection that has no address yet', async () => {
    have(conn('Web (FRP)', { kind: 'web', host: null, url: null }), SSH);
    mocks.tunnels.set([
      { connectionId: 'Web (FRP)', name: 'web-01-https', enabled: true },
      { connectionId: 'SSH', name: 'aus', enabled: false },
    ] as TunnelMapping[]);
    render(ServerConnect, { server: SERVER });
    await fireEvent.click(arrow());
    expect(entries()).toEqual([
      expect.stringMatching(/^web-01 · SSH\s*root@192\.0\.2\.10:22$/),
      expect.stringMatching(/^web-01 · Web \(FRP\)\s*web-01-https$/),
    ]);
  });

  it('offers an admin to create the first connection of the server', async () => {
    have(OTHER);
    render(ServerConnect, { server: SERVER });
    expect(screen.queryByRole('button', { name: 'Verbinden' })).toBeNull();
    expect(modalProps().open).toBe(false);
    await fireEvent.click(screen.getByRole('button', { name: 'Verbindung anlegen' }));
    expect(modalProps()).toMatchObject({ open: true, target: null, server: SERVER });
    modalProps().onSaved();
    expect(mocks.refresh).toHaveBeenCalledTimes(1);
  });

  it('shows nothing without a connection to anyone but an admin', () => {
    mocks.session = { isAdmin: false };
    render(ServerConnect, { server: SERVER });
    expect(screen.queryByRole('button')).toBeNull();
    expect(mocks.modal).not.toHaveBeenCalled();
  });

  it.each([
    ['while the list loads', { items: [], loading: true, error: null }],
    ['when the list could not be read', { items: [], loading: false, error: 'offline' }],
  ])('does not claim there is no connection %s', (_name, state) => {
    mocks.conns.set(state);
    render(ServerConnect, { server: SERVER });
    expect(screen.queryByRole('button')).toBeNull();
  });
});
