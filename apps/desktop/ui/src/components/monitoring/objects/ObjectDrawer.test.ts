// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// arch-monitoring-neu-p2 T11 (R-1560): the drawer of one object, read only. Pins every
// section (identity, metrics with their thresholds, attributes, history, rules, exception, raw
// data), the rules of a module check in words with where they come from against the thresholds
// of a built-in check, a loading and an error state per section, that Escape and the close
// button close it, and that it offers no button that writes.

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { setLanguage } from '$lib/i18n';
import type {
  MonitorCheckRules,
  MonitorObject,
  MonitorObjectException,
  MonitorObjectHistoryEvent,
} from '$lib/api/types';
import { formatCheckTime } from '$lib/models/monitoring';
import { IpcError, SESSION_EXPIRED } from '$lib/utils/errors';
import ObjectDrawer from './ObjectDrawer.svelte';

const api = vi.hoisted(() => ({
  history: vi.fn(),
  rules: vi.fn(),
  session: { serverUrl: 'https://monitor.example.org', username: 'admin', isAdmin: true },
}));

vi.mock('$lib/api/monitoring', () => ({
  // Only the two reads: a call of anything else would throw.
  monitoringApi: { fetchObjectHistory: api.history, fetchCheckRules: api.rules },
}));
vi.mock('$lib/stores/session', () => ({ currentSession: () => api.session }));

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

beforeEach(() => {
  setLanguage('de');
  api.history.mockReset();
  api.rules.mockReset();
  api.history.mockResolvedValue(HISTORY);
  api.rules.mockResolvedValue(RULES);
});
afterEach(cleanup);

describe('ObjectDrawer', () => {
  it('is a dialog named by the object, says what it is and takes the focus', () => {
    show();
    const dialog = screen.getByRole('dialog', { name: 'CPU-Temperatur' });
    expect(document.activeElement).toBe(dialog);
    expect(dialog.querySelector('.badge')?.textContent?.trim()).toBe('Warnung');
    expect(dialog.querySelector('.identity')?.textContent).toBe('Sensor · Sensoren');
    expect(dialog.querySelector('.reason')?.textContent?.replace(/\s+/g, ' ').trim()).toBe(
      'Temperatur 58 über 55 seit 2 h · nicht ok seit 3 Tagen',
    );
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
    expect(text(rows[0])).toEqual(['temp > 55, zurück bei 50', 'Warnung', 'Katalog']);
    // The admin raised the limit: the drawer says the value the check rates with.
    expect(text(rows[1])).toEqual(['temp > 65', 'Kritisch', 'geändert']);
    // A new level keeps the rule's key.
    expect(text(rows[2])).toEqual(['state ist eines von failed, dead', 'Warnung', 'geändert']);
    expect(text(rows[3])).toEqual(['age älter als 600 s', 'Warnung', 'abgeschaltet']);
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

  it('offers no button that changes anything', async () => {
    show({}, true);
    await waitFor(() => expect(section('Regeln').querySelectorAll('tr')).toHaveLength(4));
    await waitFor(() =>
      expect(section('Verlauf (30 Tage)').querySelectorAll('li')).toHaveLength(2),
    );
    const dialog = screen.getByRole('dialog');
    expect(
      within(dialog)
        .getAllByRole('button')
        .map((b) => b.getAttribute('aria-label')),
    ).toEqual(['Schließen']);
    expect(dialog.querySelectorAll('input, select, textarea, [contenteditable]')).toHaveLength(0);
  });

  it('speaks English with the English dictionary', async () => {
    setLanguage('en');
    show({}, true);
    const rules = section('Rules');
    await waitFor(() => expect(rules.querySelectorAll('tr')).toHaveLength(4));
    expect(rules.querySelector('tr td')?.textContent).toBe('temp > 55, clears at 50');
    expect(rules.querySelectorAll('tr')[3].textContent).toContain('switched off');
    expect(section('History (30 days)')).toBeTruthy();
    expect(section('Raw data').textContent).toContain('Last checked');
  });
});
