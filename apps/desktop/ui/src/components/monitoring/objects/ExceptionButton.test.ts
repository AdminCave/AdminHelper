// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// arch-monitoring-neu-p2c T3 (R-1538): the exception button of a row. Pins that only an admin
// has one, that it asks for an exception of its object, that ending asks first and names a scope
// wider than the row, that what a setting keeps out leads to the check or its template and ends
// nothing, and that a failure is told and reads the objects again.

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import type { Writable } from 'svelte/store';
import type { MonitorCheck, MonitorObject, MonitorObjectException } from '$lib/api/types';
import { setLanguage } from '$lib/i18n';
import { IpcError, SESSION_EXPIRED } from '$lib/utils/errors';

const h = vi.hoisted(() => ({
  endException: vi.fn(),
  reloadObjects: vi.fn(),
  loadMonitoring: vi.fn(),
  openCheckEditor: vi.fn(),
  setTab: vi.fn(),
  confirm: vi.fn(),
  status: vi.fn(),
  error: vi.fn(),
  session: { serverUrl: 'https://monitor.example.org', username: 'admin', isAdmin: true },
}));

vi.mock('$lib/api/monitoring', () => ({
  monitoringApi: { endException: h.endException },
}));
vi.mock('$lib/stores/session', () => ({ currentSession: () => h.session }));
vi.mock('$lib/stores/monitoring', async () => {
  const { writable } = await import('svelte/store');
  return {
    monitoring: writable({ checks: [] }),
    openCheckEditor: h.openCheckEditor,
    setTab: h.setTab,
    loadMonitoring: h.loadMonitoring,
  };
});
vi.mock('$lib/stores/monitorObjects', () => ({ reloadObjects: h.reloadObjects }));
vi.mock('$lib/stores/statusBar', () => ({ showStatus: h.status, reportError: h.error }));
vi.mock('../../ui/ConfirmDialog.svelte', () => ({ confirmDialog: h.confirm }));

import { monitoring } from '$lib/stores/monitoring';
import ExceptionButton from './ExceptionButton.svelte';

// The mock above is a writable; the button only reads it.
const store = monitoring as unknown as Writable<{ checks: MonitorCheck[] }>;

const OBJECT = {
  checkId: 'c-svc',
  checkName: 'Dienste',
  serverId: 's1',
  key: 'nginx',
  kind: 'service',
  name: 'nginx',
  status: 'warning',
  goneAt: null,
  exception: null,
  metrics: [],
  attributes: [],
  pattern: 'nginx',
} as unknown as MonitorObject;

function excepted(over: Partial<MonitorObjectException> = {}): MonitorObject {
  return {
    ...OBJECT,
    exception: {
      source: 'exception',
      effect: 'no_rating',
      setting: null,
      id: 'e1',
      scopeKind: 'object',
      reason: null,
      unstable: false,
      ...over,
    },
  };
}
const SETTING = excepted({
  source: 'setting',
  effect: 'skip',
  setting: 'ignore_services',
  id: null,
});

function check(over: Partial<MonitorCheck> = {}): MonitorCheck {
  return { id: 'c-svc', name: 'Dienste', serverId: 's1', ...over } as MonitorCheck;
}

const onAdd = vi.fn();
function show(object: MonitorObject): void {
  render(ExceptionButton, { object, onAdd });
}

beforeEach(() => {
  setLanguage('de');
  h.session.isAdmin = true;
  store.set({ checks: [check()] });
  h.endException.mockResolvedValue({});
  h.confirm.mockResolvedValue(true);
});
afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});

