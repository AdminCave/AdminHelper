// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// arch-monitoring-neu-p2b T8 (R-1885, R-1826): the exception dialog. Pins the scopes and effects
// the matrix offers from an object, what each scope takes in (present objects only, the other
// servers once they are loaded), the binding and the condition, the confirm step, the bodies of
// create and change, that a refusal of the service stays in the dialog, that "only for me" is a
// hub mute and no exception, and that ending asks first.
// arch-monitoring-neu-p2c T3 (R-1535): a guest of a cluster starts from the whole cluster, the
// confirm step names its servers and waits for them, and a change keeps the cluster.
// T4 (R-1886): an object of another server than the page's counts once its objects are here.
// R-2083: the dialog reads the objects of every server only for a chosen scope that needs them.

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import type { Writable } from 'svelte/store';
import type { MonitorException, MonitorObject } from '$lib/api/types';
import { setLanguage, tNow } from '$lib/i18n';
import { OBJECT_PAGE, OBJECT_PAGES_MAX } from '$lib/models/monitorObjects';
import { IpcError, SESSION_EXPIRED } from '$lib/utils/errors';

const h = vi.hoisted(() => ({
  fetchObjects: vi.fn(),
  createException: vi.fn(),
  updateException: vi.fn(),
  endException: vi.fn(),
  muteServer: vi.fn(),
  reloadObjects: vi.fn(),
  loadMonitoring: vi.fn(),
  showStatus: vi.fn(),
  confirmDialog: vi.fn(),
  session: { serverUrl: 'https://monitor.example.org', username: 'admin', isAdmin: true },
  stores: {} as {
    monitoring?: Writable<{ checks: unknown[]; servers: unknown[] }>;
    objects?: Writable<{ objects: MonitorObject[] }>;
  },
}));

