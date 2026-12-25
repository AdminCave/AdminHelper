// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// arch-monitoring-neu-p2 T8 (R-1560): the objects store, driven by the real monitoring store
// with a stubbed API. Pins that the objects reload with every status load and every change of
// the selected server, that objects of another server never show (a late answer is dropped),
// the error state, and that the choices of the page live in memory only.

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { get } from 'svelte/store';
import type { MonitorCheck, MonitorObject } from '$lib/api/types';
import { OBJECT_PAGE, OBJECT_PAGES_MAX } from '$lib/models/monitorObjects';
import { errMsg } from '$lib/utils/errors';

const h = vi.hoisted(() => ({
  session: { session: {}, settings: {} } as unknown,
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

type MonitoringModule = typeof import('./monitoring');
type ObjectsModule = typeof import('./monitorObjects');
let mon: MonitoringModule;
let store: ObjectsModule;

function check(serverId: string, status: string): MonitorCheck {
  return { id: `${serverId}-${status}`, serverId, state: { status } } as unknown as MonitorCheck;
}

function obj(key: string): MonitorObject {
  return { key } as unknown as MonitorObject;
}

function deferred<T>() {
  let resolve!: (v: T) => void;
  let reject!: (e: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

const flush = () => new Promise((r) => setTimeout(r, 0));
const state = () => get(store.monitorObjects);

const CHECKS = [check('srv-ok', 'ok'), check('srv-crit', 'critical')];

async function statusLoad(checks: MonitorCheck[] = CHECKS): Promise<void> {
  h.fetchStatus.mockResolvedValueOnce([...checks]);
  await mon.loadMonitoring();
  await flush();
}

beforeEach(async () => {
  // Fresh modules per test: the stores are module state.
  vi.resetModules();
  h.session = { session: {}, settings: {} };
  h.fetchStatus.mockReset();
  h.fetchObjects.mockReset();
  mon = await import('./monitoring');
  store = await import('./monitorObjects');
});

afterEach(() => {
  store.deactivateObjects();
});

describe('monitor objects store', () => {
  it('waits for the first status load, then loads the auto-selected server', async () => {
    h.fetchObjects.mockResolvedValue([obj('a')]);
    store.activateObjects();
    await flush();
    expect(h.fetchObjects).not.toHaveBeenCalled();
    await statusLoad();
    expect(h.fetchObjects).toHaveBeenCalledExactlyOnceWith(h.session, 'srv-crit');
    expect(state()).toEqual({
      serverId: 'srv-crit',
      objects: [obj('a')],
      loading: false,
      loaded: true,
      truncated: false,
      error: null,
    });
  });

  it('flags a load that ran into the page cap, and keeps the flag over a failed reload', async () => {
    const full = Array.from(
      { length: OBJECT_PAGE * OBJECT_PAGES_MAX },
      (_, i) => ({ checkId: 'c', key: `k${i}`, status: 'ok' }) as unknown as MonitorObject,
    );
    h.fetchObjects.mockResolvedValueOnce(full);
    store.activateObjects();
    await statusLoad();
    expect(state().truncated).toBe(true);
    h.fetchObjects.mockRejectedValueOnce(new Error('HTTP 502'));
    await statusLoad();
    expect(state().truncated).toBe(true);
    expect(state().error).toBe('HTTP 502');
  });

  it('keeps a row once when the pages repeat it', async () => {
    const row = (checkId: string, status: string) =>
      ({ checkId, key: 'mount:/var', status }) as unknown as MonitorObject;
    h.fetchObjects.mockResolvedValue([row('c1', 'ok'), row('c2', 'ok'), row('c1', 'warning')]);
    store.activateObjects();
    await statusLoad();
    expect(state().objects).toEqual([row('c1', 'warning'), row('c2', 'ok')]);
  });

  it('reloads with every status load, keeping the objects while it loads', async () => {
    h.fetchObjects.mockResolvedValueOnce([obj('a')]);
    store.activateObjects();
    await statusLoad();
    const next = deferred<MonitorObject[]>();
    h.fetchObjects.mockReturnValueOnce(next.promise);
    await statusLoad();
    // Two loads for two status loads: the store's other updates (loading, filters) ask nothing.
    expect(h.fetchObjects).toHaveBeenCalledTimes(2);
    expect(state()).toMatchObject({ serverId: 'srv-crit', objects: [obj('a')], loading: true });
    next.resolve([obj('b')]);
    await flush();
    expect(state()).toMatchObject({ objects: [obj('b')], loading: false });
  });

  it('another server shows none of the previous objects while its own load', async () => {
    h.fetchObjects.mockResolvedValueOnce([obj('a')]);
    store.activateObjects();
    await statusLoad();
    h.fetchObjects.mockReturnValueOnce(deferred<MonitorObject[]>().promise);
    mon.setSelectedServer('srv-ok');
    await flush();
    expect(h.fetchObjects).toHaveBeenLastCalledWith(h.session, 'srv-ok');
    expect(state()).toEqual({
      serverId: 'srv-ok',
      objects: [],
      loading: true,
      loaded: false,
      truncated: false,
      error: null,
    });
  });

  it('does not stay loading when a reload finds no session', async () => {
    store.activateObjects();
    h.fetchObjects.mockReturnValueOnce(deferred<MonitorObject[]>().promise);
    await statusLoad();
    expect(state().loading).toBe(true);
    h.session = null;
    await store.reloadObjects();
    expect(state().loading).toBe(false);
  });

  it('drops the late answer of the previous server', async () => {
    const slow = deferred<MonitorObject[]>();
    h.fetchObjects.mockReturnValueOnce(slow.promise).mockResolvedValueOnce([obj('b')]);
    store.activateObjects();
    await statusLoad();
    mon.setSelectedServer('srv-ok');
    await flush();
    slow.resolve([obj('a')]);
    await flush();
    expect(state()).toMatchObject({ serverId: 'srv-ok', objects: [obj('b')] });
  });

  it('a failed load is an error state, kept through a reload until one succeeds', async () => {
    h.fetchObjects.mockRejectedValueOnce(new Error('HTTP 502'));
    store.activateObjects();
    await statusLoad();
    expect(state()).toEqual({
      serverId: 'srv-crit',
      objects: [],
      loading: false,
      loaded: true,
      truncated: false,
      error: errMsg(new Error('HTTP 502')),
    });
    const next = deferred<MonitorObject[]>();
    h.fetchObjects.mockReturnValueOnce(next.promise);
    await statusLoad();
    expect(state()).toMatchObject({ loading: true, error: errMsg(new Error('HTTP 502')) });
    next.resolve([obj('a')]);
    await flush();
    expect(state()).toMatchObject({ objects: [obj('a')], error: null });
  });

  it('a failed reload keeps the objects of the last load with its error (R-1930)', async () => {
    h.fetchObjects.mockResolvedValueOnce([obj('a')]);
    store.activateObjects();
    await statusLoad();
    h.fetchObjects.mockRejectedValueOnce(new Error('HTTP 502'));
    await statusLoad();
    expect(state()).toEqual({
      serverId: 'srv-crit',
      objects: [obj('a')],
      loading: false,
      loaded: true,
      truncated: false,
      error: errMsg(new Error('HTTP 502')),
    });
  });

  it('an expired session is no error of the page', async () => {
    // From the fresh module graph: isSessionExpired checks instanceof IpcError.
    const { IpcError, SESSION_EXPIRED } = await import('$lib/utils/errors');
    h.fetchObjects.mockRejectedValueOnce(new IpcError('Session expired', SESSION_EXPIRED));
    store.activateObjects();
    await statusLoad();
    expect(state()).toMatchObject({ loaded: true, error: null, objects: [] });
  });

  it('the checks without a server read the fleet and keep the objects without one', async () => {
    const lost = { ...obj('a'), serverId: '' };
    h.fetchObjects.mockResolvedValueOnce([{ ...obj('b'), serverId: 'srv-crit' }, lost]);
    store.activateObjects();
    await statusLoad([check('', 'critical')]);
    expect(get(mon.selectedServerId)).toBe('__none');
    expect(h.fetchObjects.mock.calls).toEqual([[h.session]]);
    expect(state()).toMatchObject({ serverId: '__none', objects: [lost], truncated: false });
  });

  it('without a server, the limit is read from the whole answer', async () => {
    const other = { ...obj('a'), serverId: 'srv-crit' };
    h.fetchObjects.mockResolvedValueOnce(Array(OBJECT_PAGE * OBJECT_PAGES_MAX).fill(other));
    store.activateObjects();
    await statusLoad([check('', 'critical')]);
    expect(state()).toMatchObject({ objects: [], truncated: true });
  });

  it('without a session nothing is asked', async () => {
    h.session = null;
    store.activateObjects();
    await statusLoad();
    expect(h.fetchObjects).not.toHaveBeenCalled();
  });

  it('after deactivate: no reload, a late answer is dropped; activate loads again', async () => {
    const slow = deferred<MonitorObject[]>();
    h.fetchObjects.mockReturnValueOnce(slow.promise);
    store.activateObjects();
    await statusLoad();
    store.deactivateObjects();
    slow.resolve([obj('a')]);
    await statusLoad();
    expect(h.fetchObjects).toHaveBeenCalledTimes(1);
    expect(state().objects).toEqual([]);
    h.fetchObjects.mockResolvedValueOnce([obj('b')]);
    store.activateObjects();
    await flush();
    expect(h.fetchObjects).toHaveBeenCalledTimes(2);
    expect(state().objects).toEqual([obj('b')]);
  });

  it('a second activate does not subscribe twice', async () => {
    h.fetchObjects.mockResolvedValue([]);
    store.activateObjects();
    store.activateObjects();
    await statusLoad();
    expect(h.fetchObjects).toHaveBeenCalledTimes(1);
  });

  it('reloadObjects asks again for the selected server', async () => {
    h.fetchObjects.mockResolvedValueOnce([obj('a')]).mockResolvedValueOnce([obj('b')]);
    store.activateObjects();
    await statusLoad();
    await store.reloadObjects();
    expect(h.fetchObjects).toHaveBeenLastCalledWith(h.session, 'srv-crit');
    expect(state().objects).toEqual([obj('b')]);
  });

  it('reloadObjects reads the fleet too while one of its tabs is open', async () => {
    const fleet = await import('./monitorFleet');
    const leave = fleet.useFleet();
    h.fetchObjects.mockResolvedValue([obj('a')]);
    await store.reloadObjects();
    expect(h.fetchObjects.mock.calls).toEqual([[h.session]]);
    expect(get(fleet.monitorFleet).objects).toEqual([obj('a')]);
    leave();
    await store.reloadObjects();
    expect(h.fetchObjects).toHaveBeenCalledOnce();
  });
});

describe('choices of the page', () => {
  it('start by state, change in parts, and are never stored', async () => {
    const setItem = vi.spyOn(Storage.prototype, 'setItem');
    try {
      expect(get(store.objectsChoice)).toEqual({ servers: 'state', groups: 'state' });
      store.setObjectsChoice({ servers: 'name' });
      expect(get(store.objectsChoice)).toEqual({ servers: 'name', groups: 'state' });
      store.setObjectsChoice({ groups: 'name' });
      expect(get(store.objectsChoice)).toEqual({ servers: 'name', groups: 'name' });
      expect(setItem).not.toHaveBeenCalled();
      vi.resetModules();
      const fresh = await import('./monitorObjects');
      expect(get(fresh.objectsChoice)).toEqual({ servers: 'state', groups: 'state' });
    } finally {
      setItem.mockRestore();
    }
  });
});
