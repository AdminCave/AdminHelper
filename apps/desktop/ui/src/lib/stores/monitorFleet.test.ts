// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// arch-monitoring-neu-p2c T4 (R-1886): the objects of every server, driven by the real
// monitoring store with a stubbed API. Pins that they load only while a tab uses them, with
// every status load, that a late answer is dropped, the error state over the last good load,
// and that the choices of the tabs hold for the session and never reach another one.

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { get } from 'svelte/store';
import type { MonitorCheck, MonitorObject } from '$lib/api/types';
import { OBJECT_PAGE, OBJECT_PAGES_MAX } from '$lib/models/monitorObjects';

const h = vi.hoisted(() => ({
  session: null as unknown,
  fetchStatus: vi.fn(),
  fetchObjects: vi.fn(),
}));

vi.mock('./session', () => ({ currentSession: () => h.session }));
vi.mock('$lib/api/monitoring', () => ({
  monitoringApi: { fetchStatus: h.fetchStatus, fetchObjects: h.fetchObjects },
}));
vi.mock('./statusBar', () => ({ reportError: vi.fn(), showStatus: vi.fn() }));
vi.mock('$lib/i18n', async () => {
  const { readable } = await import('svelte/store');
  const same = (k: string) => k;
  return { t: readable(same), tNow: same, currentLocale: () => 'de-DE' };
});

let mon: typeof import('./monitoring');
let store: typeof import('./monitorFleet');
let leave: (() => void)[] = [];

function use(): () => void {
  const end = store.useFleet();
  leave.push(end);
  return end;
}

function obj(key: string): MonitorObject {
  return { checkId: 'c1', key } as unknown as MonitorObject;
}

function deferred<T>() {
  let resolve!: (v: T) => void;
  const promise = new Promise<T>((res) => (resolve = res));
  return { promise, resolve };
}

const flush = () => new Promise((r) => setTimeout(r, 0));
const state = () => get(store.monitorFleet);
const keys = () => state().objects.map((o) => o.key);

async function statusLoad(): Promise<void> {
  h.fetchStatus.mockResolvedValueOnce([
    { id: 'c1', serverId: 's1', state: { status: 'ok' } } as unknown as MonitorCheck,
  ]);
  await mon.loadMonitoring();
  await flush();
}

beforeEach(async () => {
  // Fresh modules per test: the stores are module state.
  vi.resetModules();
  h.session = { username: 'admin' };
  h.fetchStatus.mockReset();
  h.fetchObjects.mockReset();
  mon = await import('./monitoring');
  store = await import('./monitorFleet');
  leave = [];
});

afterEach(() => leave.forEach((end) => end()));

