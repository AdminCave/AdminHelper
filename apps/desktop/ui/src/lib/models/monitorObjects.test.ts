// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// arch-monitoring-neu-p2 T8 (R-1560): the arrangement of a server's objects. Pins the rank of
// the server's vocabulary (an unknown status ranks as critical, as app.objects._rank does), what
// an exception hides (skip, no rating; not "no notify", _EXCLUDED_LAST), the order of objects and
// groups, problems, coverage, tiles, and the text of a value with its threshold.

import { beforeEach, describe, expect, it } from 'vitest';
import { setLanguage, type TranslateFn } from '$lib/i18n';
import type {
  MonitorCheckRule,
  MonitorObject,
  MonitorObjectException,
  MonitorObjectMetric,
} from '$lib/api/types';
import {
  KIND_ORDER,
  STATUS_ORDER,
  attributeLabel,
  badSinceText,
  coverage,
  exceptionMark,
  formatValue,
  groupObjects,
  isHidden,
  isProblem,
  isSkipped,
  isUnchecked,
  kindLabel,
  leadMetric,
  meterOf,
  metricLabel,
  metricText,
  objectId,
  problems,
  ruleKey,
  sinceText,
  sortObjects,
  statusCounts,
  statusLabel,
  statusRank,
  thresholdText,
  tiles,
  uniqueObjects,
  OBJECT_PAGE,
  OBJECT_PAGES_MAX,
  objectsCapped,
} from './monitorObjects';

function obj(name: string, status: string, kind = 'mount', over: Partial<MonitorObject> = {}) {
  return {
    checkId: 'c1',
    checkName: 'Agent',
    serverId: 's1',
    key: `${kind}:${name}`,
    kind,
    name,
    status,
    reason: '',
    since: '2026-11-30T08:00:00',
    badSince: null,
    stable: true,
    goneAt: null,
    lastCheck: null,
    exception: null,
    metrics: [],
    attributes: [],
    ...over,
  } as MonitorObject;
}

function exc(effect: MonitorObjectException['effect']): MonitorObjectException {
  return {
    source: 'exception',
    effect,
    setting: null,
    id: 'e1',
    scopeKind: 'object',
    reason: null,
    unstable: false,
  };
}

function metric(over: Partial<MonitorObjectMetric>): MonitorObjectMetric {
  return {
    key: 'temp',
    value: 41,
    unit: '°C',
    warn: null,
    crit: null,
    below: null,
    status: null,
    ...over,
  };
}

const names = (list: readonly MonitorObject[]) => list.map((o) => o.name);

const DICT: Record<string, string> = {
  'monitoring.objects.status.notCollected': 'nicht erhoben',
  'monitoring.objects.kind.guestBackup': 'Gast-Sicherung',
  'monitoring.objects.metric.temp': 'Temperatur',
  'monitoring.objects.attribute.composeProject': 'Compose-Projekt',
  'monitoring.objects.value.yes': 'ja',
  'monitoring.objects.threshold.warn': 'Warnung ab {value}',
  'monitoring.objects.threshold.warnBelow': 'Warnung unter {value}',
  'monitoring.objects.threshold.crit': 'kritisch ab {value}',
  'monitoring.objects.threshold.critBelow': 'kritisch unter {value}',
  'monitoring.objects.since.justNow': 'seit gerade eben',
  'monitoring.objects.since.minutes': 'seit {count} min',
  'monitoring.objects.since.hours': 'seit {count} h',
  'monitoring.objects.since.day': 'seit 1 Tag',
  'monitoring.objects.since.days': 'seit {count} Tagen',
  'monitoring.objects.since.date': 'seit {date}',
  'monitoring.objects.badSince': 'nicht ok {since}',
  'monitoring.objects.effect.noRating': 'prüfen, nicht bewerten',
  'monitoring.objects.exception.mark': 'Ausnahme: {effect}',
  'monitoring.objects.exception.setting': 'Einstellung des Checks: {effect}',
};

// A dictionary with only some entries: a missing one comes back as its key, as translate does.
const t: TranslateFn = (key, vars = {}) =>
  (DICT[key] ?? key).replace(/\{(\w+)\}/g, (_, v: string) => String(vars[v]));

beforeEach(() => {
  setLanguage('de');
});

describe('objectsCapped', () => {
  const rows = (n: number) => Array.from({ length: n }, () => ({}));
  it('is set from the cap on, not below it', () => {
    expect(objectsCapped(rows(OBJECT_PAGE * OBJECT_PAGES_MAX - 1))).toBe(false);
    expect(objectsCapped(rows(OBJECT_PAGE * OBJECT_PAGES_MAX))).toBe(true);
  });
});

