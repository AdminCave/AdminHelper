// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// arch-monitoring-neu-p2c T8 (R-1886, R-1537, R-1536): what the drawer says of a disk, a pool and
// a guest beyond the metrics. Pins the values of each kind of disk and the critical warnings of
// NVMe in words, a sleeping disk with and without a last state, the vdevs with errors against a
// pool the agent could not read, the backup of a guest with and without one, and "Nicht erhoben"
// wherever the check has no entry for the object or no value.
//
// T9 (R-1886): the processes only under load, a container's reason, service, ports and uptime,
// the packages behind a count, the forecast with the thresholds of its own check, and the rules
// of a module with their last value and the state the check gave them, never one worked out here.

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render } from '@testing-library/svelte';
import { setLanguage } from '$lib/i18n';
import type { MonitorCheck, MonitorCheckRule, MonitorObject } from '$lib/api/types';
import { monitoring } from '$lib/stores/monitoring';
import type { Writable } from 'svelte/store';
import BackupDetail from './BackupDetail.svelte';
import ContainerDetail from './ContainerDetail.svelte';
import ForecastDetail from './ForecastDetail.svelte';
import PackagesDetail from './PackagesDetail.svelte';
import PoolDetail from './PoolDetail.svelte';
import ProcessDetail from './ProcessDetail.svelte';
import RulesDetail, { type Origin } from './RulesDetail.svelte';
import SmartDetail from './SmartDetail.svelte';

vi.mock('$lib/stores/monitoring', async () => {
  const { writable } = await import('svelte/store');
  return { monitoring: writable({ checks: [], servers: [] }) };
});

const store = monitoring as unknown as Writable<{ checks: MonitorCheck[]; servers: unknown[] }>;

const NOW = new Date('2026-12-25T12:00:00Z');
const DAY = 86_400;
const nowS = NOW.getTime() / 1000;

const object = (
  kind: string,
  name: string,
  attributes: Record<string, string> = {},
  metrics: unknown[] = [],
): MonitorObject =>
  ({
    kind,
    name,
    attributes: Object.entries(attributes).map(([key, value]) => ({ key, value })),
    metrics,
  }) as unknown as MonitorObject;

/** The rows of the list by their label, in order. */
const values = (root: HTMLElement): Record<string, string> =>
  Object.fromEntries(
    [...root.querySelectorAll('dt')].map((dt) => [
      dt.textContent ?? '',
      dt.nextElementSibling?.textContent ?? '',
    ]),
  );

const said = (root: HTMLElement) => root.textContent?.replace(/\s+/g, ' ').trim();

