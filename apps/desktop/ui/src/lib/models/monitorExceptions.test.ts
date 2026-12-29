// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// arch-monitoring-neu-p2b T8 (R-1885, R-1826): what the exception dialog offers and previews,
// against the monitoring service it mirrors. The matrix, the condition scopes and the bindable
// kinds are read from the service's own source; the pattern cases carry what Python's
// fnmatch.fnmatchcase answers (3.13); the window cases follow maintenance._weekly_active and the
// state cases the order of exception_scope.exception_state. T9: the groups of the list of hidden
// things and the review reasons, against exception_scope.review_reason.

import { describe, expect, it } from 'vitest';
import { readFileSync } from 'fs';
import { dirname, join } from 'path';
import { fileURLToPath } from 'url';
import { get } from 'svelte/store';
import type { MonitorException, MonitorObject } from '$lib/api/types';
import { setLanguage, t } from '$lib/i18n';
import {
  BINDABLE_KINDS,
  CLUSTER_KIND,
  CONDITION_SCOPES,
  SCOPES,
  SCOPE_EFFECTS,
  clusterOf,
  coveredKeys,
  covers,
  defaultEffect,
  draftProblem,
  draftState,
  effectLabel,
  fnmatchcase,
  hiddenGroup,
  holderOf,
  holderText,
  inWindow,
  localTime,
  objectRef,
  objectsText,
  reasonText,
  reportedValue,
  reviewText,
  scopeText,
  toInput,
  unmask,
  windowDuration,
  windowEnd,
  type CoverContext,
  type ExceptionDraft,
  type ScopeTarget,
} from './monitorExceptions';
import { localInputToUtcIso, utcIsoToLocalInput } from '$lib/utils/localTime';

const HERE = dirname(fileURLToPath(import.meta.url));
const APP = join(HERE, '..', '..', '..', '..', '..', 'monitoring', 'app');

function pyTuple(source: string, name: string): string[] {
  const m = new RegExp(`^${name} = \\(([^)]*)\\)`, 'm').exec(source);
  if (!m) throw new Error(`${name} not found`);
  return [...m[1].matchAll(/"([^"]+)"/g)].map((x) => x[1]);
}

const NOW = new Date('2026-11-30T12:00:00Z'); // a Monday

