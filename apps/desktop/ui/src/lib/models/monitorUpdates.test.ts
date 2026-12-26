// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// arch-monitoring-neu-p2c T7 (R-1886): the rows of the cross view "Updates". Pins the values of
// each source (the agent on Linux, the modules of Windows, Proxmox VE and OPNsense), that a value
// its source does not report stays open, one row per server with the worst object in front, and
// which reasons the row names.

import { describe, expect, it } from 'vitest';
import type { MonitorCheck, MonitorObject } from '$lib/api/types';
import { updateReasons, updateRows, type UpdateRow } from './monitorUpdates';

const NOW = Date.UTC(2026, 11, 25, 12) / 1000;

function obj(kind: string, over: object = {}): MonitorObject {
  return {
    checkId: 'c1',
    serverId: 's1',
    key: `s1/${kind}`,
    kind,
    name: kind,
    status: 'ok',
    reason: '',
    metrics: [],
    attributes: [],
    exception: null,
    ...over,
  } as unknown as MonitorObject;
}

const security = (value: number, over: object = {}) =>
  obj('updates', {
    metrics: [{ key: 'security', value, unit: null, warn: 1, crit: null, status: 'ok' }],
    ...over,
  });

const reboot = (value: 'yes' | 'no', over: object = {}) =>
  obj('reboot', {
    metrics: [{ key: 'required', value, unit: null, warn: null, crit: null, status: 'ok' }],
    ...over,
  });

const report = (view: string, values: object, over: object = {}): MonitorCheck =>
  ({
    id: 'c1',
    checkType: 'probe',
    config: { sensor: 'host', params: { view } },
    state: { status: 'ok', details: { sensor: 'host', status: 'ok', ts: NOW, values } },
    ...over,
  }) as unknown as MonitorCheck;

const rowsOf = (objects: MonitorObject[], checks: MonitorCheck[] = []) =>
  updateRows(objects, checks, (o) => o.serverId ?? '__none');

/** The values of the one row. */
function values(objects: MonitorObject[], checks: MonitorCheck[] = []) {
  const rows = rowsOf(objects, checks);
  expect(rows).toHaveLength(1);
  const { security: s, pending, reboot: r, checkedAt } = rows[0];
  return [s?.value, pending?.value, r?.value, checkedAt];
}

describe('updateRows', () => {
  it('takes the metrics the agent on Linux has, and leaves the rest open', () => {
    const [row] = rowsOf([security(3), reboot('yes')]);
    expect(row.security).toMatchObject({ value: 3, warn: 1 });
    expect(values([security(3), reboot('yes')])).toEqual([3, undefined, 'yes', undefined]);
  });

  it('reads what each module reports about updates', () => {
    const check = obj('check');
    expect(
      values(
        [check],
        [
          report('win_updates', {
            updates_open: 7,
            updates_security: 2,
            reboot_required: true,
            search_age_s: 3600,
          }),
        ],
      ),
    ).toEqual([2, 7, 'yes', NOW - 3600]);
    expect(values([check], [report('pve_updates', { updates: 12 })])).toEqual([
      undefined,
      12,
      undefined,
      undefined,
    ]);
    // An update that will need a reboot is not a reboot that is due.
    expect(
      values([check], [report('firmware', { updates: 1, update_reboot: true, check_age_s: 60 })]),
    ).toEqual([undefined, 1, undefined, NOW - 60]);
  });

  it('takes nothing from the last run of a check that is switched off', () => {
    const old = report('win_updates', { updates_open: 7, reboot_required: true });
    expect(values([obj('check', { status: 'not_collected' })], [old])).toEqual([
      undefined,
      undefined,
      undefined,
      undefined,
    ]);
  });

  it('keeps a server whose module has not reported yet', () => {
    expect(values([obj('check')], [report('win_updates', {}, { state: null })])).toEqual([
      undefined,
      undefined,
      undefined,
      undefined,
    ]);
  });

  it('leaves out what is not about updates', () => {
    const other = report('state', { updates: 5 });
    const http = { id: 'c2', checkType: 'http', config: { params: { view: 'firmware' } } };
    expect(
      rowsOf(
        [obj('check'), obj('check', { checkId: 'c2' }), obj('clock'), obj('service')],
        [other, http as unknown as MonitorCheck],
      ),
    ).toEqual([]);
  });

  it('has one row per server, led by the worst object', () => {
    const rows = rowsOf([
      security(0),
      reboot('yes', { status: 'warning' }),
      security(0, { serverId: 's2', key: 's2/updates' }),
    ]);
    expect(rows.map((r) => [r.key, r.object.kind, r.objects.length])).toEqual([
      ['s1', 'reboot', 2],
      ['s2', 'updates', 1],
    ]);
  });

  it('is led by the updates while the restart is just as bad, whatever comes first', () => {
    const warning = { status: 'warning' };
    for (const objects of [
      [reboot('yes', warning), security(3, warning)],
      [security(3, warning), reboot('yes', warning)],
    ])
      expect(rowsOf(objects)[0].object.kind).toBe('updates');
  });

  it('lets a rated object lead before one an exception hides', () => {
    const exception = { source: 'exception', effect: 'no_rating' };
    const [row] = rowsOf([security(9, { status: 'critical', exception }), reboot('no')]);
    expect(row.object.kind).toBe('reboot');
  });

  it('merges the values of two sources, the first one with a value counts', () => {
    const objects = [security(3), reboot('no'), obj('check')];
    expect(values(objects, [report('pve_updates', { updates: 12 })])).toEqual([
      3,
      12,
      'no',
      undefined,
    ]);
  });
});

describe('updateReasons', () => {
  const reasons = (...objects: MonitorObject[]) => updateReasons(rowsOf(objects)[0] as UpdateRow);

  it('names every object that is not ok, the worst first', () => {
    expect(
      reasons(
        reboot('yes', { status: 'warning', reason: 'Neustart nötig' }),
        security(3, { status: 'critical', reason: '3 Sicherheitsupdates' }),
      ),
    ).toEqual(['3 Sicherheitsupdates', 'Neustart nötig']);
  });

  it('names the updates before a restart that is just as bad', () => {
    expect(
      reasons(
        reboot('yes', { status: 'warning', reason: 'Neustart nötig' }),
        security(3, { status: 'warning', reason: '3 Sicherheitsupdates' }),
      ),
    ).toEqual(['3 Sicherheitsupdates', 'Neustart nötig']);
  });

  it('names the one reason of a row that is ok', () => {
    expect(reasons(security(0, { reason: 'Keine Updates' }), reboot('no'))).toEqual([
      'Keine Updates',
    ]);
  });

  it('names nothing an exception hides', () => {
    const exception = { source: 'exception', effect: 'no_rating' };
    const hidden = { status: 'critical', reason: '9 Sicherheitsupdates', exception };
    expect(reasons(security(9, hidden))).toEqual([]);
    expect(reasons(security(9, hidden), reboot('yes', { status: 'warning', reason: 'x' }))).toEqual(
      ['x'],
    );
  });
});
