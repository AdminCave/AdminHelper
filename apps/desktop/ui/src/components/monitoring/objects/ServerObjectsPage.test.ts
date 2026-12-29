// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// arch-monitoring-neu-p2 T10 (R-1560): the new server page. Pins that it loads the objects of
// the selected server while it is mounted, says who the server is and what is watched, shows
// the vital objects as tiles and the open problems, and offers the load error with a retry; the
// stores are replaced, so the page is seen with exactly the state a load leaves behind.
// T11: a row or a tile opens the drawer of its object, which asks for catalog rules only for a
// module's probe check, and closing it gives the focus back to what opened it.
// kern-monitoring-59 T6 (R-1919, R-1920): the page offers the server's new findings to adopt,
// scans now and checks everything now.
// kern-monitoring-59 T7 (R-1923): the head offers maintenance and a new check as the old page
// does, shows the agent's heartbeat, and the page shows what the checks of the server cost.
// arch-monitoring-neu-p2c T11 (R-1886): the history of the server loads only once its card is
// open and not again with a poll; the list of all services opens in a dialog that closes before
// the jump to the journal; a check that stands beside its objects counts like one of them.
// arch-monitoring-neu-p2c T12 (R-1544): the head leads to the connections of an inventory server.

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { tick } from 'svelte';
import { setLanguage } from '$lib/i18n';
import type {
  MonitorCheck,
  MonitorDiscovery,
  MonitorException,
  MonitorFinding,
  MonitorObject,
  Server,
} from '$lib/api/types';
import type { Writable } from 'svelte/store';
import {
  monitorObjects,
  objectsChoice,
  type MonitorObjectsState,
  type ObjectsChoice,
} from '$lib/stores/monitorObjects';
import {
  checkEditor,
  monitoring,
  monitoringDiscovery,
  monitoringFindings,
  monitoringFindingsError,
  monitoringServers,
} from '$lib/stores/monitoring';
import ServerObjectsPage from './ServerObjectsPage.svelte';

const mocks = vi.hoisted(() => ({
  activate: vi.fn(),
  deactivate: vi.fn(),
  reload: vi.fn(() => Promise.resolve()),
  history: vi.fn(() => Promise.resolve([])),
  scan: vi.fn(() => Promise.resolve(true)),
  checkAll: vi.fn(() => Promise.resolve(true)),
  adopt: vi.fn(() => Promise.resolve(null)),
  adoptAll: vi.fn(() => Promise.resolve(null)),
  dismiss: vi.fn(() => Promise.resolve(true)),
  openEditor: vi.fn(),
  toggle: vi.fn(() => Promise.resolve()),
  run: vi.fn(() => Promise.resolve(true)),
  costs: vi.fn(),
  heartbeat: vi.fn(),
  maintenance: vi.fn(),
  checkModal: vi.fn(),
  services: vi.fn(),
  connect: vi.fn(),
  serverHistory: vi.fn((..._args: unknown[]) => new Promise(() => {})),
  exceptions: vi.fn((): Promise<MonitorException[]> => Promise.resolve([])),
  session: { serverUrl: 'https://monitor.example.org', username: 'a', isAdmin: true },
  rules: vi.fn(() =>
    Promise.resolve({
      checkId: 'c1',
      frozen: false,
      catalog: [],
      overrides: {},
      effective: [],
      conflicts: [],
    }),
  ),
}));

vi.mock('$lib/stores/monitorObjects', async () => {
  const { writable } = await import('svelte/store');
  const state = writable<MonitorObjectsState>({
    serverId: null,
    objects: [],
    loading: false,
    loaded: false,
    truncated: false,
    error: null,
  });
  const choice = writable<ObjectsChoice>({ servers: 'state', groups: 'state' });
  return {
    monitorObjects: state,
    objectsChoice: choice,
    setObjectsChoice: (patch: Partial<ObjectsChoice>) => choice.update((c) => ({ ...c, ...patch })),
    activateObjects: mocks.activate,
    deactivateObjects: mocks.deactivate,
    reloadObjects: mocks.reload,
  };
});

vi.mock('$lib/stores/monitoring', async () => {
  const { writable } = await import('svelte/store');
  return {
    monitoringServers: writable<Server[]>([]),
    monitoring: writable<{ checks: MonitorCheck[] }>({ checks: [] }),
    monitoringFindings: writable<MonitorFinding[]>([]),
    monitoringFindingsError: writable<string | null>(null),
    monitoringDiscovery: writable<Record<string, MonitorDiscovery>>({}),
    monitoringCatalog: writable(null),
    requestScan: mocks.scan,
    checkAll: mocks.checkAll,
    adoptFinding: mocks.adopt,
    adoptAllFindings: mocks.adoptAll,
    dismissFinding: mocks.dismiss,
    checkEditor: writable({ open: false, target: null, serverId: '' }),
    openCheckEditor: mocks.openEditor,
    toggleCheck: mocks.toggle,
    runCheck: mocks.run,
    closeCheckEditor: vi.fn(),
    loadMonitoring: vi.fn(),
    loadMaintenanceWindows: vi.fn(),
  };
});
// The drawer's chart -> uPlot, whose module init needs matchMedia.
vi.mock('../section/ExpandChart.svelte', () => ({ default: vi.fn() }));
// The old page's parts, each with its own loads: seen here only by the props they get.
vi.mock('../card/MonCosts.svelte', () => ({ default: mocks.costs }));
vi.mock('../MonHeartbeatBar.svelte', () => ({ default: mocks.heartbeat }));
vi.mock('../MaintenanceModal.svelte', () => ({ default: mocks.maintenance }));
vi.mock('../MonitorCheckModal.svelte', () => ({ default: mocks.checkModal }));
vi.mock('../section/ServiceList.svelte', () => ({ default: mocks.services }));
vi.mock('./ServerConnect.svelte', () => ({ default: mocks.connect }));
// The history's chart -> uPlot; the panel itself is real, so its loads can be counted.
vi.mock('../charts/TimeChart.svelte', () => ({ default: vi.fn() }));

/** The props of the last mount of a mocked part. */
function propsOf(part: ReturnType<typeof vi.fn>): Record<string, unknown> {
  const calls = part.mock.calls;
  return (calls[calls.length - 1]?.[1] ?? {}) as Record<string, unknown>;
}

vi.mock('$lib/api/monitoring', () => ({
  monitoringApi: {
    fetchObjectHistory: mocks.history,
    fetchCheckRules: mocks.rules,
    fetchServerHistory: mocks.serverHistory,
    fetchExceptions: mocks.exceptions,
  },
}));
vi.mock('$lib/stores/session', async () => {
  const { writable } = await import('svelte/store');
  const session = mocks.session;
  return { currentSession: () => session, sessionStore: writable({ session, settings: {} }) };
});

