// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// The objects of one server as the new server page arranges them (R-1560, ADR 0004 §2): rank,
// groups by kind, problems, coverage, the vital tiles and the text of a value. Nothing here rates
// a value: the status is the server's. The translator comes from the caller (`$t`), so a
// language switch re-renders.

import type {
  MonitorCheckRule,
  MonitorObject,
  MonitorObjectException,
  MonitorObjectMetric,
  MonitorObjectStatus,
  MonitorRuleScalar,
} from '$lib/api/types';
import { currentLocale, type TranslateFn } from '$lib/i18n';

// GET /objects answers at most 1000 per page; ten pages bound the load of one server.
export const OBJECT_PAGE = 1000;
export const OBJECT_PAGES_MAX = 10;

/** True when a read of objects ran into the page cap: the list may be missing objects. A server
 *  with exactly the cap counts as capped too; the read cannot tell the two apart. */
export function objectsCapped(objects: readonly unknown[]): boolean {
  return objects.length >= OBJECT_PAGE * OBJECT_PAGES_MAX;
}

export type ObjectOrder = 'state' | 'name';

/** Worst first (app.objects.SEVERITY). */
export const STATUS_ORDER: readonly MonitorObjectStatus[] = [
  'critical',
  'warning',
  'unknown',
  'info',
  'not_collected',
  'ok',
];

/** A status this client does not know ranks as critical, as on the server (app.objects._rank):
 *  it must not sink below a known one. */
export function statusRank(s: string): number {
  const i = STATUS_ORDER.indexOf(s as MonitorObjectStatus);
  return i < 0 ? 0 : i;
}

/** The one metric a row or tile has room for: the worst the server rated, else the first. */
export function leadMetric(o: MonitorObject): MonitorObjectMetric | undefined {
  const rank = (m: MonitorObjectMetric) => statusRank(m.status ?? 'ok');
  return o.metrics.reduce<MonitorObjectMetric | undefined>(
    (lead, m) => (lead === undefined || rank(m) < rank(lead) ? m : lead),
    undefined,
  );
}

const PROBLEM_RANK = statusRank('unknown');

/** A skip or a "no rating" keeps the object out of the rating; "no notify" still rates it, so
 *  it keeps its place (the server's _EXCLUDED_LAST). */
export function isHidden(o: MonitorObject): boolean {
  return !!o.exception && o.exception.effect !== 'no_notify';
}

export function isProblem(o: MonitorObject): boolean {
  return !isHidden(o) && statusRank(o.status) <= PROBLEM_RANK;
}

/** A row of the page. The key names an object only within its check: two checks of one
 *  kind on a server report the same keys. No check id holds a NUL. */
export function objectId(o: MonitorObject): string {
  return `${o.checkId}\u0000${o.key}`;
}

/** One entry per row, the later one at the place of the first: offset pages sorted by
 *  state repeat a row whose state changed between two pages. */
export function uniqueObjects(list: readonly MonitorObject[]): MonitorObject[] {
  return [...new Map(list.map((o) => [objectId(o), o])).values()];
}

/** The fixed order of the kinds; a kind the server adds later follows, alphabetically. */
export const KIND_ORDER: readonly string[] = [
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
];

function kindRank(kind: string): number {
  const i = KIND_ORDER.indexOf(kind);
  return i < 0 ? KIND_ORDER.length : i;
}

function collator(): Intl.Collator {
  return new Intl.Collator(currentLocale(), { numeric: true });
}

/** 'state': worst first, then name; 'name': by name. Hidden objects close every list. */
export function sortObjects(list: readonly MonitorObject[], order: ObjectOrder): MonitorObject[] {
  const c = collator();
  const byName = (a: MonitorObject, b: MonitorObject) =>
    c.compare(a.name, b.name) || c.compare(a.key, b.key);
  const cmp =
    order === 'state'
      ? (a: MonitorObject, b: MonitorObject) =>
          statusRank(a.status) - statusRank(b.status) || byName(a, b)
      : byName;
  const shown = list.filter((o) => !isHidden(o)).sort(cmp);
  const hidden = list.filter(isHidden).sort(byName);
  return [...shown, ...hidden];
}

export type StatusCounts = Record<MonitorObjectStatus, number>;

export interface CountSummary {
  /** Objects that are not hidden, per status. */
  counts: StatusCounts;
  hidden: number;
  total: number;
}

/** The segments of a status bar. A status this client does not know counts as critical. */
export function statusCounts(list: readonly MonitorObject[]): CountSummary {
  const counts: StatusCounts = {
    critical: 0,
    warning: 0,
    unknown: 0,
    info: 0,
    not_collected: 0,
    ok: 0,
  };
  let hidden = 0;
  for (const o of list) {
    if (isHidden(o)) hidden++;
    else counts[STATUS_ORDER[statusRank(o.status)]]++;
  }
  return { counts, hidden, total: list.length };
}

