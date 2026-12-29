// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// What the exception dialog offers and sends (R-1885, R-1826, R-1535, R-1903; docs/features/
// arch-monitoring-neu-p2b-matrix.md, and arch-monitoring-neu-p2c.md, cluster): the scopes and
// effects the monitoring service takes, which objects an exception takes in (as count_affected in
// app/exception_scope.py counts them), the window of a weekly exception and the state a draft
// would have. The server decides: this only keeps the dialog from offering what it refuses and
// previews what it will say.

import type {
  MonitorCheck,
  MonitorException,
  MonitorExceptionEffect,
  MonitorExceptionInput,
  MonitorExceptionReviewReason,
  MonitorExceptionScope,
  MonitorExceptionStateReason,
  MonitorObject,
} from '$lib/api/types';
import type { TranslateFn } from '$lib/i18n';
import { parseServerTime } from '$lib/utils/timestamp';

/** "Only for me" is no monitoring exception: the desktop saves it as a hub server mute. */
export type DialogEffect = MonitorExceptionEffect | 'mute_me';

/** Narrow to wide (ADR 0004 §7); the dialog lists them in this order. The cluster ranks
 *  behind the tag, but takes in one guest: it stands beside the object. */
export const SCOPES: readonly MonitorExceptionScope[] = [
  'object',
  'cluster',
  'rule',
  'check',
  'check_type',
  'server',
  'tag',
  'all',
];

/** The effects each scope takes (schemas.EFFECT_SCOPES), the gentler one first. */
export const SCOPE_EFFECTS: Readonly<Record<MonitorExceptionScope, readonly DialogEffect[]>> = {
  object: ['no_notify', 'no_rating', 'skip'],
  cluster: ['no_rating'],
  rule: ['no_notify', 'no_rating'],
  check: ['no_notify', 'no_rating', 'skip'],
  check_type: ['no_notify', 'no_rating', 'skip'],
  server: ['no_notify', 'no_rating', 'skip', 'mute_me'],
  tag: ['no_notify', 'no_rating', 'skip'],
  all: ['no_notify'],
};

/** The effect a scope starts with: a part of a check is taken out of the rating, a whole
 *  check or more is only silent until the user says otherwise. */
export function defaultEffect(scope: MonitorExceptionScope): DialogEffect {
  return PART_SCOPES.includes(scope) ? 'no_rating' : 'no_notify';
}
const PART_SCOPES: readonly MonitorExceptionScope[] = ['object', 'cluster', 'rule'];

/** The scopes a condition may hang on: those with a server of their own (ADR 0004 §15). */
export const CONDITION_SCOPES: readonly MonitorExceptionScope[] = [
  'check',
  'object',
  'rule',
  'server',
];

/** The object kinds an exception can be bound to a value of (exception_scope.BINDABLE_KINDS). */
export const BINDABLE_KINDS: readonly string[] = ['mount', 'disk', 'container', 'guest-backup'];

/** The one kind a cluster exception takes (schemas.ExceptionInput). */
export const CLUSTER_KIND = 'guest-backup';

/** Whom a scope reaches, for a line that says what an exception applies to. */
export function scopeText(t: TranslateFn, scope: MonitorExceptionScope): string {
  // A newer service can know a scope this client does not: it shows as it came.
  return SCOPE_TEXT[scope] ? t(SCOPE_TEXT[scope]) : scope;
}
const SCOPE_TEXT: Record<MonitorExceptionScope, string> = {
  object: 'monitoring.objects.drawer.scope.object',
  cluster: 'monitoring.objects.drawer.scope.cluster',
  rule: 'monitoring.objects.drawer.scope.rule',
  check: 'monitoring.objects.drawer.scope.check',
  check_type: 'monitoring.objects.drawer.scope.checkType',
  server: 'monitoring.objects.drawer.scope.server',
  tag: 'monitoring.objects.drawer.scope.tag',
  all: 'monitoring.objects.drawer.scope.all',
};

/** What decides which objects an exception takes in; an exception and a draft both have it. */
export type ScopeTarget = Pick<
  MonitorException,
  'scopeKind' | 'scopeValue' | 'objectKind' | 'objectPattern' | 'tag'
>;

/** The scopes that name objects by kind and pattern. */
export const PATTERN_SCOPES: readonly MonitorExceptionScope[] = ['object', 'cluster'];

/** The cluster a guest's backup belongs to; null for one of a lone node and for every other
 *  kind: only guests have a cluster exception (schemas.ExceptionInput). */