// The mocks above are writables; the page only reads them.
const state = monitorObjects as unknown as Writable<MonitorObjectsState>;
const choice = objectsChoice as unknown as Writable<ObjectsChoice>;
const servers = monitoringServers as unknown as Writable<Server[]>;
const checks = monitoring as unknown as Writable<{ checks: MonitorCheck[] }>;
const findings = monitoringFindings as unknown as Writable<MonitorFinding[]>;
const findingsError = monitoringFindingsError as unknown as Writable<string | null>;
const discovery = monitoringDiscovery as unknown as Writable<Record<string, MonitorDiscovery>>;

function finding(id: string, serverId: string): MonitorFinding {
  return {
    id,
    serverId,
    moduleId: 'nextcloud',
    moduleName: 'Nextcloud',
    instanceKey: 'nextcloud@/var/www',
    kind: 'new',
    status: 'open',
    summary: {},
    catalogVersion: '1',
    firstSeen: '2026-11-30T11:00:00Z',
    lastSeen: '2026-11-30T11:00:00Z',
    decidedAt: null,
    silentChecks: [],
    droppedChecks: [],
  };
}

function scanState(scanRequestedAt: string | null): void {
  discovery.set({
    s1: {
      serverId: 's1',
      scannedAt: '2026-11-30T11:00:00Z',
      nextScanAt: null,
      scanRequestedAt,
      inventory: {},
      credentials: [],
    },
  });
}

const NOW = new Date('2026-11-30T12:00:00Z');

function obj(key: string, kind: string, over: Partial<MonitorObject> = {}): MonitorObject {
  return {
    checkId: 'c1',
    checkName: 'Agent',
    serverId: 's1',
    key,
    kind,
    name: key.split(':').pop() ?? key,
    status: 'ok',
    reason: 'OK',
    since: '2026-11-30T10:00:00Z',
    badSince: null,
    stable: true,
    goneAt: null,
    lastCheck: '2026-11-30T11:59:00Z',
    exception: null,
    metrics: [],
    attributes: [],
    pattern: null,
    ...over,
  };
}

const NO_RATING = {
  source: 'exception' as const,
  effect: 'no_rating' as const,
  setting: null,
  id: 'e1',
  scopeKind: 'object' as const,
  reason: null,
  unstable: false,
};

const OBJECTS = [
  obj('reboot', 'reboot'),
  obj('cpu', 'cpu', {
    status: 'warning',
    reason: 'Last 6,2 über 5',
    metrics: [
      { key: 'load', value: 6.2, unit: null, warn: 5, crit: 8, below: false, status: 'warning' },
    ],
  }),
  obj('memory', 'memory', {
    exception: NO_RATING,
    metrics: [
      { key: 'used', value: 92, unit: '%', warn: 85, crit: 95, below: false, status: null },
    ],
  }),
  obj('mount:/srv', 'mount', { status: 'critical', reason: '97 % belegt' }),
  obj('mount:/', 'mount', { status: 'warning', exception: { ...NO_RATING, id: 'e2' } }),
  obj('service:sshd', 'service'),
  obj('sensor:fan1', 'sensor', { status: 'not_collected', reason: 'Kein Wert' }),
];

function loaded(objects: MonitorObject[], over: Partial<MonitorObjectsState> = {}): void {
  state.set({
    serverId: 's1',
    objects,
    loading: false,
    loaded: true,
    truncated: false,
    error: null,
    ...over,
  });
}

beforeEach(() => {
  setLanguage('de');
  mocks.activate.mockClear();
  mocks.deactivate.mockClear();
  mocks.reload.mockClear();
  mocks.history.mockClear();
  mocks.rules.mockClear();
  for (const m of [
    mocks.scan,
    mocks.checkAll,
    mocks.adopt,
    mocks.adoptAll,
    mocks.dismiss,
    mocks.openEditor,
    mocks.toggle,
    mocks.run,
    mocks.costs,
    mocks.heartbeat,
    mocks.maintenance,
    mocks.checkModal,
    mocks.services,
    mocks.connect,
    mocks.serverHistory,
  ]) {
    m.mockClear();
  }
  mocks.exceptions.mockReset().mockResolvedValue([]);
  mocks.session.isAdmin = true;
  findings.set([]);
  findingsError.set(null);
  discovery.set({});
  checks.set({ checks: [] });
  servers.set([
    {
      id: 's1',
      name: 'web-01',
      hostname: 'web-01.example.org',
      osType: 'linux',
    } as Server,
  ]);
  choice.set({ servers: 'state', groups: 'state' });
  state.set({
    serverId: 's1',
    objects: [],
    loading: true,
    loaded: false,
    truncated: false,
    error: null,
  });
});
afterEach(cleanup);