function obj(over: Partial<MonitorObject>): MonitorObject {
  return {
    checkId: 'c-mount',
    checkName: 'Platten',
    serverId: 's1',
    key: 'k',
    kind: 'mount',
    name: 'n',
    status: 'ok',
    reason: '',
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

const VAR = obj({ key: 'var', name: '/var', pattern: '/var' });
const VARLOG = obj({ key: 'varlog', name: '/var/log', pattern: '/var/log' });
const OLD = obj({ key: 'old', name: '/old', pattern: '/old', goneAt: '2026-11-29T00:00:00Z' });
const NGINX = obj({
  checkId: 'c-svc',
  serverId: 's2',
  key: 'nginx',
  kind: 'service',
  name: 'nginx',
  pattern: 'nginx',
  status: 'warning',
  metrics: [
    { key: 'restarts', value: 58, unit: null, warn: null, crit: null, below: null, status: null },
  ],
});
// A disk is named with its model; the pattern names it by its device, as its checker does.
const SDA = obj({
  checkId: 'c-smart',
  key: 'sda',
  kind: 'disk',
  name: 'sda Samsung 870',
  pattern: 'sda',
});
const CENTRAL = obj({ checkId: 'c-http', serverId: null, key: 'http', kind: 'http', name: 'web' });
const OBJECTS = [VAR, VARLOG, OLD, NGINX, SDA, CENTRAL];

const CTX: CoverContext = {
  checkType: (id) =>
    ({ 'c-mount': 'disk', 'c-svc': 'service', 'c-smart': 'smart', 'c-http': 'http' })[id],
  tags: (id) => ({ s1: ['db'], s2: ['web'] })[id] ?? [],
};

function target(over: Partial<ScopeTarget>): ScopeTarget {
  return {
    scopeKind: 'check',
    scopeValue: null,
    objectKind: null,
    objectPattern: null,
    tag: null,
    ...over,
  };
}

function keys(t: ScopeTarget): string[] {
  return [...coveredKeys(t, OBJECTS, CTX)].map((k) => k.split('\u0000')[1]).sort();
}

function draft(over: Partial<ExceptionDraft> = {}): ExceptionDraft {
  return {
    scopeKind: 'check',
    scopeValue: 'c-mount',
    objectKind: null,
    objectPattern: null,
    tag: null,
    effect: 'no_notify',
    ruleKey: null,
    duration: { kind: 'permanent' },
    bound: null,
    condition: null,
    reason: '',
    enabled: true,
    ...over,
  };
}

describe('the matrix of the monitoring service', () => {
  const schemas = readFileSync(join(APP, 'schemas.py'), 'utf-8');

  it('offers every scope and, per effect, exactly the scopes EFFECT_SCOPES takes', () => {
    expect([...SCOPES].sort()).toEqual(pyTuple(schemas, 'EXCEPTION_SCOPES').sort());
    const block = /^EFFECT_SCOPES = \{([\s\S]*?)^\}/m.exec(schemas)?.[1] ?? '';
    const server = Object.fromEntries(
      [...block.matchAll(/"(\w+)": \(([^)]*)\)/g)].map((m) => [
        m[1],
        [...m[2].matchAll(/"([^"]+)"/g)].map((x) => x[1]).sort(),
      ]),
    );
    expect(Object.keys(server).sort()).toEqual(pyTuple(schemas, 'EXCEPTION_EFFECTS').sort());
    for (const [effect, scopes] of Object.entries(server)) {
      expect(SCOPES.filter((s) => SCOPE_EFFECTS[s].includes(effect as 'skip')).sort()).toEqual(
        scopes,
      );
    }
    // "Only for me" is a hub mute of the server, no effect the service knows.
    expect(SCOPES.filter((s) => SCOPE_EFFECTS[s].includes('mute_me'))).toEqual(['server']);
  });

  it('lists the gentler effect first and starts each scope with one it takes', () => {
    const order = ['no_notify', 'no_rating', 'skip', 'mute_me'];
    for (const s of SCOPES) {
      expect(SCOPE_EFFECTS[s]).toEqual(order.filter((e) => SCOPE_EFFECTS[s].includes(e as 'skip')));
      expect(SCOPE_EFFECTS[s]).toContain(defaultEffect(s));
    }
    expect(SCOPES.filter((s) => defaultEffect(s) === 'no_rating')).toEqual([
      'object',
      'cluster',
      'rule',
    ]);
  });

  it('knows the one kind a cluster exception takes', () => {
    const refused = /scope_kind == "cluster" and self\.object_kind != "([^"]+)"/.exec(schemas);
    expect(refused?.[1]).toBe(CLUSTER_KIND);
  });

  it('hangs a condition only on the scopes CONDITION_SCOPES names', () => {
    expect([...CONDITION_SCOPES].sort()).toEqual(pyTuple(schemas, 'CONDITION_SCOPES').sort());
  });

  it('binds only the kinds exception_scope.BINDABLE_KINDS names', () => {
    const scope = readFileSync(join(APP, 'exception_scope.py'), 'utf-8');
    expect([...BINDABLE_KINDS].sort()).toEqual(pyTuple(scope, 'BINDABLE_KINDS').sort());
  });
});

describe('object patterns', () => {
  it('unmasks a pattern that names one object, and none with a wildcard', () => {
    expect(unmask('CPU-Temperatur')).toBe('CPU-Temperatur');
    expect(unmask('a[*]b[?]c[[]d')).toBe('a*b?c[d');
    expect(unmask('/var/*')).toBeNull();
    expect(unmask('sd?')).toBeNull();
    expect(unmask('a[x]')).toBeNull();
  });

  it.each([
    ['sda', 'sd?', true],
    ['sdab', 'sd?', false],
    ['/var/log', '/var/*', true],
    ['/var/log/x', '/var/*', true],
    ['a[b', 'a[b', true],
    ['ab', 'a[!c]', true],
    ['ac', 'a[!c]', false],
    [']', '[]]', true],
    ['b', '[z-a]', false],
    ['a', '[z-a]', false],
    ['x.log', '*.LOG', false],
    ['^', '[^a]', true],
    ['b', '[^a]', false],
    ['a', '[^a]', true],
    ['-', '[a-c-e]', true],
    ['d', '[a-c-e]', false],
    ['a.b', 'a.b', true],
    ['axb', 'a.b', false],
    ['\\', '[\\]', true],
    ['[', '[[]', true],
    ['*', '[*]', true],
    ['x', '[*]', false],
    ['ab\nc', 'ab*', true],
    ['a!', 'a[!]', false],
    ['a!', 'a[!]]', true],
  ])('fnmatchcase(%j, %j) is %s as in Python', (name, pattern, expected) => {
    expect(fnmatchcase(name, pattern)).toBe(expected);
  });
});

