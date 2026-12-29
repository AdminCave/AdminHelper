// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// arch-monitoring-neu-p2c T10 (R-1886): what an admin does with the check of an object, in its
// drawer. Takes over what the line of the old view was tested for: "Jetzt prüfen" only where the
// service would run the check, a double click that switches it once (R-2078), the fields that
// differ from the template and the way back to it, the editor. New here: the credentials of a
// module check from the drawer. The question comes from the app's own dialog, rendered beside
// the actions as in App's layer; the check comes from the real store, so a change that did not
// reach it shows.

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const h = vi.hoisted(() => ({
  session: { username: 'admin', serverUrl: 'https://srv.example' },
  resetCheck: vi.fn(),
  toggleCheck: vi.fn(),
  runCheck: vi.fn(),
  removeCheck: vi.fn(),
  fetchStatus: vi.fn(),
  reloadObjects: vi.fn(),
}));

vi.mock('$lib/stores/session', async () => {
  const { readable } = await import('svelte/store');
  return {
    currentSession: () => h.session,
    sessionStore: readable({ session: h.session, settings: {}, ready: true }),
  };
});
// Only the calls under test; anything else the actions reached for would fail loudly.
vi.mock('$lib/api/monitoring', () => ({
  monitoringApi: {
    resetCheck: h.resetCheck,
    toggleCheck: h.toggleCheck,
    runCheck: h.runCheck,
    removeCheck: h.removeCheck,
    fetchStatus: h.fetchStatus,
  },
}));
vi.mock('$lib/stores/monitorObjects', () => ({ reloadObjects: h.reloadObjects }));

import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { SvelteMap } from 'svelte/reactivity';
import { get } from 'svelte/store';
import type { MonitorCheck } from '$lib/api/types';
import { setLanguage } from '$lib/i18n';
import {
  checkEditor,
  closeCheckEditor,
  loadMonitoring,
  monitoringChecks,
  openCheckEditor,
} from '$lib/stores/monitoring';
import { clearStatus, status } from '$lib/stores/statusBar';
import ConfirmDialog from '../../ui/ConfirmDialog.svelte';
import CheckActions from './CheckActions.svelte';

const RESET = 'Auf Template zurücksetzen';
const CREDENTIAL = 'Zugangsdaten hinterlegen';

function check(over: Partial<MonitorCheck> = {}): MonitorCheck {
  return {
    id: 'chk-1',
    serverId: 'srv-1',
    name: 'Ping',
    checkType: 'ping',
    interval: '1m',
    severity: 'warning',
    enabled: true,
    config: {},
    state: { status: 'ok' },
    ...over,
  } as MonitorCheck;
}

const changed = (over: Partial<MonitorCheck> = {}): MonitorCheck =>
  check({
    templateId: 'tpl-1',
    templateDefId: 'ping',
    overriddenFields: ['interval', 'check_type'],
    ...over,
  });

let stopFeed: (() => void) | null = null;

setLanguage('de');
beforeEach(() => {
  h.resetCheck.mockReset();
  h.toggleCheck.mockReset();
  h.runCheck.mockReset().mockResolvedValue(undefined);
  h.removeCheck.mockReset();
  h.fetchStatus.mockReset();
  h.reloadObjects.mockReset();
});
afterEach(() => {
  cleanup();
  stopFeed?.();
  stopFeed = null;
  closeCheckEditor();
  clearStatus();
});

function show(c: MonitorCheck) {
  const onCredential = vi.fn();
  const onDeleted = vi.fn();
  render(CheckActions, { props: { check: c, serverId: 'srv-page', onCredential, onDeleted } });
  return { onCredential, onDeleted };
}

// The actions with their check from the store, and the dialog layer beside them. The check
// changes through a signal of its own, the way the drawer hands it down.
async function showFromStore(initial: MonitorCheck): Promise<void> {
  h.fetchStatus.mockResolvedValue([initial]);
  await loadMonitoring();
  const row = new SvelteMap<string, MonitorCheck>();
  stopFeed = monitoringChecks.subscribe((list) => {
    const found = list.find((c) => c.id === initial.id);
    if (found) row.set('check', found);
  });
  render(CheckActions, {
    props: {
      get check(): MonitorCheck {
        return row.get('check')!;
      },
      serverId: 'srv-page',
      onCredential: vi.fn(),
      onDeleted: vi.fn(),
    },
  });
  render(ConfirmDialog);
}

