// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// arch-monitoring-neu-p2c T6 (R-1534, R-1535, R-1536): the rows of the cross view "Backups" —
// one per guest over all nodes of a cluster, its state, the time of its last backup, the counts
// of the summary, and what a check without rated guests says.

import { describe, expect, it } from 'vitest';
import type { MonitorCheck, MonitorObject } from '$lib/api/types';
import { backupCounts, backupNotes, backupRows, lastBackup, NEVER } from './monitorBackups';

function guest(server: string, id: string, over: Partial<MonitorObject> = {}): MonitorObject {
  return {
    checkId: `c-${server}`,
    serverId: server,
    key: `${server}/guest-backup/${id}`,
    kind: 'guest-backup',
    name: `VM ${id.split('/').at(-1)}`,
    status: 'ok',
    exception: null,
    metrics: [],
    attributes: [],
    ...over,
  } as unknown as MonitorObject;
}

function check(server: string, details: unknown, over: Partial<MonitorCheck> = {}): MonitorCheck {
  return {
    id: `c-${server}`,
    serverId: server,
    checkType: 'proxmox_backup',
    enabled: true,
    state: { status: 'ok', details },
    ...over,
  } as unknown as MonitorCheck;
}

const exception = (source: string, effect: string) =>
  ({ source, effect }) as MonitorObject['exception'];

describe('backupRows', () => {
  it('makes one row of the reports of all nodes of a cluster, with the worst of them', () => {
    const objects = [
      guest('pve1', 'prod/101'),
      guest('pve2', 'prod/101', { status: 'critical' }),
      guest('pve3', 'prod/101', { status: 'warning' }),
    ];
    const rows = backupRows(objects, []);
    expect(rows).toHaveLength(1);
    expect(rows[0]).toMatchObject({ cluster: 'prod', state: 'missing' });
    expect(rows[0].object).toBe(objects[1]);
    expect(rows[0].objects.map((o) => o.serverId).sort()).toEqual(['pve1', 'pve2', 'pve3']);
  });

  it('keeps guests apart whose VMID only looks the same: other cluster, no cluster', () => {
    const rows = backupRows(
      [
        guest('pve1', 'prod/101'),
        guest('pve5', 'lab/101'),
        guest('pve7', '101'),
        guest('pve8', '101'),
      ],
      [],
    );
    expect(rows.map((r) => [r.cluster, r.object.serverId])).toEqual([
      ['prod', 'pve1'],
      ['lab', 'pve5'],
      [null, 'pve7'],
      [null, 'pve8'],
    ]);
  });

  it('reads a cluster name with a slash and ignores the objects of other kinds', () => {
    const rows = backupRows(
      [guest('pve1', 'a/b/101'), guest('pve1', '7', { kind: 'pool', key: 'pve1/pool/tank' })],
      [],
    );
    expect(rows.map((r) => r.cluster)).toEqual(['a/b']);
  });

  it.each([
    ['critical', null, 'missing'],
    ['warning', null, 'outdated'],
    ['ok', null, 'ok'],
    ['not_collected', null, 'stopped'],
    ['unknown', null, 'unknown'],
    ['stale', null, 'unknown'],
    ['not_collected', exception('setting', 'skip'), 'excluded'],
    ['critical', exception('exception', 'no_rating'), 'excluded'],
    ['critical', exception('exception', 'no_notify'), 'missing'],
  ] as const)('reads %s with the exception %j as %s', (status, ex, state) => {
    const o = guest('pve1', '101', { status, exception: ex } as Partial<MonitorObject>);
    expect(backupRows([o], [])[0].state).toBe(state);
  });

  it('shows the report that rates the guest, not the one an exception hides', () => {
    const hidden = guest('pve1', 'prod/101', {
      status: 'critical',
      exception: exception('exception', 'no_rating'),
    });
    const rated = guest('pve2', 'prod/101');
    expect(backupRows([hidden, rated], [])[0]).toMatchObject({ state: 'ok', object: rated });
    expect(backupRows([rated, hidden], [])[0]).toMatchObject({ state: 'ok', object: rated });
  });

  it('adds the details of the guest from the check of its report, rated or not', () => {
    const checks = [
      check('pve1', { available: true, vms: [{ vmid: 101, lastBackupTs: 100 }] }),
      check('pve2', {
        available: true,
        vms: [{ vmid: 101, lastBackupTs: 200 }],
        unrated: [{ vmid: 102, lastBackupTs: 300, reason: 'stopped' }],
      }),
    ];
    const rows = backupRows(
      [
        guest('pve1', 'prod/101'),
        guest('pve2', 'prod/101', { status: 'warning' }),
        guest('pve2', 'prod/102', { status: 'not_collected' }),
      ],
      checks,
    );
    expect(rows.map(lastBackup)).toEqual([200, 300]);
  });
});