describe('which objects a scope takes in', () => {
  it('an object exception: its check and kind, by the name the pattern names', () => {
    const one = target({ scopeKind: 'object', scopeValue: 'c-mount', objectKind: 'mount' });
    expect(keys({ ...one, objectPattern: '/var' })).toEqual(['var']);
    expect(keys({ ...one, objectPattern: '/var*' })).toEqual(['var', 'varlog']);
    expect(keys({ ...one, objectPattern: '/var*', objectKind: 'disk' })).toEqual([]);
    expect(keys({ ...one, objectPattern: '/var*', scopeValue: 'c-svc' })).toEqual([]);
    expect(
      keys({
        scopeKind: 'object',
        scopeValue: 'c-smart',
        objectKind: 'disk',
        objectPattern: 'sd?',
        tag: null,
      }),
    ).toEqual(['sda']);
    // An object of a kind no exception takes carries no pattern.
    expect(covers({ ...one, objectPattern: '*' }, { ...VAR, pattern: null }, CTX)).toBe(false);
  });

  it('a rule and a check: the objects of the check, none gone', () => {
    expect(covers(target({ scopeValue: 'c-mount' }), OLD, CTX)).toBe(true);
    expect(keys(target({ scopeValue: 'c-mount' }))).toEqual(['var', 'varlog']);
    expect(keys(target({ scopeKind: 'rule', scopeValue: 'c-mount' }))).toEqual(['var', 'varlog']);
  });

  it('a check type: on every server, or only on servers with its tag', () => {
    const type = target({ scopeKind: 'check_type', scopeValue: 'disk' });
    expect(keys(type)).toEqual(['var', 'varlog']);
    expect(keys({ ...type, tag: 'db' })).toEqual(['var', 'varlog']);
    expect(keys({ ...type, tag: 'web' })).toEqual([]);
    expect(keys(target({ scopeKind: 'check_type', scopeValue: 'http', tag: 'db' }))).toEqual([]);
  });

  it('a server, a tag and all', () => {
    expect(keys(target({ scopeKind: 'server', scopeValue: 's2' }))).toEqual(['nginx']);
    expect(keys(target({ scopeKind: 'tag', scopeValue: 'db' }))).toEqual(['sda', 'var', 'varlog']);
    expect(keys(target({ scopeKind: 'tag', scopeValue: null }))).toEqual([]);
    expect(keys(target({ scopeKind: 'all' }))).toEqual(['http', 'nginx', 'sda', 'var', 'varlog']);
  });

  it('a cluster: its guest on every node, whatever check or server reports it', () => {
    const cluster = { key: 'cluster', value: 'pve-main' };
    const guest = (over: Partial<MonitorObject>) =>
      obj({
        checkId: 'c-pve-1',
        key: 'vm-101',
        kind: 'guest-backup',
        name: 'VM 101 (web)',
        pattern: '101',
        attributes: [cluster],
        ...over,
      });
    const here = guest({});
    const there = guest({ checkId: 'c-pve-2', serverId: 's2', key: 'vm-101-b' });
    const gone = guest({ checkId: 'c-pve-3', key: 'vm-101-c', goneAt: '2026-11-29T00:00:00Z' });
    const others = [
      guest({ key: 'vm-102', pattern: '102' }),
      guest({ checkId: 'c-pve-4', key: 'other', attributes: [{ ...cluster, value: 'pve-lab' }] }),
      guest({ checkId: 'c-pve-5', key: 'lone', attributes: [] }),
      // The exception takes guests alone, even where another kind names the cluster.
      guest({ key: 'storage', kind: 'pool' }),
    ];
    const one = target({
      scopeKind: 'cluster',
      scopeValue: 'pve-main',
      objectKind: 'guest-backup',
      objectPattern: '101',
    });
    expect([...coveredKeys(one, [here, there, gone, ...others], CTX)].sort()).toEqual(
      [objectRef(here), objectRef(there)].sort(),
    );
    // Without a name it takes in nothing, not every guest of a lone node.
    expect(covers({ ...one, scopeValue: null }, guest({ attributes: [] }), CTX)).toBe(false);
    expect(clusterOf(here)).toBe('pve-main');
    expect(clusterOf(guest({ attributes: [] }))).toBeNull();
    expect(clusterOf(guest({ attributes: [{ ...cluster, value: '' }] }))).toBeNull();
    expect(clusterOf(guest({ kind: 'pool' }))).toBeNull();
  });

  it('names an object by its check and key', () => {
    expect(objectRef(VAR)).toBe('c-mount\u0000var');
  });
});

