// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// Narrowing for a check's state.details: the monitoring service stores what the
// checker wrote, and a check switched to another type keeps the details of its
// old type until the next push. Each function reads the form of one checker; a
// field of the wrong type counts as missing, a list item without its required
// fields is dropped, valid data comes back unchanged.

import type {
  MonitorContainerDetails,
  MonitorForecastDetails,
  MonitorObject,
  MonitorProbeDetails,
  MonitorProbeValue,
  MonitorResourceDetails,
  MonitorResourceDisk,
  MonitorResourceTemp,
  MonitorServiceDetails,
  MonitorSmartDetails,
  MonitorZfsDetails,
} from '$lib/api/types';

type Reader<T> = (v: unknown) => T | undefined;
type Shape<T> = { [K in keyof T]-?: Reader<Exclude<T[K], undefined>> };

function isObject(v: unknown): v is Record<string, unknown> {
  return typeof v === 'object' && v !== null && !Array.isArray(v);
}

const str: Reader<string> = (v) => (typeof v === 'string' ? v : undefined);
const num: Reader<number> = (v) => (typeof v === 'number' && Number.isFinite(v) ? v : undefined);
const bool: Reader<boolean> = (v) => (typeof v === 'boolean' ? v : undefined);

// A value set (category, state, mode) passes as any string: a newer server may
// send a value this UI does not know yet, and the sections show it neutrally.
function label<T extends string>(): Reader<T> {
  return str as Reader<T>;
}

function nullable<T>(read: Reader<T>): Reader<T | null> {
  return (v) => (v === null ? null : read(v));
}

function listOf<T>(read: Reader<T>): Reader<T[]> {
  return (v) => (Array.isArray(v) ? v.map(read).filter((x): x is T => x !== undefined) : undefined);
}

function recordOf<T>(read: Reader<T>): Reader<Record<string, T>> {
  return (v) => {
    if (!isObject(v)) return undefined;
    const out: Record<string, T> = {};
    for (const [k, x] of Object.entries(v)) {
      const r = read(x);
      if (r !== undefined) out[k] = r;
    }
    return out;
  };
}

function shape<T>(fields: Shape<T>, required: (keyof T)[] = []): Reader<T> {
  return (v) => {
    if (!isObject(v)) return undefined;
    const out: Partial<T> = {};
    for (const k of Object.keys(fields) as (keyof T)[]) {
      const r = fields[k](v[k as string]);
      if (r !== undefined) out[k] = r as T[keyof T];
      else if (required.includes(k)) return undefined;
    }
    return out as T;
  };
}

function details<T>(read: Reader<T>): (v: unknown) => T | null {
  return (v) => read(v) ?? null;
}

// The fields arch-monitoring-ui-2 adds to the details stay local here: lib/api/types.ts
// mirrors the API, and the details are free JSON there.
export interface NamedProcess {
  pid: number;
  name: string;
}
export type CpuProcess = NamedProcess & { cpu_pct: number };
// rss in bytes.
export type MemoryProcess = NamedProcess & { rss: number };
export interface TopProcesses {
  cpu?: CpuProcess[];
  memory?: MemoryProcess[];
}
export type ResourceDetails = MonitorResourceDetails & { top_processes?: TopProcesses };

export const resourceDetails = details(
  shape<ResourceDetails>({
    cpu: nullable(num),
    memory: nullable(num),
    memory_used_mb: num,
    memory_total_mb: num,
    swap: nullable(num),
    swap_total_mb: nullable(num),
    swap_used_mb: nullable(num),
    cpu_count: nullable(num),
    load_per_cpu: nullable(num),
    load_rated: bool,
    problems: recordOf(label<'warning' | 'critical'>()),
    disks: listOf(
      shape<MonitorResourceDisk>(
        {
          mount: str,
          percent: num,
          used_gb: num,
          total_gb: num,
          free_gb: nullable(num),
          inodes_percent: nullable(num),
          ignored: bool,
        },
        ['mount', 'percent'],
      ),
    ),
    temperatures: listOf(
      shape<MonitorResourceTemp>({ sensor: str, temp_c: num, high: num, critical: num }, [
        'sensor',
        'temp_c',
        'high',
        'critical',
      ]),
    ),
    top_processes: shape<TopProcesses>({
      cpu: listOf(
        shape<CpuProcess>({ pid: num, name: str, cpu_pct: num }, ['pid', 'name', 'cpu_pct']),
      ),
      memory: listOf(
        shape<MemoryProcess>({ pid: num, name: str, rss: num }, ['pid', 'name', 'rss']),
      ),
    }),
  }),
);