describe('rank and exceptions', () => {
  it('ranks the server vocabulary worst first', () => {
    expect(STATUS_ORDER.map(statusRank)).toEqual([0, 1, 2, 3, 4, 5]);
    expect(statusRank('critical')).toBeLessThan(statusRank('not_collected'));
  });

  it('ranks a status it does not know as critical', () => {
    expect(statusRank('stale')).toBe(statusRank('critical'));
  });

  it.each([
    ['skip', true],
    ['no_rating', true],
    ['no_notify', false],
  ] as const)('an exception with effect %s hides: %s', (effect, hidden) => {
    expect(isHidden(obj('a', 'ok', 'mount', { exception: exc(effect) }))).toBe(hidden);
  });

  it.each([
    ['skip', 'server', true, true],
    ['skip', 'check', true, true],
    ['skip', 'object', true, false],
    ['no_rating', 'server', false, false],
  ] as const)('%s on a %s: unchecked %s, its check stopped %s', (effect, scopeKind, un, stop) => {
    const o = obj('a', 'not_collected', 'mount', { exception: { ...exc(effect), scopeKind } });
    expect([isUnchecked(o), isSkipped(o)]).toEqual([un, stop]);
  });

  it('a check whose setting leaves the object out runs', () => {
    const o = obj('a', 'not_collected', 'mount', {
      exception: { ...exc('skip'), source: 'setting' },
    });
    expect([isUnchecked(o), isSkipped(o)]).toEqual([false, false]);
  });

  it('an object without exception is not hidden', () => {
    expect(isHidden(obj('a', 'critical'))).toBe(false);
  });

  it.each([
    ['critical', true],
    ['warning', true],
    ['unknown', true],
    ['stale', true],
    ['info', false],
    ['not_collected', false],
    ['ok', false],
  ])('status %s is a problem: %s', (status, problem) => {
    expect(isProblem(obj('a', status))).toBe(problem);
  });

  it('a hidden object is no problem, one without notification is', () => {
    expect(isProblem(obj('a', 'critical', 'mount', { exception: exc('no_rating') }))).toBe(false);
    expect(isProblem(obj('a', 'critical', 'mount', { exception: exc('no_notify') }))).toBe(true);
  });
});

describe('rows', () => {
  it('name a row by its check and its key', () => {
    const a = obj('/var', 'ok');
    const b = obj('/var', 'ok', 'mount', { checkId: 'c2' });
    expect(a.key).toBe(b.key);
    expect(objectId(a)).not.toBe(objectId(b));
    // Paired: the same object of the same check is the same row, whatever its state.
    expect(objectId(obj('/var', 'critical'))).toBe(objectId(a));
  });

  it('never run a check id into the key', () => {
    const a = obj('x', 'ok', 'mount', { checkId: 'c1', key: 'a/b' });
    const b = obj('x', 'ok', 'mount', { checkId: 'c1/a', key: 'b' });
    expect(objectId(a)).not.toBe(objectId(b));
  });

  it('are kept once, the later entry at the place of the first', () => {
    const first = obj('/var', 'ok');
    const other = obj('/var', 'ok', 'mount', { checkId: 'c2' });
    const later = obj('/var', 'critical');
    expect(uniqueObjects([first, other, later])).toEqual([later, other]);
    expect(uniqueObjects([first, other])).toEqual([first, other]);
  });
});

describe('sortObjects', () => {
  const list = [
    obj('/srv', 'ok'),
    obj('/data10', 'warning'),
    obj('/skip', 'critical', 'mount', { exception: exc('skip') }),
    obj('/data2', 'warning'),
    obj('/boot', 'critical', 'mount', { exception: exc('no_notify') }),
    obj('/a-hidden', 'ok', 'mount', { exception: exc('no_rating') }),
    obj('/var', 'not_collected'),
  ];

  it('by state: worst first, ties by name in natural order, hidden last', () => {
    expect(names(sortObjects(list, 'state'))).toEqual([
      '/boot',
      '/data2',
      '/data10',
      '/var',
      '/srv',
      '/a-hidden',
      '/skip',
    ]);
  });

  it('by name: hidden still last', () => {
    expect(names(sortObjects(list, 'name'))).toEqual([
      '/boot',
      '/data2',
      '/data10',
      '/srv',
      '/var',
      '/a-hidden',
      '/skip',
    ]);
  });

  it('a name tie falls to the key, and the input stays as it was', () => {
    const a = obj('x', 'ok', 'mount', { key: 'b' });
    const b = obj('x', 'ok', 'mount', { key: 'a' });
    const input = [a, b];
    expect(sortObjects(input, 'state')).toEqual([b, a]);
    expect(input).toEqual([a, b]);
  });
});

