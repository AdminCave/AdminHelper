// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// arch-monitoring-neu-p2 T10 (R-1560): the new server page. Pins that it loads the objects of
// the selected server while it is mounted, says who the server is and what is watched, shows
// the vital objects as tiles and the open problems, and offers the load error with a retry; the
// stores are replaced, so the page is seen with exactly the state a load leaves behind.

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import { setLanguage } from '$lib/i18n';
import type { MonitorObject, Server } from '$lib/api/types';
import type { Writable } from 'svelte/store';
import {
  monitorObjects,
  objectsChoice,
  type MonitorObjectsState,
  type ObjectsChoice,
} from '$lib/stores/monitorObjects';
import { monitoringServers } from '$lib/stores/monitoring';
import ServerObjectsPage from './ServerObjectsPage.svelte';

const mocks = vi.hoisted(() => ({
  activate: vi.fn(),
  deactivate: vi.fn(),
  reload: vi.fn(() => Promise.resolve()),
}));

vi.mock('$lib/stores/monitorObjects', async () => {
  const { writable } = await import('svelte/store');
  const state = writable<MonitorObjectsState>({
    serverId: null,
    objects: [],
    loading: false,
    loaded: false,
    error: null,
  });
  const choice = writable<ObjectsChoice>({ page: 'new', servers: 'state', groups: 'state' });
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
  return { monitoringServers: writable<Server[]>([]) };
});

// The mocks above are writables; the page only reads them.
const state = monitorObjects as unknown as Writable<MonitorObjectsState>;
const choice = objectsChoice as unknown as Writable<ObjectsChoice>;
const servers = monitoringServers as unknown as Writable<Server[]>;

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
  state.set({ serverId: 's1', objects, loading: false, loaded: true, error: null, ...over });
}

beforeEach(() => {
  setLanguage('de');
  mocks.activate.mockClear();
  mocks.deactivate.mockClear();
  mocks.reload.mockClear();
  servers.set([
    {
      id: 's1',
      name: 'web-01',
      hostname: 'web-01.example.org',
      osType: 'linux',
    } as Server,
  ]);
  choice.set({ page: 'new', servers: 'state', groups: 'state' });
  state.set({ serverId: 's1', objects: [], loading: true, loaded: false, error: null });
});
afterEach(cleanup);

describe('ServerObjectsPage', () => {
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

  it('names the server by its host name without a name, and leaves the host out then', () => {
    servers.set([{ id: 's1', name: '', hostname: 'db.example.org', osType: null } as Server]);
    loaded(OBJECTS);
    const { container } = render(ServerObjectsPage, { now: NOW });
    expect(screen.getByRole('heading', { level: 2 }).textContent).toBe('db.example.org');
    expect(container.querySelector('.identity')).toBeNull();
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
});