// The names behind the counts of a system_state check. The counts themselves are read
// where they are shown (SecSystem).
export interface SystemStateNames {
  security_packages?: string[];
  reboot_packages?: string[];
  oom_processes?: NamedProcess[];
}

export const systemStateNames = details(
  shape<SystemStateNames>({
    security_packages: listOf(str),
    reboot_packages: listOf(str),
    oom_processes: listOf(shape<NamedProcess>({ pid: num, name: str }, ['pid', 'name'])),
  }),
);

type Watched = NonNullable<MonitorServiceDetails['watched']>[number];

export const serviceDetails = details(
  shape<MonitorServiceDetails>({
    mode: label<'auto' | 'list'>(),
    failed: listOf(str),
    enabled_inactive: listOf(str),
    active_count: num,
    total: num,
    watched: listOf(
      shape<Watched>({ name: str, state: label<NonNullable<Watched['state']>>(), running: bool }, [
        'name',
      ]),
    ),
  }),
);

type Container = NonNullable<MonitorContainerDetails['containers']>[number];

// started_at: epoch seconds of the last start, also for a container that stopped since.
export type DockerContainer = Container & {
  compose_project?: string;
  compose_service?: string;
  ports?: string[];
  started_at?: number;
};
export type ContainerDetails = Omit<MonitorContainerDetails, 'containers'> & {
  containers?: DockerContainer[];
};

export const containerDetails = details(
  shape<ContainerDetails>({
    available: bool,
    error: nullable(str),
    containers: listOf(
      shape<DockerContainer>(
        {
          id: nullable(str),
          name: str,
          image: str,
          state: str,
          category: label<Container['category']>(),
          reason: nullable(str),
          exit_code: nullable(num),
          restart_count: nullable(num),
          compose_project: str,
          compose_service: str,
          ports: listOf(str),
          started_at: num,
        },
        ['name', 'state', 'category'],
      ),
    ),
  }),
);

// The backup details of one guest of a proxmox_backup check, each only when the agent knew
// it. backupJobs [] says that no job covers the guest; backupErrorTs is the epoch second the
// failed vzdump run started.
export interface BackupJob {
  id?: string;
  schedule?: string;
  storage?: string;
}
export interface BackupGuestDetails {
  backupStorage?: string;
  backupSize?: number;
  backupVerify?: string;
  backupJobs?: BackupJob[];
  backupError?: string;
  backupErrorTs?: number;
}

const BACKUP_GUEST: Shape<BackupGuestDetails> = {
  backupStorage: str,
  backupSize: num,
  backupVerify: str,
  backupJobs: listOf(shape<BackupJob>({ id: str, schedule: str, storage: str })),
  backupError: str,
  backupErrorTs: num,
};

export const backupGuestDetails = details(shape<BackupGuestDetails>(BACKUP_GUEST));

export interface BackupGuest extends BackupGuestDetails {
  /** A number from the agent; compared as text, the object key carries it as such. */
  vmid: number | string;
  /** Epoch seconds, null without a backup; missing from a server before 0.49. */
  lastBackupTs?: number | null;
}

export interface BackupDetails {
  /** Only false is an outage. */
  available?: boolean;
  error?: string | null;
  /** The guests the check rates. */
  vms?: BackupGuest[];
  /** The excluded and the stopped ones. */
  unrated?: BackupGuest[];
}

const backupGuest = shape<BackupGuest>(
  { ...BACKUP_GUEST, vmid: (v) => num(v) ?? str(v), lastBackupTs: nullable(num) },
  ['vmid'],
);

export const backupDetails = details(
  shape<BackupDetails>({
    available: bool,
    error: nullable(str),
    vms: listOf(backupGuest),
    unrated: listOf(backupGuest),
  }),
);

const attribute = (o: MonitorObject, key: string) => o.attributes.find((a) => a.key === key)?.value;

/** The guest a guest-backup object stands for, rated or not. */
export function guestOf(o: MonitorObject, raw: unknown): BackupGuest | undefined {
  const vmid = attribute(o, 'vmid');
  const found = backupDetails(raw);
  return [...(found?.vms ?? []), ...(found?.unrated ?? [])].find((g) => String(g.vmid) === vmid);
}

type Pool = NonNullable<MonitorZfsDetails['pools']>[number];

// state as zpool status -j names it (SCANNING, FINISHED, ...); end in epoch seconds.
export interface ZfsScrub {
  state: string;
  errors: number;
  end?: number;
}
// Only the vdevs with errors.
export interface VdevErrors {
  name: string;
  read: number;
  write: number;
  checksum: number;
}
export type ZfsPool = Pool & {
  fragmentationPercent?: number;
  scrub?: ZfsScrub;
  vdevErrors?: VdevErrors[];
};
export type ZfsDetails = Omit<MonitorZfsDetails, 'pools'> & { pools?: ZfsPool[] };