vi.mock('$lib/api/monitoring', () => ({
  monitoringApi: {
    fetchObjects: h.fetchObjects,
    createException: h.createException,
    updateException: h.updateException,
    endException: h.endException,
  },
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
vi.mock('$lib/stores/monitorObjects', async () => {
  const { writable } = await import('svelte/store');
  const objects = writable<{ objects: MonitorObject[] }>({ objects: [] });
  h.stores.objects = objects;
  return { monitorObjects: objects, reloadObjects: h.reloadObjects };
});
vi.mock('$lib/stores/notifications', () => ({ muteServer: h.muteServer }));
vi.mock('$lib/stores/session', () => ({ currentSession: () => h.session }));
vi.mock('$lib/stores/statusBar', () => ({ showStatus: h.showStatus, reportError: vi.fn() }));
vi.mock('../ui/ConfirmDialog.svelte', () => ({ confirmDialog: h.confirmDialog }));

import ExceptionDialog from './ExceptionDialog.svelte';

const NOW = new Date('2026-11-30T12:00:00Z');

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

const VAR = obj({
  key: 'var',
  name: '/var',
  pattern: '/var',
  status: 'warning',
  metrics: [
    { key: 'used_pct', value: 91, unit: '%', warn: 85, crit: 95, below: false, status: 'warning' },
  ],
});
const HOME = obj({ key: 'home', name: '/home', pattern: '/home' });
const NGINX = obj({
  checkId: 'c-svc',
  checkName: 'Dienste',
  key: 'nginx',
  kind: 'service',
  name: 'nginx',
  pattern: 'nginx',
  metrics: [
    { key: 'restarts', value: 3, unit: null, warn: null, crit: null, below: null, status: null },
  ],
});
const CRON = obj({
  checkId: 'c-svc',
  checkName: 'Dienste',
  key: 'cron',
  kind: 'service',
  name: 'cron',
  pattern: 'cron',
  goneAt: '2026-11-29T00:00:00Z',
});
// The objects of the server page; the dialog loads those of every server on its own.
const PAGE = [VAR, HOME, NGINX, CRON];
const ALL = [...PAGE, obj({ checkId: 'c-mount-2', serverId: 's2', key: 'var', name: '/var' })];

const CHECKS = [
  { id: 'c-mount', checkType: 'disk' },
  { id: 'c-svc', checkType: 'service' },
  { id: 'c-mount-2', checkType: 'disk' },
  { id: 'c-http', checkType: 'http' },
];
const SERVERS = [
  { id: 's1', name: 'db1', hostname: 'db1.example.org', tags: ['db'] },
  { id: 's2', name: 'web1', hostname: 'web1.example.org', tags: ['web'] },
];
const RULES = [{ key: 'used_pct.warning', text: 'used_pct ≥ 85' }];
const ALL_EFFECTS = ['bewerten, nicht melden', 'prüfen, nicht bewerten', 'nicht prüfen'];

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

function pending<T>() {
  let resolve!: (v: T) => void;
  let reject!: (e: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function open(
  anchor: MonitorObject = VAR,
  over: { existing?: MonitorException; rules?: typeof RULES } = {},
) {
  const onClose = vi.fn();
  // `anchor` is also a mount option of Svelte: the props go under `props`.
  const view = render(ExceptionDialog, {
    props: {
      anchor,
      rules: over.rules ?? [],
      existing: over.existing ?? null,
      now: NOW,
      onClose,
    },
  });
  return { ...view, onClose };
}

/** The choices of a radio group, by their label, with what each says below it. */
function choices(group: string): { label: string; desc: string; checked: boolean }[] {
  return within(screen.getByRole('radiogroup', { name: group }))
    .getAllByRole('radio')
    .map((r) => {
      const label = r.closest('label');
      return {
        label: label?.querySelector('.label')?.textContent?.trim() ?? r.textContent?.trim() ?? '',
        desc: label?.querySelector('.desc')?.textContent?.trim() ?? '',
        checked: (r as HTMLInputElement).checked || r.getAttribute('aria-checked') === 'true',
      };
    });
}

/** What a scope says it takes in, by its label. */
function takesIn(label: string): string {
  const choice = choices('Geltung').find((c) => c.label === label);
  if (!choice) throw new Error(`no scope ${label}`);
  return choice.desc;
}

function labels(group: string): string[] {
  return choices(group).map((c) => c.label);
}

async function pick(group: string, label: string): Promise<void> {
  const radio = within(screen.getByRole('radiogroup', { name: group }))
    .getAllByRole('radio')
    .find(
      (r) => (r.closest('label')?.querySelector('.label')?.textContent ?? r.textContent) === label,
    );
  if (!radio) throw new Error(`no choice ${label} in ${group}`);
  await fireEvent.click(radio);
}

async function choose(label: string, value: string): Promise<void> {
  await fireEvent.change(screen.getByLabelText(label), { target: { value } });
}

async function type(label: string, value: string): Promise<void> {
  await fireEvent.input(screen.getByLabelText(label), { target: { value } });
}

// A checkbox is named by its label and its description: match the label at the start, so a
// query for an absent one cannot miss it by a changed description.
const BIND = /^An den aktuellen Wert binden/;
const CONDITION = /^Nur solange ein anderes Objekt dieses Servers einen Wert meldet/;

function button(name: string): HTMLButtonElement {
  return screen.getByRole('button', { name }) as HTMLButtonElement;
}

function preview(): string {
  return document.querySelector('.preview')?.textContent?.replace(/\s+/g, ' ').trim() ?? '';
}

function summary(): Record<string, string> {
  const dl = document.querySelector('dl.summary');
  if (!dl) throw new Error('not on the confirm step');
  const keys = [...dl.querySelectorAll('dt')].map((d) => d.textContent?.trim() ?? '');
  const values = [...dl.querySelectorAll('dd')].map((d) => d.textContent?.trim() ?? '');
  return Object.fromEntries(keys.map((k, i) => [k, values[i]]));
}

beforeEach(() => {
  setLanguage('de');
  h.stores.monitoring?.set({ checks: CHECKS, servers: SERVERS });
  h.stores.objects?.set({ objects: PAGE });
  h.fetchObjects.mockResolvedValue(ALL);
  h.createException.mockResolvedValue({});
  h.updateException.mockResolvedValue({});
  h.endException.mockResolvedValue({});
  h.muteServer.mockResolvedValue(true);
  h.reloadObjects.mockResolvedValue(undefined);
  h.confirmDialog.mockResolvedValue(true);
});
afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});

describe('ExceptionDialog', () => {
  it('offers from an object the scopes the matrix allows, narrowest first, with what each takes in', async () => {
    const load = pending<MonitorObject[]>();
    h.fetchObjects.mockReturnValue(load.promise);
    open(VAR, { rules: RULES });
    expect(screen.getByRole('dialog', { name: 'Ausnahme anlegen' })).toBeTruthy();
    // Only the objects of this server are read; those of the page stand in for them (R-2083).
    expect(h.fetchObjects.mock.calls).toEqual([[h.session, 's1']]);
    expect(choices('Geltung')).toEqual([
      {
        label: 'Dieses Objekt',
        desc: 'Die übrigen Objekte des Checks melden weiter · betrifft 1 Objekt',
        checked: true,
      },
      {
        label: 'Eine Regel dieses Objekts',
        desc: 'Die übrigen Regeln bewerten weiter · betrifft 2 Objekte',
        checked: false,
      },
      {
        label: 'Check Platten',
        desc: 'Alle Objekte, die dieser Check meldet · betrifft 2 Objekte',
        checked: false,
      },
      {
        label: 'Alle Checks disk',
        desc: 'Auf allen Servern oder nur auf Servern mit einem Tag',
        checked: false,
      },
      // The gone cron is counted by no scope.
      {
        label: 'Server db1',
        desc: 'Alles, was dieser Server meldet · betrifft 3 Objekte',
        checked: false,
      },
      {
        label: 'Ein Tag des Servers',
        desc: 'Alle Server mit diesem Tag',
        checked: false,
      },
    ]);
    expect(choices('Wirkung').map((c) => [c.label, c.checked])).toEqual([
      ['bewerten, nicht melden', false],
      ['prüfen, nicht bewerten', true],
      ['nicht prüfen', false],
    ]);
    expect(labels('Dauer')).toEqual(['dauerhaft', 'bis', 'wiederkehrend']);
    expect(preview()).toBe('betrifft 1 Objekt, gilt sofort');

    // Choosing a scope across servers reads the objects of every server, once.
    await pick('Geltung', 'Alle Checks disk');
    expect(h.fetchObjects.mock.calls).toEqual([[h.session, 's1'], [h.session]]);
    expect(takesIn('Alle Checks disk')).toContain('betrifft … Objekte');
    load.resolve(ALL);
    await waitFor(() =>
      expect(takesIn('Alle Checks disk')).toBe(
        'Auf allen Servern oder nur auf Servern mit einem Tag · betrifft 3 Objekte',
      ),
    );
    expect(takesIn('Ein Tag des Servers')).toBe('Alle Server mit diesem Tag · betrifft 3 Objekte');
    await pick('Geltung', 'Ein Tag des Servers');
    expect(h.fetchObjects).toHaveBeenCalledTimes(2);
  });

  it('reads only the server of an object the page does not show, and counts once it is here', async () => {
    const load = pending<MonitorObject[]>();
    h.fetchObjects.mockReturnValue(load.promise);
    h.stores.objects?.set({ objects: [obj({ checkId: 'c-page', serverId: 's9' })] });
    open();
    expect(h.fetchObjects.mock.calls).toEqual([[h.session, 's1']]);
    expect(preview()).toBe('betrifft … Objekte, gilt sofort');
    load.resolve(PAGE);
    await waitFor(() => expect(preview()).toBe('betrifft 1 Objekt, gilt sofort'));
  });

  it('does not keep the objects of a page that shows an old state', async () => {
    // The page keeps the objects of its last server after its tab closed; this one came since.
    const load = pending<MonitorObject[]>();
    h.fetchObjects.mockReturnValue(load.promise);
    h.stores.objects?.set({ objects: PAGE.filter((o) => o.key !== VAR.key) });
    open(VAR);
    expect(preview()).toBe('betrifft 0 Objekte, gilt sofort');
    load.resolve(PAGE);
    await waitFor(() => expect(preview()).toBe('betrifft 1 Objekt, gilt sofort'));
  });

  it('keeps the numbers of the narrow scopes when the list of every server lacks this one', async () => {
    // That list ends at the page limit; the objects of this server can lie past it.
    const elsewhere = [ALL[ALL.length - 1]];
    h.fetchObjects.mockImplementation((_s: unknown, serverId?: string) =>
      Promise.resolve(serverId === undefined ? elsewhere : PAGE),
    );
    open(VAR, { rules: RULES });
    await pick('Geltung', 'Alle Checks disk');
    await waitFor(() => expect(takesIn('Alle Checks disk')).toContain('betrifft 1 Objekt'));
    expect(takesIn('Dieses Objekt')).toContain('betrifft 1 Objekt');
    expect(takesIn('Check Platten')).toContain('betrifft 2 Objekte');
    expect(takesIn('Server db1')).toContain('betrifft 3 Objekte');
  });

  it('says it cannot count the other servers when they do not load', async () => {
    h.fetchObjects.mockRejectedValue(new Error('HTTP 502'));
    open();
    await pick('Geltung', 'Ein Tag des Servers');
    await waitFor(() => expect(preview()).toBe('betrifft ? Objekte, gilt sofort'));
    // Choosing such a scope again asks again.
    h.fetchObjects.mockResolvedValue(ALL);
    await pick('Geltung', 'Alle Checks disk');
    await waitFor(() => expect(preview()).toBe('betrifft 3 Objekte, gilt sofort'));
  });

  it('says it cannot count the server of the object when it does not load', async () => {
    h.fetchObjects.mockRejectedValue(new Error('HTTP 502'));
    h.stores.objects?.set({ objects: [] });
    open();
    await waitFor(() => expect(preview()).toBe('betrifft ? Objekte, gilt sofort'));
  });

  it('offers no object, rule or server scope where there is none, and never all', () => {
    open(obj({ checkId: 'c-http', checkName: 'Web', serverId: null, kind: 'http', name: 'web' }));
    expect(labels('Geltung')).toEqual(['Check Web', 'Alle Checks http']);
    expect(choices('Geltung')[0].checked).toBe(true);
    expect(labels('Wirkung')).toEqual(ALL_EFFECTS);
  });

  it.each([
    ['Dieses Objekt', ALL_EFFECTS, 'prüfen, nicht bewerten', true],
    ['Eine Regel dieses Objekts', ALL_EFFECTS.slice(0, 2), 'prüfen, nicht bewerten', true],
    ['Check Platten', ALL_EFFECTS, 'bewerten, nicht melden', true],
    ['Alle Checks disk', ALL_EFFECTS, 'bewerten, nicht melden', false],
    ['Server db1', [...ALL_EFFECTS, 'nur für mich still'], 'bewerten, nicht melden', true],
    ['Ein Tag des Servers', ALL_EFFECTS, 'bewerten, nicht melden', false],
  ])(
    '%s: its effects, its own start, every duration, a condition unless it is a skip or wide',
    async (scope, effects, start, conditional) => {
      open(VAR, { rules: RULES });
      await pick('Geltung', scope);
      expect(labels('Wirkung')).toEqual(effects);
      expect(choices('Wirkung').find((c) => c.checked)?.label).toBe(start);
      for (const effect of effects) {
        await pick('Wirkung', effect);
        const mine = effect === 'nur für mich still';
        expect(labels('Dauer')).toEqual(mine ? ['bis'] : ['dauerhaft', 'bis', 'wiederkehrend']);
        expect(!!screen.queryByLabelText(CONDITION)).toBe(
          conditional && !mine && effect !== 'nicht prüfen',
        );
      }
    },
  );

  it('takes a picked effect along to a scope that has it, and starts anew where it has not', async () => {
    open(VAR, { rules: RULES });
    await pick('Wirkung', 'nicht prüfen');
    await pick('Geltung', 'Server db1');
    expect(choices('Wirkung').find((c) => c.checked)?.label).toBe('nicht prüfen');
    // A rule is never skipped.
    await pick('Geltung', 'Eine Regel dieses Objekts');
    expect(choices('Wirkung').find((c) => c.checked)?.label).toBe('prüfen, nicht bewerten');
  });

  it('skips a server every night, without a condition or a binding', async () => {
    open();
    await fireEvent.click(screen.getByLabelText(BIND));
    await fireEvent.click(screen.getByLabelText(CONDITION));
    await pick('Geltung', 'Server db1');
    await pick('Wirkung', 'nicht prüfen');
    await fireEvent.click(screen.getByRole('radio', { name: 'wiederkehrend' }));
    await fireEvent.click(screen.getByLabelText('Mo'));
    await fireEvent.click(button('Weiter'));
    await fireEvent.click(button('Anlegen'));
    await waitFor(() => expect(h.createException).toHaveBeenCalledTimes(1));
    expect(h.createException.mock.calls[0][1]).toMatchObject({
      scope_kind: 'server',
      scope_value: 's1',
      effect: 'skip',
      duration_kind: 'weekly',
      weekdays: [0],
      start_time: '22:00',
      duration_minutes: 240,
      object_kind: null,
      object_pattern: null,
      bound_metric: null,
      condition: null,
    });
  });

  it('binds to the worst rated metric at first, as a row shows it, not to the first one', async () => {
    const inodes = { ...VAR.metrics[0]!, key: 'inodes_pct', value: 12, status: 'ok' as const };
    open({ ...VAR, metrics: [inodes, ...VAR.metrics] });
    await fireEvent.click(screen.getByLabelText(BIND));
    await type('Grund', 'x');
    await fireEvent.click(button('Weiter'));
    expect(summary()['Gebunden an']).toContain('91');
  });

  it('binds an object exception to the value of now and creates it after the confirm step', async () => {
    const { onClose } = open();
    await fireEvent.click(screen.getByLabelText(BIND));
    await type('Grund', 'Tausch beim nächsten Wartungsfenster');
    await fireEvent.click(button('Weiter'));
    const rows = summary();
    expect(Object.keys(rows)).toEqual([
      'Wirkung',
      'Geltung',
      'Dauer',
      'Gebunden an',
      'Grund',
      'Betrifft',
    ]);
    expect(rows['Wirkung']).toBe('prüfen, nicht bewerten');
    expect(rows['Geltung']).toBe('Dieses Objekt');
    expect(rows['Dauer']).toBe('dauerhaft');
    expect(rows['Gebunden an']).toContain('91');
    expect(rows['Gebunden an']).toContain('erlischt, sobald sich der Wert ändert');
    expect(rows['Betrifft']).toBe('1 Objekt, gilt sofort');
    expect(h.createException).not.toHaveBeenCalled();

    await fireEvent.click(button('Anlegen'));
    await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1));
    expect(h.createException).toHaveBeenCalledWith(h.session, {
      scope_kind: 'object',
      scope_value: 'c-mount',
      object_kind: 'mount',
      object_pattern: '/var',
      effect: 'no_rating',
      duration_kind: 'permanent',
      starts_at: null,
      ends_at: null,
      weekdays: [],
      start_time: null,
      duration_minutes: null,
      timezone: 'UTC',
      reason: 'Tausch beim nächsten Wartungsfenster',
      enabled: true,
      rule_key: null,
      tag: null,
      bound_metric: 'used_pct',
      bound_value: 91,
      condition: null,
    });
    expect(h.showStatus).toHaveBeenCalledWith('Ausnahme angelegt.');
    expect(h.reloadObjects).toHaveBeenCalledTimes(1);
    // The switch flips a check: with an old state it would do the opposite of what it says.
    expect(h.loadMonitoring).toHaveBeenCalledTimes(1);
  });

  it('binds no kind the service does not bind, and no scope but the object', async () => {
    open(NGINX);
    expect(choices('Geltung')[0]).toMatchObject({ label: 'Dieses Objekt', checked: true });
    expect(screen.queryByLabelText(BIND)).toBeNull();
    cleanup();
    open();
    await pick('Geltung', 'Check Platten');
    expect(screen.queryByLabelText(BIND)).toBeNull();
  });

  it('keeps Next shut while something is missing and says what', async () => {
    const { onClose } = open();
    await pick('Geltung', 'Check Platten');
    await fireEvent.click(screen.getByRole('radio', { name: 'bis' }));
    expect(button('Weiter').disabled).toBe(true);
    expect(document.querySelector('.problem')?.textContent).toBe('Bis wann?');
    await type('Bis einschließlich', '2020-01-01T00:00');
    expect(document.querySelector('.problem')?.textContent).toBe(
      'Das Ende muss nach dem Beginn liegen.',
    );
    expect(button('Weiter').disabled).toBe(true);
    await type('Bis einschließlich', '2026-12-24T12:00');
    expect(document.querySelector('.problem')).toBeNull();
    expect(button('Weiter').disabled).toBe(false);
    expect(preview()).toBe('betrifft 2 Objekte, gilt sofort');

    await fireEvent.click(screen.getByRole('radio', { name: 'wiederkehrend' }));
    expect(document.querySelector('.problem')?.textContent).toBe('An welchen Tagen?');
    await fireEvent.click(screen.getByLabelText('Mo'));
    await choose('Zeitzone', 'UTC');
    expect(button('Weiter').disabled).toBe(false);
    // Monday 12:00 UTC lies outside 22:00-02:00.
    expect(preview()).toBe('betrifft 2 Objekte, ruht jetzt: außerhalb des Zeitfensters');
    await fireEvent.click(button('Weiter'));
    expect(summary()['Dauer']).toBe('Mo, 22:00–02:00 (UTC)');
    await fireEvent.click(button('Anlegen'));
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(h.createException).toHaveBeenCalledWith(
      h.session,
      expect.objectContaining({
        scope_kind: 'check',
        scope_value: 'c-mount',
        effect: 'no_notify',
        duration_kind: 'weekly',
        weekdays: [0],
        start_time: '22:00',
        duration_minutes: 240,
        timezone: 'UTC',
        ends_at: null,
        reason: null,
      }),
    );
  });

  it('sends the end of a once as UTC', async () => {
    open();
    await pick('Geltung', 'Check Platten');
    await fireEvent.click(screen.getByRole('radio', { name: 'bis' }));
    await type('Bis einschließlich', '2026-12-24T12:00');
    await fireEvent.click(button('Weiter'));
    await fireEvent.click(button('Anlegen'));
    await waitFor(() =>
      expect(h.createException).toHaveBeenCalledWith(
        h.session,
        expect.objectContaining({
          duration_kind: 'once',
          starts_at: null,
          ends_at: new Date('2026-12-24T12:00').toISOString(),
        }),
      ),
    );
  });

  it('keeps the dialog open with what the service refused', async () => {
    h.createException.mockRejectedValue(new Error('the bound value has changed'));
    const { onClose } = open();
    await fireEvent.click(button('Weiter'));
    await fireEvent.click(button('Anlegen'));
    await waitFor(() => expect(document.querySelector('.error')).not.toBeNull());
    const error = document.querySelector('.error') as HTMLElement;
    expect(error.textContent).toContain('Nicht gespeichert');
    expect(error.textContent).toContain('the bound value has changed');
    expect(onClose).not.toHaveBeenCalled();
    expect(h.showStatus).not.toHaveBeenCalled();
    expect(h.reloadObjects).not.toHaveBeenCalled();
    expect(h.loadMonitoring).not.toHaveBeenCalled();
    // Back to the form, the error stays until the next try.
    await fireEvent.click(button('Zurück'));
    expect(document.querySelector('.error')).not.toBeNull();
    await fireEvent.click(button('Weiter'));
    expect(document.querySelector('.error')).toBeNull();
  });

  it('closes without a word when the session expired', async () => {
    h.createException.mockRejectedValue(new IpcError('Sitzung abgelaufen', SESSION_EXPIRED));
    const { onClose } = open();
    await fireEvent.click(button('Weiter'));
    await fireEvent.click(button('Anlegen'));
    await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1));
    expect(document.querySelector('.error')).toBeNull();
  });

  it('changes an exception: its effect stays, only the scopes that take it, sent as PUT', async () => {
    const { onClose } = open(VAR, { existing: exception({}), rules: RULES });
    expect(screen.getByRole('dialog', { name: 'Ausnahme ändern' })).toBeTruthy();
    expect(labels('Geltung')).toEqual([
      'Dieses Objekt',
      'Eine Regel dieses Objekts',
      'Check Platten',
      'Alle Checks disk',
      'Server db1',
      'Ein Tag des Servers',
    ]);
    expect(choices('Geltung')[2].checked).toBe(true);
    expect(labels('Wirkung')).toEqual(['bewerten, nicht melden']);
    expect((screen.getByLabelText('Grund') as HTMLInputElement).value).toBe('Umzug');
    await pick('Geltung', 'Server db1');
    await fireEvent.click(button('Weiter'));
    expect(summary()['Geltung']).toBe('Server db1');
    await fireEvent.click(button('Speichern'));
    await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1));
    expect(h.createException).not.toHaveBeenCalled();
    expect(h.updateException).toHaveBeenCalledWith(
      h.session,
      'e1',
      expect.objectContaining({
        scope_kind: 'server',
        scope_value: 's1',
        effect: 'no_notify',
        reason: 'Umzug',
        enabled: true,
      }),
    );
    expect(h.showStatus).toHaveBeenCalledWith('Ausnahme geändert.');
  });

  it.each([
    [
      'no_rating',
      'check',
      'c-mount',
      ['Dieses Objekt', 'Eine Regel dieses Objekts', 'Check Platten'],
    ],
    ['skip', 'check', 'c-mount', ['Dieses Objekt', 'Check Platten']],
    ['skip', 'server', 's1', ['Server db1']],
    ['no_rating', 'check_type', 'disk', ['Alle Checks disk']],
    ['skip', 'tag', 'db', ['Ein Tag des Servers']],
  ] as const)(
    'a %s on a %s keeps what it names, as the service asks',
    (effect, scopeKind, scopeValue, scopes) => {
      h.stores.monitoring?.set({
        checks: CHECKS,
        servers: [{ ...SERVERS[0], tags: ['db', 'web'] }, SERVERS[1]],
      });
      open(VAR, { existing: exception({ effect, scopeKind, scopeValue }), rules: RULES });
      expect(labels('Geltung')).toEqual(scopes);
      if (scopeKind !== 'tag') return;
      const tags = within(screen.getByLabelText('Tag')).getAllByRole('option');
      expect(tags.map((o) => o.textContent?.trim())).toEqual(['db']);
    },
  );

  it('keeps the start and the bound value of the exception it changes', async () => {
    const existing = exception({
      scopeKind: 'object',
      objectKind: 'mount',
      objectPattern: '/var',
      effect: 'no_rating',
      durationKind: 'once',
      startsAt: '2026-11-20T00:00:00Z',
      endsAt: '2026-12-24T12:00:00Z',
      boundMetric: 'used_pct',
      boundValue: 88,
    });
    open(VAR, { existing });
    expect(labels('Geltung')).toEqual(['Dieses Objekt', 'Check Platten']);
    expect((screen.getByLabelText(BIND) as HTMLInputElement).checked).toBe(true);
    await fireEvent.click(button('Weiter'));
    await fireEvent.click(button('Speichern'));
    await waitFor(() =>
      expect(h.updateException).toHaveBeenCalledWith(
        h.session,
        'e1',
        expect.objectContaining({
          starts_at: '2026-11-20T00:00:00Z',
          ends_at: '2026-12-24T12:00:00.000Z',
          bound_metric: 'used_pct',
          bound_value: 88,
        }),
      ),
    );
  });

  it('says which objects a change leaves out', async () => {
    open(VAR, { existing: exception({ scopeKind: 'tag', scopeValue: 'db' }) });
    await waitFor(() => expect(takesIn('Ein Tag des Servers')).toContain('betrifft 3 Objekte'));
    await pick('Geltung', 'Check Platten');
    await fireEvent.click(button('Weiter'));
    // The tag took in /var, /home and nginx of db1; the check keeps the two mounts.
    expect(summary()['Nicht mehr betroffen']).toBe(
      '1 Objekt; für sie gilt die Ausnahme nicht mehr',
    );
  });

  it('counts what a wide scope leaves out from the list of every server', async () => {
    h.stores.monitoring?.set({
      checks: CHECKS,
      servers: [SERVERS[0], { ...SERVERS[1], tags: ['db'] }],
    });
    h.fetchObjects.mockImplementation((_s: unknown, serverId?: string) =>
      Promise.resolve(serverId === undefined ? ALL : PAGE),
    );
    open(VAR, { existing: exception({ scopeKind: 'tag', scopeValue: 'db' }) });
    await waitFor(() => expect(takesIn('Ein Tag des Servers')).toContain('betrifft 4 Objekte'));
    await pick('Geltung', 'Check Platten');
    await fireEvent.click(button('Weiter'));
    expect(summary()['Nicht mehr betroffen']).toBe(
      '2 Objekte; für sie gilt die Ausnahme nicht mehr',
    );
  });

  it('ends an exception only after asking', async () => {
    h.confirmDialog.mockResolvedValueOnce(false);
    const { onClose } = open(VAR, { existing: exception({}) });
    await fireEvent.click(button('Aufheben'));
    await waitFor(() => expect(h.confirmDialog).toHaveBeenCalledTimes(1));
    expect(h.confirmDialog).toHaveBeenCalledWith(
      'Diese Ausnahme aufheben? Die betroffenen Objekte werden wieder wie sonst geprüft, bewertet und gemeldet.',
      { confirmLabel: 'Aufheben' },
    );
    expect(h.endException).not.toHaveBeenCalled();
    await fireEvent.click(button('Aufheben'));
    await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1));
    expect(h.endException).toHaveBeenCalledWith(h.session, 'e1');
    expect(h.showStatus).toHaveBeenCalledWith('Ausnahme aufgehoben.');
    expect(h.reloadObjects).toHaveBeenCalledTimes(1);
    expect(h.loadMonitoring).toHaveBeenCalledTimes(1);
  });

  it('offers no end for a new exception', () => {
    open();
    expect(screen.queryByRole('button', { name: 'Aufheben' })).toBeNull();
  });

  it('mutes the server for me alone as a hub mute, without an exception', async () => {
    const { onClose } = open();
    await pick('Geltung', 'Server db1');
    await pick('Wirkung', 'nur für mich still');
    expect(choices('Dauer')).toEqual([{ label: 'bis', desc: '', checked: true }]);
    expect(screen.queryByLabelText('Grund')).toBeNull();
    expect(screen.queryByLabelText(CONDITION)).toBeNull();
    await type('Bis einschließlich', '2026-12-24T12:00');
    await fireEvent.click(button('Weiter'));
    expect(Object.keys(summary())).toEqual(['Wirkung', 'Geltung', 'Dauer']);
    await fireEvent.click(button('Anlegen'));
    await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1));
    expect(h.muteServer).toHaveBeenCalledWith('s1', new Date('2026-12-24T12:00').toISOString());
    expect(h.createException).not.toHaveBeenCalled();
    expect(h.showStatus).toHaveBeenCalledWith('Deine Benachrichtigungen zu db1 schweigen.');
  });

  it('stays open when the hub refuses the mute', async () => {
    h.muteServer.mockResolvedValue(false);
    const { onClose } = open();
    await pick('Geltung', 'Server db1');
    await pick('Wirkung', 'nur für mich still');
    await type('Bis einschließlich', '2026-12-24T12:00');
    await fireEvent.click(button('Weiter'));
    await fireEvent.click(button('Anlegen'));
    await waitFor(() => expect(h.muteServer).toHaveBeenCalledTimes(1));
    expect(onClose).not.toHaveBeenCalled();
    expect(h.showStatus).not.toHaveBeenCalled();
    expect(button('Anlegen').disabled).toBe(false);
  });

  it('takes a check type on every server, or with a tag only where the tag is', async () => {
    const { onClose } = open();
    await pick('Geltung', 'Alle Checks disk');
    await waitFor(() => expect(takesIn('Alle Checks disk')).toContain('betrifft 3 Objekte'));
    expect((screen.getByLabelText('Nur auf Servern mit Tag') as HTMLSelectElement).value).toBe(
      '\u0000',
    );
    expect(preview()).toBe('betrifft 3 Objekte, gilt sofort');
    await choose('Nur auf Servern mit Tag', 'db');
    expect(preview()).toBe('betrifft 2 Objekte, gilt sofort');
    await fireEvent.click(button('Weiter'));
    expect(summary()['Geltung']).toBe('Alle Checks disk, nur auf Servern mit Tag db');
    await fireEvent.click(button('Zurück'));
    await choose('Nur auf Servern mit Tag', '\u0000');
    expect(preview()).toBe('betrifft 3 Objekte, gilt sofort');
    await fireEvent.click(button('Weiter'));
    await fireEvent.click(button('Anlegen'));
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(h.createException).toHaveBeenCalledWith(
      h.session,
      expect.objectContaining({ scope_kind: 'check_type', scope_value: 'disk', tag: null }),
    );
  });

  it('takes a rule of the object by its key', async () => {
    open(VAR, { rules: RULES });
    await pick('Geltung', 'Eine Regel dieses Objekts');
    expect((screen.getByLabelText('Regel') as HTMLSelectElement).value).toBe('used_pct.warning');
    await fireEvent.click(button('Weiter'));
    expect(summary()['Geltung']).toBe('Eine Regel dieses Objekts: used_pct ≥ 85');
    await fireEvent.click(button('Anlegen'));
    await waitFor(() =>
      expect(h.createException).toHaveBeenCalledWith(
        h.session,
        expect.objectContaining({
          scope_kind: 'rule',
          scope_value: 'c-mount',
          rule_key: 'used_pct.warning',
          effect: 'no_rating',
          object_pattern: null,
        }),
      ),
    );
  });

  it('hangs a condition on a present object of the same server', async () => {
    const { onClose } = open();
    await pick('Geltung', 'Check Platten');
    await fireEvent.click(screen.getByLabelText(CONDITION));
    const objects = screen.getByLabelText('Objekt') as HTMLSelectElement;
    // Not the object itself, not the gone cron.
    expect([...objects.options].map((o) => o.textContent)).toEqual([
      'Platten · /home',
      'Dienste · nginx',
    ]);
    expect(preview()).toBe('betrifft 2 Objekte, gilt sofort');
    await choose('Objekt', 'c-svc\u0000nginx');
    await choose('Feld', 'restarts');
    expect((screen.getByLabelText('meldet') as HTMLInputElement).value).toBe('3');
    expect(preview()).toBe('betrifft 2 Objekte, gilt sofort');
    await type('meldet', '4');
    expect(preview()).toBe('betrifft 2 Objekte, ruht jetzt: die Bedingung ist nicht erfüllt');
    await fireEvent.click(button('Weiter'));
    expect(summary()['Bedingung']).toBe('nur solange Dienste · nginx „Neustarts: 4“ meldet');
    await fireEvent.click(button('Anlegen'));
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(h.createException).toHaveBeenCalledWith(
      h.session,
      expect.objectContaining({
        condition: { check_id: 'c-svc', object_key: 'nginx', field: 'restarts', value: '4' },
      }),
    );
  });

  it("hangs a condition on an object of the anchor's server when the page shows another", async () => {
    // The list of hidden things opens the dialog with no object of the anchor's server on the
    // page: those come only with the objects of that server, after the form started.
    const anchor = obj({ checkId: 'c-mount-2', serverId: 's2', key: 'var', name: '/var' });
    const ntp = obj({
      checkId: 'c-svc',
      checkName: 'Dienste',
      serverId: 's2',
      key: 'ntp',
      kind: 'service',
      name: 'ntp',
      status: 'warning',
    });
    h.fetchObjects.mockResolvedValue([anchor, ntp]);
    open(anchor);
    await waitFor(() => expect(screen.getByLabelText(CONDITION)).toBeTruthy());
    await fireEvent.click(screen.getByLabelText(CONDITION));
    const objects = screen.getByLabelText('Objekt') as HTMLSelectElement;
    expect([...objects.options].map((o) => o.textContent)).toEqual(['Dienste · ntp']);
    expect(objects.value).toBe('c-svc\u0000ntp');
    expect((screen.getByLabelText('meldet') as HTMLSelectElement).value).toBe('warning');
    await fireEvent.click(button('Weiter'));
    await fireEvent.click(button('Anlegen'));
    await waitFor(() => expect(h.createException).toHaveBeenCalled());
    expect(h.createException).toHaveBeenCalledWith(
      h.session,
      expect.objectContaining({
        condition: { check_id: 'c-svc', object_key: 'ntp', field: 'status', value: 'warning' },
      }),
    );
  });

  it('speaks English with the English dictionary', () => {
    setLanguage('en');
    open();
    expect(screen.getByRole('dialog', { name: 'Create exception' })).toBeTruthy();
    expect(labels('Applies to')[0]).toBe('This object');
    expect(button('Next')).toBeTruthy();
  });
});

