// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// The cross view "Backups" (R-1534, R-1535, R-1536): one row per Proxmox guest over all servers.
// Every node of a cluster reports every guest, so the objects of one guest are one row with the
// worst of them. The state is the server's; the check details add when, where and how large the
// last backup is, as far as the agent and the server know it.

import type { MonitorCheck, MonitorObject } from '$lib/api/types';
import { backupDetails, type BackupGuest } from './checkDetails';
import { isHidden, objectId, statusRank } from './monitorObjects';

/** The states of the summary, problems first; "unknown" is a guest the check could not rate. */
export const BACKUP_STATES = [
  'missing',
  'outdated',
  'unknown',
  'ok',
  'excluded',
  'stopped',
] as const;
export type BackupState = (typeof BACKUP_STATES)[number];

export interface BackupRow {
  key: string;
  /** null for a guest no cluster names: it belongs to its server. */
  cluster: string | null;
  state: BackupState;
  /** The worst report of the guest: the row shows, opens and excepts it. */
  object: MonitorObject;
  /** The reports of all nodes. */
  objects: MonitorObject[];
  /** Of the same check as `object`; missing during an outage of Proxmox. */
  backup?: BackupGuest;
}

const KIND = 'guest-backup';

// The check rates a guest without a backup critical and one with an old backup as a warning
// (checkers/plugins.py); it does not rate a stopped guest.
const STATE = new Map<string, BackupState>([
  ['critical', 'missing'],
  ['warning', 'outdated'],
  ['ok', 'ok'],
  ['not_collected', 'stopped'],
]);

const stateOf = (o: MonitorObject): BackupState =>
  isHidden(o) ? 'excluded' : (STATE.get(o.status) ?? 'unknown');

/** Cluster and VMID from the object key, `<server>/guest-backup/<cluster>/<vmid>`: the
 *  attributes name them only while the agent can read Proxmox. */
function guestOf(o: MonitorObject): { cluster: string | null; vmid: string } {
  const id = o.key.slice(o.key.indexOf(`${KIND}/`) + KIND.length + 1);
  const cut = id.lastIndexOf('/');
  return { cluster: cut < 0 ? null : id.slice(0, cut), vmid: id.slice(cut + 1) };
}

/** A report that rates the guest before one an exception hides, then the worst. */
const worse = (a: MonitorObject, b: MonitorObject): boolean =>
  isHidden(a) === isHidden(b) ? statusRank(a.status) < statusRank(b.status) : isHidden(b);

const guestKey = (checkId: string, vmid: string | number): string => `${checkId}\u0000${vmid}`;

function guestDetails(checks: readonly MonitorCheck[]): Map<string, BackupGuest> {
  const guests = new Map<string, BackupGuest>();
  for (const check of checks) {
    if (check.checkType !== 'proxmox_backup') continue;
    const d = backupDetails(check.state?.details);
    // Of two entries with one VMID the first counts, as for the objects of the server.
    for (const g of [...(d?.vms ?? []), ...(d?.unrated ?? [])]) {
      const key = guestKey(check.id, g.vmid);
      if (!guests.has(key)) guests.set(key, g);
    }
  }
  return guests;
}

export function backupRows(
  objects: readonly MonitorObject[],
  checks: readonly MonitorCheck[],
): BackupRow[] {
  const details = guestDetails(checks);
  const rows = new Map<string, BackupRow>();
  for (const o of objects) {
    if (o.kind !== KIND) continue;
    const { cluster, vmid } = guestOf(o);
    // A VMID alone names a guest only on its server.
    const key = cluster === null ? objectId(o) : `${cluster}/${vmid}`;
    const row = rows.get(key);
    if (row && !worse(o, row.object)) {
      row.objects.push(o);
      continue;
    }
    rows.set(key, {
      key,
      cluster,
      state: stateOf(o),
      object: o,
      objects: [...(row?.objects ?? []), o],
      backup: details.get(guestKey(o.checkId, vmid)),
    });
  }
  return [...rows.values()];
}

export type BackupCounts = Record<BackupState, number>;

export function backupCounts(rows: readonly BackupRow[]): BackupCounts {
  const counts = Object.fromEntries(BACKUP_STATES.map((s) => [s, 0])) as BackupCounts;
  for (const row of rows) counts[row.state]++;
  return counts;
}

/** A guest without a backup sorts as the oldest one. */
export const NEVER = Number.MIN_SAFE_INTEGER;

/** Epoch seconds of the last backup, NEVER for a guest without one, null when nobody says: a
 *  server before this version sends no time, and an outage takes it away. */
export function lastBackup(row: BackupRow): number | null {
  const ts = row.backup?.lastBackupTs;
  if (typeof ts === 'number') return ts;
  return ts === null || row.state === 'missing' ? NEVER : null;
}

export interface BackupNote {
  check: MonitorCheck;
  /** Translation key. */
  text: string;
}

const ERROR_KEY = new Map<string, string>([
  ['timeout', 'monitoring.proxmox.error.timeout'],
  ['cli_failed', 'monitoring.proxmox.error.cli_failed'],
  ['parse_failed', 'monitoring.proxmox.error.parse_failed'],
  ['backup_index_incomplete', 'monitoring.proxmox.error.backup_index_incomplete'],
]);

/** The checks whose rows are old or missing, each with why: Proxmox cannot be read (the guests
 *  keep their last state), no data yet, or no guest. A check a skip stops says nothing. */
export function backupNotes(
  checks: readonly MonitorCheck[],
  objects: readonly MonitorObject[],
): BackupNote[] {
  const guests = new Set(objects.filter((o) => o.kind === KIND).map((o) => o.checkId));
  // The guests a check setting leaves out carry "skip" too, and their check runs.
  const skipped = new Set(
    objects
      .filter((o) => o.exception?.effect === 'skip' && o.exception.source === 'exception')
      .map((o) => o.checkId),
  );
  return checks.flatMap((check): BackupNote[] => {
    if (check.checkType !== 'proxmox_backup' || check.enabled === false) return [];
    if (skipped.has(check.id)) return [];
    const d = backupDetails(check.state?.details);
    // Only a JSON false is an outage, as for the checker.
    if (d?.available === false) {
      const text = ERROR_KEY.get(d.error ?? '') ?? 'monitoring.proxmox.error.unknown';
      return [{ check, text }];
    }
    if (guests.has(check.id)) return [];
    const text = d?.available ? 'monitoring.backups.noGuests' : 'monitoring.backups.noData';
    return [{ check, text }];
  });
}
