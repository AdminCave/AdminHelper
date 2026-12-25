// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// arch-monitoring-neu-p2c T5 and T7 (R-1886, R-1537, R-1538): the tab "Querschnitte", over the real
// fleet store, models and dictionaries and a stubbed API. Pins what a row says (the state with
// its reason first, then the values with their threshold), that the choice of the view and the
// order of each one hold over a change of the tab, the pages, the drawer, the exception from a
// row (none for a pool), and what a view without rows says.

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { tick } from 'svelte';
import type { Writable } from 'svelte/store';
import type { MonitorCheck, MonitorObject } from '$lib/api/types';
import { setLanguage } from '$lib/i18n';

const h = vi.hoisted(() => ({
  fetchObjects: vi.fn(),
  openServerPage: vi.fn(),
  drawer: vi.fn(),
  dialog: vi.fn(),
  session: { serverUrl: 'https://monitor.example.org', username: 'admin', isAdmin: true },
}));

vi.mock('$lib/api/monitoring', () => ({ monitoringApi: { fetchObjects: h.fetchObjects } }));
vi.mock('$lib/stores/session', () => ({ currentSession: () => h.session }));
vi.mock('$lib/stores/statusBar', () => ({ showStatus: vi.fn(), reportError: vi.fn() }));
vi.mock('$lib/stores/monitoring', async () => {
  const { derived, writable } = await import('svelte/store');
  const monitoring = writable({ hasLoaded: true, checks: [], servers: [] });
  return {
    monitoring,
    monitoringChecks: derived(monitoring, (s) => s.checks),
    monitoringServers: derived(monitoring, (s) => s.servers),
    selectedServerId: writable(null),
    checkEditor: writable({ open: false, target: null, serverId: null }),
    closeCheckEditor: vi.fn(),
    loadMonitoring: vi.fn(),
    openCheckEditor: vi.fn(),
    openServerPage: h.openServerPage,
    setTab: vi.fn(),
  };
});
vi.mock('../objects/ObjectDrawer.svelte', () => ({ default: h.drawer }));
vi.mock('../ExceptionDialog.svelte', () => ({ default: h.dialog }));
vi.mock('../MonitorCheckModal.svelte', () => ({ default: vi.fn() }));

import { monitoring } from '$lib/stores/monitoring';
import CrossView from './CrossView.svelte';

const store = monitoring as unknown as Writable<{
  hasLoaded: boolean;
  checks: unknown[];
  servers: { id: string; name: string }[];
}>;

const NOW = new Date('2026-12-25T12:00:00Z');

function obj(over: Partial<MonitorObject>): MonitorObject {
  return {
    checkId: 'c1',
    checkName: 'SMART',
    serverId: 's1',
    key: over.name ?? 'x',
    kind: 'disk',
    name: 'x',
    status: 'ok',
    reason: 'in Ordnung',
    since: '2026-12-25T10:00:00Z',
    badSince: null,
    goneAt: null,
    metrics: [],
    attributes: [],
    exception: null,
    ...over,
  } as unknown as MonitorObject;
}

const SDA = obj({
  name: '/dev/sda',
  metrics: [
    { key: 'temp', value: 41, unit: '°C', warn: 55, crit: 60, status: 'ok' },
    { key: 'realloc', value: 0, warn: 1, crit: 10, status: 'ok' },
    { key: 'pending', value: 0, warn: 1, crit: 10, status: 'ok' },
    { key: 'hours', value: 1000, unit: 'h', warn: null, crit: null, status: null },
  ] as MonitorObject['metrics'],
});
const SDB = obj({
  name: '/dev/sdb',
  serverId: 's2',
  status: 'warning',
  reason: '8 Sektoren ausstehend',
  since: '2026-12-22T12:00:00Z',
  metrics: [
    { key: 'temp', value: 36, unit: '°C', warn: 55, crit: 60, status: 'ok' },
    { key: 'realloc', value: 0, warn: 1, crit: 10, status: 'ok' },
    { key: 'pending', value: 8, warn: 1, crit: 10, status: 'warning' },
  ] as MonitorObject['metrics'],
});
const NVME = obj({
  name: '/dev/nvme0',
  exception: {
    source: 'exception',
    effect: 'no_rating',
    id: 'e1',
    scopeKind: 'object',
    reason: 'Testplatte',
  } as MonitorObject['exception'],
});
const TANK = obj({
  name: 'tank',
  kind: 'pool',
  attributes: [{ key: 'health', value: 'ONLINE' }] as MonitorObject['attributes'],
});
const VAR = obj({ name: '/var', kind: 'mount' });
const ALL = [SDA, NVME, SDB, TANK, VAR];