describe('ServerObjectsPage', () => {
  it('warns that objects are missing when the load ran into the page cap', () => {
    loaded([obj('mount:/', 'mount')], { truncated: true });
    render(ServerObjectsPage, { now: NOW });
    expect(screen.getByText(/mehr Objekte, als die Liste lädt/)).toBeTruthy();
  });

  it('says nothing of a cap when the load was complete', () => {
    loaded([obj('mount:/', 'mount')]);
    render(ServerObjectsPage, { now: NOW });
    expect(screen.queryByText(/mehr Objekte, als die Liste lädt/)).toBeNull();
  });

  it('loads the objects while it is mounted', () => {
    const { unmount } = render(ServerObjectsPage, { now: NOW });
    expect(mocks.activate).toHaveBeenCalledTimes(1);
    expect(mocks.deactivate).not.toHaveBeenCalled();
    unmount();
    expect(mocks.deactivate).toHaveBeenCalledTimes(1);
  });

  it('holds the place of the objects while the first load runs', () => {
    const { container } = render(ServerObjectsPage, { now: NOW });
    expect(container.querySelector('[aria-busy="true"]')?.textContent).toContain(
      'Objekte werden geladen',
    );
    expect(container.querySelector('.groups')).toBeNull();
    expect(screen.getByRole('heading', { level: 2 }).textContent).toBe('web-01');
  });

  it('says who the server is and what is watched', () => {
    loaded(OBJECTS);
    const { container } = render(ServerObjectsPage, { now: NOW });
    expect(screen.getByRole('heading', { level: 2 }).textContent).toBe('web-01');
    expect(container.querySelector('.identity')?.textContent).toBe('web-01.example.org · Linux');
    expect(container.querySelector('.head')?.getAttribute('data-worst')).toBe('critical');
    expect(screen.getByTestId('coverage').textContent?.trim()).toBe(
      '4 überwacht · 2 ausgeblendet · 1 nicht erhoben',
    );
    expect(container.querySelector('.head .status-bar')?.getAttribute('aria-label')).toBe(
      '1 Kritisch, 1 Warnung, 1 Nicht erhoben, 2 OK, 2 ausgeblendet',
    );
  });

  it('says why the server does not alert', async () => {
    const held = () => document.querySelector('.head .held')?.textContent;
    const pair = (a: MonitorCheck['mutedReason'], b: MonitorCheck['mutedReason']) =>
      checks.set({
        checks: [
          { id: 'c1', serverId: 's1', name: 'Agent', checkType: 'agent_resources', mutedReason: a },
          { id: 'c2', serverId: 's1', name: 'Port 443', checkType: 'tcp', mutedReason: b },
          { id: 'c3', serverId: 's2', name: 'DNS', checkType: 'tcp', mutedReason: 'host down' },
        ] as MonitorCheck[],
      });
    pair(null, null);
    loaded(OBJECTS);
    render(ServerObjectsPage, { now: NOW });
    expect(held()).toBeUndefined();
    pair('host down', null);
    await waitFor(() => expect(held()).toBe('Host down — Meldungen unterdrückt'));
    pair('maintenance window', 'maintenance window');
    await waitFor(() => expect(held()).toBe('Wartungsfenster — Meldungen unterdrückt'));
    // One silent check among others is said by the drawer of its objects.
    pair('silent check', null);
    await waitFor(() => expect(held()).toBeUndefined());
  });

  it('names the server by its host name without a name, and leaves the host out then', () => {
    servers.set([{ id: 's1', name: '', hostname: 'db.example.org', osType: null } as Server]);
    loaded(OBJECTS);
    const { container } = render(ServerObjectsPage, { now: NOW });
    expect(screen.getByRole('heading', { level: 2 }).textContent).toBe('db.example.org');
    expect(container.querySelector('.identity')).toBeNull();
  });

  it('shows in a tile the metric that made the object bad', () => {
    const metric = { unit: '%', warn: 80, crit: 95, below: false };
    loaded([
      obj('cpu', 'cpu', {
        status: 'warning',
        metrics: [
          { ...metric, key: 'usage', value: 16, status: 'ok' },
          { ...metric, key: 'load', value: 6.2, unit: null, warn: 5, crit: 8, status: 'warning' },
        ],
      }),
    ]);
    const { container } = render(ServerObjectsPage, { now: NOW });
    expect(container.querySelector('.vital .v-label')?.textContent).toBe('Last');
    expect(container.querySelector('.vital .v-value')?.textContent).toBe('6,2');
  });

  it('shows the vital objects as tiles in a fixed order, without hidden ones', () => {
    loaded(OBJECTS);
    const { container } = render(ServerObjectsPage, { now: NOW });
    const tiles = [...container.querySelectorAll<HTMLElement>('.vital')];
    expect(tiles.map((v) => v.dataset.vital)).toEqual(['cpu', 'reboot']);
    expect(tiles[0].dataset.status).toBe('warning');
    expect(tiles[0].querySelector('.v-value')?.textContent).toBe('6,2');
    expect(tiles[0].querySelector('.v-label')?.textContent).toBe('Last');
    expect(tiles[0].querySelector('.v-reason')?.textContent).toBe('Last 6,2 über 5');
    // Without a metric the tile says the state.
    expect(tiles[1].querySelector('.v-value')?.textContent).toBe('OK');
  });

  it('lists the open problems, worst first, and says so when there are none', () => {
    loaded(OBJECTS);
    const { container } = render(ServerObjectsPage, { now: NOW });
    const problems = container.querySelector('.list-box') as HTMLElement;
    expect([...problems.querySelectorAll<HTMLElement>('.row')].map((r) => r.dataset.key)).toEqual([
      'mount:/srv',
      'cpu',
    ]);
    cleanup();
    loaded([obj('cpu', 'cpu'), obj('service:sshd', 'service')]);
    const again = render(ServerObjectsPage, { now: NOW });
    expect(again.container.querySelector('.list-box')).toBeNull();
    expect(again.container.querySelector('.none')?.textContent).toBe('Keine offenen Probleme.');
  });

  it('says when a server has no objects yet', () => {
    loaded([]);
    const { container } = render(ServerObjectsPage, { now: NOW });
    expect(container.querySelector('.empty-state')?.textContent).toContain(
      'Für diesen Server gibt es noch keine Objekte.',
    );
    expect(container.querySelector('.coverage')).toBeNull();
    expect(container.querySelector('.groups')).toBeNull();
  });

  it('offers a retry when the objects could not be loaded', async () => {
    loaded([], { error: 'HTTP 502' });
    render(ServerObjectsPage, { now: NOW });
    const alert = screen.getByRole('alert');
    expect(alert.textContent).toContain('Objekte konnten nicht geladen werden: HTTP 502');
    await fireEvent.click(screen.getByRole('button', { name: 'Erneut versuchen' }));
    expect(mocks.reload).toHaveBeenCalledTimes(1);
  });

  it('keeps the list and its open groups through a failed reload (R-1930)', async () => {
    loaded(OBJECTS);
    const { container } = render(ServerObjectsPage, { now: NOW });
    const mount = () =>
      container.querySelector<HTMLDetailsElement>('details.group[data-kind="mount"]');
    mount()!.open = true;
    await fireEvent(mount()!, new Event('toggle'));
    loaded(OBJECTS, { error: 'HTTP 502' });
    await tick();
    expect(screen.getByRole('alert').textContent).toContain('HTTP 502');
    expect(mount()?.open).toBe(true);
    loaded(OBJECTS);
    await tick();
    expect(screen.queryByRole('alert')).toBeNull();
    expect(mount()?.open).toBe(true);
  });

  it('orders the groups as chosen and keeps the choice', async () => {
    loaded(OBJECTS);
    const { container } = render(ServerObjectsPage, { now: NOW });
    const kinds = () =>
      [...container.querySelectorAll<HTMLElement>('details.group')].map((g) => g.dataset.kind);
    expect(kinds()).toEqual(['mount', 'cpu', 'sensor', 'memory', 'reboot', 'service']);
    const order = screen.getByRole('radiogroup', { name: 'Reihenfolge der Gruppen' });
    await fireEvent.click(order.querySelectorAll('button')[1]);
    let current: ObjectsChoice | undefined;
    choice.subscribe((c) => (current = c))();
    expect(current?.groups).toBe('name');
    // Arbeitsspeicher, CPU, Dienst, Mount, Neustart, Sensor
    expect(kinds()).toEqual(['memory', 'cpu', 'service', 'mount', 'reboot', 'sensor']);
  });

  it('keeps the list, the open groups and the selection through a poll that brings equal objects (R-2084)', async () => {
    loaded(OBJECTS);
    const { container } = render(ServerObjectsPage, { now: NOW });
    const group = (kind: string) =>
      container.querySelector<HTMLDetailsElement>(`details.group[data-kind="${kind}"]`);
    group('mount')!.open = true;
    await fireEvent(group('mount')!, new Event('toggle'));
    await fireEvent.click(
      container.querySelector('.list-box .row[data-key="mount:/srv"]') as HTMLElement,
    );
    const kinds = () =>
      [...container.querySelectorAll<HTMLElement>('details.group')].map((g) => g.dataset.kind);
    const before = kinds();
    const rows = container.querySelectorAll('.list-box .row').length;
    expect(rows).toBeGreaterThan(0);

    // Every poll hands over new objects: the same content in new copies.
    for (let poll = 0; poll < 3; poll++) {
      loaded(OBJECTS.map((o) => ({ ...o, metrics: [...o.metrics] })));
      await tick();
    }

    expect(kinds()).toEqual(before);
    expect(group('mount')?.open).toBe(true);
    expect(group('cpu')?.open).toBe(false);
    expect(container.querySelectorAll('.list-box .row')).toHaveLength(rows);
    const row = container.querySelector('.list-box .row[data-key="mount:/srv"]');
    expect(row?.classList.contains('selected')).toBe(true);
    expect(screen.getAllByRole('dialog').length).toBeGreaterThan(0);
  });

  it('opens and closes every group with one switch', async () => {
    loaded(OBJECTS);
    const { container } = render(ServerObjectsPage, { now: NOW });
    const toggle = screen.getByRole('button', { name: 'Alle aufklappen' });
    expect(toggle.getAttribute('aria-pressed')).toBe('false');
    await fireEvent.click(toggle);
    expect(toggle.getAttribute('aria-pressed')).toBe('true');
    expect(toggle.textContent).toBe('Alle zuklappen');
    const groups = [...container.querySelectorAll<HTMLDetailsElement>('details.group')];
    expect(groups.every((g) => g.open)).toBe(true);
    expect(container.querySelectorAll('.groups .row')).toHaveLength(OBJECTS.length);
    await fireEvent.click(toggle);
    await waitFor(() => expect(container.querySelectorAll('.groups .row')).toHaveLength(0));
  });

  it('marks the object a row or a tile opens', async () => {
    loaded(OBJECTS);
    const { container } = render(ServerObjectsPage, { now: NOW });
    await fireEvent.click(
      container.querySelector('.list-box .row[data-key="mount:/srv"]') as HTMLElement,
    );
    expect(
      container
        .querySelector('.list-box .row[data-key="mount:/srv"]')
        ?.classList.contains('selected'),
    ).toBe(true);
    const cpu = container.querySelector<HTMLElement>('.vital[data-vital="cpu"]') as HTMLElement;
    await fireEvent.click(cpu);
    expect(cpu.classList.contains('selected')).toBe(true);
    expect(
      container
        .querySelector('.list-box .row[data-key="mount:/srv"]')
        ?.classList.contains('selected'),
    ).toBe(false);
  });

  it('opens the drawer of a row and gives the focus back to the row on Escape', async () => {
    loaded(OBJECTS);
    const { container } = render(ServerObjectsPage, { now: NOW });
    expect(screen.queryByRole('dialog')).toBeNull();
    const row = container.querySelector('.list-box .row[data-key="mount:/srv"]') as HTMLElement;
    await fireEvent.click(row);
    const dialog = await screen.findByRole('dialog', { name: '/srv' });
    expect(document.activeElement).toBe(dialog);
    expect(mocks.history).toHaveBeenCalledWith(expect.anything(), 'c1', 'mount:/srv');
    // A check that is not a module's: no rules to ask for.
    expect(mocks.rules).not.toHaveBeenCalled();
    await fireEvent.keyDown(window, { key: 'Escape' });
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(document.activeElement).toBe(row);
    expect(row.classList.contains('selected')).toBe(false);
  });

  it('opens the drawer of a tile and gives the focus back to it when it closes', async () => {
    loaded(OBJECTS);
    const { container } = render(ServerObjectsPage, { now: NOW });
    const cpu = container.querySelector('.vital[data-vital="cpu"]') as HTMLElement;
    await fireEvent.click(cpu);
    const dialog = await screen.findByRole('dialog', { name: 'cpu' });
    await fireEvent.click(within(dialog).getByRole('button', { name: 'Schließen' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(document.activeElement).toBe(cpu);
  });

  it('swaps the drawer when another object opens', async () => {
    loaded(OBJECTS);
    const { container } = render(ServerObjectsPage, { now: NOW });
    await fireEvent.click(container.querySelector('.vital[data-vital="cpu"]') as HTMLElement);
    await screen.findByRole('dialog', { name: 'cpu' });
    await fireEvent.click(
      container.querySelector('.list-box .row[data-key="mount:/srv"]') as HTMLElement,
    );
    await screen.findByRole('dialog', { name: '/srv' });
    expect(screen.getAllByRole('dialog')).toHaveLength(1);
    expect(mocks.history.mock.calls.map((c) => (c as unknown[])[2])).toEqual(['cpu', 'mount:/srv']);
  });

  it('asks for the catalog rules of a module probe check', async () => {
    checks.set({
      checks: [
        { id: 'c1', name: 'Agent', checkType: 'probe', moduleId: 'm-linux' } as MonitorCheck,
      ],
    });
    loaded(OBJECTS);
    const { container } = render(ServerObjectsPage, { now: NOW });
    await fireEvent.click(container.querySelector('.vital[data-vital="cpu"]') as HTMLElement);
    await screen.findByRole('dialog', { name: 'cpu' });
    await waitFor(() => expect(mocks.rules).toHaveBeenCalledWith(expect.anything(), 'c1'));
  });

  it('keeps two checks of one kind apart when their objects share a key', async () => {
    const other = obj('mount:/srv', 'mount', {
      checkId: 'c2',
      checkName: 'Agent 2',
      status: 'warning',
      reason: '90 % belegt',
    });
    loaded([...OBJECTS, other]);
    const { container } = render(ServerObjectsPage, { now: NOW });
    await fireEvent.click(screen.getByRole('button', { name: 'Alle aufklappen' }));
    const rows = (list: string) => [
      ...container.querySelectorAll<HTMLElement>(`${list} .row[data-key="mount:/srv"]`),
    ];
    const marks = (list: string) =>
      rows(list).map((r) => [r.dataset.status, r.classList.contains('selected')]);
    expect(rows('.list-box')).toHaveLength(2);
    await fireEvent.click(rows('.list-box')[1]);
    const dialog = await screen.findByRole('dialog', { name: '/srv' });
    expect(dialog.textContent).toContain('Agent 2 (c2)');
    expect(mocks.history).toHaveBeenCalledWith(expect.anything(), 'c2', 'mount:/srv');
    expect(marks('.list-box')).toEqual([
      ['critical', false],
      ['warning', true],
    ]);
    expect(marks('.groups')).toEqual([
      ['critical', false],
      ['warning', true],
    ]);
  });

  it('swaps the open drawer between two checks of one kind with the same key', async () => {
    checks.set({
      checks: ['c1', 'c2'].map(
        (id) => ({ id, name: id, checkType: 'probe', moduleId: 'm-linux' }) as MonitorCheck,
      ),
    });
    const other = { checkId: 'c2', checkName: 'Agent 2', status: 'warning' } as const;
    loaded([...OBJECTS, obj('mount:/srv', 'mount', other)]);
    const { container } = render(ServerObjectsPage, { now: NOW });
    const row = (i: number) =>
      container.querySelectorAll<HTMLElement>('.list-box .row[data-key="mount:/srv"]')[i];
    await fireEvent.click(row(0));
    await screen.findByRole('dialog', { name: '/srv' });
    await waitFor(() => expect(mocks.rules).toHaveBeenCalledTimes(1));
    await fireEvent.click(row(1));
    await waitFor(() =>
      expect(screen.getByRole('dialog', { name: '/srv' }).textContent).toContain('Agent 2 (c2)'),
    );
    expect(screen.getAllByRole('dialog')).toHaveLength(1);
    expect(mocks.history.mock.calls.map((c) => (c as unknown[])[1])).toEqual(['c1', 'c2']);
    await waitFor(() =>
      expect(mocks.rules.mock.calls.map((c) => (c as unknown[])[1])).toEqual(['c1', 'c2']),
    );
  });

  it('closes the drawer when its object leaves the server', async () => {
    loaded(OBJECTS);
    const { container } = render(ServerObjectsPage, { now: NOW });
    await fireEvent.click(container.querySelector('.vital[data-vital="cpu"]') as HTMLElement);
    await screen.findByRole('dialog', { name: 'cpu' });
    loaded(OBJECTS.filter((o) => o.key !== 'cpu'));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
  });

  it('does not reopen the drawer when its object comes back (R-1893)', async () => {
    loaded(OBJECTS);
    const { container } = render(ServerObjectsPage, { now: NOW });
    await fireEvent.click(container.querySelector('.vital[data-vital="cpu"]') as HTMLElement);
    await screen.findByRole('dialog', { name: 'cpu' });
    loaded(OBJECTS.filter((o) => o.key !== 'cpu'));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    loaded(OBJECTS);
    await tick();
    expect(screen.queryByRole('dialog')).toBeNull();
  });

  it('offers the new findings of the server to adopt (R-1919)', async () => {
    findings.set([finding('f1', 's1'), finding('f2', 's2')]);
    loaded(OBJECTS);
    render(ServerObjectsPage, { now: NOW });

    const block = screen.getByRole('region', { name: 'Neu gefunden (1)' });
    expect(within(block).getAllByRole('listitem')).toHaveLength(1);
    await fireEvent.click(within(block).getByRole('button', { name: 'Übernehmen' }));
    expect(mocks.adopt).toHaveBeenCalledWith('f1');
    await fireEvent.click(within(block).getByRole('button', { name: 'Ignorieren' }));
    expect(mocks.dismiss).toHaveBeenCalledWith('f1');
  });

  it('adopts all findings of the server and names what was left out (R-1930)', async () => {
    findings.set([finding('f1', 's1'), finding('f2', 's1'), finding('f3', 's2')]);
    mocks.adoptAll.mockResolvedValueOnce({
      adopted: [
        {
          finding: finding('f1', 's1'),
          enabledChecks: [],
          disabledChecks: [],
          skippedChecks: [{ key: 'cron', reason: 'kein Zugriff' }],
        },
      ],
      failed: [{ findingId: 'f2', reason: 'HTTP 500' }],
    } as never);
    loaded(OBJECTS);
    render(ServerObjectsPage, { now: NOW });

    await fireEvent.click(screen.getByRole('button', { name: 'Alle 2 übernehmen' }));
    expect(mocks.adoptAll).toHaveBeenCalledWith('s1');
    const note = await screen.findByText('Nicht alles übernommen');
    const lines = () =>
      [...document.querySelectorAll('.adopt-note-list li')].map((li) => li.textContent ?? '');
    expect(lines()).toHaveLength(2);
    expect(lines()[0]).toContain('kein Zugriff');
    expect(lines()[1]).toContain('nicht übernommen — HTTP 500');
    expect(note).toBeTruthy();

    // The note is the server's: another server's page does not show it.
    loaded(OBJECTS, { serverId: 's2' });
    await tick();
    expect(lines()).toHaveLength(0);
    loaded(OBJECTS);
    await tick();
    expect(lines()).toHaveLength(2);

    await fireEvent.click(
      within(
        screen.getByRole('status', { name: '' }).closest('.adopt-note') as HTMLElement,
      ).getByRole('button', { name: 'Schließen' }),
    );
    expect(lines()).toHaveLength(0);
  });

  it('shows no note when adopting left nothing out, and a new adopt clears the old', async () => {
    findings.set([finding('f1', 's1'), finding('f2', 's1')]);
    mocks.adoptAll.mockResolvedValueOnce({
      adopted: [],
      failed: [{ findingId: 'f2', reason: 'HTTP 500' }],
    } as never);
    mocks.adopt.mockResolvedValueOnce({
      finding: finding('f1', 's1'),
      enabledChecks: ['c1'],
      disabledChecks: [],
      skippedChecks: [],
    } as never);
    loaded(OBJECTS);
    render(ServerObjectsPage, { now: NOW });
    const lines = () => document.querySelectorAll('.adopt-note-list li').length;

    await fireEvent.click(screen.getByRole('button', { name: 'Alle 2 übernehmen' }));
    await waitFor(() => expect(lines()).toBe(1));
    const block = screen.getByRole('region', { name: 'Neu gefunden (2)' });
    await fireEvent.click(within(block).getAllByRole('button', { name: 'Übernehmen' })[0]);
    await waitFor(() => expect(lines()).toBe(0));
    expect(mocks.adopt).toHaveBeenCalledWith('f1');
  });

  it('says the findings cannot be loaded instead of showing nothing (R-1919)', async () => {
    findingsError.set('HTTP 502');
    loaded(OBJECTS);
    render(ServerObjectsPage, { now: NOW });
    const block = screen.getByRole('region', { name: 'Neu gefunden (0)' });
    expect(within(block).getByRole('status').textContent?.trim()).toBe(
      'Funde gerade nicht abrufbar',
    );

    findings.set([finding('f1', 's1')]);
    const stale = await screen.findByRole('region', { name: 'Neu gefunden (1)' });
    expect(within(stale).getByRole('status').textContent?.trim()).toBe(
      'Liste nicht aktuell: HTTP 502',
    );
    expect(within(stale).getAllByRole('listitem')).toHaveLength(1);
  });

  it('offers the findings before the server has any object (R-1919)', () => {
    findings.set([finding('f1', 's1')]);
    loaded([]);
    render(ServerObjectsPage, { now: NOW });
    expect(screen.getByRole('region', { name: 'Neu gefunden (1)' })).toBeTruthy();
  });

  it('scans now and checks everything now (R-1919, R-1920)', async () => {
    scanState(null);
    loaded(OBJECTS);
    render(ServerObjectsPage, { now: NOW });

    await fireEvent.click(screen.getByRole('button', { name: 'Jetzt scannen' }));
    expect(mocks.scan).toHaveBeenCalledWith('s1');

    await fireEvent.click(screen.getByRole('button', { name: 'Alles jetzt prüfen' }));
    expect(mocks.checkAll).toHaveBeenCalledWith('s1');
    await waitFor(() => expect(mocks.reload).toHaveBeenCalledTimes(1));

    mocks.checkAll.mockResolvedValueOnce(false);
    await fireEvent.click(screen.getByRole('button', { name: 'Alles jetzt prüfen' }));
    await waitFor(() => expect(mocks.checkAll).toHaveBeenCalledTimes(2));
    await tick();
    expect(mocks.reload).toHaveBeenCalledTimes(1);
  });

  it('says a requested scan and still lets everything be checked now', () => {
    scanState('2026-11-30T11:59:00Z');
    loaded(OBJECTS);
    render(ServerObjectsPage, { now: NOW });

    const scan = screen.getByRole('button', { name: 'Scan angefordert' }) as HTMLButtonElement;
    expect(scan.disabled).toBe(true);
    const all = screen.getByRole('button', { name: 'Alles jetzt prüfen' }) as HTMLButtonElement;
    expect(all.disabled).toBe(false);
  });

  it('offers maintenance and a new check for the server, as the old page does (R-1923)', async () => {
    loaded(OBJECTS);
    render(ServerObjectsPage, { now: NOW });
    expect(mocks.maintenance).not.toHaveBeenCalled();
    await fireEvent.click(screen.getByRole('button', { name: 'Wartungsfenster' }));
    await waitFor(() => expect(mocks.maintenance).toHaveBeenCalledTimes(1));
    expect(propsOf(mocks.maintenance).serverId).toBe('s1');
    await fireEvent.click(screen.getByRole('button', { name: 'Check' }));
    expect(mocks.openEditor).toHaveBeenCalledWith(null, 's1');
    expect(mocks.checkModal).not.toHaveBeenCalled();
    (checkEditor as Writable<unknown>).set({ open: true, target: null, serverId: 's1' });
    await waitFor(() => expect(mocks.checkModal).toHaveBeenCalledTimes(1));
    expect(propsOf(mocks.checkModal).serverId).toBe('s1');
    (checkEditor as Writable<unknown>).set({ open: false, target: null, serverId: '' });
  });

  it('shows the heartbeat of the agent and what the checks of the server cost', () => {
    checks.set({
      checks: [
        { id: 'hb-other', serverId: 's2', checkType: 'agent_ping' } as MonitorCheck,
        { id: 'hb-mod', serverId: 's1', checkType: 'agent_ping', moduleId: 'm' } as MonitorCheck,
        { id: 'hb', serverId: 's1', checkType: 'agent_ping' } as MonitorCheck,
      ],
    });
    loaded(OBJECTS);
    render(ServerObjectsPage, { now: NOW });
    expect(mocks.heartbeat).toHaveBeenCalledTimes(1);
    expect(propsOf(mocks.heartbeat).checkId).toBe('hb');
    expect(propsOf(mocks.costs).serverId).toBe('s1');
  });

  it('shows no heartbeat for a server without an agent check', () => {
    loaded(OBJECTS);
    render(ServerObjectsPage, { now: NOW });
    expect(mocks.heartbeat).not.toHaveBeenCalled();
  });

  it('lists the switched-off checks of the server and switches one on (R-1924)', async () => {
    checks.set({
      checks: [
        { id: 'off', serverId: 's1', name: 'Nextcloud', checkType: 'probe', enabled: false },
        { id: 'on', serverId: 's1', name: 'Disk', checkType: 'disk', enabled: true },
        { id: 'off-other', serverId: 's2', name: 'Mail', checkType: 'probe', enabled: false },
      ] as MonitorCheck[],
    });
    loaded(OBJECTS);
    render(ServerObjectsPage, { now: NOW });
    const block = screen.getByRole('region', { name: 'Ausgeschaltet (1)' });
    expect(within(block).getByText('Nextcloud')).toBeTruthy();
    expect(within(block).queryByText('Disk')).toBeNull();
    expect(within(block).queryByText('Mail')).toBeNull();
    await fireEvent.click(within(block).getByRole('button', { name: 'Einschalten' }));
    expect(mocks.toggle).toHaveBeenCalledWith('off');
    await waitFor(() => expect(mocks.reload).toHaveBeenCalled());
  });

  it('switches a check on once, however often the button is pressed meanwhile', async () => {
    let done: () => void = () => {};
    mocks.toggle.mockImplementationOnce(() => new Promise<void>((r) => (done = r)));
    checks.set({
      checks: [{ id: 'off', serverId: 's1', name: 'Nextcloud', enabled: false }] as MonitorCheck[],
    });
    loaded(OBJECTS);
    render(ServerObjectsPage, { now: NOW });
    const block = screen.getByRole('region', { name: 'Ausgeschaltet (1)' });
    const button = within(block).getByRole('button', { name: 'Einschalten' });
    await fireEvent.click(button);
    await fireEvent.click(button);
    expect(mocks.toggle).toHaveBeenCalledTimes(1);
    done();
    await waitFor(() => expect(mocks.reload).toHaveBeenCalled());
  });

  describe('a check that an exception holds (R-1903)', () => {
    const OFF = { id: 'off', serverId: 's1', name: 'Nextcloud', checkType: 'probe' };
    const skip = (over: Partial<MonitorException>): MonitorException =>
      ({
        id: 'e7',
        effect: 'skip',
        state: 'active',
        scopeKind: 'server',
        scopeValue: 's1',
        durationKind: 'permanent',
        tag: null,
        reason: 'Umbau',
        ...over,
      }) as MonitorException;
    const block = () => screen.queryByRole('region', { name: /Ausgeschaltet/ });

    beforeEach(() => {
      checks.set({ checks: [{ ...OFF, enabled: false }] as MonitorCheck[] });
      servers.set([{ id: 's1', name: 'web-01', hostname: 'web-01', tags: ['prod'] } as Server]);
    });

    it.each([
      ['its server', skip({}), 'den ganzen Server'],
      [
        'its type',
        skip({ scopeKind: 'check_type', scopeValue: 'probe' }),
        'alle Checks dieser Art',
      ],
      [
        'a tag of its server',
        skip({ scopeKind: 'tag', scopeValue: 'prod' }),
        'alle Server mit einem Tag',
      ],
      [
        'a window of its own',
        skip({ scopeKind: 'check', scopeValue: 'off', durationKind: 'once' }),
        'den ganzen Check',
      ],
    ])('says so in place of the switch for %s', async (_, exception, scope) => {
      mocks.exceptions.mockResolvedValue([exception]);
      loaded(OBJECTS);
      render(ServerObjectsPage, { now: NOW });
      await waitFor(() =>
        expect(block()!.textContent).toContain(
          `Eine Ausnahme für ${scope} hält den Check an. Grund: Umbau`,
        ),
      );
      expect(within(block()!).queryByRole('button', { name: 'Einschalten' })).toBeNull();
      expect(within(block()!).getByRole('button', { name: 'Bearbeiten' })).toBeTruthy();
    });

    it.each([
      ['its own permanent one', skip({ scopeKind: 'check', scopeValue: 'off' })],
      ['one for another server', skip({ scopeValue: 's2' })],
      ['one for a single object', skip({ scopeKind: 'object', scopeValue: 'off' })],
      ['one that rests', skip({ state: 'resting' })],
      ['one that only hides', skip({ effect: 'no_rating' })],
    ])('keeps the switch under %s', async (_, exception) => {
      mocks.exceptions.mockResolvedValue([exception]);
      loaded(OBJECTS);
      render(ServerObjectsPage, { now: NOW });
      await waitFor(() => expect(mocks.exceptions).toHaveBeenCalledTimes(1));
      await new Promise((r) => setTimeout(r, 0));
      expect(within(block()!).getByRole('button', { name: 'Einschalten' })).toBeTruthy();
    });

    it('lists it with its objects only, also while the exceptions are not known', async () => {
      const held = { ...NO_RATING, effect: 'skip' as const, scopeKind: 'server' as const };
      mocks.exceptions.mockRejectedValue(new Error('HTTP 502'));
      loaded([...OBJECTS, obj('nextcloud', 'module', { checkId: 'off', exception: held })]);
      render(ServerObjectsPage, { now: NOW });
      expect(block()).toBeNull();
      await waitFor(() => expect(mocks.exceptions).toHaveBeenCalledTimes(1));
      await new Promise((r) => setTimeout(r, 0));
      expect(block()).toBeNull();
    });

    it('asks once per set of stopped checks, not with every poll', async () => {
      loaded(OBJECTS);
      render(ServerObjectsPage, { now: NOW });
      await waitFor(() => expect(mocks.exceptions).toHaveBeenCalledTimes(1));
      checks.set({ checks: [{ ...OFF, enabled: false }] as MonitorCheck[] });
      loaded([...OBJECTS]);
      await tick();
      expect(mocks.exceptions).toHaveBeenCalledTimes(1);
      checks.set({
        checks: [
          { ...OFF, enabled: false },
          { ...OFF, id: 'off2', enabled: false },
        ] as MonitorCheck[],
      });
      await waitFor(() => expect(mocks.exceptions).toHaveBeenCalledTimes(2));
    });

    it('does not ask without a stopped check, nor for someone who is no admin', async () => {
      checks.set({ checks: [{ ...OFF, enabled: true }] as MonitorCheck[] });
      loaded(OBJECTS);
      render(ServerObjectsPage, { now: NOW });
      await tick();
      cleanup();
      mocks.session.isAdmin = false;
      checks.set({ checks: [{ ...OFF, enabled: false }] as MonitorCheck[] });
      render(ServerObjectsPage, { now: NOW });
      await tick();
      expect(mocks.exceptions).not.toHaveBeenCalled();
    });
  });

  it('opens the editor of a switched-off check', async () => {
    checks.set({
      checks: [{ id: 'off', serverId: 's1', name: 'Nextcloud', enabled: false }] as MonitorCheck[],
    });
    loaded(OBJECTS);
    render(ServerObjectsPage, { now: NOW });
    const block = screen.getByRole('region', { name: 'Ausgeschaltet (1)' });
    await fireEvent.click(within(block).getByRole('button', { name: 'Bearbeiten' }));
    expect(mocks.openEditor).toHaveBeenCalledWith(expect.objectContaining({ id: 'off' }), 's1');
  });

  it('lists the checks without an object yet, to edit and to run (R-1886)', async () => {
    checks.set({
      checks: [
        { id: 'c1', serverId: 's1', name: 'Agent', checkType: 'agent_resources', enabled: true },
        { id: 'new', serverId: 's1', name: 'Port 443', checkType: 'tcp', enabled: true },
        {
          id: 'push',
          serverId: 's1',
          name: 'Dienste',
          checkType: 'service_process',
          enabled: true,
        },
        { id: 'off', serverId: 's1', name: 'Mail', checkType: 'tcp', enabled: false },
        { id: 'other', serverId: 's2', name: 'DNS', checkType: 'tcp', enabled: true },
      ] as MonitorCheck[],
    });
    loaded(OBJECTS);
    render(ServerObjectsPage, { now: NOW });
    const block = screen.getByRole('region', { name: 'Noch nicht geprüft (2)' });
    const [fresh, push] = within(block).getAllByRole('listitem');
    expect(fresh.textContent).toContain('Port 443');
    expect(push.textContent).toContain('Dienste');
    // Only the agent brings the values of a push check.
    expect(within(push).queryByRole('button', { name: 'Jetzt prüfen' })).toBeNull();
    await fireEvent.click(within(fresh).getByRole('button', { name: 'Jetzt prüfen' }));
    expect(mocks.run).toHaveBeenCalledWith('new');
    await fireEvent.click(within(fresh).getByRole('button', { name: 'Bearbeiten' }));
    expect(mocks.openEditor).toHaveBeenCalledWith(expect.objectContaining({ id: 'new' }), 's1');
  });

  it.each([
    ['before the first load', { loaded: false }],
    ['after a failed load', { error: 'HTTP 502' }],
    ['when the load ran into the page cap', { truncated: true }],
  ])('calls no check unchecked %s', (_, over) => {
    checks.set({
      checks: [
        { id: 'new', serverId: 's1', name: 'Port 443', checkType: 'tcp', enabled: true },
      ] as MonitorCheck[],
    });
    loaded([], over);
    render(ServerObjectsPage, { now: NOW });
    expect(screen.queryByRole('region', { name: /Noch nicht geprüft/ })).toBeNull();
  });

  it('shows no switched-off block when every check of the server is on', () => {
    checks.set({
      checks: [{ id: 'on', serverId: 's1', name: 'Disk', enabled: true }] as MonitorCheck[],
    });
    loaded(OBJECTS);
    render(ServerObjectsPage, { now: NOW });
    expect(screen.queryByRole('region', { name: /Ausgeschaltet/ })).toBeNull();
  });

  const AGENT = { id: 'c-agent', serverId: 's1', checkType: 'agent_resources', name: 'Agent' };
  const historyCard = () => screen.getByRole('button', { name: 'Verlauf' });

  it('loads the history of the server once its card is open, and not again with a poll', async () => {
    checks.set({
      checks: [
        AGENT,
        { id: 'c-ping', serverId: 's1', checkType: 'ping', name: 'Ping' },
        { id: 'c-ssh', serverId: 's2', checkType: 'tcp', name: 'SSH' },
      ] as MonitorCheck[],
    });
    loaded(OBJECTS);
    render(ServerObjectsPage, { now: NOW });
    expect(historyCard().getAttribute('aria-expanded')).toBe('false');
    expect(mocks.serverHistory).not.toHaveBeenCalled();

    await fireEvent.click(historyCard());
    expect(mocks.serverHistory).toHaveBeenCalledTimes(1);
    expect(mocks.serverHistory.mock.calls[0]).toContain('s1');
    // The latency tab is there with a network check of this server.
    expect(screen.getByRole('tab', { name: 'Latenz' })).toBeTruthy();

    loaded([...OBJECTS]);
    await tick();
    expect(historyCard().getAttribute('aria-expanded')).toBe('true');
    expect(mocks.serverHistory).toHaveBeenCalledTimes(1);

    // Another server starts closed again.
    checks.set({ checks: [{ ...AGENT, serverId: 's2' }] as MonitorCheck[] });
    loaded(OBJECTS, { serverId: 's2' });
    await tick();
    expect(historyCard().getAttribute('aria-expanded')).toBe('false');
    expect(mocks.serverHistory).toHaveBeenCalledTimes(1);
  });

  it('has no history and no service list for a server without the checks that feed them', () => {
    checks.set({
      checks: [
        { id: 'c-ping', serverId: 's1', checkType: 'ping', name: 'Ping' },
        { ...AGENT, serverId: 's2' },
        { id: 'c-svc', serverId: 's2', checkType: 'service_process', name: 'Dienste' },
      ] as MonitorCheck[],
    });
    loaded(OBJECTS);
    render(ServerObjectsPage, { now: NOW });
    expect(screen.queryByRole('button', { name: 'Verlauf' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Alle Dienste' })).toBeNull();
  });

  it('opens the list of all services, which closes before the jump to the journal', async () => {
    checks.set({
      checks: [
        { id: 'c-svc', serverId: 's1', checkType: 'service_process', name: 'Dienste' },
      ] as MonitorCheck[],
    });
    loaded(OBJECTS);
    render(ServerObjectsPage, { now: NOW });
    expect(mocks.services).not.toHaveBeenCalled();
    await fireEvent.click(screen.getByRole('button', { name: 'Alle Dienste' }));
    expect(screen.getByRole('dialog', { name: 'Alle Dienste' })).toBeTruthy();
    const props = propsOf(mocks.services) as {
      serverId: string;
      platform: string;
      onJournal: () => void;
    };
    expect(props.serverId).toBe('s1');
    expect(props.platform).toBe('linux');
    props.onJournal();
    await waitFor(() => expect(screen.queryByRole('dialog', { name: 'Alle Dienste' })).toBeNull());
  });

  it('leads to the connections of the server only while the inventory has it (R-1544)', () => {
    loaded(OBJECTS);
    render(ServerObjectsPage, { now: NOW });
    expect(propsOf(mocks.connect).server).toMatchObject({ id: 's1', name: 'web-01' });
    cleanup();
    mocks.connect.mockClear();
    servers.set([]);
    render(ServerObjectsPage, { now: NOW });
    expect(mocks.connect).not.toHaveBeenCalled();
  });

  it('counts a check that stands beside its objects like one of them (R-1886)', () => {
    loaded([
      obj('reboot', 'reboot'),
      obj('s1/check/c1', 'check', {
        name: 'Systemzustand',
        status: 'critical',
        reason: '3 OOM kills since last report',
      }),
    ]);
    const { container } = render(ServerObjectsPage, { now: NOW });
    expect(container.querySelector('.head')?.getAttribute('data-worst')).toBe('critical');
    const open = screen.getByRole('region', { name: /^Probleme/ });
    expect(open.textContent).toContain('Systemzustand');
    expect(open.textContent).toContain('3 OOM kills since last report');
  });

  it('shows the checks without a server on the same page, less what needs a machine (R-1886)', async () => {
    checks.set({
      checks: [
        { id: 'c1', serverId: '', name: 'Website', checkType: 'http', enabled: true },
        { id: 'svc', serverId: null, checkType: 'service_process', name: 'Dienste', enabled: true },
        { id: 'c-s1', serverId: 's1', name: 'Port 443', checkType: 'tcp', enabled: true },
      ] as MonitorCheck[],
    });
    findings.set([finding('f1', 's1')]);
    findingsError.set('HTTP 502');
    loaded([obj('http:example.org', 'http', { serverId: '', status: 'critical' })], {
      serverId: '__none',
    });
    render(ServerObjectsPage, { now: NOW });
    expect(screen.getByRole('heading', { level: 2 }).textContent).toBe('Ohne Server');
    expect(screen.getByRole('region', { name: /^Probleme/ }).textContent).toContain('example.org');
    expect(screen.getByRole('region', { name: 'Noch nicht geprüft (1)' }).textContent).toContain(
      'Dienste',
    );
    const actions = document.querySelector('.actions') as HTMLElement;
    expect(
      within(actions)
        .getAllByRole('button')
        .map((b) => b.dataset.action),
    ).toEqual(['check-new']);
    await fireEvent.click(within(actions).getByRole('button'));
    expect(mocks.openEditor).toHaveBeenCalledWith(null, '');
    expect(screen.queryByRole('button', { name: 'Verlauf' })).toBeNull();
    expect(screen.queryByText(/HTTP 502/)).toBeNull();
    for (const part of [mocks.connect, mocks.costs, mocks.services, mocks.maintenance]) {
      expect(part).not.toHaveBeenCalled();
    }
  });
});
