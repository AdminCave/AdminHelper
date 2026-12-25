// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// arch-monitoring-neu-p2c T4 (R-1886, R-1538): the tab "Objekte" with its frame, over the real
// fleet store and dictionaries and a stubbed API. Pins what a row says, the standard order
// (worst first, hidden ones last and only when asked for), the filters and the search, that they
// hold over a change of the tab, the drawer and its focus, the exception from a row, and what
// the frame says while it loads, on an error and without objects.

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { tick } from 'svelte';
import type { Writable } from 'svelte/store';
import type { MonitorCheck, MonitorObject, MonitorObjectException } from '$lib/api/types';
import { setLanguage } from '$lib/i18n';
import { objectId } from '$lib/models/monitorObjects';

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
import { NO_FILTER, setFleetSort, setObjectsFilter } from '$lib/stores/monitorFleet';
import ObjectsView from './ObjectsView.svelte';

const store = monitoring as unknown as Writable<{
  hasLoaded: boolean;
  checks: Partial<MonitorCheck>[];
  servers: { id: string; name: string; hostname: string }[];
}>;

const NOW = new Date('2026-12-25T12:00:00Z');

function obj(over: Partial<MonitorObject>): MonitorObject {
  return {
    checkId: 'c1',
    checkName: 'Platte',
    serverId: 's1',
    key: over.name ?? 'x',
    kind: 'mount',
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

const MARK: MonitorObjectException = {
  source: 'exception',
  effect: 'no_rating',
  setting: null,
  id: 'e1',
  scopeKind: 'object',
  reason: 'Testgast',
  unstable: false,
} as unknown as MonitorObjectException;

const VAR = obj({
  name: '/var',
  status: 'critical',
  reason: 'Belegung 97 % über 95 %',
  since: '2026-12-25T11:00:00Z',
  badSince: '2026-12-23T12:00:00Z',
});
const SDA = obj({
  name: 'sda',
  checkId: 'c2',
  checkName: 'SMART',
  serverId: 's2',
  kind: 'disk',
  status: 'warning',
  reason: '8 Sektoren ausstehend',
  since: '2026-12-20T12:00:00Z',
  attributes: [{ key: 'model', value: 'ACME Turbo 9000' }],
});
const ROOT = obj({ name: '/' });
const WEB = obj({ name: 'shop.example.org', checkId: 'c3', serverId: null, kind: 'check' });
const GUEST = obj({
  name: 'VM 101',
  checkId: 'c4',
  serverId: 's2',
  kind: 'guest-backup',
  status: 'critical',
  exception: MARK,
});
const ALL = [ROOT, GUEST, SDA, WEB, VAR];

/** The props a stubbed component was last mounted with. */
// eslint-disable-next-line @typescript-eslint/no-explicit-any
const props = (stub: { mock: { calls: any[][] } }) => stub.mock.calls.at(-1)?.[1];

async function show(): Promise<void> {
  render(ObjectsView, { now: NOW });
  await waitFor(() => expect(h.fetchObjects).toHaveBeenCalled());
  await tick();
  await tick();
}

const rows = () => screen.queryAllByRole('row').slice(1);
const names = () => rows().map((r) => r.querySelector('.fleet-open')?.textContent?.trim());
const cells = (r: HTMLElement) =>
  [...r.querySelectorAll('td')].map((c) => c.textContent?.replace(/\s+/g, ' ').trim());
const count = () => screen.getByRole('status').textContent?.trim();
async function choose(label: string, value: string): Promise<void> {
  await fireEvent.change(screen.getByLabelText(label), { target: { value } });
}
const options = (label: string) =>
  [...(screen.getByLabelText(label) as HTMLSelectElement).options].map((o) => o.text.trim());

beforeEach(() => {
  setLanguage('de');
  h.session.isAdmin = true;
  h.fetchObjects.mockResolvedValue(ALL);
  store.set({
    hasLoaded: true,
    checks: [],
    servers: [
      { id: 's1', name: 'web1', hostname: 'web1.example.org' },
      { id: 's2', name: '', hostname: 'pve2' },
    ],
  });
  setObjectsFilter(NO_FILTER);
  setFleetSort('objects', { key: 'state', dir: 'asc' });
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe('the table', () => {
  it('shows the worst first and leaves hidden objects out, but counts them', async () => {
    await show();
    expect(names()).toEqual(['/var', 'sda', '/', 'shop.example.org']);
    expect(count()).toBe('4 von 4');
    expect(screen.getByRole('switch', { name: 'Ausgeblendete zeigen (1)' })).toBeTruthy();
  });

  // The global .field of app.css would stack the filters in capitals and draw a second arrow.
  it('keeps the global field rule away from the filters', async () => {
    await show();
    expect(screen.getByLabelText('Art').closest('.fleet-filters')).not.toBeNull();
    expect(document.querySelector('.field')).toBeNull();
  });

  it('says state, reason, kind, server and since when', async () => {
    await show();
    expect(cells(rows()[0]).slice(0, 5)).toEqual([
      'Kritisch',
      '/var Belegung 97 % über 95 %',
      'Mount',
      'web1',
      'seit 1 h nicht ok seit 2 Tagen',
    ]);
    expect(rows()[0].dataset.status).toBe('critical');
    // A server without a name goes by its host name, a check without one says so.
    expect(cells(rows()[1])[3]).toBe('pve2');
    expect(cells(rows()[3])[3]).toBe('Ohne Server');
  });

  it('closes with the hidden objects once they are asked for, and says why they are', async () => {
    await show();
    await fireEvent.click(screen.getByRole('switch'));
    expect(names()).toEqual(['/var', 'sda', '/', 'shop.example.org', 'VM 101']);
    const last = cells(rows()[4]);
    expect(last[0]).toBe('Ausgeblendet');
    expect(last[1]).toContain('Testgast');
    expect(count()).toBe('5 von 5');
  });

  it('sorts by a head: what just broke first, no server last', async () => {
    await show();
    await fireEvent.click(screen.getByRole('button', { name: 'Seit' }));
    expect(names()[0]).toBe('/var');
    expect(names().at(-1)).toBe('sda');
    await fireEvent.click(screen.getByRole('button', { name: 'Server' }));
    expect(names()).toEqual(['sda', '/', '/var', 'shop.example.org']);
    await fireEvent.click(screen.getByRole('button', { name: 'Server' }));
    expect(names()).toEqual(['/', '/var', 'sda', 'shop.example.org']);
  });

  it('leads to the page of the server', async () => {
    await show();
    await fireEvent.click(within(rows()[1]).getByRole('button', { name: /pve2/ }));
    expect(h.openServerPage).toHaveBeenLastCalledWith('s2');
    await fireEvent.click(within(rows()[3]).getByRole('button', { name: /Ohne Server/ }));
    expect(h.openServerPage).toHaveBeenLastCalledWith('__none');
    expect(h.drawer).not.toHaveBeenCalled();
  });
});

describe('the filters', () => {
  it('offer what the objects have', async () => {
    await show();
    expect(options('Art')).toEqual(['Alle', 'Mount', 'Platte', 'Gast-Backup', 'Check']);
    expect(options('Server')).toEqual(['Alle', 'pve2', 'web1', 'Ohne Server']);
    expect(options('Zustand').slice(0, 3)).toEqual(['Alle', 'Nur Probleme', 'Kritisch']);
  });

  it('narrow by kind, state and server, and back', async () => {
    await show();
    await choose('Art', 'mount');
    expect(names()).toEqual(['/var', '/']);
    expect(count()).toBe('2 von 4');
    await choose('Zustand', 'ok');
    expect(names()).toEqual(['/']);
    await choose('Art', 'all');
    await choose('Zustand', 'all');
    await choose('Server', '__none');
    expect(names()).toEqual(['shop.example.org']);
  });

  it('find the open problems, never a hidden object by its state', async () => {
    setObjectsFilter({ hidden: true });
    await show();
    await choose('Zustand', 'problems');
    expect(names()).toEqual(['/var', 'sda']);
    await choose('Zustand', 'critical');
    expect(names()).toEqual(['/var']);
  });

  it.each([
    ['  VAR ', ['/var']],
    ['sektoren', ['sda']],
    ['turbo 9000', ['sda']],
    ['pve2', ['sda']],
    ['mount', ['/var', '/']],
    ['smart', ['sda']],
  ])('search %j in all that names an object', async (text, found) => {
    await show();
    await fireEvent.input(screen.getByRole('searchbox', { name: 'Objekte suchen' }), {
      target: { value: text },
    });
    expect(names()).toEqual(found);
  });

  it('hold over a change of the tab, and give way together when nothing matches', async () => {
    await show();
    await choose('Server', 's2');
    await fireEvent.input(screen.getByRole('searchbox'), { target: { value: 'nichts' } });
    cleanup();
    await show();
    expect(rows()).toEqual([]);
    expect(screen.getByText('Kein Objekt passt zu Filter und Suche.')).toBeTruthy();
    await fireEvent.click(screen.getByRole('button', { name: 'Filter zurücksetzen' }));
    expect(names()).toHaveLength(4);
    expect((screen.getByRole('searchbox') as HTMLInputElement).value).toBe('');
  });

  it('keep a choice whose last object went in sight', async () => {
    setObjectsFilter({ kind: 'pool', server: 's9' });
    await show();
    expect((screen.getByLabelText('Art') as HTMLSelectElement).value).toBe('pool');
    expect((screen.getByLabelText('Server') as HTMLSelectElement).value).toBe('s9');
    expect(rows()).toEqual([]);
  });
});

describe('a row', () => {
  it('opens the drawer with its server, and closing gives the focus back', async () => {
    store.update((s) => ({
      ...s,
      checks: [{ id: 'c1', moduleId: 'linux', checkType: 'probe' }],
    }));
    await show();
    const button = screen.getByRole('button', { name: '/var' });
    await fireEvent.click(button);
    expect(props(h.drawer)).toMatchObject({ object: VAR, serverName: 'web1', catalogRules: true });
    expect(rows()[0].classList.contains('selected')).toBe(true);
    props(h.drawer).onClose();
    await tick();
    await tick();
    expect(document.activeElement).toBe(button);
    expect(rows()[0].classList.contains('selected')).toBe(false);
    await fireEvent.click(screen.getByRole('button', { name: 'sda' }));
    expect(props(h.drawer)).toMatchObject({ serverName: 'pve2', catalogRules: false });
  });

  it('does not open the drawer again when its object comes back', async () => {
    await show();
    await fireEvent.click(screen.getByRole('button', { name: '/var' }));
    expect(h.drawer).toHaveBeenCalledOnce();
    const load = async (objects: MonitorObject[]) => {
      h.fetchObjects.mockResolvedValue(objects);
      store.update((s) => ({ ...s, checks: [...s.checks] }));
      await waitFor(() => expect(rows()).toHaveLength(objects.length));
    };
    await load([SDA]);
    await load([SDA, VAR]);
    expect(h.drawer).toHaveBeenCalledOnce();
  });

  it('asks for an exception of its object, and the dialog outlives the row', async () => {
    await show();
    await fireEvent.click(screen.getByRole('button', { name: 'Ausnahme hinzufügen: /var' }));
    expect(props(h.dialog)).toMatchObject({ anchor: VAR });
    expect(h.drawer).not.toHaveBeenCalled();
    await choose('Art', 'disk');
    expect(names()).toEqual(['sda']);
    expect(objectId(props(h.dialog).anchor)).toBe(objectId(VAR));
    expect(h.dialog).toHaveBeenCalledOnce();
  });

  it('gives a reader no exception', async () => {
    h.session.isAdmin = false;
    await show();
    expect(screen.queryByRole('button', { name: /Ausnahme/ })).toBeNull();
  });
});

describe('the frame', () => {
  it('says that it loads, then that there is nothing yet', async () => {
    let answer!: (objects: MonitorObject[]) => void;
    h.fetchObjects.mockReturnValue(new Promise((res) => (answer = res)));
    // Another session starts with nothing in memory.
    h.session = { ...h.session };
    render(ObjectsView, { now: NOW });
    expect(document.querySelector('[aria-busy="true"]')?.textContent).toContain('geladen');
    answer([]);
    expect(await screen.findByText(/Es gibt noch keine Objekte/)).toBeTruthy();
  });

  it('compares names with one collator', async () => {
    // One localeCompare per pair blocked the page for seconds at 10 000 objects.
    const compare = vi.spyOn(String.prototype, 'localeCompare');
    await show();
    await fireEvent.click(screen.getByRole('switch'));
    expect(names()).toHaveLength(5);
    expect(compare).not.toHaveBeenCalled();
    compare.mockRestore();
  });

  it('keeps the objects under an error, and asks again', async () => {
    await show();
    h.fetchObjects.mockRejectedValueOnce(new Error('offline'));
    store.update((s) => ({ ...s, checks: [...s.checks] }));
    expect((await screen.findByRole('alert')).textContent).toContain('offline');
    expect(names()).toHaveLength(4);
    await fireEvent.click(screen.getByRole('button', { name: 'Erneut versuchen' }));
    await waitFor(() => expect(screen.queryByRole('alert')).toBeNull());
  });
});
