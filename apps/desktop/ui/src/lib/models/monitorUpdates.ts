// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// The cross view "Updates" (R-1886): one row per server, whatever reports its updates: the agent
// on Linux (system_state) and the modules of Windows, Proxmox VE and OPNsense. The state is the
// worst of their objects; each value comes from the first source that has it. Not every source
// has every value: the agent on Linux counts the security updates alone.

import type {
  MonitorCheck,
  MonitorObject,
  MonitorObjectMetric,
  MonitorProbeValue,
} from '$lib/api/types';
import { probeDetails } from './checkDetails';
import { isHidden, statusRank } from './monitorObjects';

/** A value with its threshold and status where the server rated it, without both elsewhere. */
export type UpdateValue = Pick<
  MonitorObjectMetric,
  'value' | 'unit' | 'warn' | 'crit' | 'below' | 'status'
>;

export interface UpdateRow {
  /** The server's key. */
  key: string;
  /** The worst object: the row shows, opens and excepts it. */
  object: MonitorObject;
  objects: MonitorObject[];
  security?: UpdateValue;
  /** All updates that wait, security or not. */
  pending?: UpdateValue;
  /** "yes" or "no". */
  reboot?: UpdateValue;
  /** When the server last looked for updates, Unix seconds. */
  checkedAt?: number;
}

type Values = Pick<UpdateRow, 'security' | 'pending' | 'reboot' | 'checkedAt'>;

/** By the view a module's check asks the agent for, the fields of its values. */
const VIEWS = new Map<
  unknown,
  { security?: string; pending: string; reboot?: string; age?: string }
>([
  [
    'win_updates',
    {
      security: 'updates_security',
      pending: 'updates_open',
      reboot: 'reboot_required',
      age: 'search_age_s',
    },
  ],
  ['pve_updates', { pending: 'updates' }],
  // Its update_reboot says that the update will need a reboot, not that one is due.
  ['firmware', { pending: 'updates', age: 'check_age_s' }],
]);

function viewOf(check: MonitorCheck | undefined) {
  const params: unknown = check?.checkType === 'probe' ? check.config?.params : null;
  return typeof params === 'object' && params !== null && 'view' in params
    ? VIEWS.get(params.view)
    : undefined;
}

function plain(value: MonitorProbeValue | undefined): UpdateValue | undefined {
  const known =
    typeof value === 'boolean' ? (value ? 'yes' : 'no') : typeof value === 'number' ? value : null;
  if (known === null) return undefined;
  return { value: known, unit: null, warn: null, crit: null, below: false, status: null };
}

/** The values one object brings; undefined for an object that is not about updates. */
function valuesOf(o: MonitorObject, check: MonitorCheck | undefined): Values | undefined {
  if (o.kind === 'updates') return { security: o.metrics.find((m) => m.key === 'security') };
  if (o.kind === 'reboot') return { reboot: o.metrics.find((m) => m.key === 'required') };
  const view = o.kind === 'check' ? viewOf(check) : undefined;
  if (!view) return undefined;
  // A check that is switched off keeps the details of its last run.
  const details = o.status === 'not_collected' ? undefined : probeDetails(check?.state?.details);
  const value = (field: string | undefined) => (field ? details?.values?.[field] : undefined);
  const age = value(view.age);
  const measured = details?.measured_ts ?? details?.ts;
  return {
    security: plain(value(view.security)),
    pending: plain(value(view.pending)),
    reboot: plain(value(view.reboot)),
    checkedAt: typeof age === 'number' && typeof measured === 'number' ? measured - age : undefined,
  };
}

/** An object the server rates before one an exception hides, then the worst; of two alike the
 *  updates lead, whose drawer names the packages. */
const order = (a: MonitorObject, b: MonitorObject): number =>
  Number(isHidden(a)) - Number(isHidden(b)) ||
  statusRank(a.status) - statusRank(b.status) ||
  Number(b.kind === 'updates') - Number(a.kind === 'updates');

export function updateRows(
  objects: readonly MonitorObject[],
  checks: readonly MonitorCheck[],
  serverKey: (o: MonitorObject) => string,
): UpdateRow[] {
  const byId = new Map(checks.map((c) => [c.id, c]));
  const rows = new Map<string, UpdateRow>();
  for (const o of objects) {
    const values = valuesOf(o, byId.get(o.checkId));
    if (!values) continue;
    const key = serverKey(o);
    const row = rows.get(key);
    rows.set(key, {
      key,
      object: row && order(row.object, o) <= 0 ? row.object : o,
      objects: [...(row?.objects ?? []), o],
      security: row?.security ?? values.security,
      pending: row?.pending ?? values.pending,
      reboot: row?.reboot ?? values.reboot,
      checkedAt: row?.checkedAt ?? values.checkedAt,
    });
  }
  return [...rows.values()];
}

/** Why the row is not ok: the reasons of all its objects that count, the worst first. */
export function updateReasons(row: UpdateRow): string[] {
  const bad = row.objects.filter((o) => !isHidden(o) && statusRank(o.status) < statusRank('ok'));
  const shown = bad.length > 0 ? bad : isHidden(row.object) ? [] : [row.object];
  return shown.sort(order).flatMap((o) => (o.reason ? [o.reason] : []));
}
