// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// arch-monitoring-neu-p2c T8 (R-1886, R-1537, R-1536): what the drawer says of a disk, a pool and
// a guest beyond the metrics. Pins the values of each kind of disk and the critical warnings of
// NVMe in words, a sleeping disk with and without a last state, the vdevs with errors against a
// pool the agent could not read, the backup of a guest with and without one, and "Nicht erhoben"
// wherever the check has no entry for the object or no value.

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render } from '@testing-library/svelte';
import { setLanguage } from '$lib/i18n';
import type { MonitorObject } from '$lib/api/types';
import BackupDetail from './BackupDetail.svelte';
import PoolDetail from './PoolDetail.svelte';
import SmartDetail from './SmartDetail.svelte';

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