beforeEach(() => {
  vi.useFakeTimers({ now: NOW, toFake: ['Date'] });
  setLanguage('de');
  store.set({ checks: [], servers: [] });
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

describe('SmartDetail', () => {
  const HDD = {
    device: '/dev/sda',
    kind: 'HDD',
    protocol: 'ATA',
    smart_passed: true,
    temp_c: 41,
    temp_warn: 45,
    temp_crit: 55,
    power_on_hours: 26_304,
    reallocated_sectors: 8,
    pending_sectors: 2,
    reported_uncorrect: 1,
    udma_crc_errors: 3,
    media_errors: 0,
    critical_warning_bits: [],
  };
  const NVME = {
    device: '/dev/nvme0n1',
    kind: 'NVMe',
    protocol: 'NVMe',
    smart_passed: false,
    temp_c: 62,
    temp_warn: 70,
    temp_crit: 80,
    power_on_hours: 20,
    available_spare_pct: 9,
    percentage_used: 97,
    media_errors: 4,
    reallocated_sectors: 0,
    pending_sectors: 0,
    critical_warning_bits: ['spare_capacity_below_threshold', 'media_read_only', 'bit_7'],
  };
  const show = (disk: Record<string, unknown>, device = disk.device as string) =>
    render(SmartDetail, {
      object: object('disk', `${device} (Modell)`, { device }),
      details: { disks: [{ device: '/dev/other', smart_passed: false }, disk] },
    }).container;

  it('names the verdict, the temperature with its thresholds, the hours and the sectors', () => {
    expect(values(show(HDD))).toEqual({
      Bauart: 'HDD',
      'Urteil des Laufwerks': 'bestanden',
      Temperatur: '41 °C (Warnung ab 45, kritisch ab 55)',
      Laufzeit: '26.304 h (1096 Tage)',
      'Umgelagerte Sektoren': '8',
      'Wartende Sektoren': '2',
      'Gemeldete nicht korrigierbare Fehler': '1',
      'CRC-Fehler (Kabel)': '3',
    });
  });

  it('names spare, wear, media errors and the critical warnings of an NVMe disk', () => {
    expect(values(show(NVME))).toEqual({
      Bauart: 'NVMe',
      'Urteil des Laufwerks': 'nicht bestanden',
      Temperatur: '62 °C (Warnung ab 70, kritisch ab 80)',
      Laufzeit: '20 h',
      Reserve: '9 %',
      Verschleiß: '97 %',
      Medienfehler: '4',
      'Kritische Warnungen':
        'Reserve unter der Schwelle des Herstellers · Laufwerk ist nur noch lesbar · bit_7',
    });
  });

  it.each([
    ['temperature_above_threshold', 'Temperatur außerhalb der Grenzen des Herstellers'],
    ['nvm_subsystem_reliability_degraded', 'Zuverlässigkeit durch Medienfehler eingeschränkt'],
    ['volatile_memory_backup_failed', 'Stützung des flüchtigen Speichers ausgefallen'],
    ['persistent_memory_region_unreliable', 'Persistenter Speicherbereich unzuverlässig'],
  ])('says %s in words', (bit, words) => {
    expect(values(show({ ...NVME, critical_warning_bits: [bit] }))['Kritische Warnungen']).toBe(
      words,
    );
  });

  it('says "keine" without a critical warning', () => {
    expect(values(show({ ...NVME, critical_warning_bits: [] }))['Kritische Warnungen']).toBe(
      'keine',
    );
  });

  it('says what the disk does not report, and never reads a missing value as zero', () => {
    const got = values(
      show({
        device: '/dev/sda',
        protocol: 'ATA',
        smart_passed: null,
        temp_c: 0,
        power_on_hours: 0,
      }),
    );
    expect(got).toEqual({
      'Urteil des Laufwerks': 'keines geliefert',
      Temperatur: 'Nicht erhoben',
      Laufzeit: 'Nicht erhoben',
      'Umgelagerte Sektoren': 'Nicht erhoben',
      'Wartende Sektoren': 'Nicht erhoben',
      'Gemeldete nicht korrigierbare Fehler': 'Nicht erhoben',
      'CRC-Fehler (Kabel)': 'Nicht erhoben',
    });
  });

  it('says from when the values of a sleeping disk are', () => {
    const root = show({ ...HDD, standby: true, read_at: '2026-12-24T08:00:00Z' });
    expect(root.querySelector('.note')?.textContent).toMatch(
      /^schläft, letzter Stand von 24\.12\.26, \d\d:00$/,
    );
    expect(values(root).Temperatur).toContain('41 °C');
  });

  it('has no values for a disk that slept since the agent started, found by its name', () => {
    const { container } = render(SmartDetail, {
      object: object('disk', '/dev/sdb'),
      details: { disks: [{ device: '/dev/sdb', category: 'ok', standby: true }] },
    });
    expect(said(container)).toBe('schläft, noch kein Stand');
  });

  it('says "Nicht erhoben" for a disk the check does not list', () => {
    expect(said(show(HDD, '/dev/sdz'))).toBe('Nicht erhoben');
  });
});

describe('PoolDetail', () => {
  const USED = { key: 'used', value: 72, unit: '%', warn: 80, crit: 90, below: false };
  const POOL = {
    name: 'tank',
    health: 'ONLINE',
    capacityPercent: 72,
    fragmentationPercent: 14,
    scrub: { state: 'FINISHED', errors: 0, end: nowS - 3 * DAY },
  };
  const show = (pool: Record<string, unknown>, metrics: unknown[] = [USED]) =>
    render(PoolDetail, {
      object: object('pool', 'tank', {}, metrics),
      details: {
        available: true,
        pools: [{ name: 'other', health: 'FAULTED', capacityPercent: 1 }, pool],
      },
    }).container;

  it('names health, fill level with its thresholds, fragmentation and the last scrub', () => {
    const root = show(POOL);
    expect(values(root)).toEqual({
      Zustand: 'ONLINE',
      Belegung: '72 % (Warnung ab 80, kritisch ab 90)',
      Fragmentierung: '14 %',
      'Letzter Scrub': 'Scrub abgeschlossen · vor 3 Tagen',
    });
    expect(root.querySelector('table')).toBeNull();
    expect(said(root)).toContain('Kein Vdev meldet Fehler.');
  });

  it('lists the vdevs with errors and their counters', () => {
    const root = show({
      ...POOL,
      health: 'DEGRADED',
      scrub: { state: 'FINISHED', errors: 2, end: nowS - 3 * DAY },
      vdevErrors: [
        { name: 'ata-WDC_1', read: 1200, write: 0, checksum: 7 },
        { name: 'mirror-0', read: 0, write: 3, checksum: 0 },
      ],
    });
    const cells = [...root.querySelectorAll('tbody tr')].map((tr) =>
      [...tr.children].map((c) => c.textContent),
    );
    expect(cells).toEqual([
      ['ata-WDC_1', '1.200', '0', '7'],
      ['mirror-0', '0', '3', '0'],
    ]);
    expect([...root.querySelectorAll('thead th')].map((th) => th.textContent)).toEqual([
      'Vdev mit Fehlern',
      'Lesen',
      'Schreiben',
      'Prüfsumme',
    ]);
    expect(values(root)['Letzter Scrub']).toBe('Scrub abgeschlossen · vor 3 Tagen · 2 Fehler');
    expect(said(root)).not.toContain('Kein Vdev');
  });

  it.each([
    [{ state: 'SCANNING', errors: 0 }, 'Scrub läuft'],
    [{ state: 'PAUSED', errors: 0 }, 'Scrub angehalten'],
    [{ state: 'CANCELED', errors: 0 }, 'Scrub abgebrochen'],
    [{ state: 'NEW', errors: 0 }, 'Scrub: NEW'],
  ])('says of the scrub %o: %s', (scrub, words) => {
    expect(values(show({ ...POOL, scrub }))['Letzter Scrub']).toBe(words);
  });

  it('claims no healthy vdevs for a pool without a scrub: the agent may not have read them', () => {
    const root = show({ name: 'tank', health: 'ONLINE', capacityPercent: 72 }, []);
    expect(values(root)).toEqual({
      Zustand: 'ONLINE',
      Belegung: '72 %',
      'Letzter Scrub': 'Nicht erhoben',
    });
    expect(said(root)).not.toContain('Vdev');
  });

  it('says "Nicht erhoben" for a pool the check does not list', () => {
    expect(said(show({ ...POOL, name: 'gone' }))).toBe('Nicht erhoben');
  });
});

describe('BackupDetail', () => {
  const GUEST = {
    vmid: 100,
    lastBackupTs: nowS - 5 * 3600,
    backupSize: 12 * 1024 ** 3,
    backupStorage: 'pbs',
    backupVerify: 'ok',
    backupJobs: [{ id: 'nightly', schedule: '02:00', storage: 'pbs' }],
  };
  const show = (guest: Record<string, unknown>, list: 'vms' | 'unrated' = 'vms') =>
    render(BackupDetail, {
      object: object('guest-backup', 'web', { vmid: '100' }),
      details: { vms: [{ vmid: 1000, lastBackupTs: null }], [list]: [guest] },
    }).container;

  it('names time, size, storage, verification and job of the newest backup', () => {
    const got = values(show(GUEST));
    expect(got['Letztes Backup']).toMatch(/^25\.12\., .+ \(vor 5 h\)$/);
    expect(got).toMatchObject({ Größe: '12 GiB', Ablage: 'pbs' });
    expect(got.Verifizierung).toBe('verifiziert');
    expect(got.Jobs).toContain('nightly');
    expect(got.Jobs).toContain('02:00');
  });

  it('names the last failed run', () => {
    const root = show({ ...GUEST, backupError: 'job failed: no space', backupErrorTs: nowS - DAY });
    expect(root.querySelector('.error')?.textContent).toContain('job failed: no space');
    expect(show(GUEST).querySelector('.error')).toBeNull();
  });

  it('says that there is no backup and that no job covers the guest', () => {
    expect(values(show({ vmid: 100, lastBackupTs: null, backupJobs: [] }))).toEqual({
      'Letztes Backup': 'keins gefunden',
      Jobs: 'kein Job',
    });
  });

  it('knows an excluded guest too, and says what the server does not send', () => {
    expect(values(show({ vmid: '100', reason: 'excluded' }, 'unrated'))).toEqual({
      'Letztes Backup': 'Nicht erhoben',
      Größe: 'Nicht erhoben',
      Ablage: 'Nicht erhoben',
      Verifizierung: 'Nicht erhoben',
      Jobs: 'Nicht erhoben',
    });
  });

  it('says "Nicht erhoben" while Proxmox does not answer', () => {
    const { container } = render(BackupDetail, {
      object: object('guest-backup', 'web'),
      details: { available: false, error: 'timeout', vms: [] },
    });
    expect(said(container)).toBe('Nicht erhoben');
  });
});

/** The text of each cell, row by row. */
const cells = (root: HTMLElement): string[][] =>
  [...root.querySelectorAll('tr')].map((tr) =>
    [...tr.querySelectorAll('th, td')].map((td) => td.textContent?.trim() ?? ''),
  );

describe('ProcessDetail', () => {
  const details = {
    top_processes: {
      cpu: [
        { pid: 4711, name: 'java', cpu_pct: 187.46 },
        { pid: 12, name: 'postgres', cpu_pct: 3 },
      ],
      memory: [{ pid: 4711, name: 'java', rss: 3 * 1024 ** 3 }],
    },
  };
  const show = (kind: string, status: string, d: unknown = details) =>
    render(ProcessDetail, {
      object: { ...object(kind, kind), status } as MonitorObject,
      details: d,
    }).container;

  it('lists what uses the CPU or the memory, in the order of the agent', () => {
    expect(cells(show('cpu', 'warning'))).toEqual([
      ['Prozess', 'PID', 'CPU'],
      ['java', '4711', '187,5 %'],
      ['postgres', '12', '3 %'],
    ]);
    cleanup();
    expect(cells(show('memory', 'critical'))).toEqual([
      ['Prozess', 'PID', 'RAM'],
      ['java', '4711', '3 GiB'],
    ]);
  });

  it('names none beside a good state, even while the agent already sends some', () => {
    const root = show('cpu', 'ok');
    expect(said(root)).toBe('Der Agent nennt die Prozesse erst bei hoher Last.');
  });

  it.each([[null], [{}], [{ top_processes: { cpu: [] } }]])(
    'says "Nicht erhoben" under load without a list (%j)',
    (d) => {
      expect(said(show('cpu', 'warning', d))).toBe('Nicht erhoben');
    },
  );
});

describe('ContainerDetail', () => {
  const running = {
    name: 'nginx',
    state: 'running',
    category: 'ok',
    reason: null,
    compose_project: 'mailcow',
    compose_service: 'nginx-mailcow',
    ports: ['0.0.0.0:443->443/tcp', '[::]:443->443/tcp'],
    started_at: nowS - 3 * DAY,
  };
  const show = (c: unknown, name = 'nginx') =>
    render(ContainerDetail, { object: object('container', name), details: { containers: [c] } })
      .container;

  it('says the compose service, the ports and how long it runs', () => {
    expect(values(show(running))).toEqual({
      Laufzeit: '3 Tage',
      'Compose-Dienst': 'nginx-mailcow',
      Ports: '0.0.0.0:443->443/tcp, [::]:443->443/tcp',
    });
  });

  it.each([
    [{ reason: 'exit:137', state: 'exited' }, 'Code 137'],
    [{ reason: 'exit:-1', state: 'exited' }, 'Code -1'],
    [{ reason: 'oom', state: 'exited' }, 'Speicher erschöpft'],
    [{ reason: 'a_new_one', state: 'removing' }, 'removing'],
  ])('says why it is not fine, and no uptime once it is down (%j)', (over, words) => {
    const v = values(show({ ...running, ...over }));
    expect(v.Grund).toContain(words);
    expect(v).not.toHaveProperty('Laufzeit');
  });

  it('counts the restarts in the reason', () => {
    const v = values(show({ ...running, reason: 'restarted', restart_count: 7 }));
    expect(v.Grund).toContain('7');
    expect(v.Laufzeit).toBe('3 Tage');
  });

  it('tells a container without anything more from one docker does not name', () => {
    expect(said(show({ name: 'nginx', state: 'exited', category: 'ok' }))).toBe(
      'Keine weiteren Angaben.',
    );
    cleanup();
    expect(said(show(running, 'redis'))).toBe('Nicht erhoben');
  });
});

describe('PackagesDetail', () => {
  const show = (kind: string, metrics: unknown[], details: unknown) =>
    render(PackagesDetail, { object: object(kind, kind, {}, metrics), details }).container;
  const names = (root: HTMLElement) => [...root.querySelectorAll('li')].map((li) => li.textContent);

  it('lists the packages with a security update and says how many more there are', () => {
    const root = show('updates', [{ key: 'security', value: 5 }], {
      security_packages: ['openssl', 'libssl3'],
      reboot_packages: ['linux-image-amd64'],
    });
    expect(names(root)).toEqual(['openssl', 'libssl3']);
    expect(said(root)).toContain('und 3 weitere');
  });

  it('lists the packages that wait for the reboot, without a count', () => {
    const root = show('reboot', [{ key: 'required', value: 'yes' }], {
      security_packages: ['openssl'],
      reboot_packages: ['linux-image-amd64'],
    });
    expect(names(root)).toEqual(['linux-image-amd64']);
    expect(said(root)).toBe('linux-image-amd64');
  });

  it.each([
    ['updates', { key: 'security', value: 0 }, 'Keine.'],
    ['updates', { key: 'security', value: 2 }, 'Nicht erhoben'],
    ['reboot', { key: 'required', value: 'no' }, 'Keine.'],
    ['reboot', { key: 'required', value: 'yes' }, 'Nicht erhoben'],
  ])('tells none from unnamed (%s, %j)', (kind, metric, words) => {
    expect(said(show(kind, [metric], {}))).toBe(words);
  });

  it('says "Nicht erhoben" where nothing was counted', () => {
    expect(said(show('updates', [], null))).toBe('Nicht erhoben');
  });
});

describe('ForecastDetail', () => {
  const mount = { ...object('mount', '/var'), serverId: 's1' } as MonitorObject;
  const forecast = (m: unknown, over: Partial<MonitorCheck> = {}) =>
    ({
      id: 'f1',
      name: 'Prognose web1',
      serverId: 's1',
      checkType: 'disk_forecast',
      enabled: true,
      config: {},
      state: { details: { mounts: [m] } },
      ...over,
    }) as unknown as MonitorCheck;
  const show = (check: MonitorCheck, objects: MonitorObject[] = []) => {
    store.set({ checks: [check], servers: [] });
    return render(ForecastDetail, { object: mount, objects }).container;
  };

  it('says when the mount is full, against the thresholds of the forecast check', () => {
    const root = show(
      forecast(
        { mount: '/var', percent: 81, hours_left: 48, rate_pp_per_hour: 0.4 },
        { config: { warn_hours: 72, crit_hours: 12 } },
      ),
    );
    expect(values(root)).toEqual({
      Aussicht: 'noch ~2 Tage bis voll',
      'Schwellen (Stunden bis voll)': 'Warnung unter 72, kritisch unter 12',
      Zuwachs: '9,6 Prozentpunkte je Tag',
      Check: 'Prognose web1',
    });
  });

  // By the hour every one of them would read 0 beside a time to full (R-1886).
  it.each([
    [0.042, 240, '1 Prozentpunkte je Tag'],
    [0.011, 900, '0,3 Prozentpunkte je Tag'],
    [-0.003, null, '-0,1 Prozentpunkte je Tag'],
    [-0.001, null, '0 Prozentpunkte je Tag'],
    [0, null, '0 Prozentpunkte je Tag'],
  ])('tells a slow growth from none (%s points an hour)', (rate, left, words) => {
    const v = values(show(forecast({ mount: '/var', hours_left: left, rate_pp_per_hour: rate })));
    expect(v.Zuwachs).toBe(words);
  });

  it('takes the defaults of the checker where the check names no threshold', () => {
    const v = values(show(forecast({ mount: '/var', hours_left: null })));
    expect(v.Aussicht).toBe('stabil');
    expect(v['Schwellen (Stunden bis voll)']).toBe('Warnung unter 24, kritisch unter 8');
    expect(v).not.toHaveProperty('Zuwachs');
  });

  it('says "Nicht erhoben" without a forecast, and for one whose check an exception stops', () => {
    expect(said(show(forecast({ mount: '/', hours_left: 48 })))).toBe('Nicht erhoben');
    cleanup();
    const stopped = {
      ...object('check', 'Prognose web1'),
      checkId: 'f1',
      exception: { source: 'exception', effect: 'skip' },
    } as unknown as MonitorObject;
    expect(said(show(forecast({ mount: '/var', hours_left: 48 }), [stopped]))).toBe(
      'Nicht erhoben',
    );
  });
});

describe('RulesDetail', () => {
  const rule = (over: Partial<MonitorCheckRule>): MonitorCheckRule => ({
    field: 'temp',
    op: 'gt',
    value: 55,
    level: 'warning',
    ...over,
  });
  const WARN = rule({});
  const CRIT = rule({ value: 65, level: 'critical' });
  const probe = (over: object = {}) => ({
    status: 'ok',
    measured_ts: nowS - 60,
    values: { temp: 61 },
    firing: ['temp.warning'],
    resting: [],
    ...over,
  });

  function show(
    rules: MonitorCheckRule[],
    details: unknown,
    {
      origin = 'catalog' as Origin,
      excepted = [] as string[],
      muted = [] as string[],
      status = 'warning',
      checkStatus = 'warning',
    } = {},
  ) {
    const { container } = render(RulesDetail, {
      object: { ...object('check', 'nginx'), status } as MonitorObject,
      check: { state: { status: checkStatus } } as unknown as MonitorCheck,
      rows: rules.map((r) => ({ rule: r, origin })),
      excepted: new Set(excepted),
      muted: new Set(muted),
      details,
    });
    return container;
  }
  const states = (root: HTMLElement) =>
    [...root.querySelectorAll<HTMLElement>('tr')].map((tr) => tr.dataset.state);
  const now = (root: HTMLElement) =>
    [...root.querySelectorAll('td.now')].map((td) => td.textContent?.replace(/\s+/g, ' ').trim());

  it('puts the value and what the check made of it beside each rule', () => {
    const root = show([WARN, CRIT], probe());
    expect(now(root)).toEqual(['61 schlägt an', '61 in Ordnung']);
    expect(root.querySelector('.note')).toBeNull();
  });

  // The value is over the limit, the check says it holds (hysteresis, "when", a delta): the
  // screen repeats the check.
  it('never compares the value with the limit itself', () => {
    expect(states(show([WARN, CRIT], probe({ values: { temp: 99 }, firing: [] })))).toEqual([
      'ok',
      'ok',
    ]);
    cleanup();
    expect(states(show([WARN], probe({ values: { temp: 52 } })))).toEqual(['firing']);
  });

  it('names a rule that is not reported, with the state it is rated as', () => {
    const root = show([WARN, CRIT], probe(), { muted: ['temp.warning'] });
    expect(states(root)).toEqual(['firing', 'ok']);
    expect([...root.querySelectorAll<HTMLElement>('tr')].map((tr) => tr.dataset.muted)).toEqual([
      'true',
      undefined,
    ]);
  });

  it('marks a rule that is switched off or excepted as not rated, whatever it said', () => {
    expect(states(show([WARN], probe(), { origin: 'off' }))).toEqual(['unrated']);
    cleanup();
    const root = show([WARN, CRIT], probe(), { excepted: ['temp.warning'] });
    expect(states(root)).toEqual(['unrated', 'ok']);
    expect(root.querySelector('tr')?.dataset.excepted).toBe('true');
  });

  it('says that a rule rests: the check says so, or its "unless" applies', () => {
    expect(
      states(show([WARN, CRIT], probe({ firing: [], resting: [{ key: 'temp.warning' }] }))),
    ).toEqual(['resting', 'ok']);
    cleanup();
    const unless = rule({ unless: { field: 'maintenance', value: true } });
    expect(
      states(show([unless], probe({ values: { temp: 61, maintenance: true }, firing: [] }))),
    ).toEqual(['resting']);
    cleanup();
    expect(states(show([unless], probe({ values: { temp: 61, maintenance: false } })))).toEqual([
      'firing',
    ]);
  });

  it.each([
    ['a run that failed', probe({ status: 'timeout' }), {}],
    ['a check without a rating', probe(), { checkStatus: 'unknown' }],
    ['an object without a rating', probe(), { status: 'unknown' }],
    ['a stale object', probe(), { status: 'stale' }],
    ['no details', null, {}],
  ])('does not read "firing" from %s', (_, details, over) => {
    expect(states(show([WARN, CRIT], details, over))).toEqual(['unknown', 'unknown']);
  });

  it.each([
    ['a run that failed', { status: 'timeout' }, {}],
    ['a stale object', {}, { status: 'stale' }],
  ])('does not read "resting" from %s either', (_, over, shown) => {
    const unless = rule({ value: 65, unless: { field: 'maintenance', value: true } });
    const details = probe({
      values: { temp: 61, maintenance: true },
      firing: [],
      resting: [{ key: 'temp.critical' }],
      ...over,
    });
    expect(states(show([CRIT, unless], details, shown))).toEqual(['unknown', 'unknown']);
  });

  it('says how old the values are once a run measured nothing', () => {
    const root = show([WARN], probe({ status: 'timeout', measured_ts: nowS - 2 * 3600 }));
    expect([...root.querySelectorAll('.note')].map((n) => n.textContent)).toEqual([
      'Fühler meldet „timeout“',
      'Werte der letzten Messung, vor 2 h.',
    ]);
    expect(now(root)).toEqual(['61 unbekannt']);
  });

  it('says why the sensor delivered nothing, and nothing of it after a good run', () => {
    const root = show([WARN], probe({ status: 'denied' }));
    expect(root.querySelector('.note')?.textContent).toBe(
      'Zugriff verweigert, der Agent wartet auf neue Zugangsdaten',
    );
    expect(show([WARN], probe()).querySelector('.note')).toBeNull();
  });

  it('takes a missing value for unknown, but for good where the rule says so', () => {
    const d = probe({ values: {}, firing: ['temp.warning', 'temp.critical'] });
    expect(now(show([WARN, rule({ ...CRIT, if_absent: 'ok' })], d))).toEqual([
      '— unbekannt',
      '— in Ordnung',
    ]);
  });

  it('knows no answer to a number rule from a text, but does to a comparison', () => {
    const d = probe({ values: { temp: 'failed' }, firing: ['state'] });
    const isFailed = rule({ op: 'in', value: ['failed', 'dead'], key: 'state' });
    expect(states(show([WARN, isFailed], d))).toEqual(['unknown', 'firing']);
  });
});