describe('the objects of every server', () => {
  it('load only while a tab uses them, with every status load', async () => {
    h.fetchObjects.mockResolvedValue([obj('a')]);
    await statusLoad();
    await store.reloadFleet();
    expect(h.fetchObjects).not.toHaveBeenCalled();
    const end = use();
    await flush();
    // Of every server: no server id.
    expect(h.fetchObjects.mock.calls).toEqual([[h.session]]);
    expect(state()).toEqual({
      objects: [obj('a')],
      loading: false,
      loaded: true,
      truncated: false,
      error: null,
    });
    await statusLoad();
    expect(h.fetchObjects).toHaveBeenCalledTimes(2);
    end();
    await statusLoad();
    await store.reloadFleet();
    expect(h.fetchObjects).toHaveBeenCalledTimes(2);
    // The next tab starts from what is here.
    expect(keys()).toEqual(['a']);
  });

  it('wait for the first status load', async () => {
    h.fetchObjects.mockResolvedValue([]);
    use();
    await flush();
    expect(h.fetchObjects).not.toHaveBeenCalled();
    expect(state().loaded).toBe(false);
    await statusLoad();
    expect(h.fetchObjects).toHaveBeenCalledOnce();
    expect(state().loaded).toBe(true);
  });

  it('stay in use when the next tab mounts before the last one leaves', async () => {
    h.fetchObjects.mockResolvedValue([obj('a')]);
    await statusLoad();
    const first = use();
    use();
    first();
    // Leaving twice is leaving once.
    first();
    await flush();
    expect(keys()).toEqual(['a']);
    await statusLoad();
    expect(h.fetchObjects).toHaveBeenCalledTimes(2);
  });

  it('drop an answer that a newer load or the leaving of the last tab outran', async () => {
    const late = deferred<MonitorObject[]>();
    h.fetchObjects.mockReturnValueOnce(late.promise).mockResolvedValueOnce([obj('new')]);
    await statusLoad();
    const end = use();
    await store.reloadFleet();
    late.resolve([obj('old')]);
    await flush();
    expect(keys()).toEqual(['new']);

    const last = deferred<MonitorObject[]>();
    h.fetchObjects.mockReturnValueOnce(last.promise);
    const load = store.reloadFleet();
    expect(state().loading).toBe(true);
    end();
    expect(state().loading).toBe(false);
    last.resolve([obj('late')]);
    await load;
    expect(keys()).toEqual(['new']);
  });

  it('show an error over the objects of the last good load, until one succeeds', async () => {
    h.fetchObjects.mockResolvedValueOnce([obj('a')]);
    await statusLoad();
    use();
    await flush();
    h.fetchObjects.mockRejectedValueOnce(new Error('offline'));
    await store.reloadFleet();
    expect(state()).toMatchObject({ error: 'offline', loading: false });
    expect(keys()).toEqual(['a']);
    h.fetchObjects.mockResolvedValueOnce([obj('b')]);
    await store.reloadFleet();
    expect(state().error).toBeNull();
    expect(keys()).toEqual(['b']);
  });

  it('are asked for after a failed status load too, so that an outage shows', async () => {
    h.fetchObjects.mockResolvedValueOnce([obj('a')]);
    await statusLoad();
    use();
    await flush();
    h.fetchStatus.mockRejectedValueOnce(new Error('offline'));
    h.fetchObjects.mockRejectedValueOnce(new Error('offline'));
    await mon.loadMonitoring();
    await flush();
    expect(h.fetchObjects).toHaveBeenCalledTimes(2);
    expect(state()).toMatchObject({ error: 'offline', loading: false });
    expect(keys()).toEqual(['a']);
    // Only the status fails: the objects are up to date.
    h.fetchStatus.mockRejectedValueOnce(new Error('offline'));
    h.fetchObjects.mockResolvedValueOnce([obj('b')]);
    await mon.loadMonitoring();
    await flush();
    expect(state().error).toBeNull();
    expect(keys()).toEqual(['b']);
  });

  it('take an expired session for no error of the tab', async () => {
    // From the fresh module graph: isSessionExpired checks instanceof IpcError.
    const { IpcError, SESSION_EXPIRED } = await import('$lib/utils/errors');
    h.fetchObjects.mockRejectedValue(new IpcError('expired', SESSION_EXPIRED));
    await statusLoad();
    use();
    await flush();
    expect(state()).toMatchObject({ error: null, loaded: true });
  });

  it('come once each, and say when the read hit its cap', async () => {
    const many = Array.from({ length: OBJECT_PAGE * OBJECT_PAGES_MAX }, (_, i) => obj(`o${i % 9}`));
    h.fetchObjects.mockResolvedValue(many);
    await statusLoad();
    use();
    await flush();
    expect(state().truncated).toBe(true);
    expect(state().objects).toHaveLength(9);
  });
});

describe('what the user chose in a tab', () => {
  it('holds over a change of the tab, in parts, and is never stored', () => {
    const setItem = vi.spyOn(Storage.prototype, 'setItem');
    try {
      const end = use();
      store.setObjectsFilter({ kind: 'disk' });
      store.setObjectsFilter({ query: 'web' });
      store.setFleetSort('objects', { key: 'server', dir: 'desc' });
      store.setFleetSort('disks', { key: 'state', dir: 'asc' });
      store.setCrossView('pools');
      store.setBackupFilter('missing');
      end();
      use();
      expect(get(store.objectsFilter)).toEqual({ ...store.NO_FILTER, kind: 'disk', query: 'web' });
      expect(get(store.fleetSorts)).toEqual({
        objects: { key: 'server', dir: 'desc' },
        disks: { key: 'state', dir: 'asc' },
      });
      expect(get(store.crossView)).toBe('pools');
      expect(get(store.backupFilter)).toBe('missing');
      expect(setItem).not.toHaveBeenCalled();
    } finally {
      setItem.mockRestore();
    }
  });

  it('shows neither the objects nor the choices of one session in the next', async () => {
    h.fetchObjects.mockResolvedValue([obj('a')]);
    await statusLoad();
    const end = use();
    await flush();
    store.setObjectsFilter({ server: 's1' });
    store.setFleetSort('objects', { key: 'server', dir: 'desc' });
    store.setCrossView('pools');
    store.setBackupFilter('missing');
    end();
    h.session = { username: 'other' };
    h.fetchObjects.mockReturnValue(new Promise(() => {}));
    use();
    expect(state()).toMatchObject({ objects: [], loaded: false });
    expect(get(store.objectsFilter)).toEqual(store.NO_FILTER);
    expect(get(store.fleetSorts)).toEqual({});
    expect(get(store.crossView)).toBe('disks');
    expect(get(store.backupFilter)).toBe('');
  });
});
