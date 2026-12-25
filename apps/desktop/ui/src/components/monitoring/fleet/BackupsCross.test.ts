// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// arch-monitoring-neu-p2c T6 (R-1534, R-1535, R-1536): the cross view "Backups", over the real
// fleet store, models and dictionaries. Pins the summary and its filter, the groups with the
// worst first, the real time of the last backup, the grey rows of excluded and stopped guests,
// the reporting servers, the exception per row, and what the view says without a time or rows.

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, within } from '@testing-library/svelte';
import { tick } from 'svelte';
import type { Writable } from 'svelte/store';
import type { MonitorCheck, MonitorObject } from '$lib/api/types';
import { setLanguage } from '$lib/i18n';

const h = vi.hoisted(() => ({
  fetchObjects: vi.fn(),
  openServerPage: vi.fn(),
  session: { serverUrl: 'https://monitor.example.org', username: 'admin', isAdmin: true },
}));

vi.mock('$lib/api/monitoring', () => ({ monitoringApi: { fetchObjects: h.fetchObjects } }));
vi.mock('$lib/stores/session', () => ({ currentSession: () => h.session }));
vi.mock('$lib/stores/statusBar', () => ({ showStatus: vi.fn(), reportError: vi.fn() }));
vi.mock('$lib/stores/monitoring', async () => {
  const { derived, writable } = await import('svelte/store');
  const monitoring = writable({ hasLoaded: true, checks: [], servers: [] });
  return {
    monitoring,
    monitoringChecks: derived(monitoring, (s) => s.checks),
    monitoringServers: derived(monitoring, (s) => s.servers),
    openServerPage: h.openServerPage,
  };
});

import { monitoring } from '$lib/stores/monitoring';
import { setBackupFilter, useFleet } from '$lib/stores/monitorFleet';
import BackupsCross from './BackupsCross.svelte';

const store = monitoring as unknown as Writable<{
  hasLoaded: boolean;
  checks: unknown[];
  servers: { id: string; name: string }[];
}>;

const NOW = new Date('2026-12-25T12:00:00Z');
const hoursAgo = (n: number) => NOW.getTime() / 1000 - n * 3600;

function guest(server: string, id: string, over: Partial<MonitorObject> = {}): MonitorObject {
  return {
    checkId: `c-${server}`,
    checkName: 'Backups',
    serverId: server,
    key: `${server}/guest-backup/${id}`,
    kind: 'guest-backup',
    name: `VM ${id.split('/').at(-1)}`,
    status: 'ok',
    reason: '',
    since: '2026-12-25T10:00:00Z',
    badSince: null,
    goneAt: null,
    metrics: [],
    attributes: [],
    exception: null,
    ...over,
  } as unknown as MonitorObject;
}

const age = (value: number, status: string) =>
  [
    { key: 'age', value, unit: 'h', warn: 26, crit: null, status },
  ] as unknown as MonitorObject['metrics'];

const check = (server: string, details: unknown, over: object = {}): MonitorCheck =>
  ({
    id: `c-${server}`,
    serverId: server,
    checkType: 'proxmox_backup',
    enabled: true,
    state: { status: 'ok', details },
    ...over,
  }) as unknown as MonitorCheck;

const EXCLUDED = { source: 'setting', effect: 'skip' } as MonitorObject['exception'];

// Two nodes of the cluster "prod" and a host of its own.
const OBJECTS = [
  guest('s1', 'prod/101', { metrics: age(3, 'ok') }),
  guest('s2', 'prod/101', { metrics: age(3, 'ok') }),
  guest('s1', 'prod/102', { status: 'warning', reason: '50h old', metrics: age(50, 'warning') }),
  guest('s2', 'prod/102', { metrics: age(3, 'ok') }),
  guest('s1', 'prod/103', { status: 'not_collected', exception: EXCLUDED, metrics: age(900, '') }),
  guest('s1', 'prod/104', { status: 'not_collected', reason: 'Not running, backup not rated' }),
  guest('s3', '101', { status: 'critical', reason: 'No backup' }),
];
const CHECKS = [
  check('s1', {
    available: true,
    error: null,
    vms: [
      {
        vmid: 101,
        lastBackupTs: hoursAgo(3),
        backupStorage: 'pbs',
        backupSize: 1_073_741_824,
        backupVerify: 'ok',
      },
      {
        vmid: 102,
        lastBackupTs: hoursAgo(50),
        backupVerify: 'failed',
        backupJobs: [],
        backupError: 'ERROR: Backup of VM 102 failed - lock',
        backupErrorTs: hoursAgo(5),
      },
    ],
    unrated: [
      { vmid: 103, lastBackupTs: hoursAgo(900), reason: 'excluded' },
      {
        vmid: 104,
        lastBackupTs: hoursAgo(240),
        backupVerify: 'running',
        backupError: 'ERROR: Backup of VM 104 failed - timeout',
        reason: 'stopped',
      },
    ],
  }),
  check('s2', { available: true, vms: [{ vmid: 101, lastBackupTs: hoursAgo(3) }] }),
  check('s3', { available: true, vms: [{ vmid: 101, lastBackupTs: null, backupJobs: [] }] }),
];