describe('lastBackup', () => {
  const row = (status: string, vm?: object) =>
    backupRows(
      [guest('pve1', '101', { status } as Partial<MonitorObject>)],
      vm ? [check('pve1', { available: true, vms: [vm] })] : [],
    )[0];

  it('sorts a guest without a backup before the oldest one', () => {
    expect(lastBackup(row('critical', { vmid: 101, lastBackupTs: null }))).toBe(NEVER);
    expect(lastBackup(row('critical'))).toBe(NEVER);
    const oldest = lastBackup(row('warning', { vmid: 101, lastBackupTs: 1 }))!;
    // A number, not -Infinity: two of them must compare equal, not NaN.
    expect([oldest, NEVER, NEVER].sort((a, b) => a - b)).toEqual([NEVER, NEVER, 1]);
    expect(NEVER - NEVER).toBe(0);
  });

  it('knows no time from a server that sends none', () => {
    expect(lastBackup(row('ok', { vmid: 101 }))).toBeNull();
    expect(lastBackup(row('warning'))).toBeNull();
  });
});

describe('backupCounts', () => {
  it('counts each guest once', () => {
    const rows = backupRows(
      [
        guest('pve1', 'prod/101'),
        guest('pve2', 'prod/101'),
        guest('pve1', 'prod/102', { status: 'critical' }),
        guest('pve1', 'prod/103', { status: 'not_collected' }),
      ],
      [],
    );
    expect(backupCounts(rows)).toEqual({
      missing: 1,
      outdated: 0,
      unknown: 0,
      ok: 1,
      excluded: 0,
      stopped: 1,
    });
  });
});

describe('backupNotes', () => {
  const texts = (checks: MonitorCheck[], objects: MonitorObject[] = []) =>
    backupNotes(checks, objects).map((n) => n.text);

  it('says nothing for a check with guests', () => {
    expect(
      texts([check('pve1', { available: true, vms: [{ vmid: 101 }] })], [guest('pve1', '101')]),
    ).toEqual([]);
  });

  it.each([
    ['timeout', 'monitoring.proxmox.error.timeout'],
    ['no such code', 'monitoring.proxmox.error.unknown'],
    [null, 'monitoring.proxmox.error.unknown'],
  ])('names the outage %s, also while the guests keep their last state', (error, text) => {
    const down = check('pve1', { available: false, error, vms: [] });
    expect(texts([down], [guest('pve1', '101')])).toEqual([text]);
  });

  it('tells a host without guests from one without data', () => {
    expect(texts([check('pve1', { available: true, error: null, vms: [] })])).toEqual([
      'monitoring.backups.noGuests',
    ]);
    expect(texts([check('pve1', { vms: [] })])).toEqual(['monitoring.backups.noData']);
    expect(texts([check('pve1', null, { state: null } as Partial<MonitorCheck>)])).toEqual([
      'monitoring.backups.noData',
    ]);
  });

  it('leaves out disabled checks, checks of other types and one an exception stops', () => {
    const skip = guest('pve3', '', {
      kind: 'check',
      status: 'not_collected',
      exception: exception('exception', 'skip'),
    });
    expect(
      texts(
        [
          check('pve1', null, { enabled: false }),
          check('pve2', null, { checkType: 'smart_health' }),
          check('pve3', null),
        ],
        [skip],
      ),
    ).toEqual([]);
  });

  it('still names the outage of a check whose setting leaves out a guest', () => {
    const down = check('pve1', { available: false, error: 'timeout', vms: [] });
    const left = guest('pve1', '101', { exception: exception('setting', 'skip') });
    expect(texts([down], [left])).toEqual(['monitoring.proxmox.error.timeout']);
  });
});