describe('statusCounts', () => {
  it('counts the rated objects per status, the hidden apart', () => {
    const s = statusCounts([
      obj('a', 'ok'),
      obj('b', 'ok'),
      obj('c', 'warning'),
      obj('d', 'stale'),
      obj('e', 'critical', 'mount', { exception: exc('skip') }),
      obj('f', 'info', 'mount', { exception: exc('no_notify') }),
    ]);
    expect(s).toEqual({
      counts: { critical: 1, warning: 1, unknown: 0, info: 1, not_collected: 0, ok: 2 },
      hidden: 1,
      total: 6,
    });
  });
});

describe('groupObjects', () => {
  const LABEL: Record<string, string> = { cpu: 'Z-CPU', memory: 'A-Speicher' };
  const label = (k: string) => LABEL[k] ?? k;

  it('by state: groups with problems first, ties in the fixed kind order', () => {
    const groups = groupObjects(
      [
        obj('m', 'ok', 'memory'),
        obj('c', 'ok', 'cpu'),
        obj('d1', 'ok', 'disk'),
        obj('d2', 'warning', 'disk'),
        obj('z', 'ok', 'zfs-future'),
        obj('a', 'ok', 'apt-future'),
      ],
      'state',
      label,
    );
    expect(groups.map((g) => g.kind)).toEqual([
      'disk',
      'cpu',
      'memory',
      'apt-future',
      'zfs-future',
    ]);
    expect(groups[0]).toMatchObject({ worst: 'warning', total: 2 });
    expect(names(groups[0].objects)).toEqual(['d2', 'd1']);
  });

  it('by name: groups by their label, objects by name', () => {
    const groups = groupObjects(
      [obj('c2', 'critical', 'cpu'), obj('c1', 'ok', 'cpu'), obj('m', 'ok', 'memory')],
      'name',
      label,
    );
    expect(groups.map((g) => g.kind)).toEqual(['memory', 'cpu']);
    expect(names(groups[1].objects)).toEqual(['c1', 'c2']);
  });

  it('worst skips hidden objects and is ok when all are hidden', () => {
    const [g] = groupObjects(
      [obj('a', 'critical', 'disk', { exception: exc('skip') }), obj('b', 'not_collected', 'disk')],
      'state',
      label,
    );
    expect(g.worst).toBe('not_collected');
    const [h] = groupObjects(
      [obj('a', 'critical', 'disk', { exception: exc('no_rating') })],
      'state',
      label,
    );
    expect(h).toMatchObject({ worst: 'ok', hidden: 1 });
  });

  it('knows every kind the server sends', () => {
    expect(KIND_ORDER).toEqual(
      expect.arrayContaining([
        'cpu',
        'memory',
        'mount',
        'sensor',
        'disk',
        'pool',
        'updates',
        'reboot',
        'clock',
        'service',
        'container',
        'guest-backup',
        'check',
      ]),
    );
  });
});

describe('leadMetric', () => {
  const metric = (key: string, status: MonitorObjectMetric['status']): MonitorObjectMetric => ({
    key,
    value: 1,
    unit: null,
    warn: null,
    crit: null,
    below: null,
    status,
  });
  const lead = (...metrics: MonitorObjectMetric[]) =>
    leadMetric(obj('sdb', 'warning', 'disk', { metrics }))?.key;

  it('is the metric with the worst state, not the first', () => {
    expect(lead(metric('temp', 'ok'), metric('pending', 'warning'))).toBe('pending');
    expect(
      lead(metric('temp', 'warning'), metric('pending', 'critical'), metric('wear', 'critical')),
    ).toBe('pending');
  });

  it('stays the first one while none is worse, a metric without a state included', () => {
    expect(lead(metric('temp', 'ok'), metric('pending', 'ok'))).toBe('temp');
    expect(lead(metric('used', null), metric('free', 'ok'))).toBe('used');
    expect(lead(metric('used', null), metric('free', null))).toBe('used');
  });

  it('is nothing for an object without metrics', () => {
    expect(lead()).toBeUndefined();
  });
});