const button = (name: string) => screen.getByRole<HTMLButtonElement>('button', { name });
const hint = () => screen.queryByText(/^Weicht vom Template ab/)?.textContent;

async function ask(): Promise<HTMLElement> {
  await fireEvent.click(button(RESET));
  return screen.findByRole('dialog');
}

describe('run and edit', () => {
  it.each(['ping', 'agent_ping'])('runs a %s check, which the scheduler rates', async (type) => {
    show(check({ checkType: type as MonitorCheck['checkType'] }));
    expect(button('Jetzt prüfen').disabled).toBe(false);
    await fireEvent.click(button('Jetzt prüfen'));
    expect(h.runCheck).toHaveBeenCalledExactlyOnceWith(h.session, 'chk-1');
  });

  it.each([
    ['a push-evaluated check', { checkType: 'smart_health' as const }, /Agent-Push/],
    ['a check that is switched off', { enabled: false }, /^Check ist deaktiviert$/],
  ])('does not run %s and says why', (_name, over, why) => {
    show(check(over));
    expect(button('Jetzt prüfen').disabled).toBe(true);
    expect(button('Jetzt prüfen').title).toMatch(why);
  });

  it('opens the editor with the check', async () => {
    const target = check();
    show(target);
    await fireEvent.click(button('Bearbeiten'));
    expect(get(checkEditor)).toEqual({ open: true, target, serverId: 'srv-1' });
  });

  it('opens it on the server of the page for a check that names none', async () => {
    show(check({ serverId: null }));
    await fireEvent.click(button('Bearbeiten'));
    expect(get(checkEditor).serverId).toBe('srv-page');
  });

  it('prepares a new check without a target, and closing resets', () => {
    openCheckEditor(null, 'srv-9');
    expect(get(checkEditor)).toEqual({ open: true, target: null, serverId: 'srv-9' });
    closeCheckEditor();
    expect(get(checkEditor)).toEqual({ open: false, target: null, serverId: '' });
  });
});

describe('switching the check off and on', () => {
  it('calls /toggle once on a double click while the answer is pending (R-2078)', async () => {
    let answer = (): void => {};
    h.toggleCheck.mockReturnValue(new Promise<void>((resolve) => (answer = resolve)));
    await showFromStore(check());
    const off = button('Deaktivieren');
    // Both clicks before the page can lock the button.
    off.click();
    off.click();
    await waitFor(() => expect(off.disabled).toBe(true));
    expect(h.toggleCheck).toHaveBeenCalledExactlyOnceWith(h.session, 'chk-1');
    expect(h.reloadObjects).not.toHaveBeenCalled();

    h.fetchStatus.mockResolvedValue([check({ enabled: false })]);
    answer();
    await waitFor(() => expect(button('Aktivieren').disabled).toBe(false));
    expect(h.reloadObjects).toHaveBeenCalledTimes(1);
  });

  it('shows a failure in the status bar and can be tried again', async () => {
    h.toggleCheck.mockRejectedValue(new Error('HTTP 500'));
    await showFromStore(check());
    await fireEvent.click(button('Deaktivieren'));
    await waitFor(() => expect(get(status)).toMatchObject({ isError: true, text: 'HTTP 500' }));
    await waitFor(() => expect(button('Deaktivieren').disabled).toBe(false));
  });
});

describe('a check an exception stopped', () => {
  it('offers no switch and says what holds it, also where it cannot run', () => {
    const stoppedBy = 'Eine Ausnahme für den ganzen Server hält den Check an.';
    render(CheckActions, {
      props: {
        check: check({ enabled: false }),
        serverId: 'srv-1',
        stoppedBy,
        onCredential: vi.fn(),
        onDeleted: vi.fn(),
      },
    });
    expect(screen.queryByRole('button', { name: /ktivieren$/ })).toBeNull();
    expect(screen.getByText(stoppedBy)).toBeTruthy();
    expect(button('Jetzt prüfen').disabled).toBe(true);
    expect(button('Jetzt prüfen').title).toBe(stoppedBy);
  });

  it('keeps the switch of one that was switched off', () => {
    show(check({ enabled: false }));
    expect(button('Aktivieren').disabled).toBe(false);
  });
});