describe('the exception that holds a check and that its switch does not end', () => {
  const ctx: CoverContext = { checkType: () => 'probe', tags: () => ['prod'] };
  const check = { id: 'c1', serverId: 's1', enabled: false };
  const skip = (over: Partial<MonitorException>): MonitorException =>
    ({
      effect: 'skip',
      state: 'active',
      scopeKind: 'server',
      scopeValue: 's1',
      durationKind: 'permanent',
      tag: null,
      reason: null,
      ...over,
    }) as MonitorException;
  const own = skip({ scopeKind: 'check', scopeValue: 'c1' });
  const ownWindow = { ...own, durationKind: 'weekly' as const };
  const type = skip({ scopeKind: 'check_type', scopeValue: 'probe' });
  const tag = skip({ scopeKind: 'tag', scopeValue: 'prod' });
  const held = (exception: Partial<MonitorException>) =>
    obj({ exception: { source: 'exception', ...exception } as MonitorObject['exception'] });

  it('is the narrowest, whatever the order they come in', () => {
    const all = [tag, skip({}), type, ownWindow];
    for (const list of [all, [...all].reverse()]) {
      expect(holderOf(check, undefined, list, ctx)?.scopeKind).toBe('check');
      const wide = list.filter((e) => e !== ownWindow);
      expect(holderOf(check, undefined, wide, ctx)?.scopeKind).toBe('check_type');
    }
  });

  it('is not the permanent one of the check, which the switch ends, but the one beside it', () => {
    expect(holderOf(check, held(own), [own], ctx)).toBeNull();
    expect(holderOf(check, held(own), [own, skip({})], ctx)?.scopeKind).toBe('server');
  });

  it('is named by an object of the check where the exceptions are not known', () => {
    const wide = skip({ reason: 'Umbau' });
    expect(holderOf(check, held(wide), [], ctx)).toEqual({ scopeKind: 'server', reason: 'Umbau' });
    // Without them a window of the check and its switch look the same.
    expect(holderOf(check, held(ownWindow), [], ctx)).toBeNull();
    expect(holderOf(check, held(skip({ scopeKind: 'object' })), [], ctx)).toBeNull();
    expect(holderOf(check, held(skip({ effect: 'no_rating' })), [], ctx)).toBeNull();
    expect(holderOf(check, undefined, [], ctx)).toBeNull();
  });

  it('is none for a check that runs, nor for one of another server or type', () => {
    expect(holderOf({ ...check, enabled: true }, held(skip({})), [skip({})], ctx)).toBeNull();
    const elsewhere = [
      skip({ scopeValue: 's2' }),
      skip({ scopeKind: 'check_type', scopeValue: 'tcp' }),
      { ...type, tag: 'lab' },
      skip({ scopeKind: 'tag', scopeValue: 'lab' }),
      { ...ownWindow, scopeValue: 'c2' },
    ];
    expect(holderOf(check, undefined, elsewhere, ctx)).toBeNull();
    // A check without a server has no tags.
    expect(holderOf({ ...check, serverId: null }, undefined, [tag], ctx)).toBeNull();
  });

  it('reads with its reason, where it has one', () => {
    setLanguage('de');
    expect(holderText(get(t), { scopeKind: 'server', reason: null })).toBe(
      'Eine Ausnahme für den ganzen Server hält den Check an.',
    );
    expect(holderText(get(t), { scopeKind: 'server', reason: 'Umbau' })).toMatch(/Grund: Umbau$/);
  });
});