export interface KindGroup extends CountSummary {
  kind: string;
  /** Sorted by the group order. */
  objects: MonitorObject[];
  /** The worst status of a rated object; 'ok' when every object is hidden. */
  worst: string;
}

/** One group per kind. 'state': groups with problems first, ties in the fixed kind order;
 *  'name': by the label the caller shows. */
export function groupObjects(
  list: readonly MonitorObject[],
  order: ObjectOrder,
  label: (kind: string) => string,
): KindGroup[] {
  const by = new Map<string, MonitorObject[]>();
  for (const o of list) {
    const own = by.get(o.kind);
    if (own) own.push(o);
    else by.set(o.kind, [o]);
  }
  const c = collator();
  const groups = [...by].map(([kind, own]): KindGroup => {
    const objects = sortObjects(own, order);
    const rated = sortObjects(own, 'state').find((o) => !isHidden(o));
    return { kind, objects, worst: rated ? rated.status : 'ok', ...statusCounts(own) };
  });
  const byKind = (a: KindGroup, b: KindGroup) =>
    kindRank(a.kind) - kindRank(b.kind) || c.compare(a.kind, b.kind);
  return groups.sort(
    order === 'state'
      ? (a, b) => statusRank(a.worst) - statusRank(b.worst) || byKind(a, b)
      : (a, b) => c.compare(label(a.kind), label(b.kind)) || byKind(a, b),
  );
}

/** The open problems of the server, worst first. */
export function problems(list: readonly MonitorObject[]): MonitorObject[] {
  return sortObjects(list.filter(isProblem), 'state');
}

export interface Coverage {
  watched: number;
  hidden: number;
  notCollected: number;
}

export function coverage(list: readonly MonitorObject[]): Coverage {
  let watched = 0;
  let hidden = 0;
  let notCollected = 0;
  for (const o of list) {
    if (isHidden(o)) hidden++;
    else if (o.status === 'not_collected') notCollected++;
    else watched++;
  }
  return { watched, hidden, notCollected };
}

/** The kinds a tile shows, in this order, when the server has them. */
export const TILE_KINDS: readonly string[] = ['cpu', 'memory', 'updates', 'reboot'];

/** Per tile kind its worst rated object. */
export function tiles(list: readonly MonitorObject[]): MonitorObject[] {
  const sorted = sortObjects(list, 'state');
  return TILE_KINDS.flatMap((k) => sorted.filter((o) => o.kind === k && !isHidden(o)).slice(0, 1));
}

// Spelled out: the i18n "no unused keys" guard only sees quoted keys.
const STATUS_KEY = new Map<string, string>([
  ['critical', 'monitoring.objects.status.critical'],
  ['warning', 'monitoring.objects.status.warning'],
  ['unknown', 'monitoring.objects.status.unknown'],
  ['info', 'monitoring.objects.status.info'],
  ['not_collected', 'monitoring.objects.status.notCollected'],
  ['ok', 'monitoring.objects.status.ok'],
]);

const KIND_KEY = new Map<string, string>([
  ['cpu', 'monitoring.objects.kind.cpu'],
  ['memory', 'monitoring.objects.kind.memory'],
  ['mount', 'monitoring.objects.kind.mount'],
  ['sensor', 'monitoring.objects.kind.sensor'],
  ['disk', 'monitoring.objects.kind.disk'],
  ['pool', 'monitoring.objects.kind.pool'],
  ['updates', 'monitoring.objects.kind.updates'],
  ['reboot', 'monitoring.objects.kind.reboot'],
  ['clock', 'monitoring.objects.kind.clock'],
  ['service', 'monitoring.objects.kind.service'],
  ['container', 'monitoring.objects.kind.container'],
  ['guest-backup', 'monitoring.objects.kind.guestBackup'],
  ['check', 'monitoring.objects.kind.check'],
]);

const METRIC_KEY = new Map<string, string>([
  ['usage', 'monitoring.objects.metric.usage'],
  ['load', 'monitoring.objects.metric.load'],
  ['used', 'monitoring.objects.metric.used'],
  ['swap', 'monitoring.objects.metric.swap'],
  ['free', 'monitoring.objects.metric.free'],
  ['inodes', 'monitoring.objects.metric.inodes'],
  ['temp', 'monitoring.objects.metric.temp'],
  ['realloc', 'monitoring.objects.metric.realloc'],
  ['pending', 'monitoring.objects.metric.pending'],
  ['wear', 'monitoring.objects.metric.wear'],
  ['hours', 'monitoring.objects.metric.hours'],
  ['required', 'monitoring.objects.metric.required'],
  ['security', 'monitoring.objects.metric.security'],
  ['synced', 'monitoring.objects.metric.synced'],
  ['errors', 'monitoring.objects.metric.errors'],
  ['state', 'monitoring.objects.metric.state'],
  ['restarts', 'monitoring.objects.metric.restarts'],
  ['age', 'monitoring.objects.metric.age'],
]);