describe('problems, coverage, tiles', () => {
  const list = [
    obj('cpu', 'warning', 'cpu'),
    obj('memory', 'ok', 'memory'),
    obj('/', 'critical'),
    obj('/x', 'critical', 'mount', { exception: exc('skip') }),
    obj('/y', 'info'),
    obj('/z', 'not_collected'),
    obj('updates-a', 'ok', 'updates', { exception: exc('no_rating') }),
    obj('updates-b', 'unknown', 'updates'),
    obj('updates-c', 'warning', 'updates'),
  ];

  it('problems: rated problems, worst first', () => {
    expect(names(problems(list))).toEqual(['/', 'cpu', 'updates-c', 'updates-b']);
  });

  it('coverage: watched, hidden, not collected', () => {
    expect(coverage(list)).toEqual({ watched: 6, hidden: 2, notCollected: 1 });
  });

  it('tiles: per vital kind its worst rated object, in tile order', () => {
    expect(names(tiles(list))).toEqual(['cpu', 'memory', 'updates-c']);
  });

  it('tiles: a hidden object is no tile', () => {
    expect(tiles([obj('r', 'warning', 'reboot', { exception: exc('skip') })])).toEqual([]);
  });
});

describe('labels', () => {
  it('translate through the spelled-out keys', () => {
    expect(statusLabel(t, 'not_collected')).toBe('nicht erhoben');
    expect(kindLabel(t, 'guest-backup')).toBe('Gast-Sicherung');
    expect(metricLabel(t, 'temp')).toBe('Temperatur');
    expect(attributeLabel(t, 'compose_project')).toBe('Compose-Projekt');
  });

  it('fall back to the server key without a dictionary entry', () => {
    expect(statusLabel(t, 'warning')).toBe('warning');
    expect(kindLabel(t, 'zfs-future')).toBe('zfs-future');
    expect(metricLabel(t, 'iops')).toBe('iops');
    expect(attributeLabel(t, 'firmware')).toBe('firmware');
  });
});

describe('values', () => {
  it('formats a number in the locale with its unit', () => {
    expect(formatValue(t, metric({ value: 12.345, unit: '%' }))).toBe('12,3 %');
    setLanguage('en');
    expect(formatValue(t, metric({ value: 1234.5, unit: null }))).toBe('1,234.5');
  });

  it('words yes and no, other strings as sent', () => {
    expect(formatValue(t, metric({ value: 'yes', unit: null }))).toBe('ja');
    expect(formatValue(t, metric({ value: 'no', unit: null }))).toBe('no');
    expect(formatValue(t, metric({ value: 'restarting', unit: null }))).toBe('restarting');
  });

  it('names the thresholds, lower bounds with "unter"', () => {
    expect(thresholdText(t, metric({ warn: 55, crit: 60 }))).toBe('Warnung ab 55, kritisch ab 60');
    expect(thresholdText(t, metric({ warn: 20.25, crit: null, below: true }))).toBe(
      'Warnung unter 20,3',
    );
    expect(thresholdText(t, metric({ warn: null, crit: 5, below: true }))).toBe('kritisch unter 5');
    expect(thresholdText(t, metric({}))).toBe('');
  });

  it('a value with its threshold in brackets, without one bare', () => {
    expect(metricText(t, metric({ warn: 55, crit: 60 }))).toBe(
      '41 °C (Warnung ab 55, kritisch ab 60)',
    );
    expect(metricText(t, metric({}))).toBe('41 °C');
    expect(metricText(t, metric({ warn: 0, crit: null }))).toBe('41 °C (Warnung ab 0)');
  });
});