describe('weekly windows', () => {
  it('runs from `from` to `to`, past midnight onto the next day, a whole day at the same time', () => {
    expect(windowDuration('22:00', '02:00')).toBe(240);
    expect(windowDuration('02:00', '04:30')).toBe(150);
    expect(windowDuration('08:00', '08:00')).toBe(1440);
    expect(windowEnd('22:00', 240)).toBe('02:00');
    expect(windowEnd('02:00', 150)).toBe('04:30');
  });

  const monday = { weekdays: [0], startTime: '22:00', durationMinutes: 240, timezone: 'UTC' };

  it.each([
    ['2026-11-30T21:59:00Z', false],
    ['2026-11-30T22:00:00Z', true],
    ['2026-11-30T23:30:00Z', true],
    // Started on Monday, still runs on Tuesday until its end, which is not part of it.
    ['2026-12-01T01:59:00Z', true],
    ['2026-12-01T02:00:00Z', false],
    ['2026-12-01T23:00:00Z', false],
    ['2026-11-29T23:00:00Z', false],
  ])('a Monday window 22:00-02:00 at %s runs: %s', (at, expected) => {
    expect(inWindow(monday, new Date(at))).toBe(expected);
  });

  it('reads the clock of its zone, and UTC for a zone the runtime does not know', () => {
    const tuesday = { weekdays: [1], startTime: '00:00', durationMinutes: 60, timezone: 'UTC' };
    const at = new Date('2026-11-30T23:30:00Z'); // Tuesday 00:30 in Berlin
    expect(inWindow(tuesday, at)).toBe(false);
    expect(inWindow({ ...tuesday, timezone: 'Europe/Berlin' }, at)).toBe(true);
    expect(localTime(at, 'Mars/Olympus')).toEqual(localTime(at, 'UTC'));
    expect(localTime(at, 'UTC')).toEqual({ weekday: 0, minute: 23 * 60 + 30 });
  });
});

describe('the body a save sends', () => {
  it('an object exception with a binding, until a point in time', () => {
    const body = toInput(
      draft({
        scopeKind: 'object',
        objectKind: 'mount',
        objectPattern: '/var',
        effect: 'no_rating',
        duration: { kind: 'once', startsAt: null, endsAt: '2026-12-24T12:00:00.000Z' },
        bound: { metric: 'used_pct', value: 91 },
        reason: '  Tausch  ',
      }),
    );
    expect(body).toEqual({
      scope_kind: 'object',
      scope_value: 'c-mount',
      object_kind: 'mount',
      object_pattern: '/var',
      effect: 'no_rating',
      duration_kind: 'once',
      starts_at: null,
      ends_at: '2026-12-24T12:00:00.000Z',
      weekdays: [],
      start_time: null,
      duration_minutes: null,
      timezone: 'UTC',
      reason: 'Tausch',
      enabled: true,
      rule_key: null,
      tag: null,
      bound_metric: 'used_pct',
      bound_value: 91,
      condition: null,
    });
  });

  it('a cluster exception names the cluster and the guest', () => {
    const body = toInput(
      draft({
        scopeKind: 'cluster',
        scopeValue: 'pve-main',
        objectKind: 'guest-backup',
        objectPattern: '101',
        effect: 'no_rating',
      }),
    );
    expect(body).toMatchObject({
      scope_kind: 'cluster',
      scope_value: 'pve-main',
      object_kind: 'guest-backup',
      object_pattern: '101',
      effect: 'no_rating',
      bound_metric: null,
      condition: null,
    });
  });

  it('a weekly window with its days in order and its length, and a condition', () => {
    const body = toInput(
      draft({
        scopeKind: 'rule',
        ruleKey: 'used_pct.critical',
        effect: 'no_rating',
        duration: {
          kind: 'weekly',
          weekdays: [6, 0, 3],
          from: '22:00',
          to: '02:00',
          timezone: 'Europe/Berlin',
        },
        condition: { checkId: 'c-svc', objectKey: 'nginx', field: 'status', value: 'warning' },
      }),
    );
    expect(body).toMatchObject({
      scope_kind: 'rule',
      rule_key: 'used_pct.critical',
      duration_kind: 'weekly',
      weekdays: [0, 3, 6],
      start_time: '22:00',
      duration_minutes: 240,
      timezone: 'Europe/Berlin',
      starts_at: null,
      ends_at: null,
      reason: null,
      condition: { check_id: 'c-svc', object_key: 'nginx', field: 'status', value: 'warning' },
    });
  });

  it('sends only what its scope takes: no pattern, rule or tag elsewhere, no value for all', () => {
    const stray = { objectKind: 'mount', objectPattern: '/var', ruleKey: 'x', tag: 'db' };
    expect(toInput(draft({ ...stray, scopeKind: 'check' }))).toMatchObject({
      object_kind: null,
      object_pattern: null,
      rule_key: null,
      tag: null,
    });
    expect(toInput(draft({ ...stray, scopeKind: 'check_type', scopeValue: 'disk' }))).toMatchObject(
      { scope_value: 'disk', tag: 'db', rule_key: null, object_pattern: null },
    );
    expect(toInput(draft({ scopeKind: 'all', scopeValue: 'leftover' })).scope_value).toBeNull();
  });
});