const ATTRIBUTE_KEY = new Map<string, string>([
  ['fstype', 'monitoring.objects.attribute.fstype'],
  ['size', 'monitoring.objects.attribute.size'],
  ['model', 'monitoring.objects.attribute.model'],
  ['serial', 'monitoring.objects.attribute.serial'],
  ['device', 'monitoring.objects.attribute.device'],
  ['health', 'monitoring.objects.attribute.health'],
  ['image', 'monitoring.objects.attribute.image'],
  ['compose_project', 'monitoring.objects.attribute.composeProject'],
  ['vmid', 'monitoring.objects.attribute.vmid'],
  ['cluster', 'monitoring.objects.attribute.cluster'],
]);

// The words of a yes/no value (reboot.required, clock.synced).
const VALUE_KEY = new Map<string, string>([
  ['yes', 'monitoring.objects.value.yes'],
  ['no', 'monitoring.objects.value.no'],
]);

/** The translation, or `fallback` while the dictionary has no entry (translate returns the key). */
function label(t: TranslateFn, key: string | undefined, fallback: string): string {
  if (!key) return fallback;
  const text = t(key);
  return text === key ? fallback : text;
}

/** An exception keeps the object from being checked: the service sends it without values, but
 *  the check keeps the details of its last run. An object a setting leaves out carries "skip"
 *  too, and its check runs. */
export const isUnchecked = (o: MonitorObject): boolean =>
  o.exception?.source === 'exception' && o.exception.effect === 'skip';

/** The exception stopped the whole check, not the object alone (R-1903). */
export const isSkipped = (o: MonitorObject): boolean =>
  isUnchecked(o) && o.exception?.scopeKind !== 'object';

export function statusLabel(t: TranslateFn, status: string): string {
  return label(t, STATUS_KEY.get(status), status);
}

export function kindLabel(t: TranslateFn, kind: string): string {
  return label(t, KIND_KEY.get(kind), kind);
}

export function metricLabel(t: TranslateFn, key: string): string {
  return label(t, METRIC_KEY.get(key), key);
}

export function attributeLabel(t: TranslateFn, key: string): string {
  return label(t, ATTRIBUTE_KEY.get(key), key);
}

function numberFormat(): Intl.NumberFormat {
  return new Intl.NumberFormat(currentLocale(), { maximumFractionDigits: 1 });
}

/** "41 °C", "12,5 %", "ja"; another string as the server sent it. */
export function formatValue(
  t: TranslateFn,
  m: Pick<MonitorObjectMetric, 'value' | 'unit'>,
): string {
  const v =
    typeof m.value === 'number'
      ? numberFormat().format(m.value)
      : label(t, VALUE_KEY.get(m.value), m.value);
  return m.unit ? `${v} ${m.unit}` : v;
}

/** "Warnung ab 55, kritisch ab 60"; "unter" for a lower bound; empty without a threshold. */
export function thresholdText(
  t: TranslateFn,
  m: Pick<MonitorObjectMetric, 'warn' | 'crit' | 'below'>,
): string {
  const nf = numberFormat();
  const parts: string[] = [];
  if (m.warn !== null)
    parts.push(
      t(m.below ? 'monitoring.objects.threshold.warnBelow' : 'monitoring.objects.threshold.warn', {
        value: nf.format(m.warn),
      }),
    );
  if (m.crit !== null)
    parts.push(
      t(m.below ? 'monitoring.objects.threshold.critBelow' : 'monitoring.objects.threshold.crit', {
        value: nf.format(m.crit),
      }),
    );
  return parts.join(', ');
}

/** "41 °C (Warnung ab 55, kritisch ab 60)". */
export function metricText(t: TranslateFn, m: MonitorObjectMetric): string {
  const value = formatValue(t, m);
  const threshold = thresholdText(t, m);
  return threshold ? `${value} (${threshold})` : value;
}

export interface MeterScale {
  /** Percent of the bar: the value, and where warning and critical start. */
  fill: number;
  warn: number | null;
  crit: number | null;
  /** The bad side of the bar: from the nearer limit to the end, or for a lower bound from the
   *  start to the higher limit. */
  zone: { from: number; to: number };
}

/** Where a numeric metric sits against its threshold; null for a value a bar cannot show. A
 *  percentage runs to 100, anything else a quarter past the largest of value and limits. */
