// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// arch-monitoring-neu-p2 T11 (R-1560): the drawer of one object, read only. Pins every
// section (identity, metrics with their thresholds, attributes, history, rules, exception, raw
// data), the rules of a module check in words with where they come from against the thresholds
// of a built-in check, a loading and an error state per section, that Escape and the close
// button close it, and that it offers a reader no button that writes.
// arch-monitoring-neu-p2b T8 (R-1885): an admin gets one button more, which opens the exception
// dialog to create one or loads the exception that holds to change it, says when that exception
// is gone, and leaves the drawer open when Escape closes the dialog.
// arch-monitoring-neu-p2b T13 (R-1826): a rule an active exception of the check keeps out of the
// rating is marked "ausgenommen", a resting one or one of another check marks none, the marks
// come again when the dialog closes, and a failed request says so beside the rules.
// kern-monitoring-59 T7 (R-1923): an admin runs, edits or deletes the object's check from the
// drawer; a push check cannot be run, a delete asks first, and a reader gets none of it.
// arch-monitoring-neu-p2c T8 (R-1886, R-1537): a disk, a pool and a guest show what their check
// knows of them alone, under their own head; another kind of object has no such block, nor has
// one whose check is not loaded.
// arch-monitoring-neu-p2c T10 (R-1886): the check's credentials dialog opens over the drawer with
// the server's SSH connections, and Escape closes the dialog alone. What the other actions do is
// in CheckActions.test.ts.
// arch-monitoring-neu-p2c T11 (R-1886): the drawer of a check object names the processes ended
// for lack of memory, which no object of the check stands for.

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { setLanguage } from '$lib/i18n';
import type { Writable } from 'svelte/store';
import type {
  MonitorCheck,
  MonitorCheckRules,
  MonitorException,
  MonitorObject,
  MonitorObjectException,
  MonitorObjectHistoryEvent,
} from '$lib/api/types';
import { formatCheckTime } from '$lib/models/monitoring';
import { IpcError, SESSION_EXPIRED } from '$lib/utils/errors';
import { monitoring } from '$lib/stores/monitoring';
import ObjectDrawer from './ObjectDrawer.svelte';

const api = vi.hoisted(() => ({
  history: vi.fn(),
  rules: vi.fn(),
  exceptions: vi.fn(),
  objects: vi.fn(),
  reloadObjects: vi.fn(),
  removeCheck: vi.fn(),
  runCheck: vi.fn(),
  openCheckEditor: vi.fn(),
  toggleCheck: vi.fn(),
  resetCheck: vi.fn(),
  connectCredential: vi.fn(),
  loadMonitoring: vi.fn(),
  confirm: vi.fn(),
  status: vi.fn(),
  error: vi.fn(),
  session: { serverUrl: 'https://monitor.example.org', username: 'admin', isAdmin: true },
}));

// ExpandChart -> MonChart -> uPlot, whose module init needs matchMedia.
vi.mock('../section/ExpandChart.svelte', async () => ({
  default: (await import('./__fixtures__/ChartStub.svelte')).default,
}));
vi.mock('$lib/api/monitoring', () => ({
  // Only reads: the drawer's two, the exception it changes and the objects the dialog counts.
  // A call of anything that writes would throw.
  monitoringApi: {
    fetchObjectHistory: api.history,
    fetchCheckRules: api.rules,
    fetchExceptions: api.exceptions,
    fetchObjects: api.objects,
    removeCheck: api.removeCheck,
  },
}));
vi.mock('$lib/stores/session', () => ({ currentSession: () => api.session }));
// The dialog's stores, without the page that loads them.
vi.mock('$lib/stores/monitoring', async () => {
  const { derived, writable } = await import('svelte/store');
  const monitoring = writable({ checks: [], servers: [] });
  return {
    monitoring,
    monitoringServers: derived(monitoring, (s) => s.servers),
    runCheck: api.runCheck,
    openCheckEditor: api.openCheckEditor,
    toggleCheck: api.toggleCheck,
    resetCheck: api.resetCheck,
    loadMonitoring: api.loadMonitoring,
  };
});
vi.mock('$lib/stores/monitorObjects', async () => {
  const { writable } = await import('svelte/store');
  return { monitorObjects: writable({ objects: [] }), reloadObjects: api.reloadObjects };
});
vi.mock('$lib/stores/connections', async () => {
  const { writable } = await import('svelte/store');
  const ssh = (id: string, serverId: string) => ({ id, name: id, kind: 'ssh', serverId });
  return {
    connections: writable([
      ssh('Konsole', 's1'),
      ssh('Fremder Host', 's2'),
      { ...ssh('Weboberfläche', 's1'), kind: 'web' },
    ]),
  };
});
vi.mock('$lib/stores/connectFlow', () => ({ connectCredential: api.connectCredential }));
vi.mock('$lib/stores/notifications', () => ({ muteServer: vi.fn() }));
vi.mock('$lib/stores/statusBar', () => ({ showStatus: api.status, reportError: api.error }));
vi.mock('../../ui/ConfirmDialog.svelte', () => ({ confirmDialog: api.confirm }));

// The mock above is a writable; the drawer only reads it.
const store = monitoring as unknown as Writable<{ checks: MonitorCheck[]; servers: unknown[] }>;

function check(over: Partial<MonitorCheck> = {}): MonitorCheck {
  return {
    id: 'c-temp',
    name: 'Sensoren',
    serverId: 's1',
    checkType: 'ping',
    interval: 300,
    severity: 'warning',
    enabled: true,
    ...over,
  } as MonitorCheck;
}

const NOW = new Date('2026-11-30T12:00:00Z');

const OBJECT: MonitorObject = {
  checkId: 'c-temp',
  checkName: 'Sensoren',
  serverId: 's1',
  key: 's1/sensor/cpu-temp',
  kind: 'sensor',
  name: 'CPU-Temperatur',
  status: 'warning',
  reason: 'Temperatur 58 über 55',
  since: '2026-11-30T10:00:00Z',
  badSince: '2026-11-27T12:00:00Z',
  stable: true,
  goneAt: null,
  lastCheck: '2026-11-30T11:59:00Z',
  exception: null,
  metrics: [
    { key: 'temp', value: 58, unit: '°C', warn: 55, crit: 60, below: false, status: 'warning' },
    { key: 'fan', value: 'yes', unit: null, warn: null, crit: null, below: null, status: null },
  ],
  attributes: [{ key: 'fstype', value: 'ext4' }],
  pattern: 'CPU-Temperatur',
};

