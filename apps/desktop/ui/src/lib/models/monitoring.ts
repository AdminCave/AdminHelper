// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// Monitoring model: sorting, filtering, grouping, formatting helpers (a few read
// the i18n language store for the "no server" label and the date/number locale).

import type { AlignedData } from 'uplot';
import type {
  MonCheckSummary,
  MonStatus,
  MonitorCheck,
  MonitorCheckType,
  MonitoringMetricSeries,
  Server,
} from '$lib/api/types';
import { tNow, currentLocale } from '$lib/i18n';
import { parseServerTime } from '$lib/utils/timestamp';

export const STATUS_PRIORITY: Record<MonStatus, number> = {
  critical: 4,
  warning: 3,
  unknown: 2,
  pending: 1,
  ok: 0,
  info: 0,
};

/** What the status helpers read of a check. A disabled one keeps its last state frozen,
 *  so they skip it (like GET /status/summary): it must not hold a card or server red. */
type StatusCheck = { enabled?: boolean | null; state?: { status?: MonStatus } | null };

export function worstStatus(checks: StatusCheck[]): MonStatus {
  let worst: MonStatus = 'ok';
  for (const c of checks) {
    if (c.enabled === false) continue;
    const s: MonStatus = (c.state?.status ?? 'pending') as MonStatus;
    if ((STATUS_PRIORITY[s] ?? 0) > (STATUS_PRIORITY[worst] ?? 0)) {
      worst = s;
    }
  }
  return worst;
}

/** The status of a card: the worst of its checks, but info when that is ok and a check
 *  carries a hint, so the card shows the blue info tone while the host light stays green. */
export function cardStatus(checks: StatusCheck[]): MonStatus {
  const worst = worstStatus(checks);
  return worst === 'ok' && checks.some((c) => c.enabled !== false && c.state?.status === 'info')
    ? 'info'
    : worst;
}

export interface ServerGroup {
  serverId: string | null;
  serverName: string;
  checks: MonitorCheck[];
}

export interface ServerGroupSummary extends ServerGroup {
  key: string;
  summary: MonitoringSummary;
  worst: MonStatus;
}

/** The server groups with their summary, worst first and then by name; `order` 'name' lists
 *  them by name alone (the server list's choice, R-1560). */
export function groupChecksByServerWithSummary(
  checks: MonitorCheck[],
  servers: Server[] = [],
  search = '',
  order: 'state' | 'name' = 'state',
): ServerGroupSummary[] {
  const base = groupChecksByServer(checks, servers);
  const q = search.trim().toLowerCase();
  const withSummary: ServerGroupSummary[] = base.map((g) => ({
    ...g,
    key: g.serverId ?? '__none',
    summary: computeSummary(g.checks),
    worst: worstStatus(g.checks),
  }));
  const filtered = q
    ? withSummary.filter((g) => g.serverName.toLowerCase().includes(q))
    : withSummary;
  filtered.sort((a, b) => {
    const pa = order === 'state' ? (STATUS_PRIORITY[a.worst] ?? 0) : 0;
    const pb = order === 'state' ? (STATUS_PRIORITY[b.worst] ?? 0) : 0;
    if (pa !== pb) return pb - pa;
    return a.serverName.localeCompare(b.serverName);
  });
  return filtered;
}

export function groupChecksByServer(checks: MonitorCheck[], servers: Server[] = []): ServerGroup[] {
  const serverMap: Record<string, Server> = {};
  for (const s of servers) serverMap[s.id] = s;
  const map = new Map<string, ServerGroup>();
  for (const c of checks) {
    const key = c.serverId || '__none';
    if (!map.has(key)) {
      const srv = c.serverId ? serverMap[c.serverId] : null;
      const serverName = srv
        ? srv.name || srv.hostname || c.serverId || ''
        : c.serverId || tNow('monitoring.server.noServer');
      map.set(key, { serverId: c.serverId ?? null, serverName, checks: [] });
    }
    map.get(key)!.checks.push(c);
  }
  const groups = Array.from(map.values());
  groups.sort((a, b) => (a.serverName || '').localeCompare(b.serverName || ''));
  return groups;
}

export interface MonitoringFilters {
  server: string;
  type: string;
  status: string;
  search: string;
}

export function filterChecks(checks: MonitorCheck[], filters: MonitoringFilters): MonitorCheck[] {
  const query = (filters.search || '').toLowerCase();
  return checks.filter((c) => {
    if (filters.server && c.serverId !== filters.server) return false;
    if (filters.type && c.checkType !== filters.type) return false;
    if (filters.status) {
      const s = (c.state?.status ?? 'pending') as string;
      if (s !== filters.status) return false;
    }
    if (query) {
      const hay =
        `${c.name} ${c.description || ''} ${c.checkType} ${c.state?.message || ''}`.toLowerCase();
      if (!hay.includes(query)) return false;
    }
    return true;
  });
}

export function statusClass(status: MonStatus | string | undefined | null): string {
  return `mon-${status || 'pending'}`;
}

