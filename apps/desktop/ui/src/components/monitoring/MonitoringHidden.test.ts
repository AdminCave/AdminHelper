// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// arch-monitoring-neu-p2b T9 (R-1885): the list "Ausgeblendet". Pins the groups and their order
// (up for review first, whatever the state), what a line says, that one a user ended comes only
// on request and offers nothing, the actions (confirm, change from the first present object it
// takes in, end after asking), that a refusal is reported and reloads, and that the reader's
// own hub mutes stand among those that apply and can be lifted there.

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import type { Writable } from 'svelte/store';
import type {
  MonitorCheckRules,
  MonitorException,
  MonitorObject,
  NotificationItem,
} from '$lib/api/types';
import { setLanguage } from '$lib/i18n';
import { IpcError, SESSION_EXPIRED } from '$lib/utils/errors';

const h = vi.hoisted(() => ({
  fetchExceptions: vi.fn(),
  reviewException: vi.fn(),
  endException: vi.fn(),
  fetchObjects: vi.fn(),
  fetchCheckRules: vi.fn(),
  fetchServerMutes: vi.fn(),
  fetchFeed: vi.fn(),
  unmuteServer: vi.fn(),
  loadMonitoring: vi.fn(),
  unmuteIncident: vi.fn(),
  showStatus: vi.fn(),
  reportError: vi.fn(),
  confirmDialog: vi.fn(),
  dialog: vi.fn(),
  session: { serverUrl: 'https://monitor.example.org', username: 'admin', isAdmin: true },
  stores: {} as { monitoring?: Writable<{ checks: unknown[]; servers: unknown[] }> },
}));

vi.mock('$lib/api/monitoring', () => ({
  monitoringApi: {
    fetchExceptions: h.fetchExceptions,
    reviewException: h.reviewException,
    endException: h.endException,
    fetchObjects: h.fetchObjects,
    fetchCheckRules: h.fetchCheckRules,
  },
}));
vi.mock('$lib/api/notifications', () => ({
  notificationsApi: { fetchServerMutes: h.fetchServerMutes, fetchFeed: h.fetchFeed },
}));
vi.mock('$lib/stores/monitoring', async () => {
  const { derived, writable } = await import('svelte/store');
  const monitoring = writable<{ checks: unknown[]; servers: unknown[] }>({
    checks: [],
    servers: [],
  });
  h.stores.monitoring = monitoring;
  return {
    monitoring,
    monitoringServers: derived(monitoring, (s) => s.servers),
    loadMonitoring: h.loadMonitoring,
  };
});
vi.mock('$lib/stores/notifications', () => ({
  CENTER_PAGE: 500,
  unmuteServer: h.unmuteServer,
  unmuteIncident: h.unmuteIncident,
}));
vi.mock('$lib/stores/session', () => ({ currentSession: () => h.session }));
vi.mock('$lib/stores/statusBar', () => ({ showStatus: h.showStatus, reportError: h.reportError }));
vi.mock('../ui/ConfirmDialog.svelte', () => ({ confirmDialog: h.confirmDialog }));
vi.mock('./ExceptionDialog.svelte', () => ({ default: h.dialog }));

import MonitoringHidden from './MonitoringHidden.svelte';

const NOW = new Date('2026-11-30T12:00:00Z');

const CHECKS = [
  { id: 'c-mount', name: 'Platten', checkType: 'disk', moduleId: null },
  { id: 'c-pve', name: 'Proxmox', checkType: 'probe', moduleId: 'proxmox' },
  { id: 'c-ping', name: 'Ping', checkType: 'probe', moduleId: null },
];
const SERVERS = [
  { id: 's1', name: 'db1', hostname: 'db1.example.org', tags: ['db'] },
  { id: 's2', name: 'web1', hostname: 'web1.example.org', tags: ['web'] },
];

function exception(over: Partial<MonitorException>): MonitorException {
  return {
    id: 'e1',
    scopeKind: 'check',
    scopeValue: 'c-mount',
    serverId: 's1',
    objectKind: null,
    objectPattern: null,
    unstable: false,
    effect: 'no_notify',
    durationKind: 'permanent',
    startsAt: null,
    endsAt: null,
    weekdays: [],
    startTime: null,
    durationMinutes: null,
    timezone: 'UTC',
    reason: 'Umzug',
    enabled: true,
    origin: 'api',
    createdAt: '2026-11-01T00:00:00Z',
    createdBy: 'admin',
    createdById: 'u1',
    updatedAt: null,
    updatedBy: null,
    updatedById: null,
    endedAt: null,
    endedBy: null,
    endedById: null,
    ruleKey: null,
    tag: null,
    boundMetric: null,
    boundValue: null,
    condition: null,
    reviewedAt: null,
    reviewedBy: null,
    reviewedById: null,
    state: 'active',
    stateReason: null,
    affected: 2,
    reviewReason: null,
    ...over,
  };
}

