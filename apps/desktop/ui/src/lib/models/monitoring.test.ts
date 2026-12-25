// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import {
  worstStatus,
  cardStatus,
  STATUS_PRIORITY,
  groupChecksByServer,
  filterChecks,
  statusClass,
  computeSummary,
  groupChecksByServerWithSummary,
  checkTypeUnit,
  isPercentCheck,
  buildAlignedData,
  metricSeriesLabel,
  metricUnit,
  isPushOnlyCheck,
  canRunManually,
  formatCheckTime,
} from './monitoring';
import type { MonitorCheck, Server } from '$lib/api/types';

const chk = (
  id: string,
  serverId: string | null,
  type: MonitorCheck['checkType'],
  status?: MonitorCheck['state'],
): MonitorCheck => ({
  id,
  name: id,
  serverId,
  checkType: type,
  interval: '5m',
  severity: 'warning',
  enabled: true,
  state: status ?? null,
});

describe('worstStatus', () => {
  it('critical beats warning beats ok', () => {
    expect(
      worstStatus([
        { state: { status: 'ok' } },
        { state: { status: 'warning' } },
        { state: { status: 'critical' } },
      ]),
    ).toBe('critical');
    expect(worstStatus([{ state: { status: 'ok' } }, { state: { status: 'warning' } }])).toBe(
      'warning',
    );
  });
  it('all ok yields ok', () => {
    expect(worstStatus([{ state: { status: 'ok' } }])).toBe('ok');
  });
  it('info keeps the host green and loses to every problem (R-1280)', () => {
    expect(worstStatus([{ state: { status: 'ok' } }, { state: { status: 'info' } }])).toBe('ok');
    expect(worstStatus([{ state: { status: 'info' } }, { state: { status: 'warning' } }])).toBe(
      'warning',
    );
    expect(STATUS_PRIORITY.info).toBe(STATUS_PRIORITY.ok);
  });
  it('a card with a hint shows info, a problem still wins (R-1280)', () => {
    expect(cardStatus([{ state: { status: 'ok' } }, { state: { status: 'info' } }])).toBe('info');
    expect(cardStatus([{ state: { status: 'ok' } }])).toBe('ok');
    expect(cardStatus([{ state: { status: 'info' } }, { state: { status: 'warning' } }])).toBe(
      'warning',
    );
    expect(cardStatus([{ state: { status: 'info' } }, { state: { status: 'pending' } }])).toBe(
      'pending',
    );
  });
});

describe('groupChecksByServer', () => {
  it('groups by serverId and names from server list', () => {
    const servers: Server[] = [
      { id: 's1', name: 'Alpha', hostname: 'a' },
      { id: 's2', name: 'Bravo', hostname: 'b' },
    ];
    const checks = [chk('c1', 's1', 'ping'), chk('c2', 's2', 'ping'), chk('c3', 's1', 'tcp')];
    const groups = groupChecksByServer(checks, servers);
    expect(groups.map((g) => g.serverName)).toEqual(['Alpha', 'Bravo']);
    expect(groups[0].checks.map((c) => c.id).sort()).toEqual(['c1', 'c3']);
  });

  it('puts orphan checks into "Ohne Server"', () => {
    const groups = groupChecksByServer([chk('c1', null, 'ping')], []);
    expect(groups).toHaveLength(1);
    expect(groups[0].serverId).toBeNull();
  });
});

describe('groupChecksByServerWithSummary order (R-1560)', () => {
  const servers = [
    { id: 's1', name: 'alpha' },
    { id: 's2', name: 'bravo' },
    { id: 's3', name: 'charlie' },
  ] as Server[];
  const checks = [
    chk('1', 's1', 'ping', { status: 'ok' }),
    chk('2', 's2', 'ping', { status: 'warning' }),
    chk('3', 's3', 'ping', { status: 'critical' }),
  ];
  const names = (gs: { serverName: string }[]) => gs.map((g) => g.serverName);

  it('puts the worst first by default, as before', () => {
    expect(names(groupChecksByServerWithSummary(checks, servers))).toEqual([
      'charlie',
      'bravo',
      'alpha',
    ]);
    expect(names(groupChecksByServerWithSummary(checks, servers, '', 'state'))).toEqual([
      'charlie',
      'bravo',
      'alpha',
    ]);
  });

  it('lists by name alone when asked to', () => {
    expect(names(groupChecksByServerWithSummary(checks, servers, '', 'name'))).toEqual([
      'alpha',
      'bravo',
      'charlie',
    ]);
  });

  it('filters before it orders', () => {
    expect(names(groupChecksByServerWithSummary(checks, servers, 'a', 'name'))).toEqual([
      'alpha',
      'bravo',
      'charlie',
    ]);
    expect(names(groupChecksByServerWithSummary(checks, servers, 'br', 'name'))).toEqual(['bravo']);
  });
});