export function formatCheckTime(isoStr: string | null | undefined): string {
  if (!isoStr) return '-';
  // Monitoring values are UTC; services before R-0202 send them without a zone,
  // which new Date() would read as local time.
  const d = parseServerTime(isoStr);
  if (Number.isNaN(d.getTime())) return '-';
  return d.toLocaleString(currentLocale(), {
    day: '2-digit',
    month: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  });
}

export function metricLabel(name: string): string {
  return name
    .replace('monitor_check_', '')
    .replace('monitor_agent_', '')
    .replace('monitor_', '')
    .replace(/_value$/, '')
    .replace(/_/g, ' ');
}

/**
 * Label a returned metric series. The agent-resources dimensional schema writes one series per
 * disk/sensor that all share the same __name__ (monitor_agent_disk_percent), distinguished only by
 * a `mount`/`sensor` tag — so appending that tag is what keeps the per-mount lines apart in the
 * chart legend and the current-values list, whose {#each} keys must be unique (1.18).
 */
export function metricSeriesLabel(metric: MonitoringMetricSeries['metric']): string {
  const base = metricLabel(metric?.__name__ || '');
  const dimension = metric?.mount ?? metric?.sensor;
  return dimension ? `${base} ${dimension}` : base;
}

export function checkTypeUnit(checkType: MonitorCheckType | string): string {
  if (['ping', 'tcp', 'http'].includes(checkType)) return 'ms';
  if (['agent_resources', 'zfs_health'].includes(checkType)) return '%';
  if (['service_process', 'proxmox_backup', 'docker_health'].includes(checkType)) return '';
  if (checkType === 'agent_ping') return 's';
  return '';
}

/**
 * Unit of one returned series, read from its metric name (R-2079): one check can return series
 * of different units (a resources check carries percentages and temperatures), so the check type
 * cannot name it. A name without a known unit gets none rather than a guess.
 */
export function metricUnit(name: string): string {
  if (/_(percent|pct)(_|$)|_capacity_/.test(name)) return '%';
  if (/_temp(_|$)/.test(name)) return '°C';
  if (/_ms(_value)?$/.test(name)) return 'ms';
  if (/_seconds(_value)?$/.test(name)) return 's';
  return '';
}

export function isPercentCheck(checkType: MonitorCheckType | string): boolean {
  return ['agent_resources', 'zfs_health'].includes(checkType);
}

// Push-evaluated check types — data arrives only via the agent report, so the
// scheduler never runs them and a manual trigger is impossible (the backend
// answers 409). Source of truth is apps/monitoring/app/check_types.py
// (push_only: true); keep in sync there. agent_ping is deliberately NOT in here
// — the scheduler evaluates it, since it measures the ABSENCE of a push.
const PUSH_ONLY_CHECK_TYPES = [
  'agent_resources',
  'service_process',
  'proxmox_backup',
  'zfs_health',
  'docker_health',
  'smart_health',
  'system_state',
  'probe',
];

export function isPushOnlyCheck(checkType: MonitorCheckType | string): boolean {
  return PUSH_ONLY_CHECK_TYPES.includes(checkType);
}

/** A manual run only does something for an enabled, non-push check. */
export function canRunManually(check: {
  checkType: MonitorCheckType | string;
  enabled: boolean | null;
}): boolean {
  return check.enabled === true && !isPushOnlyCheck(check.checkType);
}

export interface MonitoringSummary {
  total: number;
  ok: number;
  warning: number;
  critical: number;
  unknown: number;
  pending: number;
  info: number;
}

export function computeSummary(checks: MonCheckSummary[] | MonitorCheck[]): MonitoringSummary {
  const s: MonitoringSummary = {
    total: 0,
    ok: 0,
    warning: 0,
    critical: 0,
    unknown: 0,
    pending: 0,
    info: 0,
  };
  for (const c of checks) {
    if ('enabled' in c && c.enabled === false) continue;
    s.total += 1;
    const st = (c.state?.status ?? 'pending') as keyof MonitoringSummary;
    if (st in s && st !== 'total') s[st] += 1;
  }
  return s;
}

/**
 * Join metric series on the UNION of their timestamps so uPlot AlignedData stays correct even when
 * series have different-length or shifted point sets (a metric added later, gaps after an agent
 * restart). Returns [timestamps, ...perSeriesValues] with null where a series has no point for a
 * given timestamp (4.102).
 */
export function buildAlignedData(series: MonitoringMetricSeries[]): AlignedData {
  const timestamps = [...new Set(series.flatMap((s) => s.values.map((v) => Number(v[0]))))].sort(
    (a, b) => a - b,
  );
  const aligned: AlignedData = [timestamps];
  for (const s of series) {
    const byTs = new Map(s.values.map((v) => [Number(v[0]), parseFloat(v[1])]));
    aligned.push(
      timestamps.map((ts) => {
        const n = byTs.get(ts);
        return n === undefined || Number.isNaN(n) ? null : n;
      }),
    );
  }
  return aligned;
}