describe('what differs from the template', () => {
  it.each([
    [['interval', 'check_type'], 'Weicht vom Template ab: Intervall, Typ'],
    // A field this version does not know, by its raw name.
    [['severity', 'retry_after'], 'Weicht vom Template ab: Schweregrad, retry_after'],
    [
      ['consecutive_fails', 'consecutive_oks'],
      'Weicht vom Template ab: Fehlversuche bis Alarm, OKs bis Entwarnung',
    ],
  ])('names %j', (overriddenFields, text) => {
    show(changed({ overriddenFields }));
    expect(hint()).toBe(text);
    expect(button(RESET)).toBeTruthy();
  });

  it.each([
    ['an unchanged template check', { overriddenFields: [] }],
    ['a template check from a server without the field', { overriddenFields: undefined }],
    ['a check of its own', { templateId: null, templateDefId: null }],
  ])('offers neither hint nor reset on %s', (_name, over: Partial<MonitorCheck>) => {
    show(changed(over));
    expect(hint()).toBeUndefined();
    expect(screen.queryByRole('button', { name: RESET })).toBeNull();
  });

  it('asks first, resets once on confirm, and shows the answer', async () => {
    const answer = changed({ interval: '5m', overriddenFields: [] });
    h.resetCheck.mockResolvedValue(answer);
    await showFromStore(changed());

    const dialog = await ask();
    expect(dialog.textContent).toContain('Intervall, Typ');
    expect(h.resetCheck).not.toHaveBeenCalled();
    await fireEvent.click(within(dialog).getByRole('button', { name: RESET }));

    await waitFor(() => expect(hint()).toBeUndefined());
    expect(h.resetCheck).toHaveBeenCalledExactlyOnceWith(h.session, 'chk-1');
    expect(get(monitoringChecks)).toEqual([answer]);
    expect(screen.queryByRole('button', { name: RESET })).toBeNull();
    await waitFor(() => expect(h.reloadObjects).toHaveBeenCalledTimes(1));
  });

  it('resets nothing when the admin says no', async () => {
    await showFromStore(changed());
    const dialog = await ask();
    await fireEvent.click(within(dialog).getByRole('button', { name: 'Abbrechen' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(h.resetCheck).not.toHaveBeenCalled();
    expect(hint()).toBeDefined();
  });

  it('shows a failed reset in the status bar and keeps the hint', async () => {
    h.resetCheck.mockRejectedValue(new Error('Check was not created by a template'));
    await showFromStore(changed());
    const dialog = await ask();
    await fireEvent.click(within(dialog).getByRole('button', { name: RESET }));
    await waitFor(() =>
      expect(get(status)).toMatchObject({
        isError: true,
        text: 'Check was not created by a template',
      }),
    );
    expect(h.resetCheck).toHaveBeenCalledTimes(1);
    expect(hint()).toBeDefined();
  });
});

describe('the credentials of a module check', () => {
  const probe = (status: string, ref: unknown = 'opnsense/fw-1'): MonitorCheck =>
    check({
      checkType: 'probe',
      config: { credential: { ref } },
      // The rating of the check says nothing on why: the sensor's own status does.
      state: { status: 'unknown', details: { status, problems: [] } } as MonitorCheck['state'],
    });

  it.each(['no_credential', 'denied'])('offers to store them on %s', async (reason) => {
    const { onCredential } = show(probe(reason));
    await fireEvent.click(button(CREDENTIAL));
    expect(onCredential).toHaveBeenCalledExactlyOnceWith('opnsense/fw-1');
  });

  it.each([
    ['a sensor that delivers', probe('ok')],
    ['a sensor that failed for another reason', probe('timeout')],
    ['a ref the agent would not take', probe('denied', 'fw; reboot')],
    ['a check without credentials', check({ state: { status: 'critical' } as never })],
  ])('offers nothing for %s', (_name, c) => {
    show(c);
    expect(screen.queryByRole('button', { name: CREDENTIAL })).toBeNull();
  });
});