export function meterOf(m: MonitorObjectMetric): MeterScale | null {
  if (typeof m.value !== 'number' || (m.warn === null && m.crit === null)) return null;
  const max = m.unit === '%' ? 100 : Math.max(m.value, m.warn ?? 0, m.crit ?? 0) * 1.25;
  if (!(max > 0)) return null;
  const at = (v: number) => Math.min(100, Math.max(0, (v / max) * 100));
  const warn = m.warn === null ? null : at(m.warn);
  const crit = m.crit === null ? null : at(m.crit);
  const limits = [warn, crit].filter((v): v is number => v !== null);
  const zone = m.below
    ? { from: 0, to: Math.max(...limits) }
    : { from: Math.min(...limits), to: 100 };
  return { fill: at(m.value), warn, crit, zone };
}

const MINUTE = 60_000;

/** "seit 3 h", "seit 2 Tagen", after 30 days the date; empty for a value that is no date. */
export function sinceText(t: TranslateFn, iso: string, now: Date): string {
  const at = new Date(iso);
  if (Number.isNaN(at.getTime())) return '';
  const diff = now.getTime() - at.getTime();
  if (diff < MINUTE) return t('monitoring.objects.since.justNow');
  if (diff < 60 * MINUTE)
    return t('monitoring.objects.since.minutes', { count: Math.floor(diff / MINUTE) });
  if (diff < 24 * 60 * MINUTE)
    return t('monitoring.objects.since.hours', { count: Math.floor(diff / (60 * MINUTE)) });
  const days = Math.floor(diff / (24 * 60 * MINUTE));
  if (days === 1) return t('monitoring.objects.since.day');
  if (days < 30) return t('monitoring.objects.since.days', { count: days });
  return t('monitoring.objects.since.date', { date: at.toLocaleDateString(currentLocale()) });
}

/** "nicht ok seit 3 Tagen" when the object turned bad before its last status change. */
export function badSinceText(
  t: TranslateFn,
  o: Pick<MonitorObject, 'since' | 'badSince'>,
  now: Date,
): string {
  if (!o.badSince || o.badSince === o.since) return '';
  return t('monitoring.objects.badSince', { since: sinceText(t, o.badSince, now) });
}

const EFFECT_KEY = new Map<string, string>([
  ['skip', 'monitoring.objects.effect.skip'],
  ['no_rating', 'monitoring.objects.effect.noRating'],
  ['no_notify', 'monitoring.objects.effect.noNotify'],
]);

/** "Ausnahme: nicht bewerten · Wartung bis Freitag"; a check setting says so. */
export function exceptionMark(t: TranslateFn, e: MonitorObjectException): string {
  const effect = label(t, EFFECT_KEY.get(e.effect), e.effect);
  const mark = t(
    e.source === 'setting'
      ? 'monitoring.objects.exception.setting'
      : 'monitoring.objects.exception.mark',
    { effect },
  );
  return e.reason ? `${mark} · ${e.reason}` : mark;
}

const OP_KEY = new Map<string, string>([
  ['eq', 'monitoring.objects.rule.op.eq'],
  ['ne', 'monitoring.objects.rule.op.ne'],
  ['lt', 'monitoring.objects.rule.op.lt'],
  ['le', 'monitoring.objects.rule.op.le'],
  ['gt', 'monitoring.objects.rule.op.gt'],
  ['ge', 'monitoring.objects.rule.op.ge'],
  ['in', 'monitoring.objects.rule.op.in'],
  ['max_age', 'monitoring.objects.rule.op.maxAge'],
  ['delta_gt', 'monitoring.objects.rule.op.deltaGt'],
  ['drop_pct_gt', 'monitoring.objects.rule.op.dropPctGt'],
]);

function scalar(t: TranslateFn, v: MonitorRuleScalar): string {
  const value = typeof v === 'boolean' ? (v ? 'yes' : 'no') : v;
  return formatValue(t, { value, unit: null });
}

/** "temp > 55, zurück bei 50"; an operator this page does not know as the catalog names it. */
export function ruleText(t: TranslateFn, r: MonitorCheckRule): string {
  const value = Array.isArray(r.value)
    ? r.value.map((v) => scalar(t, v)).join(', ')
    : scalar(t, r.value);
  const key = OP_KEY.get(r.op);
  const text = key ? t(key, { field: r.field, value }) : `${r.field} ${r.op} ${value}`;
  return typeof r.clear !== 'number'
    ? text
    : `${text}, ${t('monitoring.objects.rule.clear', { value: scalar(t, r.clear) })}`;
}

/** The name of a rule in the overrides and in an exception (ruleKey). */
export const ruleKey = (r: MonitorCheckRule): string => r.key || `${r.field}.${r.level}`;