describe('ExceptionDialog dismiss (R-2066)', () => {
  it('closes unchanged at once; with a typed reason backdrop and Escape ask first', async () => {
    const { onClose } = open();
    const backdrop = document.querySelector('.modal-backdrop') as HTMLElement;
    await fireEvent.pointerDown(backdrop);
    await fireEvent.click(backdrop);
    await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1));
    expect(h.confirmDialog).not.toHaveBeenCalled();
    cleanup();

    h.confirmDialog.mockResolvedValue(false);
    const second = open();
    const reason = screen.getByPlaceholderText(tNow('monitoring.exceptions.reasonPlaceholder'));
    await fireEvent.input(reason, { target: { value: 'Wartung bis Freitag' } });
    const shownBackdrop = document.querySelector('.modal-backdrop') as HTMLElement;
    await fireEvent.pointerDown(shownBackdrop);
    await fireEvent.click(shownBackdrop);
    await fireEvent.keyDown(document, { key: 'Escape' });
    await waitFor(() => expect(h.confirmDialog).toHaveBeenCalledTimes(2));
    expect(second.onClose).not.toHaveBeenCalled();
  });
});

describe('a guest of a cluster', () => {
  const CLUSTER = 'Dieser Gast im ganzen Cluster pve-main';
  const HINT = 'Auf jedem Knoten, der ihn meldet, auch nach einem Umzug';
  function guest(over: Partial<MonitorObject> = {}): MonitorObject {
    return obj({
      checkId: 'c-pve-1',
      checkName: 'Proxmox',
      key: 'vm-101',
      kind: 'guest-backup',
      name: 'VM 101 (web)',
      pattern: '101',
      attributes: [{ key: 'cluster', value: 'pve-main' }],
      ...over,
    });
  }
  const GUEST = guest();
  const MOVED = guest({ checkId: 'c-pve-2', serverId: 's2' });
  const LAB = guest({
    checkId: 'c-pve-3',
    serverId: 's3',
    attributes: [{ key: 'cluster', value: 'pve-lab' }],
  });
  const ON_CLUSTER = exception({
    scopeKind: 'cluster',
    scopeValue: 'pve-main',
    serverId: null,
    objectKind: 'guest-backup',
    objectPattern: '101',
    effect: 'no_rating',
  });

  beforeEach(() => {
    h.stores.objects?.set({ objects: [GUEST] });
    h.fetchObjects.mockResolvedValue([GUEST, MOVED, LAB]);
  });

  it('starts from the whole cluster and saves the guest for it, without a reason', async () => {
    open(GUEST);
    expect(choices('Geltung').find((c) => c.checked)?.label).toBe(CLUSTER);
    expect(labels('Wirkung')).toEqual(['prüfen, nicht bewerten']);
    await waitFor(() => expect(takesIn(CLUSTER)).toBe(`${HINT} · betrifft 2 Objekte`));
    await fireEvent.click(button('Weiter'));
    // The servers, by name: a second cluster of the same name shows here.
    expect(summary()).toMatchObject({ Geltung: CLUSTER, Server: 'db1, web1' });
    await fireEvent.click(button('Anlegen'));
    await waitFor(() => expect(h.createException).toHaveBeenCalledOnce());
    expect(h.createException.mock.calls[0][1]).toMatchObject({
      scope_kind: 'cluster',
      scope_value: 'pve-main',
      object_kind: 'guest-backup',
      object_pattern: '101',
      effect: 'no_rating',
      reason: null,
    });
  });

  it('waits with the save until the servers are known, and says when they are not', async () => {
    const load = pending<MonitorObject[]>();
    h.fetchObjects.mockReturnValue(load.promise);
    open(GUEST);
    await fireEvent.click(button('Weiter'));
    expect(summary().Server).toBe('werden geladen …');
    expect(button('Anlegen').disabled).toBe(true);
    load.reject(new Error('offline'));
    await waitFor(() => expect(summary().Server).toMatch(/^unbekannt: /));
    expect(button('Anlegen').disabled).toBe(false);
  });

  it('says that the servers may be more when the read of the objects was cut short', async () => {
    const many = Array.from({ length: OBJECT_PAGE * OBJECT_PAGES_MAX - 2 }, () => LAB);
    h.fetchObjects.mockResolvedValue([GUEST, MOVED, ...many]);
    open(GUEST);
    await fireEvent.click(button('Weiter'));
    await waitFor(() =>
      expect(summary().Server).toBe(
        'db1, web1 und vielleicht weitere: Die Liste der Objekte ist unvollständig',
      ),
    );
  });

  it('starts from the object where the node has no cluster, and names no servers', async () => {
    open(guest({ attributes: [] }));
    expect(choices('Geltung').find((c) => c.checked)?.label).toBe('Dieses Objekt');
    expect(labels('Geltung').some((l) => l.includes('Cluster'))).toBe(false);
    await fireEvent.click(button('Weiter'));
    expect(summary()).not.toHaveProperty('Server');
  });

  it('keeps a cluster exception with its cluster, and no other scope becomes one', () => {
    // Opened from a guest of another cluster, it still names its own.
    open(LAB, { existing: ON_CLUSTER });
    expect(labels('Geltung')).toEqual([CLUSTER]);
    cleanup();
    open(GUEST, { existing: { ...ON_CLUSTER, scopeKind: 'object', scopeValue: 'c-pve-1' } });
    expect(labels('Geltung')).toContain('Dieses Objekt');
    expect(labels('Geltung')).not.toContain(CLUSTER);
  });
});

it('names the maintenance window for a pause, on a new exception only', () => {
  open();
  expect(screen.getByText(/Dafür gibt es das Wartungsfenster/)).toBeTruthy();
  cleanup();
  open(VAR, { existing: exception({}) });
  expect(screen.queryByText(/Dafür gibt es das Wartungsfenster/)).toBeNull();
});