/** The props a stubbed component was last mounted with. */
// eslint-disable-next-line @typescript-eslint/no-explicit-any
const props = (stub: { mock: { calls: any[][] } }) => stub.mock.calls.at(-1)?.[1];

async function show(): Promise<void> {
  render(CrossView, { now: NOW });
  await waitFor(() => expect(h.fetchObjects).toHaveBeenCalled());
  await tick();
  await tick();
}

const rows = () => screen.queryAllByRole('row').slice(1);
const names = () => rows().map((r) => r.querySelector('.fleet-open')?.textContent?.trim());
const cells = (r: HTMLElement) =>
  [...r.querySelectorAll('td')].map((c) => c.textContent?.replace(/\s+/g, ' ').trim());
const heads = () => screen.getAllByRole('columnheader').map((c) => c.textContent?.trim());
const view = (name: string) => fireEvent.click(screen.getByRole('radio', { name }));

beforeEach(() => {
  setLanguage('de');
  // Another session: no test starts with the choices of the last one.
  h.session = { ...h.session, isAdmin: true };
  h.fetchObjects.mockResolvedValue(ALL);
  store.set({
    hasLoaded: true,
    checks: [],
    servers: [
      { id: 's1', name: 'web1' },
      { id: 's2', name: 'pve2' },
    ],
  });
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe('a row', () => {
  it('starts with the state, its reason and since when, then the values and thresholds', async () => {
    await show();
    expect(heads()).toEqual([
      'Zustand',
      'Objekt',
      'Server',
      'Temperatur',
      'Defekte Sektoren',
      'Verschleiß',
      'Laufzeit',
      'Aktionen',
    ]);
    expect(names()).toEqual(['/dev/sdb', '/dev/sda', '/dev/nvme0']);
    const [state, name, server, temp, sectors, wear, hours] = cells(rows()[0]);
    expect(state).toBe('Warnung 8 Sektoren ausstehend · seit 3 Tagen');
    expect(name).toBe('/dev/sdb');
    expect(server).toBe('pve2');
    expect(temp).toMatch(/^36 °C.*55/);
    // Only the count above zero, by its name and with its status.
    expect(sectors).toMatch(/ausstehend.* 8/i);
    expect(sectors).not.toMatch(/ 0\b/);
    expect(within(rows()[0]).getByRole('img', { name: 'Warnung' })).toBeTruthy();
    expect(wear).toBe('–');
    expect(hours).toBe('–');
    expect(cells(rows()[1])[4]).toBe('0');
  });

  it('names the exception of a hidden object instead of its reason, at the end', async () => {
    await show();
    const last = rows()[2];
    expect(last.dataset.status).toBe('hidden');
    expect(cells(last)[0]).toContain('Testplatte');
    expect(cells(last)[0]).not.toContain('in Ordnung');
  });

  it('opens the drawer, and the exception is one click away', async () => {
    await show();
    await fireEvent.click(screen.getByRole('button', { name: '/dev/sdb' }));
    expect(props(h.drawer)).toMatchObject({ object: SDB, serverName: 'pve2' });
    cleanup();
    await show();
    await fireEvent.click(within(rows()[0]).getByRole('button', { name: /Ausnahme/ }));
    expect(h.dialog).toHaveBeenCalled();
  });

  it('leads to the page of the server', async () => {
    await show();
    await fireEvent.click(within(rows()[0]).getByRole('button', { name: /pve2/ }));
    expect(h.openServerPage).toHaveBeenLastCalledWith('s2');
  });

  it('shows the forecast of the mount from the checks', async () => {
    store.update((s) => ({
      ...s,
      checks: [
        {
          serverId: 's1',
          checkType: 'disk_forecast',
          state: { details: { mounts: [{ mount: '/var', hours_left: 72 }] } },
        },
      ] as unknown as MonitorCheck[],
    }));
    await show();
    await view('Mounts');
    expect(cells(rows()[0])[6]).toBe('noch ~3 Tage bis voll');
  });

  it('shows of a certificate its date and the time left, and sorts by it', async () => {
    const DAY = 86_400;
    const at = NOW.getTime() / 1000;
    const https = (id: string, cert: object | undefined) => ({
      id,
      serverId: 's1',
      checkType: 'http',
      enabled: true,
      config: { url: `https://${id}.example/` },
      state: { status: 'ok', details: { cert } },
    });
    const store4 = {
      id: 'store',
      serverId: 's1',
      checkType: 'probe',
      enabled: true,
      config: { sensor: 'host', fields: ['certs', 'min_days_left'], params: {} },
      state: {
        details: { sensor: 'host', ts: at - 60, values: { certs: 4, min_days_left: 12 } },
      },
    };
    // Whole days, reported 20 hours ago: 0 is a certificate that is still good.
    const store0 = {
      ...store4,
      id: 'today',
      state: {
        details: { sensor: 'host', ts: at - 72_000, values: { certs: 1, min_days_left: 0 } },
      },
    };
    store.update((s) => ({
      ...s,
      checks: [
        https('late', { not_after: at + 40 * DAY, issuer: 'R11' }),
        https('soon', { not_after: at + 5 * DAY, issuer: 'R11' }),
        store4,
        store0,
      ] as unknown as MonitorCheck[],
    }));
    const row = (id: string) => obj({ kind: 'check', key: id, checkId: id, name: id });
    h.fetchObjects.mockResolvedValue([
      row('late'),
      row('store'),
      row('today'),
      row('soon'),
      row('ping'),
      SDA,
    ]);
    await show();
    await view('Zertifikate');
    await fireEvent.click(screen.getByRole('button', { name: 'Ablauf' }));
    expect(names()).toEqual(['today', 'soon', 'store', 'late']);
    const said = (name: string) => cells(rows()[names().indexOf(name)]).slice(3, 6);
    expect(said('late')).toEqual([
      'https://late.example/',
      'R11',
      expect.stringMatching(/^03\.02\.2027 .*40 Tage/),
    ]);
    // A check over several certificates reports days, no date.
    expect(said('store')).toEqual(['Zertifikate: 4', '–', expect.stringMatching(/^\D*12 Tage/)]);
    expect(said('today')[2]).toBe('Läuft in weniger als einem Tag ab');
  });
});

describe('the views', () => {
  it('sort by a value from its worse end, unmeasured ones last', async () => {
    await show();
    await fireEvent.click(screen.getByRole('button', { name: 'Temperatur' }));
    expect(names()).toEqual(['/dev/sda', '/dev/sdb', '/dev/nvme0']);
    await fireEvent.click(screen.getByRole('button', { name: 'Laufzeit' }));
    expect(names()).toEqual(['/dev/sda', '/dev/sdb', '/dev/nvme0']);
  });

  it('keep the choice and the order of each over a change of the tab', async () => {
    await show();
    await fireEvent.click(screen.getByRole('button', { name: 'Objekt' }));
    await view('Pools');
    expect(names()).toEqual(['tank']);
    // A pool has no exception of its own, and its order is not that of the disks.
    expect(heads()).toEqual(['Zustand', 'Objekt', 'Server', 'Belegt', 'Fehler', 'Pool-Zustand']);
    expect(screen.getAllByRole('columnheader')[0].getAttribute('aria-sort')).toBe('ascending');
    cleanup();
    await show();
    expect(screen.getByRole('radio', { name: 'Pools' }).getAttribute('aria-checked')).toBe('true');
    await view('Platten');
    expect(screen.getAllByRole('columnheader')[1].getAttribute('aria-sort')).toBe('ascending');
  });

  it('give the updates a table of their own, one row per server', async () => {
    const updates = (key: string, over: Partial<MonitorObject> = {}) =>
      obj({ kind: 'updates', key, name: key, ...over });
    h.fetchObjects.mockResolvedValue([
      updates('u1'),
      updates('u2', { serverId: 's2' }),
      obj({ kind: 'reboot', key: 'r1', name: 'r1' }),
    ]);
    await show();
    await view('Updates');
    expect(heads().slice(3, 7)).toEqual([
      'Sicherheitsupdates',
      'Ausstehende Pakete',
      'Neustart nötig',
      'Paketliste geprüft',
    ]);
    expect(rows()).toHaveLength(2);
    await fireEvent.click(rows()[0].querySelector('.fleet-open')!);
    expect(props(h.drawer).object.serverId).toBe('s1');
  });

  it('draw 150 rows at a time', async () => {
    h.fetchObjects.mockResolvedValue(
      Array.from({ length: 160 }, (_, i) => obj({ name: `/dev/sd${i}` })),
    );
    await show();
    expect(rows()).toHaveLength(150);
    await fireEvent.click(screen.getByRole('button', { name: '10 weitere anzeigen' }));
    expect(rows()).toHaveLength(160);
  });

  it('say what they list, and that there is nothing', async () => {
    await show();
    await view('Dienste');
    expect(screen.getByText(/Dienste, die nicht laufen/)).toBeTruthy();
    expect(screen.getByText(/keiner hat eine Ausnahme/)).toBeTruthy();
    expect(screen.queryByRole('table')).toBeNull();
  });
});