const onOpen = vi.fn();
const onAdd = vi.fn();
let leave: () => void;

async function show(objects = OBJECTS, checks: unknown[] = CHECKS): Promise<void> {
  h.fetchObjects.mockResolvedValue(objects);
  store.update((s) => ({ ...s, checks }));
  leave = useFleet();
  await tick();
  await tick();
  await tick();
  render(BackupsCross, { clock: NOW, selected: null, onOpen, onAdd, pageSize: 150 });
}

const text = (e: Element | null | undefined) => e?.textContent?.replace(/\s+/g, ' ').trim();
const body = () => screen.getAllByRole('row').slice(1);
/** Groups as "# name", guests by their name. */
const list = () =>
  body().map((r) =>
    r.classList.contains('fleet-group') ? `# ${text(r)}` : text(r.querySelector('.fleet-open')),
  );
const row = (name: string, nth = 0) =>
  body().filter((r) => text(r.querySelector('.fleet-open')) === name)[nth];
/** The cell of a row under a column head. */
const cell = (r: Element, head: string) => {
  const at = screen.getAllByRole('columnheader').findIndex((h) => text(h)?.startsWith(head));
  return r.children[at];
};
const pill = (e: Element) => e.querySelector('.pill')?.className.match(/pill-(\w+)/)?.[1];
const chips = () => screen.getAllByRole('radio').map(text);

beforeEach(() => {
  vi.useFakeTimers({ now: NOW, toFake: ['Date'] });
  setLanguage('de');
  h.session = { ...h.session };
  store.set({
    hasLoaded: true,
    checks: [],
    servers: [
      { id: 's1', name: 'pve1' },
      { id: 's2', name: 'pve2' },
      { id: 's3', name: 'solo' },
    ],
  });
});
afterEach(() => {
  cleanup();
  leave?.();
  setBackupFilter('');
  vi.useRealTimers();
  vi.clearAllMocks();
});

