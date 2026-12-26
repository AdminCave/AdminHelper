// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// arch-monitoring-neu-p2 T9 (R-1560): one object in a list, with the real dictionaries. Pins the
// state with its stripe hook, name, reason and "seit", the first metric with its threshold
// context, the exception mark (hidden or not), and that the row is one button in the tab order
// that opens the drawer with the object's key.

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render } from '@testing-library/svelte';
import { setLanguage } from '$lib/i18n';
import type { MonitorObject, MonitorObjectException, MonitorObjectMetric } from '$lib/api/types';
import { objectId } from '$lib/models/monitorObjects';
import ObjectRow from './ObjectRow.svelte';

const NOW = new Date('2026-11-30T12:00:00Z');

beforeEach(() => setLanguage('de'));
afterEach(cleanup);

function used(over: Partial<MonitorObjectMetric> = {}): MonitorObjectMetric {
  return {
    key: 'used',
    value: 91,
    unit: '%',
    warn: 80,
    crit: 90,
    below: null,
    status: 'critical',
    ...over,
  };
}

function obj(over: Partial<MonitorObject> = {}): MonitorObject {
  return {
    checkId: 'c1',
    checkName: 'Agent',
    serverId: 's1',
    key: 'mount:/var',
    kind: 'mount',
    name: '/var',
    status: 'warning',
    reason: 'Fast voll',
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

function exc(
  effect: MonitorObjectException['effect'],
  over: Partial<MonitorObjectException> = {},
): MonitorObjectException {
  return {
    source: 'exception',
    effect,
    setting: null,
    id: 'e1',
    scopeKind: 'object',
    reason: null,
    unstable: false,
    ...over,
  };
}

function row(o: MonitorObject, props: Record<string, unknown> = {}) {
  const r = render(ObjectRow, { object: o, now: NOW, ...props });
  const button = r.container.querySelector<HTMLButtonElement>('button.row');
  if (!button) throw new Error('no row');
  return { ...r, button };
}

describe('ObjectRow', () => {
  it('shows state, name, reason and since when', () => {
    const { button } = row(obj());
    expect(button.dataset.status).toBe('warning');
    expect(button.dataset.key).toBe('mount:/var');
    expect(button.querySelector('.badge')?.classList.contains('badge-warning')).toBe(true);
    expect(button.querySelector('.badge')?.textContent).toContain('Warnung');
    expect(button.querySelector('.name')?.textContent).toBe('/var');
    expect(button.querySelector('.reason')?.textContent).toBe('Fast voll');
    expect(button.querySelector('.since')?.textContent).toBe('seit 2 h');
  });

  it('adds when it turned bad if that came before the last change', () => {
    const { button } = row(obj({ badSince: '2026-11-27T12:00:00Z' }));
    expect(button.querySelector('.since')?.textContent).toBe('seit 2 h · nicht ok seit 3 Tagen');
  });

  it('shows the first metric with its bar and threshold context, only the first', () => {
    const { button } = row(
      obj({ metrics: [used(), used({ key: 'inodes', value: 12, status: 'ok' })] }),
    );
    const metrics = button.querySelectorAll('.metric');
    expect(metrics).toHaveLength(1);
    const m = metrics[0];
    expect(m.querySelector('.m-label')?.textContent).toBe('Belegt');
    expect(m.querySelector('.m-value')?.textContent?.trim()).toBe('91 %');
    expect(m.querySelector('.m-threshold')?.textContent).toBe('(Warnung ab 80, kritisch ab 90)');
    expect(m.querySelector('.meter')).not.toBeNull();
    expect(button.textContent).not.toContain('Inodes');
  });

  it('shows the metric that made the object bad before the first one', () => {
    const { button } = row(
      obj({
        metrics: [used({ status: 'ok' }), used({ key: 'inodes', value: 97, status: 'critical' })],
      }),
    );
    const metrics = button.querySelectorAll<HTMLElement>('.metric');
    expect(metrics).toHaveLength(1);
    expect(metrics[0].dataset.metric).toBe('inodes');
    expect(metrics[0].querySelector('.m-value')?.textContent?.trim()).toBe('97 %');
  });

  it('shows a lower bound as such, and a word without bar or brackets', () => {
    const below = row(
      obj({
        metrics: [used({ key: 'free', value: 8, unit: 'GB', warn: 20, crit: 10, below: true })],
      }),
    ).button;
    expect(below.querySelector('.m-threshold')?.textContent).toBe(
      '(Warnung unter 20, kritisch unter 10)',
    );
    expect(below.querySelector<HTMLElement>('.meter')?.dataset.below).toBe('true');
    cleanup();
    const word = row(
      obj({
        kind: 'reboot',
        metrics: [used({ key: 'required', value: 'yes', unit: null, warn: null, crit: null })],
      }),
    ).button;
    expect(word.querySelector('.m-value')?.textContent?.trim()).toBe('ja');
    expect(word.querySelector('.m-threshold')).toBeNull();
    expect(word.querySelector('.meter')).toBeNull();
  });

  it('has no metric line without values', () => {
    expect(row(obj()).button.querySelector('.metric')).toBeNull();
  });

  it('dims an object an exception hides and names the exception', () => {
    const { button } = row(obj({ exception: exc('no_rating', { reason: 'Wartung' }) }));
    expect(button.dataset.status).toBe('hidden');
    expect(button.classList.contains('is-hidden')).toBe(true);
    expect(button.querySelector('.badge')?.textContent).toContain('Ausgeblendet');
    expect(button.querySelector('.exception')?.textContent).toBe(
      'Ausnahme: prüfen, nicht bewerten · Wartung',
    );
  });

  it('keeps the state of an object that is only not notified, with its mark', () => {
    const { button } = row(obj({ exception: exc('no_notify') }));
    expect(button.dataset.status).toBe('warning');
    expect(button.classList.contains('is-hidden')).toBe(false);
    expect(button.querySelector('.exception')?.textContent).toBe(
      'Ausnahme: bewerten, nicht melden',
    );
  });

  it('names a setting of the check as such', () => {
    const setting = exc('skip', {
      source: 'setting',
      id: null,
      scopeKind: null,
      setting: 'exclude',
    });
    const { button } = row(obj({ status: 'not_collected', exception: setting }));
    expect(button.querySelector('.exception')?.textContent).toBe(
      'Einstellung des Checks: nicht prüfen',
    );
  });

  it('shows a status it does not know like the one it ranks as, with its own word', () => {
    const { button } = row(obj({ status: 'exploded' as MonitorObject['status'] }));
    expect(button.dataset.status).toBe('critical');
    expect(button.querySelector('.badge')?.classList.contains('badge-danger')).toBe(true);
    expect(button.querySelector('.badge')?.textContent).toContain('exploded');
  });

  it('speaks English with the English dictionary', () => {
    setLanguage('en');
    const { button } = row(
      obj({ metrics: [used()], exception: exc('no_notify', { reason: 'Maintenance' }) }),
    );
    expect(button.querySelector('.badge')?.textContent).toContain('Warning');
    expect(button.querySelector('.since')?.textContent).toBe('for 2 h');
    expect(button.querySelector('.m-threshold')?.textContent).toBe(
      '(warning from 80, critical from 90)',
    );
    expect(button.querySelector('.exception')?.textContent).toBe(
      'Exception: rated, not notified · Maintenance',
    );
  });

  describe('keyboard', () => {
    it('is one button in the tab order that announces the drawer', () => {
      const { button, container } = row(obj({ metrics: [used()] }));
      expect(container.querySelectorAll('button, [tabindex]')).toHaveLength(1);
      expect(button.type).toBe('button');
      expect(button.tabIndex).toBe(0);
      expect(button.getAttribute('aria-haspopup')).toBe('dialog');
      button.focus();
      expect(document.activeElement).toBe(button);
    });

    it('opens with its check and its key: two checks of one kind stay apart', async () => {
      const onOpen = vi.fn();
      const other = obj({ checkId: 'c2' });
      await fireEvent.click(row(obj(), { onOpen }).button);
      await fireEvent.click(row(other, { onOpen }).button);
      expect(onOpen.mock.calls).toEqual([[objectId(obj())], [objectId(other)]]);
      expect(objectId(other)).not.toBe(objectId(obj()));
    });

    it('marks the open one', () => {
      expect(row(obj(), { selected: true }).button.classList.contains('selected')).toBe(true);
    });
  });
});
