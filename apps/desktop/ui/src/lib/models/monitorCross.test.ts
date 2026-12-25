// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// arch-monitoring-neu-p2c T5 and T7 (R-1886, R-1537, R-1538): what each cross view lists and
// shows of an object. Pins that a cell takes the values and thresholds the server sent and rates
// nothing, that a value nobody measured is a dash without a sort value, which of two forecasts of
// a mount counts and how it reads, which services the view of the services lists, and that the
// views of the certificates and domains list the checks that look at one.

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
import type { Expiry } from './monitorExpiry';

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

const context = (
  checks: MonitorCheck[] = [],
  expiries: CrossContext['expiries'] = new Map(),
  objects: MonitorObject[] = [],
): CrossContext => ({ t: get(t), forecasts: forecasts(checks, objects), expiries });

const keys = (id: TableId, objects: MonitorObject[], c = context()) =>
  crossRows(id, objects, c).map((o) => o.key);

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
    expect(keys('disks', objects)).toEqual(['a', 'b']);
    expect(keys('pools', objects)).toEqual(['c']);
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

describe('the forecast of a check that does not run', () => {
  const mount = obj({ kind: 'mount', key: 'mount:/var', name: '/var' });
  const stopped = (source: string, effect: string | null) =>
    obj({
      kind: 'check',
      checkId: 'f1',
      status: 'not_collected',
      exception: { source, effect } as unknown as MonitorObject['exception'],
    });

  it('is none under an exception that skips the check, whatever it said last', () => {
    const c = context([check([{ mount: '/var', hours_left: 3 }])], new Map(), [
      stopped('exception', 'skip'),
    ]);
    expect(cell('mounts', 'forecast', mount, c)).toEqual(NONE);
  });

  it.each([
    ['exception', 'no_rating'],
    ['setting', null],
  ])('stays where the check still runs (%s, %s)', (source, effect) => {
    const c = context([check([{ mount: '/var', hours_left: 3 }])], new Map(), [
      stopped(source, effect),
    ]);
    expect(cell('mounts', 'forecast', mount, c).sort).toBe(3);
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
    expect(keys('services', objects)).toEqual(['failed', 'info', 'unread', 'excluded']);
  });
});

describe('certificates and domains', () => {
  const NOT_AFTER = new Date(2027, 1, 3, 12).getTime() / 1000;
  const certificate = (over: Partial<Expiry> = {}): Expiry => ({
    kind: 'certificate',
    target: 'web.example',
    issuer: 'R11',
    notAfter: NOT_AFTER,
    ...over,
  });
  const row = (checkId: string, over: Partial<MonitorObject> = {}) =>
    obj({ kind: 'check', key: checkId, checkId, ...over });
  /** The cells of a check with this expiry. */
  const said = (id: TableId, e: Expiry) => {
    const c = context([], new Map([['c1', e]]));
    return CROSS[id].columns.map((col) => col.cell(row('c1'), c));
  };

  it('list the checks that look at one, whatever their state', () => {
    const c = context(
      [],
      new Map([
        ['tls', certificate()],
        ['blind', certificate({ notAfter: null })],
        ['rdap', certificate({ kind: 'domain' })],
      ]),
    );
    const objects = [
      row('tls'),
      row('blind', { status: 'unknown' }),
      row('rdap'),
      row('ping'),
      // Another object of the check of a certificate is not that check.
      obj({ kind: 'service', key: 'service', checkId: 'tls' }),
    ];
    expect(keys('certificates', objects, c)).toEqual(['tls', 'blind']);
    expect(keys('domains', objects, c)).toEqual(['rdap']);
  });

  it('show the target, the issuer and the date, and count the time to it', () => {
    expect(said('certificates', certificate())).toEqual([
      { text: 'web.example', sort: 'web.example' },
      { text: 'R11', sort: 'R11' },
      { text: '03.02.2027', expires: NOT_AFTER, sort: NOT_AFTER },
    ]);
    expect(said('domains', certificate({ kind: 'domain', target: 'example.org' }))).toEqual([
      { text: 'example.org', sort: 'example.org' },
      { text: '03.02.2027', expires: NOT_AFTER, sort: NOT_AFTER },
    ]);
  });

  it('say how many certificates a check looks at, and no date where it reports only days', () => {
    expect(
      said('certificates', certificate({ target: null, issuer: null, count: 4, countedAt: 7 })),
    ).toEqual([
      { text: 'Zertifikate: 4', sort: 'Zertifikate: 4' },
      NONE,
      { countedAt: 7, expires: NOT_AFTER, sort: NOT_AFTER },
    ]);
  });

  it('rate nothing: no cell has a metric or a threshold', () => {
    for (const c of said('certificates', certificate({ notAfter: 0 })))
      expect(c.metrics).toBeUndefined();
  });

  it('leave the date open where the check saw none', () => {
    expect(said('certificates', certificate({ notAfter: null }))[2]).toEqual(NONE);
  });
});