describe('meterOf', () => {
  it('runs a percentage to 100, the limits where they are', () => {
    expect(meterOf(metric({ value: 72, unit: '%', warn: 80, crit: 90 }))).toEqual({
      fill: 72,
      warn: 80,
      crit: 90,
      zone: { from: 80, to: 100 },
    });
  });

  it('runs anything else a quarter past the largest of value and limits', () => {
    // 60 °C critical: the bar ends at 75.
    const s = meterOf(metric({ value: 41, warn: 55, crit: 60 }));
    expect(s?.fill).toBeCloseTo((41 / 75) * 100);
    expect(s?.warn).toBeCloseTo((55 / 75) * 100);
    expect(s?.crit).toBeCloseTo(80);
    expect(s?.zone.from).toBeCloseTo((55 / 75) * 100);
    expect(s?.zone.to).toBe(100);
    // A value past the limits stretches the bar, and stays inside it.
    expect(meterOf(metric({ value: 90, warn: 55, crit: 60 }))?.fill).toBeCloseTo(80);
  });

  it('puts the bad side left of the higher limit for a lower bound', () => {
    // 8 GB free, warning under 20, critical under 10: the bar ends at 25.
    expect(meterOf(metric({ value: 8, unit: 'GB', warn: 20, crit: 10, below: true }))).toEqual({
      fill: 32,
      warn: 80,
      crit: 40,
      zone: { from: 0, to: 80 },
    });
    expect(meterOf(metric({ value: 3, unit: null, crit: 5, below: true }))).toEqual({
      fill: 48,
      warn: null,
      crit: 80,
      zone: { from: 0, to: 80 },
    });
  });

  it('keeps the fill inside the bar', () => {
    expect(meterOf(metric({ value: 130, unit: '%', warn: 80, crit: 90 }))?.fill).toBe(100);
    expect(meterOf(metric({ value: -4, unit: '%', warn: 80, crit: null }))?.fill).toBe(0);
  });

  it('has no bar without a threshold, for a word, or on an empty scale', () => {
    expect(meterOf(metric({}))).toBeNull();
    expect(meterOf(metric({ value: 'yes', unit: null, warn: 1, crit: null }))).toBeNull();
    expect(meterOf(metric({ value: 0, unit: null, warn: 0, crit: 0 }))).toBeNull();
  });
});

describe('since', () => {
  const now = new Date('2026-11-30T12:00:00Z');
  const ago = (ms: number) => new Date(now.getTime() - ms).toISOString();
  const MIN = 60_000;

  it('words the age in steps, after 30 days the date', () => {
    expect(sinceText(t, ago(30_000), now)).toBe('seit gerade eben');
    expect(sinceText(t, ago(MIN), now)).toBe('seit 1 min');
    expect(sinceText(t, ago(59 * MIN), now)).toBe('seit 59 min');
    expect(sinceText(t, ago(60 * MIN), now)).toBe('seit 1 h');
    expect(sinceText(t, ago(23 * 60 * MIN + 59 * MIN), now)).toBe('seit 23 h');
    expect(sinceText(t, ago(24 * 60 * MIN), now)).toBe('seit 1 Tag');
    expect(sinceText(t, ago(29 * 24 * 60 * MIN), now)).toBe('seit 29 Tagen');
    // A local date, as the text shows it in the zone of the machine.
    expect(sinceText(t, new Date(2026, 9, 1, 12).toISOString(), now)).toBe('seit 1.10.2026');
  });

  it('is empty for a value that is no date', () => {
    expect(sinceText(t, 'gestern', now)).toBe('');
  });

  it('names the turn to bad only when it came before the last change', () => {
    const since = ago(2 * 60 * MIN);
    expect(badSinceText(t, { since, badSince: ago(3 * 24 * 60 * MIN) }, now)).toBe(
      'nicht ok seit 3 Tagen',
    );
    expect(badSinceText(t, { since, badSince: since }, now)).toBe('');
    expect(badSinceText(t, { since, badSince: null }, now)).toBe('');
  });
});

describe('exceptionMark', () => {
  it('names the effect and the reason of an exception', () => {
    expect(exceptionMark(t, exc('no_rating'))).toBe('Ausnahme: prüfen, nicht bewerten');
    expect(exceptionMark(t, { ...exc('no_rating'), reason: 'Wartung' })).toBe(
      'Ausnahme: prüfen, nicht bewerten · Wartung',
    );
  });

  it('says a setting of the check, and an unknown effect as sent', () => {
    const setting: MonitorObjectException = {
      ...exc('skip'),
      source: 'setting',
      id: null,
      scopeKind: null,
      setting: 'exclude_fs',
    };
    expect(exceptionMark(t, setting)).toBe('Einstellung des Checks: skip');
    expect(exceptionMark(t, exc('pause' as MonitorObjectException['effect']))).toBe(
      'Ausnahme: pause',
    );
  });
});

describe('ruleKey', () => {
  const rule = (key: string | undefined) =>
    ({ key, field: 'used_pct', level: 'warning' }) as unknown as MonitorCheckRule;

  it('names a rule by its key, else by field and level, as the server does', () => {
    expect(ruleKey(rule('disk_warn'))).toBe('disk_warn');
    expect(ruleKey(rule(undefined))).toBe('used_pct.warning');
    // An empty key counts as none on the server (`or`).
    expect(ruleKey(rule(''))).toBe('used_pct.warning');
  });
});
