// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// arch-monitoring-neu-p2c T7 (R-1886): the cross view "Updates", over the real fleet store,
// models and dictionaries. Pins one row per server with the state and the reasons of its objects,
// the four values with the threshold the server sent, a dash for what a source does not report,
// the order by each value, the drawer and the exception of a row, and the view without a row.

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, within } from '@testing-library/svelte';
import { tick } from 'svelte';
import type { Writable } from 'svelte/store';
import type { MonitorObject } from '$lib/api/types';
import { setLanguage } from '$lib/i18n';
import { objectId } from '$lib/models/monitorObjects';

const h = vi.hoisted(() => ({
  fetchObjects: vi.fn(),
  openServerPage: vi.fn(),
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
    openServerPage: h.openServerPage,
  };
});

import { monitoring } from '$lib/stores/monitoring';
import { useFleet } from '$lib/stores/monitorFleet';
import UpdatesCross from './UpdatesCross.svelte';

const store = monitoring as unknown as Writable<{
  hasLoaded: boolean;
  checks: unknown[];
  servers: { id: string; name: string }[];
}>;

const NOW = new Date('2026-12-25T12:00:00Z');

function obj(server: string, kind: string, name: string, over: object = {}): MonitorObject {
  return {
    checkId: `c-${server}`,
    checkName: name,
    serverId: server,
    key: `${server}/${kind}`,
    kind,
    name,
    status: 'ok',
    reason: '',
    since: '2026-12-25T10:00:00Z',
    badSince: null,
    goneAt: null,
    metrics: [],
    attributes: [],
    exception: null,
    ...over,
  } as unknown as MonitorObject;
}

const metric = (key: string, value: number | string, warn: number | null, status: string) => [
  { key, value, unit: null, warn, crit: null, below: false, status },
];

// A Linux server, a Windows server and a Proxmox host.
const LINUX = obj('s1', 'updates', 'Systemupdates', {
  status: 'warning',
  reason: '3 Sicherheitsupdates',
  metrics: metric('security', 3, 1, 'warning'),
});
const REBOOT = obj('s1', 'reboot', 'Neustart', {
  status: 'warning',
  reason: 'Neustart nötig',
  metrics: metric('required', 'yes', null, 'warning'),
});
const WINDOWS = obj('s2', 'check', 'Windows Update');
const PROXMOX = obj('s3', 'check', 'Proxmox-Updates');
const OBJECTS = [WINDOWS, REBOOT, LINUX, PROXMOX, obj('s1', 'clock', 'Uhr')];

const report = (server: string, view: string, values: object) => ({
  id: `c-${server}`,
  serverId: server,
  checkType: 'probe',
  enabled: true,
  config: { sensor: 'host', params: { view } },
  state: {
    status: 'ok',
    details: { sensor: 'host', status: 'ok', ts: NOW.getTime() / 1000, values },
  },
});
const CHECKS = [
  report('s2', 'win_updates', {
    updates_open: 7,
    updates_security: 0,
    reboot_required: false,
    search_age_s: 7200,
  }),
  report('s3', 'pve_updates', { updates: 12 }),
];

const onOpen = vi.fn();
const onAdd = vi.fn();
let leave: () => void;

async function show(objects = OBJECTS, selected: string | null = null): Promise<void> {
  h.fetchObjects.mockResolvedValue(objects);
  store.update((s) => ({ ...s, checks: CHECKS }));
  leave = useFleet();
  await tick();
  await tick();
  await tick();
  render(UpdatesCross, { clock: NOW, selected, onOpen, onAdd, pageSize: 150 });
}

const text = (e: Element | null | undefined) => e?.textContent?.replace(/\s+/g, ' ').trim();
const rows = () => screen.queryAllByRole('row').slice(1);
const servers = () => rows().map((r) => cell(r, 'Server'));
/** What a row says under a column head. */
function cell(r: Element, head: string) {
  const at = screen.getAllByRole('columnheader').findIndex((c) => text(c)?.startsWith(head));
  return text(r.children[at]);
}
const sort = (head: string) => fireEvent.click(screen.getByRole('button', { name: head }));