const HISTORY: MonitorObjectHistoryEvent[] = [
  { at: '2026-11-30T10:00:00Z', oldStatus: 'ok', newStatus: 'warning' },
  { at: '2026-11-27T12:00:00Z', oldStatus: 'critical', newStatus: 'ok' },
];

const RULES: MonitorCheckRules = {
  checkId: 'c-temp',
  frozen: false,
  catalog: [
    { field: 'temp', op: 'gt', value: 55, level: 'warning', clear: 50 },
    { field: 'temp', op: 'gt', value: 60, level: 'critical' },
    { field: 'state', op: 'in', value: ['failed', 'dead'], level: 'critical', key: 'state' },
    { field: 'age', op: 'max_age', value: 600, level: 'warning' },
  ],
  overrides: {
    'temp.critical': { value: 65 },
    state: { level: 'warning' },
    'age.warning': { enabled: false },
  },
  effective: [
    { field: 'temp', op: 'gt', value: 55, level: 'warning', clear: 50 },
    { field: 'temp', op: 'gt', value: 65, level: 'critical' },
    { field: 'state', op: 'in', value: ['failed', 'dead'], level: 'warning', key: 'state' },
  ],
  conflicts: [],
};

function pending<T>() {
  let resolve!: (v: T) => void;
  let reject!: (e: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function show(over: Partial<MonitorObject> = {}, catalogRules = false) {
  const onClose = vi.fn();
  const view = render(ObjectDrawer, {
    object: { ...OBJECT, ...over },
    now: NOW,
    catalogRules,
    onClose,
  });
  return { ...view, onClose };
}

function section(name: string): HTMLElement {
  return screen.getByRole('region', { name }) as HTMLElement;
}

/** The buttons of the drawer by their names, the visible text where there is no label. */
function buttons(): (string | undefined)[] {
  return within(screen.getByRole('dialog', { name: 'CPU-Temperatur' }))
    .getAllByRole('button')
    .map((b) => b.getAttribute('aria-label') ?? b.textContent?.trim());
}

const HELD: MonitorObjectException = {
  source: 'exception',
  effect: 'no_notify',
  setting: null,
  id: 'e7',
  scopeKind: 'check',
  reason: 'Wartung bis Freitag',
  unstable: false,
};

function exception(id: string, reason: string): MonitorException {
  return {
    id,
    scopeKind: 'check',
    scopeValue: 'c-temp',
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
    reason,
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
    affected: 1,
    reviewReason: null,
  };
}

beforeEach(() => {
  setLanguage('de');
  api.session.isAdmin = true;
  api.history.mockReset();
  api.rules.mockReset();
  api.exceptions.mockReset();
  api.objects.mockReset();
  api.reloadObjects.mockReset();
  for (const f of [api.removeCheck, api.runCheck, api.openCheckEditor, api.loadMonitoring])
    f.mockReset();
  api.confirm.mockReset();
  api.status.mockReset();
  api.error.mockReset();
  store.set({ checks: [], servers: [] });
  api.history.mockResolvedValue(HISTORY);
  api.rules.mockResolvedValue(RULES);
  api.objects.mockResolvedValue([]);
  api.exceptions.mockResolvedValue([]);
});
afterEach(cleanup);

/** A rule exception of the check `checkId` for the rule `key`, in the state `state`. */
function ruleException(
  id: string,
  key: string,
  state: MonitorException['state'] = 'active',
  checkId = 'c-temp',
): MonitorException {
  return {
    ...exception(id, 'Fühler defekt'),
    scopeKind: 'rule',
    scopeValue: checkId,
    ruleKey: key,
    effect: 'no_rating',
    state,
  };
}

/** The rows of the rules section once the rules are in, and which of them carry the mark. */
async function ruleRowsShown(count = 4): Promise<HTMLElement[]> {
  const rules = section('Regeln');
  await waitFor(() => expect(rules.querySelectorAll('tr')).toHaveLength(count));
  return [...rules.querySelectorAll<HTMLElement>('tr')];
}

describe('ObjectDrawer', () => {
  it('names the server where the page around it does not', () => {
    render(ObjectDrawer, {
      object: OBJECT,
      now: NOW,
      catalogRules: false,
      serverName: 'web1',
      onClose: vi.fn(),
    });
    const dialog = screen.getByRole('dialog', { name: 'CPU-Temperatur' });
    expect(dialog.querySelector('.identity')?.textContent?.trim()).toBe('Sensor · Sensoren · web1');
  });

  it('is a dialog named by the object, says what it is and takes the focus', () => {
    show();
    const dialog = screen.getByRole('dialog', { name: 'CPU-Temperatur' });
    expect(document.activeElement).toBe(dialog);
    expect(dialog.querySelector('.badge')?.textContent?.trim()).toBe('Warnung');
    expect(dialog.querySelector('.identity')?.textContent?.trim()).toBe('Sensor · Sensoren');
    expect(dialog.querySelector('.reason')?.textContent?.replace(/\s+/g, ' ').trim()).toBe(
      'Temperatur 58 über 55 seit 2 h · nicht ok seit 3 Tagen',
    );
  });

  it.each([
    ['host down', 'Host down — Meldungen unterdrückt'],
    ['silent check', 'Stiller Check — meldet erst nach dem Übernehmen'],
    ['maintenance window', 'Wartungsfenster — Meldungen unterdrückt'],
  ] as const)('says why its check does not alert: %s', (mutedReason, text) => {
    store.set({ checks: [check({ mutedReason })], servers: [] });
    show();
    expect(screen.getByRole('dialog').querySelector('.head .held')?.textContent).toBe(text);
  });

  it('says nothing of alerts while its check alerts as usual', () => {
    store.set({ checks: [check({ mutedReason: null })], servers: [] });
    show();
    expect(screen.getByRole('dialog').querySelector('.held')).toBeNull();
  });

  it('marks a hidden object as hidden instead of its state', () => {
    show({
      exception: {
        source: 'exception',
        effect: 'no_rating',
        setting: null,
        id: 'e1',
        scopeKind: 'object',
        reason: null,
        unstable: false,
      },
    });
    expect(screen.getByRole('dialog').querySelector('.badge')?.textContent?.trim()).toBe(
      'Ausgeblendet',
    );
  });

  it('lists the metrics with value, bar and threshold', () => {
    show();
    const rows = section('Kennzahlen').querySelectorAll<HTMLElement>('tr');
    expect([...rows].map((r) => r.dataset.metric)).toEqual(['temp', 'fan']);
    expect(rows[0].querySelector('th')?.textContent).toBe('Temperatur');
    expect(rows[0].querySelector('.value')?.textContent?.trim()).toBe('58 °C');
    expect(rows[0].querySelector('.meter .meter')).not.toBeNull();
    expect(rows[0].querySelector('.threshold')?.textContent).toBe('Warnung ab 55, kritisch ab 60');
    expect(rows[1].querySelector('.value')?.textContent?.trim()).toBe('ja');
    expect(rows[1].querySelector('.threshold')?.textContent).toBe('ohne Schwelle');
  });

  it('says when an object has no metrics and leaves out attributes it does not have', () => {
    show({ metrics: [], attributes: [] });
    expect(section('Kennzahlen').textContent).toContain('Keine Kennzahlen.');
    expect(screen.queryByRole('region', { name: 'Eigenschaften' })).toBeNull();
  });

  it('lists the attributes by their names', () => {
    show();
    const attrs = section('Eigenschaften');
    expect(attrs.textContent).toContain('Dateisystem');
    expect(attrs.textContent).toContain('ext4');
  });

  it('loads the history of 30 days and shows each change with its time', async () => {
    const load = pending<MonitorObjectHistoryEvent[]>();
    api.history.mockReturnValue(load.promise);
    show();
    const history = section('Verlauf (30 Tage)');
    expect(history.getAttribute('aria-busy')).toBe('true');
    expect(history.querySelector('.skeleton')).not.toBeNull();
    expect(api.history).toHaveBeenCalledWith(api.session, 'c-temp', 's1/sensor/cpu-temp');
    load.resolve(HISTORY);
    await waitFor(() => expect(history.querySelectorAll('li')).toHaveLength(2));
    expect(history.getAttribute('aria-busy')).toBe('false');
    const items = [...history.querySelectorAll<HTMLElement>('li')];
    expect(items.map((i) => i.dataset.status)).toEqual(['warning', 'ok']);
    expect(items[0].querySelector('time')?.getAttribute('datetime')).toBe(HISTORY[0].at);
    expect(items[0].querySelector('time')?.textContent).toBe(formatCheckTime(HISTORY[0].at));
    expect(items[0].querySelector('.change')?.textContent).toBe('OK → Warnung');
    expect(items[1].querySelector('.change')?.textContent).toBe('Kritisch → OK');
  });

  it('says when nothing changed in 30 days', async () => {
    api.history.mockResolvedValue([]);
    show();
    await waitFor(() =>
      expect(section('Verlauf (30 Tage)').textContent).toContain(
        'Kein Statuswechsel in den letzten 30 Tagen.',
      ),
    );
  });

  it('offers a retry when the history could not be loaded', async () => {
    api.history.mockRejectedValueOnce(new Error('HTTP 502'));
    show();
    const history = section('Verlauf (30 Tage)');
    await waitFor(() =>
      expect(history.textContent).toContain('Der Verlauf konnte nicht geladen werden: HTTP 502'),
    );
    await fireEvent.click(within(history).getByRole('button', { name: 'Erneut versuchen' }));
    await waitFor(() => expect(history.querySelectorAll('li')).toHaveLength(2));
    expect(api.history).toHaveBeenCalledTimes(2);
  });

  it('says nothing in a section when the session expired', async () => {
    api.history.mockRejectedValueOnce(new IpcError('Sitzung abgelaufen', SESSION_EXPIRED));
    show();
    const history = section('Verlauf (30 Tage)');
    await waitFor(() => expect(history.getAttribute('aria-busy')).toBe('false'));
    expect(history.querySelector('.callout')).toBeNull();
    expect(history.querySelector('li')).toBeNull();
  });

  it('shows the rules of a module check in words, with where each comes from', async () => {
    show({}, true);
    expect(api.rules).toHaveBeenCalledWith(api.session, 'c-temp');
    const rules = section('Regeln');
    await waitFor(() => expect(rules.querySelectorAll('tr')).toHaveLength(4));
    const rows = [...rules.querySelectorAll<HTMLElement>('tr')];
    const text = (r: HTMLElement) =>
      [...r.querySelectorAll('td')].map((c) => c.textContent?.replace(/\s+/g, ' ').trim());
    expect(text(rows[0])).toEqual([
      'temp > 55, zurück bei 50',
      '— unbekannt',
      'Warnung',
      'Katalog',
    ]);
    // The admin raised the limit: the drawer says the value the check rates with.
    expect(text(rows[1])).toEqual(['temp > 65', '— unbekannt', 'Kritisch', 'geändert']);
    // A new level keeps the rule's key.
    expect(text(rows[2])).toEqual([
      'state ist eines von failed, dead',
      '— unbekannt',
      'Warnung',
      'geändert',
    ]);
    expect(text(rows[3])).toEqual([
      'age älter als 600 s',
      '— nicht bewertet',
      'Warnung',
      'abgeschaltet',
    ]);
    expect(rows.map((r) => r.classList.contains('off'))).toEqual([false, false, false, true]);
    expect(rules.textContent).not.toContain('eingebauter Check');
  });

  it('shows the own rules of a frozen check as such', async () => {
    api.rules.mockResolvedValue({
      checkId: 'c-temp',
      frozen: true,
      catalog: [],
      overrides: {},
      effective: [{ field: 'used_pct', op: 'ge', value: 90, level: 'critical' }],
      conflicts: [],
    } satisfies MonitorCheckRules);
    show({}, true);
    const rules = section('Regeln');
    await waitFor(() => expect(rules.querySelectorAll('tr')).toHaveLength(1));
    expect(rules.textContent).toContain('Eigene Regeln von vor dem Katalog-Abgleich');
    expect(rules.querySelector('tr')?.dataset.origin).toBe('own');
    expect(rules.querySelector('tr td')?.textContent).toBe('used_pct ≥ 90');
  });

  it('says when a module check has no rules', async () => {
    api.rules.mockResolvedValue({ ...RULES, catalog: [], overrides: {}, effective: [] });
    show({}, true);
    await waitFor(() =>
      expect(section('Regeln').textContent).toContain('Dieser Check hat keine Regeln.'),
    );
  });

  it('offers a retry when the rules could not be loaded', async () => {
    api.rules.mockRejectedValueOnce(new Error('HTTP 500'));
    show({}, true);
    const rules = section('Regeln');
    await waitFor(() =>
      expect(rules.textContent).toContain('Die Regeln konnten nicht geladen werden: HTTP 500'),
    );
    // The history beside it is not touched by the error.
    await waitFor(() =>
      expect(section('Verlauf (30 Tage)').querySelectorAll('li')).toHaveLength(2),
    );
    await fireEvent.click(within(rules).getByRole('button', { name: 'Erneut versuchen' }));
    await waitFor(() => expect(rules.querySelectorAll('tr')).toHaveLength(4));
    expect(api.rules).toHaveBeenCalledTimes(2);
  });

  it('shows the thresholds of the metrics for a built-in check, without asking for rules', () => {
    show();
    const rules = section('Regeln');
    expect(api.rules).not.toHaveBeenCalled();
    expect(api.exceptions).not.toHaveBeenCalled();
    expect(rules.textContent).toContain('Ein eingebauter Check bewertet nach den Schwellen');
    const rows = [...rules.querySelectorAll<HTMLElement>('tr')];
    expect(rows.map((r) => r.dataset.metric)).toEqual(['temp']);
    expect(rows[0].querySelector('td')?.textContent).toBe('Warnung ab 55, kritisch ab 60');
    cleanup();
    show({ metrics: [] });
    expect(section('Regeln').textContent).toContain('Dieses Objekt hat keine Schwellen.');
  });

  it('asks for the rules once it learns the check is a module check', async () => {
    const view = show();
    expect(api.rules).not.toHaveBeenCalled();
    await view.rerender({ object: OBJECT, now: NOW, catalogRules: true, onClose: view.onClose });
    await waitFor(() => expect(section('Regeln').querySelectorAll('tr')).toHaveLength(4));
    expect(api.rules).toHaveBeenCalledTimes(1);
    // The history is not asked for again.
    expect(api.history).toHaveBeenCalledTimes(1);
  });

  it('marks the rule an active exception of the check keeps out, and no other', async () => {
    api.exceptions.mockResolvedValue([
      ruleException('e1', 'temp.critical'),
      // Outside its window the probe rates the rule.
      ruleException('e2', 'temp.warning', 'resting'),
      ruleException('e3', 'state', 'ended'),
      ruleException('e4', 'age.warning', 'active', 'c-other'),
      // An exception of the object, not of a rule.
      { ...exception('e5', 'andere'), scopeKind: 'object', scopeValue: 'c-temp' },
    ]);
    show({}, true);
    expect(api.exceptions).toHaveBeenCalledWith(api.session);
    const rows = await ruleRowsShown();
    await waitFor(() => expect(rows[1].dataset.excepted).toBe('true'));
    expect(rows.map((r) => r.dataset.excepted)).toEqual([undefined, 'true', undefined, undefined]);
    expect(rows[1].querySelector('td.origin')?.textContent?.replace(/\s+/g, ' ').trim()).toBe(
      'geändert ausgenommen',
    );
    expect(section('Regeln').textContent?.match(/ausgenommen/g)).toHaveLength(1);
  });

  it('marks a rule that is rated but not reported, unless it is not rated either', async () => {
    const muted = (id: string, key: string, state: MonitorException['state'] = 'active') => ({
      ...ruleException(id, key, state),
      effect: 'no_notify' as const,
    });
    api.exceptions.mockResolvedValue([
      muted('e1', 'temp.warning'),
      muted('e2', 'temp.critical'),
      ruleException('e3', 'temp.critical'),
      muted('e4', 'state', 'resting'),
    ]);
    const details = { status: 'ok', values: { temp: 61 }, firing: ['temp.warning'], resting: [] };
    store.set({
      checks: [
        check({ state: { status: 'warning', details } } as unknown as Partial<MonitorCheck>),
      ],
      servers: [],
    });
    show({}, true);
    const rows = await ruleRowsShown();
    await waitFor(() => expect(rows[0].dataset.muted).toBe('true'));
    expect(rows.map((r) => r.dataset.muted)).toEqual(['true', undefined, undefined, undefined]);
    expect(rows.map((r) => r.dataset.excepted)).toEqual([undefined, 'true', undefined, undefined]);
    // It still shows how it is rated.
    expect(rows[0].dataset.state).toBe('firing');
    expect(rows[0].querySelector('td.origin')?.textContent).toContain('wird nicht gemeldet');
    expect(
      [...section('Ausnahme').querySelectorAll('.mark')].map((p) => p.textContent?.trim()),
    ).toEqual([
      '1 Regel(n) dieses Checks sind per Ausnahme aus der Bewertung genommen (siehe Regeln).',
      '1 Regel(n) dieses Checks werden per Ausnahme bewertet, aber nicht gemeldet (siehe Regeln).',
    ]);
  });

  it.each([
    ['a window of its own', 'check', 'once', 'den ganzen Check'],
    ['a skip of the server', 'server', 'permanent', 'den ganzen Server'],
    ['a skip of a tag', 'tag', 'weekly', 'alle Server mit einem Tag'],
  ] as const)('says that %s stopped the check in place of its switch', async (...row) => {
    const [, scopeKind, durationKind, text] = row;
    store.set({ checks: [check({ enabled: false })], servers: [] });
    api.exceptions.mockResolvedValue([
      { ...exception('e7', 'Umbau'), effect: 'skip', scopeKind, durationKind },
    ]);
    show({ exception: { ...HELD, effect: 'skip', scopeKind, reason: 'Umbau' } });
    const actions = section('Check');
    await waitFor(() =>
      expect(actions.textContent).toContain(
        `Eine Ausnahme für ${text} hält den Check an. Grund: Umbau`,
      ),
    );
    expect(within(actions).queryByRole('button', { name: /ktivieren$/ })).toBeNull();
  });

  it('keeps the switch of a check that was switched off, and of one with a skipped object', async () => {
    store.set({ checks: [check({ enabled: false })], servers: [] });
    api.exceptions.mockResolvedValue([{ ...exception('e7', 'aus'), effect: 'skip' }]);
    show({ exception: { ...HELD, effect: 'skip' } });
    await waitFor(() => expect(api.exceptions).toHaveBeenCalledTimes(1));
    await new Promise((r) => setTimeout(r, 0));
    expect(within(section('Check')).getByRole('button', { name: 'Aktivieren' })).toBeTruthy();
    cleanup();
    store.set({ checks: [check()], servers: [] });
    show({ exception: { ...HELD, effect: 'skip', scopeKind: 'object' } });
    expect(within(section('Check')).getByRole('button', { name: 'Deaktivieren' })).toBeTruthy();
    expect(api.exceptions).toHaveBeenCalledTimes(1);
  });

  it('asks for the exceptions again when the dialog closes', async () => {
    show({}, true);
    let rows = await ruleRowsShown();
    await waitFor(() => expect(api.exceptions).toHaveBeenCalledTimes(1));
    expect(rows.every((r) => r.dataset.excepted === undefined)).toBe(true);
    // Saved in the dialog: the next list has the exception.
    api.exceptions.mockResolvedValue([ruleException('e1', 'temp.warning')]);
    await fireEvent.click(screen.getByRole('button', { name: 'Ausnahme anlegen …' }));
    const modal = await screen.findByRole('dialog', { name: 'Ausnahme anlegen' });
    await fireEvent.click(within(modal).getByRole('button', { name: 'Abbrechen' }));
    await waitFor(() => expect(api.exceptions).toHaveBeenCalledTimes(2));
    rows = await ruleRowsShown();
    await waitFor(() => expect(rows[0].dataset.excepted).toBe('true'));
  });

  it('drops a late list of exceptions that a newer request has overtaken', async () => {
    const first = pending<MonitorException[]>();
    api.exceptions.mockReturnValueOnce(first.promise);
    show({}, true);
    const rows = await ruleRowsShown();
    api.exceptions.mockResolvedValue([ruleException('e1', 'temp.warning')]);
    await fireEvent.click(screen.getByRole('button', { name: 'Ausnahme anlegen …' }));
    const modal = await screen.findByRole('dialog', { name: 'Ausnahme anlegen' });
    await fireEvent.click(within(modal).getByRole('button', { name: 'Abbrechen' }));
    await waitFor(() => expect(rows[0].dataset.excepted).toBe('true'));
    // The first list, empty, comes in last: the mark stays.
    first.resolve([]);
    await new Promise((r) => setTimeout(r, 0));
    expect(rows[0].dataset.excepted).toBe('true');
  });

  it('says beside the rules when the exceptions could not be loaded, not once the session expired', async () => {
    api.exceptions.mockRejectedValue(new Error('HTTP 502'));
    show({}, true);
    await ruleRowsShown();
    await waitFor(() =>
      expect(section('Regeln').textContent).toContain(
        'Welche Regeln eine Ausnahme ausnimmt, konnte nicht geladen werden: HTTP 502',
      ),
    );
    cleanup();
    api.exceptions.mockRejectedValue(new IpcError('Sitzung abgelaufen', SESSION_EXPIRED));
    show({}, true);
    await ruleRowsShown();
    await waitFor(() => expect(api.exceptions).toHaveBeenCalledTimes(2));
    expect(section('Regeln').querySelector('p.note')).toBeNull();
  });

  it('says which exception keeps the object out, for what and why', () => {
    const exception: MonitorObjectException = {
      source: 'exception',
      effect: 'no_notify',
      setting: null,
      id: 'e7',
      scopeKind: 'check',
      reason: 'Wartung bis Freitag',
      unstable: true,
    };
    show({ exception });
    const ex = section('Ausnahme');
    expect(ex.querySelector('.mark')?.textContent).toBe(
      'Ausnahme: bewerten, nicht melden · Wartung bis Freitag',
    );
    expect(ex.textContent).toContain('Gilt für');
    expect(ex.textContent).toContain('den ganzen Check');
    expect(ex.textContent).toContain('Das Muster nennt Objekte bei einem Namen');
  });

  it('names the setting of the check that keeps the object out', () => {
    show({
      exception: {
        source: 'setting',
        effect: 'skip',
        setting: 'ignore_mounts',
        id: null,
        scopeKind: null,
        reason: null,
        unstable: null,
      },
    });
    const ex = section('Ausnahme');
    expect(ex.querySelector('.mark')?.textContent).toBe('Einstellung des Checks: nicht prüfen');
    expect(ex.textContent).toContain('Einstellung');
    expect(ex.textContent).toContain('ignore_mounts');
    expect(ex.textContent).not.toContain('Das Muster');
  });

  it('says when no exception holds', () => {
    show();
    expect(section('Ausnahme').textContent).toContain('Keine Ausnahme.');
  });

  it('names the rules an active exception keeps out where the object has none', async () => {
    // R-1909: the rules section marks a rule; the exception section said "no exception".
    api.exceptions.mockResolvedValue([ruleException('e1', 'temp.critical')]);
    show({}, true);
    await ruleRowsShown();
    await waitFor(() =>
      expect(section('Ausnahme').querySelector('.mark')?.textContent?.trim()).toBe(
        '1 Regel(n) dieses Checks sind per Ausnahme aus der Bewertung genommen (siehe Regeln).',
      ),
    );
    expect(section('Ausnahme').textContent).not.toContain('Keine Ausnahme.');
  });

  it('still says no exception while the rule exception rests', async () => {
    api.exceptions.mockResolvedValue([ruleException('e1', 'temp.critical', 'resting')]);
    show({}, true);
    await ruleRowsShown();
    await waitFor(() => expect(api.exceptions).toHaveBeenCalledTimes(1));
    await new Promise((r) => setTimeout(r, 0));
    expect(section('Ausnahme').textContent).toContain('Keine Ausnahme.');
  });

  it('shows the raw data of the object', () => {
    show();
    const raw = section('Rohdaten');
    expect(raw.textContent).toContain('s1/sensor/cpu-temp');
    expect(raw.textContent).toContain('Sensoren (c-temp)');
    expect(raw.textContent).toContain(formatCheckTime(OBJECT.lastCheck));
  });

  it('closes on Escape and with its close button', async () => {
    const { onClose } = show();
    await fireEvent.keyDown(window, { key: 'Enter' });
    expect(onClose).not.toHaveBeenCalled();
    await fireEvent.keyDown(window, { key: 'Escape' });
    expect(onClose).toHaveBeenCalledTimes(1);
    await fireEvent.click(screen.getByRole('button', { name: 'Schließen' }));
    expect(onClose).toHaveBeenCalledTimes(2);
  });

  it('leaves an Escape another element already handled', async () => {
    const { onClose } = show();
    const stop = (e: KeyboardEvent) => e.preventDefault();
    document.body.addEventListener('keydown', stop);
    try {
      await fireEvent.keyDown(document.body, { key: 'Escape' });
    } finally {
      document.body.removeEventListener('keydown', stop);
    }
    expect(onClose).not.toHaveBeenCalled();
  });

  it('offers a reader no button that changes anything', async () => {
    api.session.isAdmin = false;
    show({ exception: HELD }, true);
    await waitFor(() => expect(section('Regeln').querySelectorAll('tr')).toHaveLength(4));
    await waitFor(() =>
      expect(section('Verlauf (30 Tage)').querySelectorAll('li')).toHaveLength(2),
    );
    const dialog = screen.getByRole('dialog');
    expect(buttons()).toEqual(['Schließen']);
    expect(dialog.querySelectorAll('input, select, textarea, [contenteditable]')).toHaveLength(0);
  });

  it('offers an admin one button more, the exception, and no field', async () => {
    show({}, true);
    await waitFor(() => expect(section('Regeln').querySelectorAll('tr')).toHaveLength(4));
    const dialog = screen.getByRole('dialog');
    expect(buttons()).toEqual(['Schließen', 'Ausnahme anlegen …']);
    expect(dialog.querySelectorAll('input, select, textarea, [contenteditable]')).toHaveLength(0);
    cleanup();
    show({ exception: HELD });
    expect(buttons()).toEqual(['Schließen', 'Ausnahme ändern …']);
  });

  it('opens the dialog to create an exception, and Escape closes the dialog alone', async () => {
    const { onClose } = show({}, true);
    await waitFor(() => expect(section('Regeln').querySelectorAll('tr')).toHaveLength(4));
    // The drawer asks once for its marks; creating asks for no exception.
    await waitFor(() => expect(api.exceptions).toHaveBeenCalledTimes(1));
    await fireEvent.click(screen.getByRole('button', { name: 'Ausnahme anlegen …' }));
    const modal = await screen.findByRole('dialog', { name: 'Ausnahme anlegen' });
    expect(api.exceptions).toHaveBeenCalledTimes(1);
    // The rules of the check go along: the dialog offers one of them as a scope.
    const scopes = within(within(modal).getByRole('radiogroup', { name: 'Geltung' }))
      .getAllByRole('radio')
      .map((r) => r.closest('label')?.querySelector('.label')?.textContent);
    expect(scopes).toContain('Eine Regel dieses Objekts');

    await fireEvent.keyDown(document.activeElement ?? document.body, { key: 'Escape' });
    expect(screen.queryByRole('dialog', { name: 'Ausnahme anlegen' })).toBeNull();
    expect(onClose).not.toHaveBeenCalled();
    await fireEvent.keyDown(document.activeElement ?? document.body, { key: 'Escape' });
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('loads the exception that holds and opens the dialog to change it', async () => {
    const load = pending<MonitorException[]>();
    api.exceptions.mockReturnValue(load.promise);
    show({ exception: HELD });
    const open = screen.getByRole('button', { name: 'Ausnahme ändern …' }) as HTMLButtonElement;
    await fireEvent.click(open);
    expect(api.exceptions).toHaveBeenCalledWith(api.session);
    expect(open.disabled).toBe(true);
    expect(screen.queryByRole('dialog', { name: 'Ausnahme ändern' })).toBeNull();
    load.resolve([exception('e3', 'andere'), exception('e7', 'Wartung bis Freitag')]);
    const modal = await screen.findByRole('dialog', { name: 'Ausnahme ändern' });
    expect((within(modal).getByLabelText('Grund') as HTMLInputElement).value).toBe(
      'Wartung bis Freitag',
    );
    expect(api.reloadObjects).not.toHaveBeenCalled();
  });

  it('says when the exception is gone and reloads the objects', async () => {
    api.exceptions.mockResolvedValue([exception('e3', 'andere')]);
    show({ exception: HELD });
    await fireEvent.click(screen.getByRole('button', { name: 'Ausnahme ändern …' }));
    await waitFor(() =>
      expect(section('Ausnahme').textContent).toContain(
        'Diese Ausnahme gibt es nicht mehr; die Liste wird neu geladen.',
      ),
    );
    expect(api.reloadObjects).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole('dialog', { name: 'Ausnahme ändern' })).toBeNull();
  });

  it('says why the exception did not load, and nothing once the session expired', async () => {
    api.exceptions.mockRejectedValue(new Error('HTTP 502'));
    show({ exception: HELD });
    await fireEvent.click(screen.getByRole('button', { name: 'Ausnahme ändern …' }));
    await waitFor(() =>
      expect(section('Ausnahme').textContent).toContain(
        'Die Ausnahme konnte nicht geladen werden: HTTP 502',
      ),
    );
    cleanup();
    api.exceptions.mockRejectedValue(new IpcError('Sitzung abgelaufen', SESSION_EXPIRED));
    show({ exception: HELD });
    const open = screen.getByRole('button', { name: 'Ausnahme ändern …' }) as HTMLButtonElement;
    await fireEvent.click(open);
    await waitFor(() => expect(open.disabled).toBe(false));
    expect(section('Ausnahme').querySelector('.callout')).toBeNull();
    expect(screen.queryByRole('dialog', { name: 'Ausnahme ändern' })).toBeNull();
  });

  it('lets an admin run, edit and delete the check of the object (R-1923)', async () => {
    store.set({ checks: [check()], servers: [] });
    api.removeCheck.mockResolvedValue(undefined);
    api.confirm.mockResolvedValue(true);
    const { onClose } = show();
    const actions = section('Check');
    await fireEvent.click(within(actions).getByRole('button', { name: 'Jetzt prüfen' }));
    expect(api.runCheck).toHaveBeenCalledWith('c-temp');
    await fireEvent.click(within(actions).getByRole('button', { name: 'Bearbeiten' }));
    expect(api.openCheckEditor).toHaveBeenCalledWith(
      expect.objectContaining({ id: 'c-temp' }),
      's1',
    );
    await fireEvent.click(within(actions).getByRole('button', { name: 'Löschen' }));
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(api.confirm).toHaveBeenCalledTimes(1);
    expect(api.removeCheck).toHaveBeenCalledWith(api.session, 'c-temp');
    expect(api.status).toHaveBeenCalledWith('Check gelöscht');
    expect(api.loadMonitoring).toHaveBeenCalled();
    expect(api.reloadObjects).toHaveBeenCalled();
  });

  it('reports a failed delete and keeps the drawer and the check (R-1930)', async () => {
    store.set({ checks: [check()], servers: [] });
    api.confirm.mockResolvedValue(true);
    api.removeCheck.mockRejectedValue(new Error('HTTP 500'));
    const { onClose } = show();
    const remove = within(section('Check')).getByRole('button', { name: 'Löschen' });
    await fireEvent.click(remove);
    await waitFor(() => expect(api.error).toHaveBeenCalledTimes(1));
    expect(api.error.mock.calls[0][0]).toContain('HTTP 500');
    expect(onClose).not.toHaveBeenCalled();
    expect(api.status).not.toHaveBeenCalled();
    expect(api.reloadObjects).not.toHaveBeenCalled();
    await waitFor(() => expect((remove as HTMLButtonElement).disabled).toBe(false));
  });

  it('deletes nothing when the admin says no, and keeps the drawer open', async () => {
    store.set({ checks: [check()], servers: [] });
    api.confirm.mockResolvedValue(false);
    const { onClose } = show();
    await fireEvent.click(within(section('Check')).getByRole('button', { name: 'Löschen' }));
    await waitFor(() => expect(api.confirm).toHaveBeenCalled());
    await Promise.resolve();
    expect(api.removeCheck).not.toHaveBeenCalled();
    expect(onClose).not.toHaveBeenCalled();
  });

  it('cannot run a push check or a switched off one, and says why', () => {
    store.set({ checks: [check({ checkType: 'agent_resources' })], servers: [] });
    show();
    const run = within(section('Check')).getByRole('button', {
      name: 'Jetzt prüfen',
    }) as HTMLButtonElement;
    expect(run.disabled).toBe(true);
    expect(run.title).not.toBe('');
    cleanup();
    store.set({ checks: [check({ enabled: false })], servers: [] });
    show();
    const off = within(section('Check')).getByRole('button', {
      name: 'Jetzt prüfen',
    }) as HTMLButtonElement;
    expect(off.disabled).toBe(true);
    expect(off.title).not.toBe(run.title);
  });

  it('names the processes ended for lack of memory in the drawer of the check alone', () => {
    const details = {
      oom_kills: 2,
      oom_processes: [
        { pid: 4711, name: 'java' },
        { pid: 4712, name: 'java' },
      ],
    };
    const state = { details } as unknown as MonitorCheck['state'];
    const killed = () => screen.queryByRole('region', { name: 'Wegen Speichermangel beendet' });
    store.set({ checks: [check({ checkType: 'system_state', state })], servers: [] });
    show({ kind: 'check', key: 's1/check/c-temp' });
    expect([...killed()!.querySelectorAll('li')].map((li) => li.textContent)).toEqual([
      'java (PID 4711)',
      'java (PID 4712)',
    ]);
    cleanup();
    // Another object of the same check has its own block for what it stands for.
    show({ kind: 'reboot', key: 's1/reboot' });
    expect(killed()).toBeNull();
    cleanup();
    // A skipped check keeps the names of its last run: they are not current.
    show({
      kind: 'check',
      key: 's1/check/c-temp',
      status: 'not_collected',
      exception: { ...HELD, effect: 'skip', scopeKind: 'check' },
    });
    expect(killed()).toBeNull();
    cleanup();
    store.set({
      checks: [check({ state: { details: { oom_kills: 0 } } as unknown as MonitorCheck['state'] })],
      servers: [],
    });
    show({ kind: 'check', key: 's1/check/c-temp' });
    expect(killed()).toBeNull();
  });

  it('opens the credentials dialog of the check over the drawer (R-1886)', async () => {
    const probe = check({
      checkType: 'probe',
      config: { credential: { ref: 'postgres/main' } },
      state: { details: { status: 'no_credential' } } as unknown as MonitorCheck['state'],
    });
    store.set({ checks: [probe], servers: [{ id: 's1', name: 'web-1', osType: 'linux' }] });
    const { onClose } = show();
    await fireEvent.click(
      within(section('Check')).getByRole('button', { name: 'Zugangsdaten hinterlegen' }),
    );
    const dialog = screen.getByRole('dialog', { name: /Zugangsdaten/ });
    expect(dialog.textContent).toContain('credential set postgres/main');
    await fireEvent.keyDown(dialog, { key: 'Escape' });
    expect(screen.queryByRole('dialog', { name: /Zugangsdaten/ })).toBeNull();
    expect(onClose).not.toHaveBeenCalled();

    // The SSH connections of this server alone: one, so there is nothing to choose.
    await fireEvent.click(
      within(section('Check')).getByRole('button', { name: 'Zugangsdaten hinterlegen' }),
    );
    expect(screen.queryByRole('radio')).toBeNull();
    await fireEvent.click(screen.getByRole('button', { name: 'Terminal öffnen' }));
    expect(api.connectCredential).toHaveBeenCalledExactlyOnceWith(
      expect.objectContaining({ id: 'Konsole' }),
      'postgres/main',
    );
  });

  it('offers a reader no check actions, and nobody one for a check it does not know', () => {
    api.session.isAdmin = false;
    store.set({ checks: [check()], servers: [] });
    show();
    expect(screen.queryByRole('region', { name: 'Check' })).toBeNull();
    cleanup();
    api.session.isAdmin = true;
    store.set({ checks: [check({ id: 'other' })], servers: [] });
    show();
    expect(screen.queryByRole('region', { name: 'Check' })).toBeNull();
  });

  it.each([
    [
      'SMART-Werte',
      { kind: 'disk', attributes: [{ key: 'device', value: '/dev/sda' }] },
      { disks: [{ device: '/dev/sda', smart_passed: true }] },
      'bestanden',
    ],
    [
      'ZFS-Pool',
      { kind: 'pool', name: 'CPU-Temperatur' },
      { pools: [{ name: 'CPU-Temperatur', health: 'DEGRADED', capacityPercent: 1 }] },
      'DEGRADED',
    ],
    [
      'Backup',
      { kind: 'guest-backup', attributes: [{ key: 'vmid', value: '100' }] },
      { vms: [{ vmid: 100, backupStorage: 'pbs' }] },
      'pbs',
    ],
    [
      'Prozesse',
      { kind: 'cpu', status: 'warning' },
      { top_processes: { cpu: [{ pid: 1, name: 'java', cpu_pct: 99 }] } },
      'java',
    ],
    [
      'Prozesse',
      { kind: 'memory', status: 'warning' },
      { top_processes: { memory: [{ pid: 1, name: 'postgres', rss: 1024 }] } },
      'postgres',
    ],
    [
      'Container',
      { kind: 'container', name: 'nginx' },
      { containers: [{ name: 'nginx', state: 'running', category: 'ok', ports: ['443/tcp'] }] },
      '443/tcp',
    ],
    ['Pakete', { kind: 'updates' }, { security_packages: ['openssl'] }, 'openssl'],
    ['Pakete', { kind: 'reboot' }, { reboot_packages: ['linux-image'] }, 'linux-image'],
  ])('shows under "%s" what the check of the object says of it', (head, object, details, words) => {
    store.set({
      checks: [check({ state: { details } } as unknown as Partial<MonitorCheck>)],
      servers: [],
    });
    show(object as Partial<MonitorObject>);
    expect(section(head).textContent).toContain(words);
  });

  it('shows for a mount what the forecast check of its server says, unless that one is stopped', () => {
    const forecast = check({
      id: 'f1',
      serverId: 's1',
      checkType: 'disk_forecast',
      state: { details: { mounts: [{ mount: '/var', hours_left: 0 }] } },
    } as unknown as Partial<MonitorCheck>);
    store.set({ checks: [check(), forecast], servers: [] });
    const mount = { ...OBJECT, serverId: 's1', kind: 'mount', name: '/var' };
    const stopped = {
      ...OBJECT,
      checkId: 'f1',
      exception: { source: 'exception', effect: 'skip' } as MonitorObjectException,
    };
    const props = { object: mount, now: NOW, catalogRules: false, onClose: vi.fn() };
    render(ObjectDrawer, { ...props, objects: [mount] });
    expect(section('Prognose').textContent).toContain('Aussicht voll');
    cleanup();
    render(ObjectDrawer, { ...props, objects: [mount, stopped] });
    expect(section('Prognose').textContent).toContain('Nicht erhoben');
  });

  it('loads the chart of the check only once it is opened, and drops it again', async () => {
    store.set({ checks: [check()], servers: [] });
    show();
    const chart = section('Diagramm');
    expect(chart.querySelector('[data-stub="chart"]')).toBeNull();
    const open = within(chart).getByRole('button', { name: 'Diagramm zeigen' });
    expect(open.getAttribute('aria-expanded')).toBe('false');
    await fireEvent.click(open);
    expect(chart.querySelector('[data-stub="chart"]')?.textContent).toBe('c-temp');
    const close = within(chart).getByRole('button', { name: 'Diagramm ausblenden' });
    expect(close.getAttribute('aria-expanded')).toBe('true');
    await fireEvent.click(close);
    expect(chart.querySelector('[data-stub="chart"]')).toBeNull();
    cleanup();
    store.set({ checks: [], servers: [] });
    show();
    expect(screen.queryByRole('region', { name: 'Diagramm' })).toBeNull();
  });

  it('puts the state the check gave a rule beside it, none under an exception that skips it', async () => {
    const details = {
      status: 'ok',
      values: { temp: 61, state: 'active', age: 30 },
      firing: ['temp.warning'],
      resting: [],
    };
    store.set({
      checks: [
        check({ state: { status: 'warning', details } } as unknown as Partial<MonitorCheck>),
      ],
      servers: [],
    });
    show({}, true);
    let rows = await ruleRowsShown();
    expect(rows.map((r) => r.dataset.state)).toEqual(['firing', 'ok', 'ok', 'unrated']);
    expect(rows[0].querySelector('td.now')?.textContent).toContain('61');
    cleanup();
    show(
      {
        status: 'not_collected',
        exception: { source: 'exception', effect: 'skip' } as MonitorObjectException,
      },
      true,
    );
    rows = await ruleRowsShown();
    expect(rows.map((r) => r.dataset.state)).toEqual(['unknown', 'unknown', 'unknown', 'unrated']);
    expect(section('Regeln').textContent).not.toContain('61');
    cleanup();
    // One that is not rated keeps its values, but no rule of it counts as firing.
    show({ status: 'ok', exception: { ...HELD, effect: 'no_rating', scopeKind: 'server' } }, true);
    rows = await ruleRowsShown();
    expect(new Set(rows.map((r) => r.dataset.state))).toEqual(new Set(['unrated']));
    expect(section('Regeln').textContent).toContain('61');
  });

  it.each([
    ['skip', 'Nicht erhoben'],
    ['no_rating', 'ONLINE'],
  ])('shows the last details of a check with the exception %s as "%s"', (effect, words) => {
    const details = { pools: [{ name: 'tank', health: 'ONLINE', capacityPercent: 72 }] };
    store.set({
      checks: [check({ state: { details } } as unknown as Partial<MonitorCheck>)],
      servers: [],
    });
    show({
      kind: 'pool',
      name: 'tank',
      status: 'not_collected',
      metrics: [],
      attributes: [],
      exception: {
        source: 'exception',
        effect: effect as 'skip' | 'no_rating',
        setting: null,
        id: 'e1',
        scopeKind: 'check',
        reason: null,
        unstable: null,
      },
    });
    const text = section('ZFS-Pool').textContent ?? '';
    expect(text).toContain(words);
    expect(text.includes('72')).toBe(effect === 'no_rating');
  });

  it('has no such block for another kind of object, nor without the check', () => {
    const heads = () =>
      ['SMART-Werte', 'ZFS-Pool', 'Backup', 'Prozesse', 'Container', 'Pakete', 'Prognose'].filter(
        (name) => screen.queryByRole('region', { name }),
      );
    show({ kind: 'disk' });
    expect(heads()).toEqual([]);
    cleanup();
    store.set({ checks: [check()], servers: [] });
    show();
    expect(heads()).toEqual([]);
  });

  it('speaks English with the English dictionary', async () => {
    setLanguage('en');
    show({}, true);
    const rules = section('Rules');
    await waitFor(() => expect(rules.querySelectorAll('tr')).toHaveLength(4));
    expect(rules.querySelector('tr td')?.textContent).toBe('temp > 55, clears at 50');
    expect(rules.querySelectorAll('tr')[3].textContent).toContain('switched off');
    cleanup();
    api.exceptions.mockResolvedValue([ruleException('e1', 'temp.warning')]);
    show({}, true);
    const marked = section('Rules');
    await waitFor(() =>
      expect(marked.querySelector('tr td.origin')?.textContent).toContain('excepted'),
    );
    expect(section('History (30 days)')).toBeTruthy();
    expect(section('Raw data').textContent).toContain('Last checked');
  });
});