describe('what keeps a draft from being saved', () => {
  it.each<[string, Partial<ExceptionDraft>, string | null]>([
    ['nothing', {}, null],
    ['a rule scope without a rule', { scopeKind: 'rule', ruleKey: null }, 'problem.rule'],
    ['a tag scope without a tag', { scopeKind: 'tag', scopeValue: null }, 'problem.tag'],
    [
      'an end not given',
      { duration: { kind: 'once', startsAt: null, endsAt: '' } },
      'problem.until',
    ],
    [
      'an end in the past',
      { duration: { kind: 'once', startsAt: null, endsAt: '2026-11-30T11:00:00.000Z' } },
      'problem.untilPast',
    ],
    [
      'an end before the start that is kept',
      {
        duration: {
          kind: 'once',
          startsAt: '2026-12-10T00:00:00Z',
          endsAt: '2026-12-05T00:00:00.000Z',
        },
      },
      'problem.untilPast',
    ],
    [
      'a window without days',
      { duration: { kind: 'weekly', weekdays: [], from: '22:00', to: '02:00', timezone: 'UTC' } },
      'problem.days',
    ],
    [
      'a window without a time',
      { duration: { kind: 'weekly', weekdays: [1], from: '', to: '02:00', timezone: 'UTC' } },
      'problem.window',
    ],
    ['a binding without a value', { bound: { metric: '', value: null } }, 'problem.metric'],
    [
      'a condition on no object',
      { condition: { checkId: '', objectKey: '', field: 'status', value: 'ok' } },
      'problem.condition',
    ],
    [
      // The service names the object of a condition by check and key.
      'a condition on a key without its check',
      { condition: { checkId: '', objectKey: 'nginx', field: 'status', value: 'ok' } },
      'problem.condition',
    ],
    [
      'a condition without a value',
      { condition: { checkId: 'c-svc', objectKey: 'nginx', field: 'restarts', value: '' } },
      'problem.condition',
    ],
  ])('%s', (_, over, expected) => {
    expect(draftProblem(draft(over), NOW)).toBe(
      expected === null ? null : `monitoring.exceptions.${expected}`,
    );
  });
});

describe('the state a draft would have', () => {
  const past = { kind: 'once' as const, startsAt: null, endsAt: '2026-11-30T11:00:00.000Z' };

  it('has ended past its end even when switched off, as exception_state orders it', () => {
    expect(draftState(draft({ duration: past }), OBJECTS, NOW)).toEqual({
      state: 'ended',
      reason: 'expired',
    });
    expect(draftState(draft({ duration: past, enabled: false }), OBJECTS, NOW)).toEqual({
      state: 'ended',
      reason: 'expired',
    });
    expect(draftState(draft({ enabled: false }), OBJECTS, NOW)).toEqual({
      state: 'resting',
      reason: 'disabled',
    });
  });

  it('rests before its start and outside its window', () => {
    const later = {
      kind: 'once' as const,
      startsAt: '2026-12-01T00:00:00Z',
      endsAt: '2026-12-02T00:00:00.000Z',
    };
    expect(draftState(draft({ duration: later }), OBJECTS, NOW)).toEqual({
      state: 'resting',
      reason: 'not_started',
    });
    const night = {
      kind: 'weekly' as const,
      weekdays: [0],
      from: '22:00',
      to: '02:00',
      timezone: 'UTC',
    };
    expect(draftState(draft({ duration: night }), OBJECTS, NOW)).toEqual({
      state: 'resting',
      reason: 'outside_window',
    });
    expect(
      draftState(draft({ duration: { ...night, from: '11:00', to: '13:00' } }), OBJECTS, NOW),
    ).toEqual({ state: 'active' });
  });

  it('reads its condition from the object it names: no data, unmet or met', () => {
    const on = (field: string, value: string, objectKey = 'nginx') =>
      draftState(draft({ condition: { checkId: 'c-svc', objectKey, field, value } }), OBJECTS, NOW);
    expect(on('status', 'warning', 'gone')).toEqual({
      state: 'resting',
      reason: 'condition_no_data',
    });
    expect(on('load', '1')).toEqual({ state: 'resting', reason: 'condition_no_data' });
    expect(on('status', 'critical')).toEqual({ state: 'resting', reason: 'condition_unmet' });
    expect(on('status', 'warning')).toEqual({ state: 'active' });
    // A number compares as JavaScript writes it, which value_text mirrors on the server.
    expect(on('restarts', '58')).toEqual({ state: 'active' });
    expect(reportedValue(NGINX, 'restarts')).toBe('58');
    expect(reportedValue(NGINX, 'status')).toBe('warning');
    expect(reportedValue(NGINX, 'load')).toBeNull();
  });
});

