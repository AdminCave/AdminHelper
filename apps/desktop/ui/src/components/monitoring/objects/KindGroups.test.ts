// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// arch-monitoring-neu-p2 T10 (R-1560): the objects of a server grouped by kind. Pins the order
// of the groups (problems first, then the fixed kind order; or by name), that a closed group
// shows dots up to 42 objects and a bar above, that rows are drawn only once a group opens, a
// page of 60 at a time, and that a row hands its key to the page.

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { tick, type ComponentProps } from 'svelte';
import { SvelteMap } from 'svelte/reactivity';
import { cleanup, fireEvent, render, waitFor } from '@testing-library/svelte';
import { setLanguage } from '$lib/i18n';
import type { MonitorObject } from '$lib/api/types';
import { objectId, type ObjectOrder } from '$lib/models/monitorObjects';
import KindGroups from './KindGroups.svelte';

type Props = ComponentProps<typeof KindGroups>;

const NOW = new Date('2026-11-30T12:00:00Z');

beforeEach(() => setLanguage('de'));
afterEach(cleanup);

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

function many(kind: string, n: number): MonitorObject[] {
  return Array.from({ length: n }, (_, i) => obj(`${kind}:c${String(i).padStart(3, '0')}`, kind));
}

function groups(container: HTMLElement) {
  return [...container.querySelectorAll<HTMLDetailsElement>('details.group')];
}

function group(container: HTMLElement, kind: string): HTMLDetailsElement {
  const g = container.querySelector<HTMLDetailsElement>(`details.group[data-kind="${kind}"]`);
  if (!g) throw new Error(`no group ${kind}`);
  return g;
}

async function openGroup(g: HTMLDetailsElement): Promise<void> {
  await fireEvent.click(g.querySelector('summary') as HTMLElement);
  await waitFor(() => expect(g.querySelector('.rows')).not.toBeNull());
}

const SERVER = [
  obj('cpu', 'cpu'),
  obj('service:sshd', 'service'),
  obj('mount:/var', 'mount', { status: 'warning' }),
  obj('disk:sda', 'disk', { status: 'critical' }),
  obj('mount:/srv', 'mount', { status: 'warning' }),
  obj('mount:/', 'mount'),
  obj('service:cron', 'service', {
    exception: {
      source: 'exception',
      effect: 'no_rating',
      setting: null,
      id: 'e1',
      scopeKind: 'object',
      reason: null,
      unstable: false,
    },
  }),
];

