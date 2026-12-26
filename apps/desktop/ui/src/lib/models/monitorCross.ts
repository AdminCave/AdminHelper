// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// The cross views (ADR 0004 §3.1, R-1886): one kind of object over all servers, side by side.
// State, object and server are the same in each; here is what else a view shows, at most four
// values. The columns pick what the server measured and rated, they rate nothing themselves: a
// value nobody measured is a dash and sorts last.

import type { MonitorCheck, MonitorObject, MonitorObjectMetric } from '$lib/api/types';
import type { TranslateFn } from '$lib/i18n';
import { forecastDetails } from './checkDetails';
import type { Expiry } from './monitorExpiry';
import { isSkipped, statusRank } from './monitorObjects';
import { spanText, valueText } from './monitoringText';

export const TABLE_IDS = [
  'disks',
  'pools',
  'mounts',
  'containers',
  'services',
  'certificates',
  'domains',
] as const;
/** The views with one row per object; "backups" merges the reports of a cluster, "updates" the
 *  objects of a server. */
export type TableId = (typeof TABLE_IDS)[number];
export const CROSS_IDS = [...TABLE_IDS, 'updates', 'backups'] as const;
export type CrossId = (typeof CROSS_IDS)[number];

export interface CrossCell {
  /** Drawn with their threshold and status. */
  metrics?: MonitorObjectMetric[];
  /** Each metric needs its own label: the column holds more than one. */
  labels?: boolean;
  /** What a cell without metrics says. */
  text?: string;
  /** Unix seconds: a line under the text counts the time to it, in whole days where countedAt
   *  says when those were reported. */
  expires?: number;
  countedAt?: number;
  /** null sorts last in both directions. */
  sort: number | string | null;
}

export interface CrossContext {
  t: TranslateFn;
  /** forecasts() of the checks. */
  forecasts: ReadonlyMap<string, MountForecast>;
  /** expiries() of the checks. */
  expiries: ReadonlyMap<string, Expiry>;
}

export interface CrossColumn {
  key: string;
  /** Translation key. */
  label: string;
  /** The high values are the bad ones: the first click starts there. */
  first?: 'desc';
  numeric?: boolean;
  cell: (o: MonitorObject, c: CrossContext) => CrossCell;
}

export interface CrossSpec {
  kind: string;
  columns: CrossColumn[];
  /** Which objects of the kind the view lists; all without. */
  shows?: (o: MonitorObject, c: Pick<CrossContext, 'expiries'>) => boolean;
  /** Whether an exception can name an object of this kind. */
  exceptions: boolean;
}

const NONE: CrossCell = { text: '–', sort: null };

const metricOf = (o: MonitorObject, key: string): MonitorObjectMetric | undefined =>
  o.metrics.find((m) => m.key === key);

function metric(key: string): CrossColumn['cell'] {
  return (o) => {
    const m = metricOf(o, key);
    return m ? { metrics: [m], sort: m.value } : NONE;
  };
}

function attribute(key: string): CrossColumn['cell'] {
  return (o) => {
    const value = o.attributes.find((a) => a.key === key)?.value;
    return value ? { text: value, sort: value } : NONE;
  };
}

/** Reallocated and pending sectors of an ATA disk: each has its own threshold, so each count
 *  above zero stands for itself. */
function sectors(o: MonitorObject): CrossCell {
  const counts = ['realloc', 'pending'].flatMap((key) => metricOf(o, key) ?? []);
  if (counts.length === 0) return NONE;
  const found = counts.filter((m) => m.value !== 0);
  const sort = counts.reduce((sum, m) => sum + Number(m.value), 0);
  return found.length > 0 ? { metrics: found, labels: true, sort } : { text: '0', sort };
}

type Mount = NonNullable<NonNullable<ReturnType<typeof forecastDetails>>['mounts']>[number];
/** The forecast of a mount and the check it comes from. */
export type MountForecast = Mount & { check: MonitorCheck };

const forecastKey = (serverId: string | null | undefined, mount: string): string =>
  `${serverId ?? ''}\u0000${mount}`;

/** A time to full before "stable", and both before a mount without a forecast. */
function urgency(m: Mount): number {
  if (typeof m.hours_left === 'number') return m.hours_left;
  return m.hours_left === null ? Number.MAX_VALUE : Infinity;
}

/** The forecast of each mount, from the forecast checks of its server; of two checks the one
 *  that sees it full first. A check that does not run has none: what it said last is old. */
export function forecasts(
  checks: readonly MonitorCheck[],
  objects: readonly MonitorObject[],
): Map<string, MountForecast> {
  const skipped = new Set(objects.filter(isSkipped).map((o) => o.checkId));
  const byMount = new Map<string, MountForecast>();
  for (const check of checks) {
    if (check.checkType !== 'disk_forecast' || check.enabled === false) continue;
    if (skipped.has(check.id)) continue;
    for (const m of forecastDetails(check.state?.details)?.mounts ?? []) {
      const key = forecastKey(check.serverId, m.mount);
      const known = byMount.get(key);
      if (!known || urgency(m) < urgency(known)) byMount.set(key, { ...m, check });
    }
  }
  return byMount;
}

// The notes the disk_forecast checker leaves instead of a time.
const FORECAST_NOTE = new Map<string, string>([
  ['enough free space', 'monitoring.cross.forecast.enoughFree'],
  ['insufficient history', 'monitoring.cross.forecast.noHistory'],
]);

export const forecastOf = (
  o: MonitorObject,
  forecasts: ReadonlyMap<string, MountForecast>,
): MountForecast | undefined => forecasts.get(forecastKey(o.serverId, o.name));