describe('ExceptionButton', () => {
  it('gives a reader no button, whatever holds the object', () => {
    h.session.isAdmin = false;
    for (const object of [OBJECT, excepted(), SETTING]) {
      show(object);
      expect(screen.queryByRole('button')).toBeNull();
      cleanup();
    }
  });

  it('asks for an exception of its object', async () => {
    show(OBJECT);
    await fireEvent.click(screen.getByRole('button', { name: 'Ausnahme hinzufügen: nginx' }));
    expect(onAdd).toHaveBeenCalledExactlyOnceWith(OBJECT);
    expect(h.endException).not.toHaveBeenCalled();
  });

  it('ends the exception of the object after a yes, and reads the objects again', async () => {
    show(excepted());
    const end = screen.getByRole('button', { name: 'Ausnahme aufheben: nginx' });
    h.confirm.mockResolvedValueOnce(false);
    await fireEvent.click(end);
    expect(h.confirm).toHaveBeenCalledWith(expect.stringMatching(/^Diese Ausnahme aufheben\?/), {
      confirmLabel: 'Aufheben',
    });
    expect(h.endException).not.toHaveBeenCalled();
    await fireEvent.click(end);
    await waitFor(() => expect(h.reloadObjects).toHaveBeenCalledOnce());
    expect(h.loadMonitoring).toHaveBeenCalledOnce();
    expect(h.endException).toHaveBeenCalledWith(h.session, 'e1');
    expect(h.status).toHaveBeenCalledWith('Ausnahme aufgehoben.');
  });

  it.each([
    ['cluster', 'diesen Gast im ganzen Cluster'],
    ['tag', 'alle Server mit einem Tag'],
    ['check', 'den ganzen Check'],
  ] as const)(
    'says before ending that a %s exception holds more than the row',
    async (scope, text) => {
      h.confirm.mockResolvedValue(false);
      show(excepted({ scopeKind: scope }));
      await fireEvent.click(screen.getByRole('button', { name: 'Ausnahme aufheben: nginx' }));
      expect(h.confirm.mock.calls[0][0]).toContain(`gilt für ${text}, nicht nur für „nginx“`);
    },
  );

  it('tells a failure, reads again and stays usable; an expired session is told elsewhere', async () => {
    h.endException.mockRejectedValueOnce(new Error('offline'));
    show(excepted());
    const end = screen.getByRole('button', { name: 'Ausnahme aufheben: nginx' });
    await fireEvent.click(end);
    await waitFor(() => expect(h.error).toHaveBeenCalledWith('offline'));
    // Someone else may have ended it: the row must not offer it again.
    expect(h.reloadObjects).toHaveBeenCalledOnce();
    expect(h.status).not.toHaveBeenCalled();
    await waitFor(() => expect((end as HTMLButtonElement).disabled).toBe(false));
    h.endException.mockRejectedValueOnce(new IpcError('expired', SESSION_EXPIRED));
    await fireEvent.click(end);
    await waitFor(() => expect(h.endException).toHaveBeenCalledTimes(2));
    await waitFor(() => expect((end as HTMLButtonElement).disabled).toBe(false));
    expect(h.error).toHaveBeenCalledOnce();
    expect(h.reloadObjects).toHaveBeenCalledOnce();
  });

  it('leads from a setting of the check to the check, and ends nothing', async () => {
    const own = check({ templateId: 't1', overriddenFields: ['config'] });
    for (const c of [check(), own]) {
      store.set({ checks: [c] });
      show(SETTING);
      const button = screen.getByRole('button', { name: 'Im Check ausgenommen' });
      expect(button.title).toContain('„ignore_services“ des Checks Dienste nimmt „nginx“ aus');
      await fireEvent.click(button);
      expect(h.openCheckEditor).toHaveBeenLastCalledWith(c, 's1');
      cleanup();
    }
    expect(h.setTab).not.toHaveBeenCalled();
    expect(h.confirm).not.toHaveBeenCalled();
  });

  it('leads from a setting of the template to the templates', async () => {
    const templated = check({ templateId: 't1', overriddenFields: ['interval'] });
    store.set({ checks: [templated] });
    show(SETTING);
    const button = screen.getByRole('button', { name: 'In der Vorlage ausgenommen' });
    expect(button.title).toContain('der Vorlage von Dienste nimmt „nginx“ aus');
    await fireEvent.click(button);
    expect(h.setTab).toHaveBeenCalledWith('templates');
    expect(h.openCheckEditor).not.toHaveBeenCalled();
  });

  it('shows no way to a check the page does not know', () => {
    store.set({ checks: [] });
    show(SETTING);
    expect(screen.queryByRole('button')).toBeNull();
  });
});
