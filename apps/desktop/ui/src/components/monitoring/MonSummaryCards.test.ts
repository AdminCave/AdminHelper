// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// R-2084: the five cards count the checks the filter lets through: enabled ones only, by state.

import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, cleanup } from '@testing-library/svelte';
import { tick } from 'svelte';
import type { Writable } from 'svelte/store';

vi.mock('$lib/stores/monitoring', async () => {
  const { writable } = await import('svelte/store');
  return { monitoringChecks: writable([]) };
});

import { monitoringChecks } from '$lib/stores/monitoring';
import { setLanguage } from '$lib/i18n';
import MonSummaryCards from './MonSummaryCards.svelte';

const checks = monitoringChecks as unknown as Writable<unknown[]>;
const check = (status: string, enabled = true) => ({ enabled, state: { status } });

const values = (c: HTMLElement) =>
  [...c.querySelectorAll('.mon-summary-card')].map((card) => ({
    label: card.querySelector('.mon-summary-label')?.textContent,
    value: card.querySelector('.mon-summary-value')?.textContent,
  }));

setLanguage('de');
afterEach(() => {
  cleanup();
  checks.set([]);
});

describe('MonSummaryCards', () => {
  it('shows zero everywhere without checks', () => {
    const { container } = render(MonSummaryCards);
    expect(values(container).map((v) => v.value)).toEqual(['0', '0', '0', '0', '0']);
  });

  it('counts the shown checks by state and leaves switched-off ones out', async () => {
    const { container } = render(MonSummaryCards);
    checks.set([
      check('ok'),
      check('ok'),
      check('warning'),
      check('warning'),
      check('critical'),
      check('critical', false),
      check('info'),
      check('pending'),
    ]);
    await tick();
    expect(values(container)).toEqual([
      { label: 'Gesamt', value: '7' },
      { label: 'OK', value: '2' },
      { label: 'Hinweis', value: '1' },
      { label: 'Warnung', value: '2' },
      { label: 'Kritisch', value: '1' },
    ]);
  });
});