describe('texts', () => {
  it('names every scope, and shows one a newer service brings as it came', () => {
    for (const scope of SCOPES) expect(scopeText(get(t), scope)).not.toBe(scope);
    expect(scopeText(get(t), 'galaxy' as never)).toBe('galaxy');
  });

  it('counts objects, names the reasons of a state and the hub mute', () => {
    setLanguage('de');
    const tr = get(t);
    expect(objectsText(tr, 1)).toBe('1 Objekt');
    expect(objectsText(tr, 3)).toBe('3 Objekte');
    expect(objectsText(tr, 0)).toBe('0 Objekte');
    expect(reasonText(tr, 'outside_window')).toBe('außerhalb des Zeitfensters');
    expect(reasonText(tr, 'condition_no_data')).toBe('das Objekt der Bedingung meldet keinen Wert');
    expect(effectLabel(tr, 'mute_me')).toBe('nur für mich still');
    expect(effectLabel(tr, 'no_rating')).toBe('prüfen, nicht bewerten');
  });
});

describe('the list of hidden things', () => {
  const scope = readFileSync(join(APP, 'exception_scope.py'), 'utf-8');

  it('puts one up for review first, whatever its state, and the rest by state', () => {
    expect(hiddenGroup({ state: 'active', reviewReason: 'permanent_old' })).toBe('review');
    expect(hiddenGroup({ state: 'resting', reviewReason: 'migrated' })).toBe('review');
    expect(hiddenGroup({ state: 'active', reviewReason: null })).toBe('active');
    expect(hiddenGroup({ state: 'resting', reviewReason: null })).toBe('resting');
    expect(hiddenGroup({ state: 'ended', reviewReason: null })).toBe('ended');
  });

  it('names every reason review_reason gives, with its span of days', () => {
    const body = /^def review_reason\([\s\S]*?(?=^def )/m.exec(scope)?.[0] ?? '';
    const reasons = [...body.matchAll(/return "(\w+)"/g)].map((m) => m[1]).sort();
    expect(reasons).toEqual(['condition_gone', 'migrated', 'no_object', 'permanent_old']);
    const days = /^REVIEW_AFTER = timedelta\(days=(\d+)\)/m.exec(scope)?.[1];
    expect(days).toBeDefined();
    for (const lang of ['de', 'en'] as const) {
      setLanguage(lang);
      const tr = get(t);
      const texts = reasons.map((r) => reviewText(tr, r as 'migrated'));
      expect(new Set(texts).size).toBe(reasons.length);
      for (const text of texts) expect(text).not.toMatch(/^monitoring\./);
      expect(reviewText(tr, 'permanent_old')).toContain(days);
    }
    setLanguage('de');
    expect(reviewText(get(t), 'no_object')).toBe('betrifft kein Objekt mehr');
  });
});

describe('times between the API and a datetime-local input', () => {
  it('reads UTC with or without its Z and writes UTC back, on any host zone', () => {
    const local = utcIsoToLocalInput('2026-11-30T12:34:00Z');
    expect(local).toMatch(/^\d{4}-\d\d-\d\dT\d\d:\d\d$/);
    expect(utcIsoToLocalInput('2026-11-30T12:34:00')).toBe(local);
    expect(utcIsoToLocalInput('2026-11-30T14:34:00+02:00')).toBe(local);
    expect(utcIsoToLocalInput('2026-11-30T12:34:00+00:00')).toBe(local);
    expect(localInputToUtcIso(local)).toBe('2026-11-30T12:34:00.000Z');
    expect(utcIsoToLocalInput(null)).toBe('');
    expect(utcIsoToLocalInput('kaputt')).toBe('');
    expect(localInputToUtcIso('')).toBe('');
    expect(localInputToUtcIso('kaputt')).toBe('');
  });
});