function obj(over: Partial<MonitorObject>): MonitorObject {
  return {
    checkId: 'c-mount',
    checkName: 'Platten',
    serverId: 's1',
    key: 'k',
    kind: 'mount',
    name: 'n',
    status: 'ok',
    reason: '',
    since: '2026-11-30T10:00:00Z',
    badSince: null,
    stable: true,
    goneAt: null,
    lastCheck: '2026-11-30T11:59:00Z',
    exception: null,
    metrics: [],
    attributes: [],
    pattern: null,
    ...over,
  };
}

function feedRow(over: Partial<NotificationItem>): NotificationItem {
  return {
    id: 1,
    createdAt: '2026-11-30T08:00:00Z',
    severity: 'warning',
    category: 'monitoring',
    eventType: 'monitor.alert',
    title: 'Platte voll',
    read: false,
    incidentId: 7,
    muted: false,
    mutedUntil: null,
    muteSource: null,
    ...over,
  };
}

const ACTIVE = exception({ id: 'e-active' });
const RESTING = exception({
  id: 'e-resting',
  state: 'resting',
  stateReason: 'outside_window',
  durationKind: 'weekly',
  weekdays: [0, 2],
  startTime: '22:00',
  durationMinutes: 120,
  timezone: 'Europe/Berlin',
});
const OLD = exception({
  id: 'e-old',
  createdAt: '2026-08-01T00:00:00Z',
  reviewReason: 'permanent_old',
});
const MIGRATED = exception({
  id: 'e-migrated',
  origin: 'migration',
  createdBy: null,
  createdById: null,
  createdAt: null,
  reason: null,
  state: 'resting',
  stateReason: 'disabled',
  reviewReason: 'migrated',
});
// Ended by the system: the service lists it until someone ends it.
const EXPIRED = exception({
  id: 'e-expired',
  durationKind: 'once',
  endsAt: '2026-11-29T00:00:00Z',
  state: 'ended',
  stateReason: 'expired',
});
// Ended by a user: listed only on request.
const LIFTED = exception({
  id: 'e-lifted',
  state: 'ended',
  stateReason: 'ended',
  endedAt: '2026-11-29T10:00:00Z',
  endedBy: 'kevin',
});

function setup(
  list: MonitorException[] = [ACTIVE, RESTING, OLD, MIGRATED, EXPIRED],
  mutes: { servers?: { serverId: string; until: string }[]; feed?: NotificationItem[] } = {},
) {
  h.fetchExceptions.mockImplementation((_s: unknown, includeEnded: boolean) =>
    Promise.resolve(includeEnded ? [...list, LIFTED] : list),
  );
  h.fetchServerMutes.mockResolvedValue(mutes.servers ?? []);
  h.fetchFeed.mockResolvedValue(mutes.feed ?? []);
}

function show() {
  return render(MonitoringHidden, { props: { now: NOW } });
}

function row(id: string): HTMLElement {
  const el = document.querySelector<HTMLElement>(`li[data-id="${id}"]`);
  if (!el) throw new Error(`no row ${id}`);
  return el;
}

function group(id: string): HTMLElement | null {
  return document.querySelector<HTMLElement>(`section[data-group="${id}"]`);
}

function idsIn(id: string): string[] {
  return [...(group(id)?.querySelectorAll('li[data-id]') ?? [])].map(
    (li) => li.getAttribute('data-id') ?? '',
  );
}