describe('the list', () => {
  it('groups by cluster or server, the worst first, unrated guests last in their group', async () => {
    await show();
    expect(list()).toEqual([
      '# solo',
      'VM 101',
      '# Cluster prod',
      'VM 102',
      'VM 101',
      'VM 103',
      'VM 104',
    ]);
  });

  it('says when the last backup ran, with its threshold, or that there is none', async () => {
    await show();
    const old = text(row('VM 102'));
    expect(old).toContain('vor 2 Tagen');
    expect(old).toContain('23.12.26');
    expect(old).toContain('Warnung ab 26 h');
    expect(old).not.toContain('innerhalb');
    expect(text(row('VM 101'))).toContain('keins gefunden');
  });

  it('names the cause beside the reason: no job covers the guest', async () => {
    await show();
    expect(text(row('VM 102'))).toContain('50h old');
    expect(text(row('VM 102')?.querySelector('.backup-sub'))).toContain('Job');
  });

  it('says where the last backup lies, how big it is and whether it was verified', async () => {
    await show();
    // VM 102 ran without a storage, VM 101 of "solo" never.
    expect(text(cell(row('VM 101', 1), 'Ablage'))).toBe('pbs · 1 GiB');
    expect(text(cell(row('VM 102'), 'Ablage'))).toBe('–');
    const [ok, failed, other, none] = [
      row('VM 101', 1),
      row('VM 102'),
      row('VM 104'),
      row('VM 101'),
    ];
    expect([ok, failed, other, none].map((r) => text(cell(r, 'Verifizierung')))).toEqual([
      'verifiziert',
      'Verifizierung fehlgeschlagen',
      'Verifizierung: running',
      '–',
    ]);
    expect([ok, failed, other, none].map((r) => pill(cell(r, 'Verifizierung')))).toEqual([
      'ok',
      'crit',
      'muted',
      undefined,
    ]);
  });

  it('names the last error of a rated guest, with its age', async () => {
    await show();
    const error = 'ERROR: Backup of VM 102 failed - lock';
    expect(text(row('VM 102').querySelector('.backup-sub'))).toContain(
      `Letzter Fehler (vor 5 h): ${error}`,
    );
    // Nobody rates the stopped guest: its error is no cause of anything.
    expect(text(row('VM 104'))).not.toContain('Letzter Fehler');
  });

  it('shows an excluded guest grey as "Ausnahme", a stopped one as not rated', async () => {
    await show();
    const [excluded, stopped] = [row('VM 103'), row('VM 104')];
    expect(text(excluded)).toContain('Ausnahme');
    expect(text(stopped)).toContain('gestoppt, nicht bewertet');
    for (const r of [excluded, stopped]) expect(r.classList.contains('is-hidden')).toBe(true);
    expect(text(stopped)).toContain('vor 10 Tagen');
    expect(row('VM 102').classList.contains('is-hidden')).toBe(false);
  });

  it('links every server that reports the guest', async () => {
    await show();
    const servers = row('VM 102').querySelector<HTMLElement>('.backup-servers')!;
    expect(text(servers)).toMatch(/pve1.*pve2/);
    await fireEvent.click(within(servers).getByText('pve2'));
    expect(h.openServerPage).toHaveBeenCalledWith('s2');
  });

  it('opens the worst report of a guest and offers an exception for it', async () => {
    await show();
    await fireEvent.click(within(row('VM 102')).getByRole('button', { name: 'VM 102' }));
    expect(onOpen.mock.calls[0][0]).toBe(OBJECTS[2]);
    await fireEvent.click(within(row('VM 102')).getByRole('button', { name: /Ausnahme/ }));
    expect(onAdd.mock.calls[0][0]).toMatchObject({ key: OBJECTS[2].key });
  });

  it('keeps the groups together when another column sorts', async () => {
    await show();
    await fireEvent.click(screen.getByRole('button', { name: /Gast/ }));
    expect(list()).toEqual([
      '# Cluster prod',
      'VM 101',
      'VM 102',
      'VM 103',
      'VM 104',
      '# solo',
      'VM 101',
    ]);
  });
});

describe('the summary', () => {
  it('counts the states, "unknown" only while there is one', async () => {
    await show();
    expect(chips()).toEqual([
      'Alle 5',
      'Kein Backup 1',
      'Veraltet 1',
      'Aktuell 1',
      'Ausgenommen 1',
      'Gestoppt 1',
    ]);
    cleanup();
    leave();
    h.session = { ...h.session };
    await show([...OBJECTS, guest('s3', '105', { status: 'unknown' })]);
    expect(chips()).toContain('Unbekannt 1');
  });

  it('filters by a state, and says when none is in it', async () => {
    await show();
    await fireEvent.click(screen.getByRole('radio', { name: 'Gestoppt 1' }));
    expect(list()).toEqual(['# Cluster prod', 'VM 104']);
    cleanup();
    leave();
    h.session = { ...h.session };
    await show([OBJECTS[0]]);
    setBackupFilter('missing');
    await tick();
    expect(screen.queryByRole('table')).toBeNull();
    expect(screen.getByRole('radio', { name: 'Kein Backup 0' })).toBeTruthy();
  });
});

describe('a server before this version, and one without data', () => {
  it('shows the same rows without a time', async () => {
    await show(OBJECTS, [
      check('s1', { available: true, vms: [{ vmid: 101 }, { vmid: 102 }] }),
      check('s3', { available: true, vms: [{ vmid: 101 }] }),
    ]);
    expect(list()).toHaveLength(7);
    expect(text(row('VM 102'))).not.toContain('vor ');
    expect(text(row('VM 104'))).toContain('gestoppt, nicht bewertet');
  });

  it('names an outage above the rows, which keep their last state', async () => {
    const down = { available: false, error: 'timeout', vms: [] };
    await show(OBJECTS, [check('s1', down, { state: { status: 'unknown', details: down } })]);
    const notes = screen.getByRole('list', { name: 'Hinweise zu den Backup-Checks' });
    expect(within(notes).getAllByRole('listitem')).toHaveLength(1);
    expect(text(notes)).toContain('pve1');
    expect(list()).toHaveLength(7);
  });

  it('points to the template while no server has a backup check', async () => {
    await show([], []);
    expect(document.body.textContent).toContain('Template „Proxmox Host“');
    expect(screen.queryByRole('radiogroup')).toBeNull();
  });
});