export function clusterOf(o: Pick<MonitorObject, 'kind' | 'attributes'>): string | null {
  if (o.kind !== CLUSTER_KIND) return null;
  const name = o.attributes.find((a) => a.key === 'cluster')?.value;
  return typeof name === 'string' && name !== '' ? name : null;
}

/** What the objects alone do not say: the type of a check and the tags of a server. */
export interface CoverContext {
  checkType(checkId: string): string | undefined;
  tags(serverId: string): readonly string[];
}

const MASKED: Readonly<Record<string, string>> = { '[[]': '[', '[*]': '*', '[?]': '?' };

/** The one name a masked pattern matches; null for a pattern with a wildcard
 *  (exception_scope.unmask). */
export function unmask(pattern: string): string | null {
  let name = '';
  for (let i = 0; i < pattern.length;) {
    const c = pattern[i];
    if (c === '[') {
      const char = MASKED[pattern.slice(i, i + 3)];
      if (char === undefined) return null;
      name += char;
      i += 3;
    } else if (c === '*' || c === '?') {
      return null;
    } else {
      name += c;
      i += 1;
    }
  }
  return name;
}

// fnmatch.translate of Python: * and ?, a class [...] with ! as negation and a ] right after the
// opening bracket as a literal, a [ without its ] as a literal.
function translate(pattern: string): string {
  let out = '';
  let i = 0;
  while (i < pattern.length) {
    const c = pattern[i++];
    if (c === '*') {
      while (pattern[i] === '*') i++;
      out += '.*';
    } else if (c === '?') {
      out += '.';
    } else if (c === '[') {
      let j = i;
      if (pattern[j] === '!') j++;
      if (pattern[j] === ']') j++;
      while (j < pattern.length && pattern[j] !== ']') j++;
      if (j >= pattern.length) {
        out += '\\[';
        continue;
      }
      let body = pattern.slice(i, j).replace(/\\/g, '\\\\').replace(/]/g, '\\]');
      i = j + 1;
      if (body.startsWith('!')) body = `^${body.slice(1)}`;
      else if (body.startsWith('^')) body = `\\${body}`;
      out += `[${body}]`;
    } else {
      out += c.replace(/[.*+?^${}()|[\]\\/]/g, '\\$&');
    }
  }
  return `^(?:${out})$`;
}

/** fnmatch.fnmatchcase: case-sensitive, a pattern JavaScript cannot compile (a range out of
 *  order) matches nothing. */
export function fnmatchcase(name: string, pattern: string): boolean {
  try {
    return new RegExp(translate(pattern), 's').test(name);
  } catch {
    return false;
  }
}

function matchesPattern(target: ScopeTarget, o: MonitorObject): boolean {
  if (o.kind !== target.objectKind || o.pattern === null || target.objectPattern === null)
    return false;
  const name = unmask(o.pattern);
  return name !== null && fnmatchcase(name, target.objectPattern);
}

/** Whether the exception takes the object in by its scope, whether it applies now or not. */
export function covers(target: ScopeTarget, o: MonitorObject, ctx: CoverContext): boolean {
  switch (target.scopeKind) {
    case 'object':
      return o.checkId === target.scopeValue && matchesPattern(target, o);
    case 'cluster':
      return (
        target.scopeValue !== null &&
        clusterOf(o) === target.scopeValue &&
        matchesPattern(target, o)
      );
    default:
      return coversCheck(target, o.checkId, o.serverId, ctx);
  }
}

/** The scopes that take in a check as a whole. */
function coversCheck(
  target: ScopeTarget,
  checkId: string,
  serverId: string | null,
  ctx: CoverContext,
): boolean {
  const tagged = (tag: string) => serverId !== null && ctx.tags(serverId).includes(tag);
  switch (target.scopeKind) {
    case 'rule':
    case 'check':
      return checkId === target.scopeValue;
    case 'check_type':
      return (
        ctx.checkType(checkId) === target.scopeValue && (target.tag === null || tagged(target.tag))
      );
    case 'server':
      return serverId === target.scopeValue;
    case 'tag':
      return target.scopeValue !== null && tagged(target.scopeValue);
    case 'all':
      return true;
    default:
      return false;
  }
}

/** What holds a check, for its text. */
export type CheckHolder = { scopeKind: MonitorExceptionScope; reason: string | null };

/** The exception that keeps a check from running and that its switch does not end, the
 *  narrowest first: one with a duration, or of a check type, a server or a tag. The switch ends
 *  the check's own permanent skip only, under any other the service refuses it (409). `object`,
 *  one of the check, names it where `exceptions` is not loaded or the tags here are behind. */