describe('filterChecks', () => {
  const data = [
    chk('c1', 's1', 'ping', { status: 'ok' }),
    chk('c2', 's1', 'tcp', { status: 'warning' }),
    chk('c3', 's2', 'ping', { status: 'critical' }),
  ];
  it('filters by server', () => {
    const out = filterChecks(data, { server: 's1', type: '', status: '', search: '' });
    expect(out.map((c) => c.id)).toEqual(['c1', 'c2']);
  });
  it('filters by type', () => {
    const out = filterChecks(data, { server: '', type: 'ping', status: '', search: '' });
    expect(out.map((c) => c.id)).toEqual(['c1', 'c3']);
  });
  it('filters by status', () => {
    const out = filterChecks(data, { server: '', type: '', status: 'critical', search: '' });
    expect(out.map((c) => c.id)).toEqual(['c3']);
  });
  it('free-text search is case insensitive and matches name', () => {
    const out = filterChecks(data, { server: '', type: '', status: '', search: 'C2' });
    expect(out.map((c) => c.id)).toEqual(['c2']);
  });
});

describe('statusClass + units', () => {
  it('maps status to css class', () => {
    expect(statusClass('ok')).toBe('mon-ok');
    expect(statusClass(undefined)).toBe('mon-pending');
  });
  it('checkTypeUnit for common types', () => {
    expect(checkTypeUnit('ping')).toBe('ms');
    expect(checkTypeUnit('agent_resources')).toBe('%');
    expect(checkTypeUnit('docker_health')).toBe('');
  });
  it('isPercentCheck only for resource-type checks', () => {
    expect(isPercentCheck('agent_resources')).toBe(true);
    expect(isPercentCheck('zfs_health')).toBe(true);
    expect(isPercentCheck('ping')).toBe(false);
  });
});

describe('metricSeriesLabel (1.18)', () => {
  it('strips the metric prefix/suffix like metricLabel when there is no dimension tag', () => {
    expect(metricSeriesLabel({ __name__: 'monitor_agent_cpu_percent_value' })).toBe('cpu percent');
  });
  it('appends the mount tag so per-disk series stay distinguishable', () => {
    const base = { __name__: 'monitor_agent_disk_percent_value' };
    expect(metricSeriesLabel({ ...base, mount: '/' })).toBe('disk percent /');
    expect(metricSeriesLabel({ ...base, mount: '/home' })).toBe('disk percent /home');
  });
  it('appends the sensor tag for temperatures', () => {
    expect(metricSeriesLabel({ __name__: 'monitor_agent_temp_value', sensor: 'coretemp' })).toBe(
      'temp coretemp',
    );
  });
  it('is empty for a missing metric so callers can fall back', () => {
    expect(metricSeriesLabel(undefined)).toBe('');
  });
});

describe('metricUnit', () => {
  it.each([
    ['monitor_agent_cpu_percent_value', '%'],
    ['monitor_agent_mem_pct', '%'],
    ['monitor_zfs_capacity_tank_value', '%'],
    ['monitor_smart_temp_sda_value', '°C'],
    ['monitor_ping_ms_value', 'ms'],
    ['monitor_backup_age_seconds', 's'],
    ['monitor_smart_reallocated_sda_value', ''],
    ['monitor_items_value', ''],
  ])('%s is in "%s"', (name, unit) => {
    expect(metricUnit(name)).toBe(unit);
  });
});

describe('computeSummary', () => {
  it('counts by status', () => {
    const s = computeSummary([
      chk('1', null, 'ping', { status: 'ok' }),
      chk('2', null, 'ping', { status: 'warning' }),
      chk('3', null, 'ping', { status: 'critical' }),
      chk('4', null, 'ping'),
    ]);
    expect(s.total).toBe(4);
    expect(s.ok).toBe(1);
    expect(s.warning).toBe(1);
    expect(s.critical).toBe(1);
    expect(s.pending).toBe(1);
  });
  it('counts info apart from ok (R-1280)', () => {
    const s = computeSummary([
      chk('1', null, 'ping', { status: 'ok' }),
      chk('2', null, 'ping', { status: 'info' }),
      chk('3', null, 'ping', { status: 'info' }),
    ]);
    expect([s.total, s.ok, s.info]).toEqual([3, 1, 2]);
  });
});

// A disabled check keeps its last state frozen: it must not hold a count, card or server
// red after it was switched off (R-1640, like GET /status/summary).
describe('disabled checks (R-1640)', () => {
  const off = (c: MonitorCheck): MonitorCheck => ({ ...c, enabled: false });
  const checks = [
    off(chk('1', 's1', 'ping', { status: 'critical' })),
    off(chk('2', 's1', 'ping', { status: 'info' })),
    chk('3', 's1', 'ping', { status: 'ok' }),
  ];
  it('computeSummary skips them', () => {
    const s = computeSummary(checks);
    expect([s.total, s.ok, s.critical, s.info]).toEqual([1, 1, 0, 0]);
  });
  it('worstStatus and cardStatus skip them', () => {
    expect(worstStatus(checks)).toBe('ok');
    expect(cardStatus(checks)).toBe('ok');
  });
  it('a card with only disabled checks is not red', () => {
    expect(worstStatus([checks[0]])).toBe('ok');
  });
  it('the server group neither counts nor ranks them', () => {
    const [g] = groupChecksByServerWithSummary(checks, [{ id: 's1', name: 's1' } as Server]);
    expect(g.worst).toBe('ok');
    expect([g.summary.total, g.summary.critical]).toEqual([1, 0]);
  });
});