export const zfsDetails = details(
  shape<ZfsDetails>({
    available: bool,
    error: nullable(str),
    pools: listOf(
      shape<ZfsPool>(
        {
          name: str,
          health: str,
          capacityPercent: num,
          fragmentationPercent: num,
          scrub: shape<ZfsScrub>({ state: str, errors: num, end: num }, ['state', 'errors']),
          vdevErrors: listOf(
            shape<VdevErrors>({ name: str, read: num, write: num, checksum: num }, [
              'name',
              'read',
              'write',
              'checksum',
            ]),
          ),
        },
        ['name', 'health', 'capacityPercent'],
      ),
    ),
  }),
);

/** The pool a pool object stands for. */
export function poolOf(o: MonitorObject, raw: unknown): ZfsPool | undefined {
  return zfsDetails(raw)?.pools?.find((p) => p.name === o.name);
}

type Disk = NonNullable<MonitorSmartDetails['disks']>[number];

/** What the checker keeps of a disk beside its rated values. */
export type SmartDisk = Disk & {
  /** What the disk's object is keyed by (smart.py _disk_ident). */
  id?: string;
  /** The verdict of the disk itself; null without one. */
  smart_passed?: boolean | null;
  reported_uncorrect?: number;
  udma_crc_errors?: number;
  media_errors?: number;
};

// Without a disk the checker writes {absent: <reason code>} instead of disks.
export type SmartDetails = Omit<MonitorSmartDetails, 'disks'> & {
  disks?: SmartDisk[];
  absent?: string;
};

export const smartDetails = details(
  shape<SmartDetails>({
    absent: str,
    disks: listOf(
      shape<SmartDisk>(
        {
          id: str,
          device: str,
          kind: str,
          protocol: str,
          model: str,
          category: label<NonNullable<Disk['category']>>(),
          temp_c: num,
          temp_warn: num,
          temp_crit: num,
          power_on_hours: num,
          available_spare_pct: num,
          percentage_used: num,
          reallocated_sectors: num,
          pending_sectors: num,
          smart_passed: nullable(bool),
          reported_uncorrect: num,
          udma_crc_errors: num,
          media_errors: num,
          critical_warning_bits: listOf(str),
          standby: bool,
          read_at: str,
        },
        ['device'],
      ),
    ),
  }),
);

// The service cuts a longer object key and ends it in a hash (app/objects.py KEY_MAX).
const KEY_MAX = 200;

/** The disk a disk object stands for. A disk that has slept since the agent started has no
 *  attributes yet; its device is its name. A disk put in its place may have taken the device
 *  over while the object of the old one still stands: the details name theirs by its id. */
export function diskOf(o: MonitorObject, raw: unknown): SmartDisk | undefined {
  const device = attribute(o, 'device') ?? o.name;
  const disk = smartDetails(raw)?.disks?.find((d) => d.device === device);
  if (disk?.id === undefined || o.key.length >= KEY_MAX) return disk;
  return o.key.endsWith(`/${disk.id}`) ? disk : undefined;
}

type Mount = NonNullable<MonitorForecastDetails['mounts']>[number];

export const forecastDetails = details(
  shape<MonitorForecastDetails>({
    mounts: listOf(
      shape<Mount>(
        {
          mount: str,
          percent: num,
          rate_pp_per_hour: num,
          hours_left: nullable(num),
          note: str,
        },
        ['mount'],
      ),
    ),
  }),
);

// A value the probe checker keeps: a scalar, never a list or an object.
const probeValue: Reader<MonitorProbeValue> = (v) =>
  v === null || typeof v === 'boolean' || typeof v === 'string' ? v : num(v);

// Partial: unlike the other forms, MonitorProbeDetails names every field as present,
// and an empty or foreign object must not read as one that has them.
export type ProbeDetails = Partial<MonitorProbeDetails> & {
  /** The keys of the rules that held in the last rated run; a run without a rating keeps them. */
  firing?: string[];
  /** The rules whose condition kept them out of this run. */
  resting?: { key: string }[];
};

export const probeDetails = details(
  shape<ProbeDetails>({
    ts: nullable(num),
    status: nullable(str),
    error: nullable(str),
    measured_ts: nullable(num),
    values: recordOf(probeValue),
    baseline: nullable(recordOf(probeValue)),
    problems: listOf(str),
    firing: listOf(str),
    resting: listOf(shape<{ key: string }>({ key: str }, ['key'])),
  }),
);