export function holderOf(
  check: Pick<MonitorCheck, 'id' | 'serverId' | 'enabled'>,
  object: MonitorObject | undefined,
  exceptions: readonly MonitorException[],
  ctx: CoverContext,
): CheckHolder | null {
  if (check.enabled !== false) return null;
  const holding = exceptions.filter(
    (e) =>
      e.effect === 'skip' &&
      e.state === 'active' &&
      e.scopeKind !== 'object' &&
      !(e.scopeKind === 'check' && e.durationKind === 'permanent') &&
      coversCheck(e, check.id, check.serverId ?? null, ctx),
  );
  if (holding.length > 0) {
    const rank = (e: MonitorException) => SCOPES.indexOf(e.scopeKind);
    return holding.reduce((a, b) => (rank(b) < rank(a) ? b : a));
  }
  const named = object?.exception;
  if (named?.source !== 'exception' || named.effect !== 'skip' || !named.scopeKind) return null;
  if (named.scopeKind === 'object' || named.scopeKind === 'check') return null;
  return { scopeKind: named.scopeKind, reason: named.reason };
}

export function holderText(t: TranslateFn, holder: CheckHolder): string {
  const text = t('monitoring.check.stoppedBy', { scope: scopeText(t, holder.scopeKind) });
  return holder.reason
    ? `${text} ${t('monitoring.check.stoppedReason', { reason: holder.reason })}`
    : text;
}

/** The keys (check and object) of the present objects the exception takes in; count_affected
 *  counts no gone one. */
export function coveredKeys(
  target: ScopeTarget,
  objects: readonly MonitorObject[],
  ctx: CoverContext,
): Set<string> {
  return new Set(objects.filter((o) => o.goneAt === null && covers(target, o, ctx)).map(objectRef));
}

export function objectRef(o: Pick<MonitorObject, 'checkId' | 'key'>): string {
  return `${o.checkId}\u0000${o.key}`;
}

function minutes(hhmm: string): number {
  const [h, m] = hhmm.split(':').map(Number);
  return h * 60 + m;
}

