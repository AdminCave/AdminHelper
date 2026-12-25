// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// arch-monitoring-neu-p2c T5 (R-1886, R-1537, R-1538): what each cross view lists and shows of
// an object. Pins that a cell takes the values and thresholds the server sent and rates nothing,
// that a value nobody measured is a dash without a sort value, which of two forecasts of a mount
// counts and how it reads, and which services the view of the services lists.

import { beforeEach, describe, expect, it } from 'vitest';
import { get } from 'svelte/store';
import { setLanguage, t } from '$lib/i18n';
import type { MonitorCheck, MonitorObject, MonitorObjectMetric } from '$lib/api/types';
import {
  CROSS,
  TABLE_IDS,
  crossRows,
  forecasts,
  type CrossCell,
  type CrossContext,
  type TableId,
} from './monitorCross';

const metric = (
  key: string,
  value: number | string,
  over: Partial<MonitorObjectMetric> = {},
): MonitorObjectMetric => ({ key, value, ...over }) as MonitorObjectMetric;

function obj(over: Partial<MonitorObject> = {}): MonitorObject {
  return {
    checkId: 'c1',
    serverId: 's1',
    key: 'x',
    kind: 'disk',
    name: 'x',
    status: 'ok',
    metrics: [],
    attributes: [],
    exception: null,
    ...over,
  } as unknown as MonitorObject;
}

function check(mounts: unknown[], over: Partial<MonitorCheck> = {}): MonitorCheck {
  return {
    id: 'f1',
    serverId: 's1',
    checkType: 'disk_forecast',
    enabled: true,
    state: { details: { mounts } },
    ...over,
  } as unknown as MonitorCheck;
}

const context = (checks: MonitorCheck[] = []): CrossContext => ({
  t: get(t),
  forecasts: forecasts(checks),
});

function cell(id: TableId, key: string, o: MonitorObject, c = context()): CrossCell {
  const column = CROSS[id].columns.find((col) => col.key === key);
  if (!column) throw new Error(`no column ${key} in ${id}`);
  return column.cell(o, c);
}

const NONE = { text: '–', sort: null };

beforeEach(() => setLanguage('de'));

describe('every view', () => {
  it('shows at most four values, each one a dash until it was measured', () => {
    for (const id of TABLE_IDS) {
      const { kind, columns } = CROSS[id];
      expect(columns.length).toBeLessThanOrEqual(4);
      for (const c of columns) expect(c.cell(obj({ kind }), context()), c.key).toEqual(NONE);
    }
  });

  it('lists the objects of its kind over all servers', () => {
    const objects = [
      obj({ key: 'a' }),
      obj({ key: 'b', serverId: 's2' }),
      obj({ key: 'c', kind: 'pool' }),
    ];
    expect(crossRows('disks', objects).map((o) => o.key)).toEqual(['a', 'b']);
    expect(crossRows('pools', objects).map((o) => o.key)).toEqual(['c']);
  });

  it('offers an exception where one can name the object: not for a pool', () => {
    expect(TABLE_IDS.filter((id) => !CROSS[id].exceptions)).toEqual(['pools']);
  });
});

describe('disks', () => {
  it('take the value with the threshold and status the server gave it', () => {
    const temp = metric('temp', 58, { unit: '°C', warn: 55, crit: 60, status: 'warning' });
    expect(cell('disks', 'temp', obj({ metrics: [temp] }))).toEqual({ metrics: [temp], sort: 58 });
  });

  it('show each count of bad sectors above zero, and one zero for none', () => {
    const realloc = metric('realloc', 0, { warn: 1, crit: 10, status: 'ok' });
    const pending = metric('pending', 8, { warn: 1, crit: 5, status: 'critical' });
    expect(cell('disks', 'sectors', obj({ metrics: [realloc, pending] }))).toEqual({
      metrics: [pending],
      labels: true,
      sort: 8,
    });
    const both = [metric('realloc', 3), pending];
    expect(cell('disks', 'sectors', obj({ metrics: both }))).toEqual({
      metrics: both,
      labels: true,
      sort: 11,
    });
    const none = [realloc, metric('pending', 0)];
    expect(cell('disks', 'sectors', obj({ metrics: none }))).toEqual({ text: '0', sort: 0 });
  });
});