/** When the mount is full, or why there is no time; null for a note this UI does not know. */
export function forecastText(t: TranslateFn, m: MountForecast): string | null {
  if (typeof m.hours_left === 'number') {
    return m.hours_left <= 0
      ? t('monitoring.cross.forecast.full')
      : t('monitoring.cross.forecast.fullIn', { span: spanText(t, m.hours_left * 3600) });
  }
  if (m.hours_left === null) return t('monitoring.forecast.stable');
  const note = FORECAST_NOTE.get(m.note ?? '');
  return note ? t(note) : null;
}

/** Without a status: the check rates the server, not the mount. */
function forecast(o: MonitorObject, { t, forecasts }: CrossContext): CrossCell {
  const m = forecastOf(o, forecasts);
  const text = m ? forecastText(t, m) : null;
  return m && text !== null ? { text, sort: m.hours_left ?? null } : NONE;
}

const watches =
  (kind: Expiry['kind']): CrossSpec['shows'] =>
  (o, { expiries }) =>
    expiries.get(o.checkId)?.kind === kind;

/** What the check looks at; one that looks at several certificates says how many. */
function target(o: MonitorObject, { t, expiries }: CrossContext): CrossCell {
  const e = expiries.get(o.checkId);
  const text = e?.count ? t('monitoring.cross.certificates.count', { count: e.count }) : e?.target;
  return text ? { text, sort: text } : NONE;
}

function issuer(o: MonitorObject, { expiries }: CrossContext): CrossCell {
  const name = expiries.get(o.checkId)?.issuer;
  return name ? { text: name, sort: name } : NONE;
}

/** Without a status: the check rates the date, and that is the state of the row. */
function expires(o: MonitorObject, { t, expiries }: CrossContext): CrossCell {
  const e = expiries.get(o.checkId);
  if (!e || e.notAfter === null) return NONE;
  const when = { expires: e.notAfter, sort: e.notAfter };
  return e.countedAt === undefined
    ? { text: valueText(t, 'not_after', e.notAfter), ...when }
    : { countedAt: e.countedAt, ...when };
}

export const CROSS: Record<TableId, CrossSpec> = {
  disks: {
    kind: 'disk',
    exceptions: true,
    columns: [
      {
        key: 'temp',
        label: 'monitoring.objects.metric.temp',
        first: 'desc',
        cell: metric('temp'),
      },
      { key: 'sectors', label: 'monitoring.cross.col.sectors', first: 'desc', cell: sectors },
      {
        key: 'wear',
        label: 'monitoring.objects.metric.wear',
        first: 'desc',
        cell: metric('wear'),
      },
      {
        key: 'hours',
        label: 'monitoring.objects.metric.hours',
        first: 'desc',
        numeric: true,
        cell: metric('hours'),
      },
    ],
  },
  pools: {
    kind: 'pool',
    exceptions: false,
    columns: [
      {
        key: 'used',
        label: 'monitoring.objects.metric.used',
        first: 'desc',
        cell: metric('used'),
      },
      {
        key: 'errors',
        label: 'monitoring.objects.metric.errors',
        first: 'desc',
        cell: metric('errors'),
      },
      { key: 'health', label: 'monitoring.cross.col.health', cell: attribute('health') },
    ],
  },
  mounts: {
    kind: 'mount',
    exceptions: true,
    columns: [
      {
        key: 'used',
        label: 'monitoring.objects.metric.used',
        first: 'desc',
        cell: metric('used'),
      },
      { key: 'free', label: 'monitoring.objects.metric.free', cell: metric('free') },
      {
        key: 'inodes',
        label: 'monitoring.objects.metric.inodes',
        first: 'desc',
        cell: metric('inodes'),
      },
      { key: 'forecast', label: 'monitoring.cross.col.forecast', cell: forecast },
    ],
  },
  containers: {
    kind: 'container',
    exceptions: true,
    columns: [
      { key: 'docker', label: 'monitoring.cross.col.docker', cell: metric('state') },
      {
        key: 'restarts',
        label: 'monitoring.objects.metric.restarts',
        first: 'desc',
        numeric: true,
        cell: metric('restarts'),
      },
      {
        key: 'project',
        label: 'monitoring.objects.attribute.composeProject',
        cell: attribute('compose_project'),
      },
    ],
  },
  // A server has hundreds of running services: the list of all is on its page.
  services: {
    kind: 'service',
    exceptions: true,
    columns: [],
    shows: (o) => o.exception !== null || statusRank(o.status) < statusRank('ok'),
  },
  // Both views list checks: a certificate and a domain have no object of their own.
  certificates: {
    kind: 'check',
    exceptions: true,
    shows: watches('certificate'),
    columns: [
      { key: 'target', label: 'monitoring.cross.col.certificate', cell: target },
      { key: 'issuer', label: 'monitoring.cross.col.issuer', cell: issuer },
      { key: 'expires', label: 'monitoring.cross.col.expires', cell: expires },
    ],
  },
  domains: {
    kind: 'check',
    exceptions: true,
    shows: watches('domain'),
    columns: [
      { key: 'target', label: 'monitoring.cross.col.domain', cell: target },
      { key: 'expires', label: 'monitoring.cross.col.expires', cell: expires },
    ],
  },
};

/** The objects a view lists. */
export function crossRows(
  id: TableId,
  objects: readonly MonitorObject[],
  context: Pick<CrossContext, 'expiries'>,
): MonitorObject[] {
  const { kind, shows } = CROSS[id];
  return objects.filter((o) => o.kind === kind && (!shows || shows(o, context)));
}