function hhmm(total: number): string {
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${pad(Math.floor(total / 60))}:${pad(total % 60)}`;
}

/** The minutes from `from` to `to`; a `to` at or before `from` lies on the next day, the same
 *  time is a whole day. */
export function windowDuration(from: string, to: string): number {
  return (minutes(to) - minutes(from) + 1440) % 1440 || 1440;
}

/** The end of a window as HH:MM, past midnight on the clock of the next day. */
export function windowEnd(start: string, duration: number): string {
  return hhmm((minutes(start) + duration) % 1440);
}

const WEEKDAY: Readonly<Record<string, number>> = {
  Mon: 0,
  Tue: 1,
  Wed: 2,
  Thu: 3,
  Fri: 4,
  Sat: 5,
  Sun: 6,
};

/** Weekday (0 = Monday) and minute of the day `now` has in `timezone`; UTC for a zone the
 *  runtime does not know, as the server falls back. */
export function localTime(now: Date, timezone: string): { weekday: number; minute: number } {
  let parts: Intl.DateTimeFormatPart[];
  try {
    parts = new Intl.DateTimeFormat('en-US', {
      timeZone: timezone,
      weekday: 'short',
      hour: '2-digit',
      minute: '2-digit',
      hourCycle: 'h23',
    }).formatToParts(now);
  } catch {
    return localTime(now, 'UTC');
  }
  const part = (type: string) => parts.find((p) => p.type === type)?.value ?? '';
  return {
    weekday: WEEKDAY[part('weekday')] ?? 0,
    minute: Number(part('hour')) * 60 + Number(part('minute')),
  };
}

/** Whether a weekly window runs at `now`: one that started today, or yesterday and runs past
 *  midnight (maintenance._weekly_active). */
export function inWindow(
  w: { weekdays: readonly number[]; startTime: string; durationMinutes: number; timezone: string },
  now: Date,
): boolean {
  const { weekday, minute } = localTime(now, w.timezone);
  const start = minutes(w.startTime);
  if (w.weekdays.includes(weekday) && minute >= start && minute < start + w.durationMinutes) {
    return true;
  }
  const yesterday = (weekday + 6) % 7;
  return w.weekdays.includes(yesterday) && minute + 1440 < start + w.durationMinutes;
}

export type DraftDuration =
  | { kind: 'permanent' }
  | { kind: 'once'; startsAt: string | null; endsAt: string }
  | { kind: 'weekly'; weekdays: number[]; from: string; to: string; timezone: string };

/** An exception as the dialog has it: the scope, the effect, when and under what it applies. */
export interface ExceptionDraft extends ScopeTarget {
  effect: MonitorExceptionEffect;
  ruleKey: string | null;
  duration: DraftDuration;
  bound: { metric: string; value: number | string | null } | null;
  condition: { checkId: string; objectKey: string; field: string; value: string } | null;
  reason: string;
  enabled: boolean;
}

/** The body of POST and PUT /exceptions: every field, snake_case. */
export function toInput(d: ExceptionDraft): MonitorExceptionInput {
  const dur = d.duration;
  const reason = d.reason.trim();
  return {
    scope_kind: d.scopeKind,
    scope_value: d.scopeKind === 'all' ? null : d.scopeValue,
    object_kind: PATTERN_SCOPES.includes(d.scopeKind) ? d.objectKind : null,
    object_pattern: PATTERN_SCOPES.includes(d.scopeKind) ? d.objectPattern : null,
    effect: d.effect,
    duration_kind: dur.kind,
    starts_at: dur.kind === 'once' ? dur.startsAt : null,
    ends_at: dur.kind === 'once' ? dur.endsAt : null,
    weekdays: dur.kind === 'weekly' ? [...dur.weekdays].sort((a, b) => a - b) : [],
    start_time: dur.kind === 'weekly' ? dur.from : null,
    duration_minutes: dur.kind === 'weekly' ? windowDuration(dur.from, dur.to) : null,
    timezone: dur.kind === 'weekly' ? dur.timezone : 'UTC',
    reason: reason || null,
    enabled: d.enabled,
    rule_key: d.scopeKind === 'rule' ? d.ruleKey : null,
    tag: d.scopeKind === 'check_type' ? d.tag : null,
    bound_metric: d.bound?.metric ?? null,
    bound_value: d.bound?.value ?? null,
    condition: d.condition
      ? {
          check_id: d.condition.checkId,
          object_key: d.condition.objectKey,
          field: d.condition.field,
          value: d.condition.value,
        }
      : null,
  };
}

/** The value a field of an object reports as the condition compares it: the status, or the
 *  value of the metric as a text; null when it reports none. */
export function reportedValue(o: MonitorObject, field: string): string | null {
  if (field === 'status') return o.status;
  const m = o.metrics.find((x) => x.key === field);
  return m ? String(m.value) : null;
}

export type DraftState =
  { state: 'active' } | { state: 'resting' | 'ended'; reason: MonitorExceptionStateReason };

/** The state the draft would have if saved at `now`, as the server computes it; a binding takes
 *  the value of now and holds. */
export function draftState(
  d: ExceptionDraft,
  objects: readonly MonitorObject[],
  now: Date,
): DraftState {
  const dur = d.duration;
  // The order of exception_state: past its end it has ended, even when switched off.
  if (dur.kind === 'once' && new Date(dur.endsAt).getTime() <= now.getTime()) {
    return { state: 'ended', reason: 'expired' };
  }
  if (!d.enabled) return { state: 'resting', reason: 'disabled' };
  if (dur.kind === 'once' && dur.startsAt && new Date(dur.startsAt).getTime() > now.getTime()) {
    return { state: 'resting', reason: 'not_started' };
  }
  if (
    dur.kind === 'weekly' &&
    !inWindow(
      {
        weekdays: dur.weekdays,
        startTime: dur.from,
        durationMinutes: windowDuration(dur.from, dur.to),
        timezone: dur.timezone,
      },
      now,
    )
  ) {
    return { state: 'resting', reason: 'outside_window' };
  }
  if (d.condition) {
    const c = d.condition;
    const other = objects.find((o) => o.checkId === c.checkId && o.key === c.objectKey);
    const value = other ? reportedValue(other, c.field) : null;
    if (value === null) return { state: 'resting', reason: 'condition_no_data' };
    if (value !== c.value) return { state: 'resting', reason: 'condition_unmet' };
  }
  return { state: 'active' };
}

/** What still keeps the draft from being saved, as an i18n key; null when nothing does. */
export function draftProblem(d: ExceptionDraft, now: Date): string | null {
  if (d.scopeKind === 'rule' && !d.ruleKey) return 'monitoring.exceptions.problem.rule';
  if (d.scopeKind === 'tag' && !d.scopeValue) return 'monitoring.exceptions.problem.tag';
  const dur = d.duration;
  if (dur.kind === 'once') {
    const end = new Date(dur.endsAt).getTime();
    if (!dur.endsAt || Number.isNaN(end)) return 'monitoring.exceptions.problem.until';
    const start = dur.startsAt ? new Date(dur.startsAt).getTime() : now.getTime();
    if (end <= start) return 'monitoring.exceptions.problem.untilPast';
  }
  if (dur.kind === 'weekly') {
    if (!dur.weekdays.length) return 'monitoring.exceptions.problem.days';
    if (!/^\d\d:\d\d$/.test(dur.from) || !/^\d\d:\d\d$/.test(dur.to))
      return 'monitoring.exceptions.problem.window';
  }
  if (d.bound && !d.bound.metric) return 'monitoring.exceptions.problem.metric';
  const c = d.condition;
  if (c && (!c.checkId || !c.objectKey || c.value === ''))
    return 'monitoring.exceptions.problem.condition';
  return null;
}

const STATE_REASON_KEY: Readonly<Record<MonitorExceptionStateReason, string>> = {
  ended: 'monitoring.exceptions.stateReason.ended',
  bound_changed: 'monitoring.exceptions.stateReason.boundChanged',
  bound_missing: 'monitoring.exceptions.stateReason.boundMissing',
  expired: 'monitoring.exceptions.stateReason.expired',
  disabled: 'monitoring.exceptions.stateReason.disabled',
  not_started: 'monitoring.exceptions.stateReason.notStarted',
  outside_window: 'monitoring.exceptions.stateReason.outsideWindow',
  condition_unmet: 'monitoring.exceptions.stateReason.conditionUnmet',
  condition_no_data: 'monitoring.exceptions.stateReason.conditionNoData',
};

/** Why an exception rests or ended, in words: "außerhalb des Fensters". */
export function reasonText(t: TranslateFn, reason: MonitorExceptionStateReason): string {
  return t(STATE_REASON_KEY[reason]);
}

/** The groups of the list of hidden things, in its order. */
export type HiddenGroup = 'review' | 'active' | 'resting' | 'ended';

/** One up for review stands there alone, whatever its state; the service names no reason for an
 *  ended one (exception_scope.review_reason). */
export function hiddenGroup(e: Pick<MonitorException, 'state' | 'reviewReason'>): HiddenGroup {
  return e.reviewReason ? 'review' : e.state;
}

const REVIEW_KEY: Readonly<Record<MonitorExceptionReviewReason, string>> = {
  condition_gone: 'monitoring.hidden.reviewReason.conditionGone',
  migrated: 'monitoring.hidden.reviewReason.migrated',
  permanent_old: 'monitoring.hidden.reviewReason.permanentOld',
  no_object: 'monitoring.hidden.reviewReason.noObject',
};

/** Why it is up for review, in words: "taken over from a check setting, never reviewed". */
export function reviewText(t: TranslateFn, reason: MonitorExceptionReviewReason): string {
  return t(REVIEW_KEY[reason]);
}

const EFFECT_KEY: Readonly<Record<DialogEffect, string>> = {
  skip: 'monitoring.objects.effect.skip',
  no_rating: 'monitoring.objects.effect.noRating',
  no_notify: 'monitoring.objects.effect.noNotify',
  mute_me: 'monitoring.exceptions.effect.muteMe',
};

const EFFECT_HINT_KEY: Readonly<Record<DialogEffect, string>> = {
  skip: 'monitoring.exceptions.effectHint.skip',
  no_rating: 'monitoring.exceptions.effectHint.noRating',
  no_notify: 'monitoring.exceptions.effectHint.noNotify',
  mute_me: 'monitoring.exceptions.effectHint.muteMe',
};

export function effectLabel(t: TranslateFn, effect: DialogEffect): string {
  return t(EFFECT_KEY[effect]);
}

export function effectHint(t: TranslateFn, effect: DialogEffect): string {
  return t(EFFECT_HINT_KEY[effect]);
}

/** "3 Objekte". */
export function objectsText(t: TranslateFn, n: number): string {
  return t(n === 1 ? 'monitoring.exceptions.objects.one' : 'monitoring.exceptions.objects.many', {
    n,
  });
}

/** The zone of this computer, for a new weekly window. */
export function clientTimezone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC';
  } catch {
    return 'UTC';
  }
}

// The API speaks UTC ISO, a datetime-local input the wall clock of this computer.
export function utcIsoToLocalInput(iso: string | null | undefined): string {
  if (!iso) return '';
  const d = parseServerTime(iso);
  if (Number.isNaN(d.getTime())) return '';
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export function localInputToUtcIso(v: string): string {
  if (!v) return '';
  const d = new Date(v);
  return Number.isNaN(d.getTime()) ? '' : d.toISOString();
}