describe('KindGroups', () => {
  it('puts groups with problems first, then the fixed order of the kinds', () => {
    const { container } = render(KindGroups, { objects: SERVER, now: NOW, order: 'state' });
    expect(groups(container).map((g) => g.dataset.kind)).toEqual([
      'disk',
      'mount',
      'cpu',
      'service',
    ]);
    expect(groups(container).map((g) => g.dataset.worst)).toEqual([
      'critical',
      'warning',
      'ok',
      'ok',
    ]);
  });

  it('orders the groups by their name on request', () => {
    const { container } = render(KindGroups, { objects: SERVER, now: NOW, order: 'name' });
    // CPU, Dienst, Mount, Platte
    expect(groups(container).map((g) => g.dataset.kind)).toEqual([
      'cpu',
      'service',
      'mount',
      'disk',
    ]);
  });

  it('says what is wrong in a closed group, or that all is fine', () => {
    const { container } = render(KindGroups, { objects: SERVER, now: NOW, order: 'state' });
    const mount = group(container, 'mount');
    expect(mount.querySelector('.g-name')?.textContent).toBe('Mount');
    expect(mount.querySelector('.g-count')?.textContent).toBe('3');
    expect(mount.querySelector('.g-text')?.textContent).toBe('2 mit Warnung');
    expect(group(container, 'service').querySelector('.g-text')?.textContent).toBe(
      'alles in Ordnung · 1 ausgeblendet',
    );
    expect(group(container, 'disk').querySelector('.g-text')?.textContent).toBe('1 kritisch');
  });

  it('shows a closed group as dots in the order of its rows, without drawing rows', () => {
    const { container } = render(KindGroups, { objects: SERVER, now: NOW, order: 'state' });
    const mount = group(container, 'mount');
    expect(mount.open).toBe(false);
    const dots = [...mount.querySelectorAll<HTMLElement>('.dot')];
    expect(dots.map((d) => d.dataset.status)).toEqual(['warning', 'warning', 'ok']);
    expect(dots.map((d) => d.title)).toEqual(['/srv', '/var', '/']);
    expect(
      group(container, 'service').querySelectorAll<HTMLElement>('.dot')[1].dataset.status,
    ).toBe('hidden');
    expect(container.querySelectorAll('.row')).toHaveLength(0);
  });

  it('draws the rows of a group when it opens and drops them when it closes', async () => {
    const { container } = render(KindGroups, { objects: SERVER, now: NOW, order: 'state' });
    const mount = group(container, 'mount');
    await openGroup(mount);
    expect([...mount.querySelectorAll<HTMLElement>('.row')].map((r) => r.dataset.key)).toEqual([
      'mount:/srv',
      'mount:/var',
      'mount:/',
    ]);
    expect(container.querySelectorAll('.row')).toHaveLength(3);
    await fireEvent.click(mount.querySelector('summary') as HTMLElement);
    await waitFor(() => expect(mount.querySelector('.rows')).toBeNull());
  });

  it('sorts the rows of a group by name on request', async () => {
    const { container } = render(KindGroups, { objects: SERVER, now: NOW, order: 'name' });
    const mount = group(container, 'mount');
    await openGroup(mount);
    expect([...mount.querySelectorAll<HTMLElement>('.row')].map((r) => r.dataset.key)).toEqual([
      'mount:/',
      'mount:/srv',
      'mount:/var',
    ]);
  });

  it('shows dots up to 42 objects and a bar above', () => {
    const { container } = render(KindGroups, {
      objects: [...many('service', 42), ...many('container', 43)],
      now: NOW,
      order: 'state',
    });
    const service = group(container, 'service');
    expect(service.querySelectorAll('.dot')).toHaveLength(42);
    expect(service.querySelector('.status-bar')).toBeNull();
    const container43 = group(container, 'container');
    expect(container43.querySelectorAll('.dot')).toHaveLength(0);
    expect(container43.querySelector('.status-bar')?.getAttribute('aria-label')).toBe('43 OK');
  });

  it('draws an open group a page of 60 rows at a time', async () => {
    const { container } = render(KindGroups, {
      objects: many('container', 130),
      now: NOW,
      order: 'state',
    });
    const g = group(container, 'container');
    await openGroup(g);
    expect(g.querySelectorAll('.row')).toHaveLength(60);
    expect(g.querySelector('.page span')?.textContent).toBe('60 von 130');
    const more = () => g.querySelector<HTMLButtonElement>('.page-btn');
    expect(more()?.textContent).toBe('60 weitere anzeigen');
    await fireEvent.click(more() as HTMLButtonElement);
    expect(g.querySelectorAll('.row')).toHaveLength(120);
    expect(more()?.textContent).toBe('10 weitere anzeigen');
    await fireEvent.click(more() as HTMLButtonElement);
    expect(g.querySelectorAll('.row')).toHaveLength(130);
    expect(g.querySelector('.page')).toBeNull();
  });

  // The page hands new objects every 30 s and leaves the other props alone; rerender() would
  // swap them all, so the props here are getters on signals of their own.
  function live(over: Partial<Props> = {}) {
    const p = new SvelteMap<string, unknown>(
      Object.entries({ objects: SERVER, now: NOW, order: 'state', open: false, ...over }),
    );
    const props = {
      get objects() {
        return p.get('objects') as MonitorObject[];
      },
      get now() {
        return p.get('now') as Date;
      },
      get order() {
        return p.get('order') as ObjectOrder;
      },
      get open() {
        return p.get('open') as boolean;
      },
    };
    return { props, set: (k: keyof Props, v: unknown) => p.set(k, v) };
  }

  it('keeps an opened group open when the objects of the server reload (R-1918)', async () => {
    const { props, set } = live();
    const { container } = render(KindGroups, props);
    await openGroup(group(container, 'service'));
    set(
      'objects',
      SERVER.map((o) => (o.key === 'service:sshd' ? { ...o, status: 'critical' } : { ...o })),
    );
    set('now', new Date(NOW.getTime() + 30_000));
    await tick();
    const service = group(container, 'service');
    expect(service.open).toBe(true);
    expect(service.dataset.worst).toBe('critical');
    expect(service.querySelectorAll('.row')).toHaveLength(2);
    expect(group(container, 'mount').open).toBe(false);
  });

  it('keeps a group the user closed closed while every group is open (R-1918)', async () => {
    const { props, set } = live({ open: true });
    const { container } = render(KindGroups, props);
    const mount = group(container, 'mount');
    await fireEvent.click(mount.querySelector('summary') as HTMLElement);
    await waitFor(() => expect(mount.querySelector('.rows')).toBeNull());
    set(
      'objects',
      SERVER.map((o) => ({ ...o })),
    );
    await tick();
    expect(group(container, 'mount').open).toBe(false);
    expect(group(container, 'service').open).toBe(true);
    set('open', false);
    await waitFor(() => expect(groups(container).some((g) => g.open)).toBe(false));
    set('open', true);
    await waitFor(() => expect(groups(container).every((g) => g.open)).toBe(true));
  });

  it('opens every group on request', () => {
    const { container } = render(KindGroups, {
      objects: SERVER,
      now: NOW,
      order: 'state',
      open: true,
    });
    expect(groups(container).every((g) => g.open)).toBe(true);
    expect(container.querySelectorAll('.row')).toHaveLength(SERVER.length);
  });

  it('hands the key of a row to the page and marks the selected one', async () => {
    const onOpen = vi.fn();
    const { container } = render(KindGroups, {
      objects: SERVER,
      now: NOW,
      order: 'state',
      selected: objectId(obj('disk:sda', 'disk')),
      open: true,
      onOpen,
    });
    const row = container.querySelector<HTMLElement>('.row[data-key="disk:sda"]');
    expect(row?.classList.contains('selected')).toBe(true);
    await fireEvent.click(row as HTMLElement);
    expect(onOpen).toHaveBeenCalledWith(objectId(obj('disk:sda', 'disk')));
  });

  it('draws the objects of two checks of one kind with the same key apart', async () => {
    const onOpen = vi.fn();
    const mine = obj('mount:/var', 'mount');
    const other = obj('mount:/var', 'mount', { checkId: 'c2', status: 'warning' });
    const { container } = render(KindGroups, {
      objects: [mine, other],
      now: NOW,
      order: 'state',
      selected: objectId(other),
      open: true,
      onOpen,
    });
    const g = group(container, 'mount');
    expect(g.querySelectorAll('summary .dots .dot')).toHaveLength(2);
    const rows = [...g.querySelectorAll<HTMLElement>('.row')];
    expect(rows.map((r) => [r.dataset.status, r.classList.contains('selected')])).toEqual([
      ['warning', true],
      ['ok', false],
    ]);
    await fireEvent.click(rows[1]);
    expect(onOpen).toHaveBeenCalledWith(objectId(mine));
  });

  it('names kinds and problems in English with the English dictionary', () => {
    setLanguage('en');
    const { container } = render(KindGroups, { objects: SERVER, now: NOW, order: 'state' });
    expect(group(container, 'disk').querySelector('.g-name')?.textContent).toBe('Disk');
    expect(group(container, 'mount').querySelector('.g-text')?.textContent).toBe('2 warning');
    expect(group(container, 'service').querySelector('.g-text')?.textContent).toBe(
      'all fine · 1 hidden',
    );
  });
});