describe('buildAlignedData (4.102)', () => {
  it('joins series on the union of timestamps, null where a series has no point', () => {
    const series = [
      {
        values: [
          ['1', '10'],
          ['2', '20'],
          ['3', '30'],
        ],
      },
      {
        // fewer + shifted points (a metric added later / gaps after an agent restart)
        values: [
          ['2', '200'],
          ['4', '400'],
        ],
      },
    ] as unknown as Parameters<typeof buildAlignedData>[0];

    const aligned = buildAlignedData(series);
    expect(aligned[0]).toEqual([1, 2, 3, 4]); // union of all timestamps, sorted
    expect(aligned[1]).toEqual([10, 20, 30, null]); // series 1: null at ts 4
    expect(aligned[2]).toEqual([null, 200, null, 400]); // series 2: aligned, not truncated/shifted
  });

  it('maps NaN values to null', () => {
    const series = [{ values: [['1', 'not-a-number']] }] as unknown as Parameters<
      typeof buildAlignedData
    >[0];
    expect(buildAlignedData(series)[1]).toEqual([null]);
  });
});

describe('isPushOnlyCheck / canRunManually', () => {
  // All seven push-evaluated types, so a typo in any single list entry shows up —
  // the component test only ever touches smart_health.
  const pushOnly = [
    'agent_resources',
    'service_process',
    'proxmox_backup',
    'zfs_health',
    'docker_health',
    'smart_health',
    'system_state',
  ];

  it('flags every push-evaluated type', () => {
    for (const t of pushOnly) expect(isPushOnlyCheck(t)).toBe(true);
  });

  it('leaves pull types and agent_ping alone', () => {
    // agent_ping measures the ABSENCE of a push and is scheduler-evaluated.
    for (const t of ['ping', 'tcp', 'http', 'agent_ping', 'disk_forecast'])
      expect(isPushOnlyCheck(t)).toBe(false);
  });

  it('requires both enabled and non-push for a manual run', () => {
    expect(canRunManually({ checkType: 'ping', enabled: true })).toBe(true);
    expect(canRunManually({ checkType: 'ping', enabled: false })).toBe(false);
    expect(canRunManually({ checkType: 'smart_health', enabled: true })).toBe(false);
    expect(canRunManually({ checkType: 'smart_health', enabled: false })).toBe(false);
  });

  it('answers false, not null, for a check whose enabled is null', () => {
    expect(canRunManually({ checkType: 'ping', enabled: null })).toBe(false);
  });
});

describe('formatCheckTime (R-0202)', () => {
  // A zone other than UTC: on a UTC machine like the CI, a value read as local time
  // would show the same clock as one read as UTC, and the test could not fail.
  beforeEach(() => {
    vi.stubEnv('TZ', 'Europe/Berlin');
  });
  afterEach(() => {
    vi.unstubAllEnvs();
  });

  it('shows a value with Z as that UTC instant in local time', () => {
    expect(formatCheckTime('2026-10-09T08:15:30Z')).toContain('10:15:30'); // CEST
  });

  it('reads a value without a zone as UTC, as monitoring services before R-0202 send it', () => {
    expect(formatCheckTime('2026-10-09T08:15:30.123456')).toBe(
      formatCheckTime('2026-10-09T08:15:30.123456Z'),
    );
    expect(formatCheckTime('2026-10-09T08:15:30')).toContain('10:15:30');
  });

  it.each([
    ['2026-10-09T08:15:30Z', '10:15:30'],
    ['2026-10-09T08:15:30+00:00', '10:15:30'],
    ['2026-10-09T08:15:30+0000', '10:15:30'],
    ['2026-10-09T10:15:30+0200', '10:15:30'],
    ['2026-10-09T10:15:30+02:00', '10:15:30'],
    ['2026-10-09T05:15:30-03:00', '10:15:30'],
    ['2026-10-09T08:15:30.987654Z', '10:15:30'],
    ['2026-10-09T08:15:30.987654+00:00', '10:15:30'],
  ])('reads the offset of %s as given, not as UTC again', (iso, clock) => {
    expect(formatCheckTime(iso)).toContain(clock);
  });

  it('shows a dash for a missing or unreadable value', () => {
    expect(formatCheckTime(null)).toBe('-');
    expect(formatCheckTime(undefined)).toBe('-');
    expect(formatCheckTime('')).toBe('-');
    expect(formatCheckTime('not a date')).toBe('-');
  });
});