beforeEach(() => {
  vi.useFakeTimers({ now: NOW, toFake: ['Date'] });
  setLanguage('de');
  h.session = { ...h.session };
  store.set({
    hasLoaded: true,
    checks: [],
    servers: [
      { id: 's1', name: 'web1' },
      { id: 's2', name: 'win1' },
      { id: 's3', name: 'pve1' },
    ],
  });
});

afterEach(() => {
  cleanup();
  leave();
  vi.useRealTimers();
  vi.clearAllMocks();
});

describe('a row', () => {
  it('stands for a server and names the reasons of all its objects', async () => {
    await show();
    expect(rows()).toHaveLength(3);
    const [first] = rows();
    expect(cell(first, 'Server')).toBe('web1');
    expect(cell(first, 'Zustand')).toContain('Warnung');
    expect(text(first)).toContain('3 Sicherheitsupdates · Neustart nötig · seit');
  });

  it('shows the values of each source, and a dash for what it does not report', async () => {
    await show();
    const said = (server: string) => {
      const r = rows().find((e) => cell(e, 'Server') === server)!;
      return [
        'Sicherheitsupdates',
        'Ausstehende Pakete',
        'Neustart nötig',
        'Paketliste geprüft',
      ].map((head) => cell(r, head));
    };
    expect(said('web1')).toEqual(['3 Warnung ab 1', '–', 'ja', '–']);
    expect(said('win1')).toEqual(['0', '7', 'nein', 'vor 2 h']);
    expect(said('pve1')).toEqual(['–', '12', '–', '–']);
  });

  it('opens its worst object, and stays marked while any of its objects is open', async () => {
    await show(OBJECTS, objectId(REBOOT));
    const [first, second] = rows();
    expect(first.classList.contains('selected')).toBe(true);
    expect(second.classList.contains('selected')).toBe(false);
    await fireEvent.click(first.querySelector('.fleet-open')!);
    expect(onOpen.mock.calls[0][0].serverId).toBe('s1');
  });

  it('leads to its server and to an exception', async () => {
    await show();
    const [first] = rows();
    await fireEvent.click(within(first).getByRole('button', { name: 'web1' }));
    expect(h.openServerPage).toHaveBeenLastCalledWith('s1');
    await fireEvent.click(within(first).getByRole('button', { name: /Ausnahme/ }));
    expect(onAdd).toHaveBeenCalledTimes(1);
  });

  it('names its exception instead of a reason, at the end', async () => {
    const exception = { source: 'exception', effect: 'no_rating', id: 'e1', scopeKind: 'object' };
    await show([{ ...LINUX, exception } as unknown as MonitorObject, WINDOWS]);
    expect(servers()).toEqual(['win1', 'web1']);
    expect(text(rows()[1])).not.toContain('seit');
    expect(text(rows()[1])).toContain('Ausnahme');
  });
});

describe('the view', () => {
  it('names the exception of another of its objects, whose value the row shows too', async () => {
    const exception = { source: 'exception', effect: 'no_rating', id: 'e1', scopeKind: 'object' };
    await show([LINUX, { ...REBOOT, exception } as unknown as MonitorObject]);
    expect(cell(rows()[0], 'Zustand')).toBe(
      'Warnung 3 Sicherheitsupdates · seit 2 h Neustart: Ausnahme: prüfen, nicht bewerten',
    );
  });

  it('sorts by a value from its worse end, a server without it last', async () => {
    await show();
    await sort('Sicherheitsupdates');
    expect(servers()).toEqual(['web1', 'win1', 'pve1']);
    await sort('Ausstehende Pakete');
    expect(servers()).toEqual(['pve1', 'win1', 'web1']);
    await sort('Neustart nötig');
    expect(servers()).toEqual(['web1', 'win1', 'pve1']);
    await sort('Paketliste geprüft');
    expect(servers()[0]).toBe('win1');
  });

  it('says that no server reports its updates', async () => {
    await show([obj('s1', 'clock', 'Uhr')]);
    expect(screen.getByText(/Kein Server meldet seine Updates/)).toBeTruthy();
    expect(screen.queryByRole('table')).toBeNull();
  });
});