beforeEach(() => {
  setLanguage('de');
  h.stores.monitoring?.set({ checks: CHECKS, servers: SERVERS });
  h.confirmDialog.mockResolvedValue(true);
  h.unmuteServer.mockResolvedValue(true);
  h.unmuteIncident.mockResolvedValue(feedRow({}));
  setup();
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe('the groups', () => {
  it('puts those up for review first, then those that apply, rest and ended', async () => {
    show();
    await waitFor(() => expect(group('review')).not.toBeNull());
    const order = [...document.querySelectorAll('section')].map((s) => s.dataset.group);
    expect(order).toEqual(['review', 'active', 'resting', 'ended']);
    expect(idsIn('review')).toEqual(['e-old', 'e-migrated']);
    expect(idsIn('active')).toEqual(['e-active']);
    expect(idsIn('resting')).toEqual(['e-resting']);
    expect(idsIn('ended')).toEqual(['e-expired']);
    const review = group('review') as HTMLElement;
    expect(within(review).getByRole('heading').textContent).toMatch(/Zur Prüfung\s*2/);
    expect(review.textContent).toContain('bestätigen, ändern oder aufheben');
    expect(h.fetchExceptions).toHaveBeenCalledWith(h.session, false);
  });

  it('drops a late answer that a newer request has overtaken', async () => {
    let late!: (list: MonitorException[]) => void;
    h.fetchExceptions.mockImplementationOnce(
      () => new Promise<MonitorException[]>((resolve) => (late = resolve)),
    );
    show();
    await fireEvent.click(screen.getByLabelText('Aufgehobene zeigen'));
    await waitFor(() => expect(idsIn('ended')).toContain('e-lifted'));
    // The answer of the first request comes in after the second: it must not replace it.
    late([ACTIVE]);
    await new Promise((r) => setTimeout(r, 0));
    expect(idsIn('ended')).toContain('e-lifted');
  });

  it('brings the ones a user ended only on request, without any action', async () => {
    show();
    await waitFor(() => expect(group('ended')).not.toBeNull());
    expect(document.querySelector('li[data-id="e-lifted"]')).toBeNull();
    await fireEvent.click(screen.getByLabelText('Aufgehobene zeigen'));
    await waitFor(() => expect(idsIn('ended')).toEqual(['e-expired', 'e-lifted']));
    expect(h.fetchExceptions).toHaveBeenLastCalledWith(h.session, true);
    expect(within(row('e-lifted')).queryAllByRole('button')).toHaveLength(0);
    expect(row('e-lifted').textContent).toMatch(/aufgehoben von kevin/);
    // The service ended this one by itself: it can still be changed or ended.
    expect(
      within(row('e-expired'))
        .getAllByRole('button')
        .map((b) => b.textContent?.trim()),
    ).toEqual(['Ändern …', 'Aufheben']);
  });

  it('says so when there is nothing hidden', async () => {
    setup([]);
    show();
    expect(await screen.findByText('Keine Ausnahmen')).toBeTruthy();
    expect(screen.getByText('Alles, was gemeldet wird, wird bewertet.')).toBeTruthy();
    expect(document.querySelector('section')).toBeNull();
  });

  it('shows a load error and keeps the mutes apart', async () => {
    h.fetchExceptions.mockRejectedValue(new Error('timeout'));
    h.fetchServerMutes.mockRejectedValue(new Error('hub down'));
    show();
    expect(await screen.findByText('Ausnahmen konnten nicht geladen werden')).toBeTruthy();
    expect(screen.getByText('timeout')).toBeTruthy();
    expect(screen.getByText('Deine Stummschaltungen konnten nicht geladen werden')).toBeTruthy();
    expect(screen.getByText('hub down')).toBeTruthy();
    expect(screen.queryByText('Keine Ausnahmen')).toBeNull();
  });
});

describe('a line', () => {
  it('says what, where, why, who, how long and how it stands', async () => {
    show();
    await waitFor(() => expect(group('resting')).not.toBeNull());
    const resting = row('e-resting').textContent ?? '';
    expect(resting).toContain('bewerten, nicht melden');
    expect(resting).toContain('Check Platten auf db1');
    expect(resting).toContain('Grund: Umzug');
    expect(resting).toContain('angelegt von admin');
    expect(resting).toContain('Mo, Mi, 22:00–00:00 (Europe/Berlin)');
    expect(resting).toContain('betrifft 2 Objekte');
    expect(resting).toContain('ruht: außerhalb des Zeitfensters');
    const old = row('e-old').textContent ?? '';
    expect(old).toContain('Zur Prüfung: dauerhaft, seit über 90 Tagen nicht bestätigt');
    expect(old).toContain('dauerhaft');
    const migrated = row('e-migrated').textContent ?? '';
    expect(migrated).toContain('migriert, wer und wann unbekannt');
    expect(migrated).toContain('Grund: keiner angegeben');
    expect(migrated).toContain('Zur Prüfung: migriert, wer und wann unbekannt');
    expect(row('e-expired').textContent).toContain('erloschen: abgelaufen');
    expect(row('e-expired').textContent).toContain('bis einschließlich');
  });

  it('names the other scopes, a binding, a condition and later hands', async () => {
    setup([
      exception({
        id: 'e-object',
        scopeKind: 'object',
        objectKind: 'mount',
        objectPattern: '/var*',
        boundMetric: 'used_pct',
        boundValue: 91,
        updatedBy: 'kevin',
        updatedAt: '2026-11-20T00:00:00Z',
        reviewedBy: 'anna',
        reviewedAt: '2026-11-21T00:00:00Z',
      }),
      exception({ id: 'e-rule', scopeKind: 'rule', ruleKey: 'used_pct.warning' }),
      exception({
        id: 'e-type',
        scopeKind: 'check_type',
        scopeValue: 'disk',
        serverId: null,
        tag: 'db',
        condition: { checkId: 'c-pve', objectKey: 'node1', field: 'status', value: 'online' },
      }),
      exception({ id: 'e-server', scopeKind: 'server', scopeValue: 's2', serverId: 's2' }),
      exception({ id: 'e-tag', scopeKind: 'tag', scopeValue: 'web', serverId: null }),
      exception({ id: 'e-all', scopeKind: 'all', scopeValue: null, serverId: null }),
      exception({
        id: 'e-cluster',
        scopeKind: 'cluster',
        scopeValue: 'pve-main',
        serverId: null,
        objectKind: 'guest-backup',
        objectPattern: '101',
        effect: 'no_rating',
      }),
    ]);
    show();
    await waitFor(() => expect(idsIn('active')).toHaveLength(7));
    expect(row('e-cluster').textContent).toContain('Gast „101“ im ganzen Cluster pve-main');
    const object = row('e-object').textContent ?? '';
    expect(object).toContain('Objekte „/var*“ von Platten auf db1');
    expect(object).toContain('gilt nur bei used_pct = 91');
    expect(object).toMatch(/geändert von kevin.*bestätigt von anna/);
    expect(row('e-rule').textContent).toContain('Regel „used_pct.warning“ von Platten auf db1');
    const type = row('e-type').textContent ?? '';
    expect(type).toContain('Alle Checks disk, nur auf Servern mit Tag db');
    expect(type).toContain('nur solange node1 (Proxmox) „status: online“ meldet');
    expect(row('e-server').textContent).toContain('Server web1');
    expect(row('e-tag').textContent).toContain('Server mit Tag web');
    expect(row('e-all').textContent).toContain('Alle Server');
  });

  it('offers to confirm only one up for review and to change only one that takes in objects', async () => {
    setup([ACTIVE, OLD, exception({ id: 'e-none', affected: 0, reviewReason: 'no_object' })]);
    show();
    await waitFor(() => expect(group('review')).not.toBeNull());
    const buttons = (id: string) =>
      within(row(id))
        .getAllByRole('button')
        .map((b) => b.textContent?.trim());
    expect(buttons('e-active')).toEqual(['Ändern …', 'Aufheben']);
    expect(buttons('e-old')).toEqual(['Bestätigen', 'Ändern …', 'Aufheben']);
    expect(buttons('e-none')).toEqual(['Bestätigen', 'Aufheben']);
  });
});

describe('the actions', () => {
  it('confirms one up for review, which then stands with its state', async () => {
    h.reviewException.mockResolvedValue({ ...OLD, reviewReason: null, reviewedBy: 'admin' });
    show();
    await waitFor(() => expect(group('review')).not.toBeNull());
    await fireEvent.click(within(row('e-old')).getByRole('button', { name: 'Bestätigen' }));
    expect(h.reviewException).toHaveBeenCalledWith(h.session, 'e-old');
    await waitFor(() => expect(idsIn('active')).toEqual(['e-active', 'e-old']));
    expect(idsIn('review')).toEqual(['e-migrated']);
    expect(h.showStatus).toHaveBeenCalledWith('Ausnahme bestätigt.');
  });

  it('ends one only after asking, then reloads', async () => {
    h.confirmDialog.mockResolvedValueOnce(false);
    h.endException.mockResolvedValue(undefined);
    show();
    await waitFor(() => expect(group('active')).not.toBeNull());
    const end = () => within(row('e-active')).getByRole('button', { name: 'Aufheben' });
    await fireEvent.click(end());
    await waitFor(() => expect(h.confirmDialog).toHaveBeenCalledTimes(1));
    expect(h.endException).not.toHaveBeenCalled();
    await fireEvent.click(end());
    await waitFor(() => expect(h.endException).toHaveBeenCalledWith(h.session, 'e-active'));
    await waitFor(() => expect(h.fetchExceptions).toHaveBeenCalledTimes(2));
    expect(h.showStatus).toHaveBeenCalledWith('Ausnahme aufgehoben.');
    // The checks it held run again: the page a reader goes back to must know.
    expect(h.loadMonitoring).toHaveBeenCalledTimes(1);
  });

  it('reports a refusal and reloads the stale list', async () => {
    h.endException.mockRejectedValue(new Error('409 ended'));
    show();
    await waitFor(() => expect(group('active')).not.toBeNull());
    await fireEvent.click(within(row('e-active')).getByRole('button', { name: 'Aufheben' }));
    await waitFor(() => expect(h.reportError).toHaveBeenCalledWith('409 ended'));
    await waitFor(() => expect(h.fetchExceptions).toHaveBeenCalledTimes(2));
  });

  it('reports nothing when the session expired', async () => {
    h.reviewException.mockRejectedValue(new IpcError('Sitzung abgelaufen', SESSION_EXPIRED));
    show();
    await waitFor(() => expect(group('review')).not.toBeNull());
    await fireEvent.click(within(row('e-old')).getByRole('button', { name: 'Bestätigen' }));
    await waitFor(() => expect(h.reviewException).toHaveBeenCalled());
    await Promise.resolve();
    expect(h.reportError).not.toHaveBeenCalled();
  });

  it('changes one from the first present object it takes in', async () => {
    h.fetchObjects.mockResolvedValue([
      obj({ key: 'old', name: '/old', goneAt: '2026-11-01T00:00:00Z' }),
      obj({ checkId: 'c-ping', checkName: 'Ping', key: 'ping', kind: 'host' }),
      obj({ key: 'var', name: '/var' }),
      obj({ key: 'home', name: '/home' }),
    ]);
    show();
    await waitFor(() => expect(group('active')).not.toBeNull());
    await fireEvent.click(within(row('e-active')).getByRole('button', { name: 'Ändern …' }));
    await waitFor(() => expect(h.dialog).toHaveBeenCalled());
    expect(h.fetchObjects).toHaveBeenCalledWith(h.session, 's1');
    expect(h.fetchCheckRules).not.toHaveBeenCalled();
    const props = h.dialog.mock.calls[0][1];
    expect(props.anchor.key).toBe('var');
    expect(props.existing.id).toBe('e-active');
    expect(props.rules).toEqual([]);
    expect(props.now).toBe(NOW);
    props.onClose();
    await waitFor(() => expect(h.fetchExceptions).toHaveBeenCalledTimes(2));
  });

  it("brings a module probe's rules into the dialog, as on the server page", async () => {
    const rules: MonitorCheckRules = {
      checkId: 'c-pve',
      frozen: false,
      catalog: [],
      overrides: {},
      effective: [
        { field: 'cpu_pct', op: 'gt', value: 90, level: 'warning', clear: 80 },
        { field: 'status', op: 'ne', value: 'online', level: 'critical', key: 'down' },
      ],
      conflicts: [],
    };
    h.fetchCheckRules.mockResolvedValue(rules);
    h.fetchObjects.mockResolvedValue([
      obj({ checkId: 'c-pve', checkName: 'Proxmox', key: 'node1', kind: 'node' }),
    ]);
    setup([exception({ id: 'e-pve', scopeValue: 'c-pve' })]);
    show();
    await waitFor(() => expect(group('active')).not.toBeNull());
    await fireEvent.click(within(row('e-pve')).getByRole('button', { name: 'Ändern …' }));
    await waitFor(() => expect(h.dialog).toHaveBeenCalled());
    expect(h.fetchCheckRules).toHaveBeenCalledWith(h.session, 'c-pve');
    const props = h.dialog.mock.calls[0][1];
    expect(props.rules.map((r: { key: string }) => r.key)).toEqual(['cpu_pct.warning', 'down']);
    expect(props.rules[0].text).toContain('80');
  });

  it('asks no rules for a probe outside the catalog', async () => {
    h.fetchObjects.mockResolvedValue([
      obj({ checkId: 'c-ping', checkName: 'Ping', key: 'ping', kind: 'host' }),
    ]);
    setup([exception({ id: 'e-ping', scopeValue: 'c-ping' })]);
    show();
    await waitFor(() => expect(group('active')).not.toBeNull());
    await fireEvent.click(within(row('e-ping')).getByRole('button', { name: 'Ändern …' }));
    await waitFor(() => expect(h.dialog).toHaveBeenCalled());
    expect(h.fetchCheckRules).not.toHaveBeenCalled();
    expect(h.dialog.mock.calls[0][1].rules).toEqual([]);
  });

  it('takes the objects of every server for one without a server', async () => {
    h.fetchObjects.mockResolvedValue([
      obj({ serverId: 's1', key: 'var' }),
      obj({ serverId: 's2', key: 'srv' }),
    ]);
    setup([exception({ id: 'e-tag', scopeKind: 'tag', scopeValue: 'web', serverId: null })]);
    show();
    await waitFor(() => expect(group('active')).not.toBeNull());
    await fireEvent.click(within(row('e-tag')).getByRole('button', { name: 'Ändern …' }));
    await waitFor(() => expect(h.dialog).toHaveBeenCalled());
    expect(h.fetchObjects).toHaveBeenCalledWith(h.session, undefined);
    expect(h.dialog.mock.calls[0][1].anchor.serverId).toBe('s2');
  });

  it('says so when no present object is left to change it from', async () => {
    h.fetchObjects.mockResolvedValue([obj({ key: 'var', goneAt: '2026-11-29T00:00:00Z' })]);
    show();
    await waitFor(() => expect(group('active')).not.toBeNull());
    await fireEvent.click(within(row('e-active')).getByRole('button', { name: 'Ändern …' }));
    await waitFor(() =>
      expect(row('e-active').textContent).toContain('Kein vorhandenes Objekt mehr'),
    );
    expect(h.dialog).not.toHaveBeenCalled();
    expect(h.fetchExceptions).toHaveBeenCalledTimes(2);
  });
});

describe('the hub mutes', () => {
  it('stand among those that apply and can be lifted there', async () => {
    setup([], {
      servers: [{ serverId: 's2', until: '2026-12-01T00:00:00Z' }],
      feed: [
        feedRow({
          id: 1,
          incidentId: 7,
          muted: true,
          mutedUntil: '2026-12-02T00:00:00Z',
          muteSource: 'incident',
        }),
        // Muted through its server: the server line above stands for it.
        feedRow({
          id: 2,
          incidentId: 8,
          muted: true,
          mutedUntil: '2026-12-01T00:00:00Z',
          muteSource: 'server',
        }),
        feedRow({ id: 3, incidentId: 9 }),
      ],
    });
    show();
    await waitFor(() => expect(group('active')).not.toBeNull());
    expect(h.fetchFeed).toHaveBeenCalledWith(h.session, 500);
    expect(screen.queryByText('Keine Ausnahmen')).toBeNull();
    const server = document.querySelector<HTMLElement>('li[data-mute="server"]') as HTMLElement;
    expect(server.textContent).toContain('nur für mich still');
    expect(server.textContent).toContain('Server web1');
    const incidents = document.querySelectorAll<HTMLElement>('li[data-mute="incident"]');
    expect(incidents).toHaveLength(1);
    expect(incidents[0].textContent).toContain('Vorfall „Platte voll“');
    expect(within(group('active') as HTMLElement).getByRole('heading').textContent).toMatch(
      /Aktiv\s*2/,
    );

    await fireEvent.click(within(server).getByRole('button', { name: 'Stumm aufheben' }));
    await waitFor(() => expect(h.unmuteServer).toHaveBeenCalledWith('s2'));
    await waitFor(() => expect(h.fetchServerMutes).toHaveBeenCalledTimes(2));
    await fireEvent.click(within(incidents[0]).getByRole('button', { name: 'Stumm aufheben' }));
    await waitFor(() => expect(h.unmuteIncident).toHaveBeenCalledWith(7));
    await waitFor(() => expect(h.fetchServerMutes).toHaveBeenCalledTimes(3));
  });

  it('keeps the list when the hub refuses to lift a mute', async () => {
    h.unmuteServer.mockResolvedValue(false);
    setup([], { servers: [{ serverId: 's1', until: '2026-12-01T00:00:00Z' }] });
    show();
    await waitFor(() => expect(group('active')).not.toBeNull());
    await fireEvent.click(screen.getByRole('button', { name: 'Stumm aufheben' }));
    await waitFor(() => expect(h.unmuteServer).toHaveBeenCalledWith('s1'));
    await Promise.resolve();
    expect(h.fetchServerMutes).toHaveBeenCalledTimes(1);
  });
});