describe('pools and containers', () => {
  it('show the health a pool reports', () => {
    const o = obj({ kind: 'pool', attributes: [{ key: 'health', value: 'DEGRADED' }] });
    expect(cell('pools', 'health', o)).toEqual({ text: 'DEGRADED', sort: 'DEGRADED' });
  });

  it('show state, restarts and project of a container', () => {
    const o = obj({
      kind: 'container',
      metrics: [metric('state', 'exited'), metric('restarts', 4)],
      attributes: [{ key: 'compose_project', value: 'shop' }],
    });
    expect(CROSS.containers.columns.map((c) => c.cell(o, context()).sort)).toEqual([
      'exited',
      4,
      'shop',
    ]);
  });
});

describe('the forecast of a mount', () => {
  const mount = (name = '/var', serverId: string | null = 's1') =>
    obj({ kind: 'mount', name, serverId });
  const text = (m: unknown) =>
    cell('mounts', 'forecast', mount(), context([check([{ mount: '/var', ...(m as object) }])]));

  it('says when the mount is full, and sorts by it', () => {
    expect(text({ hours_left: 72 })).toEqual({ text: 'noch ~3 Tage bis voll', sort: 72 });
    expect(text({ hours_left: 0 })).toEqual({ text: 'voll', sort: 0 });
  });

  it('says why there is no time, and sorts it last', () => {
    expect(text({ hours_left: null })).toEqual({ text: 'stabil', sort: null });
    expect(text({ note: 'enough free space' })).toEqual({ text: 'genug frei', sort: null });
    expect(text({ note: 'insufficient history' })).toEqual({
      text: 'zu wenig Verlauf',
      sort: null,
    });
    // A note of a newer server.
    expect(text({ note: 'something else' })).toEqual(NONE);
  });

  it('belongs to its server and its mount', () => {
    const c = context([check([{ mount: '/var', hours_left: 72 }])]);
    expect(cell('mounts', 'forecast', mount('/var', 's2'), c)).toEqual(NONE);
    expect(cell('mounts', 'forecast', mount('/var', null), c)).toEqual(NONE);
    expect(cell('mounts', 'forecast', mount('/'), c)).toEqual(NONE);
  });

  it('is the most urgent one of two checks, in any order, without the disabled ones', () => {
    const checks = [
      check([{ mount: '/var', note: 'insufficient history' }]),
      check([{ mount: '/var', hours_left: null }]),
      check([{ mount: '/var', hours_left: 48 }]),
      check([{ mount: '/var', hours_left: 72 }]),
      check([{ mount: '/var', hours_left: 1 }], { enabled: false }),
      check([{ mount: '/var', hours_left: 2 }], { checkType: 'agent_resources' }),
      check([], { state: undefined }),
    ];
    for (const list of [checks, [...checks].reverse()]) {
      expect(cell('mounts', 'forecast', mount(), context(list)).sort).toBe(48);
    }
    for (const list of [checks.slice(0, 2), checks.slice(0, 2).reverse()]) {
      expect(cell('mounts', 'forecast', mount(), context(list)).text).toBe('stabil');
    }
  });
});

describe('services', () => {
  it('are listed when they do not run or have an exception', () => {
    const service = (key: string, over: Partial<MonitorObject> = {}) =>
      obj({ kind: 'service', key, ...over });
    const except = { effect: 'no_rating' } as MonitorObject['exception'];
    const objects = [
      service('runs'),
      service('failed', { status: 'critical' }),
      service('info', { status: 'info' }),
      service('unread', { status: 'not_collected' }),
      service('excluded', { exception: except }),
    ];
    expect(crossRows('services', objects).map((o) => o.key)).toEqual([
      'failed',
      'info',
      'unread',
      'excluded',
    ]);
  });
});
