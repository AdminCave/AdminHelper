// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// arch-monitoring-neu-p2 T9 (R-1560): the bar of a group's objects by state. Pins the order
// (worst first, hidden last), that only states with objects take a segment, their share, and
// what a screen reader hears.

import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { cleanup, render } from '@testing-library/svelte';
import { setLanguage } from '$lib/i18n';
import type { StatusCounts } from '$lib/models/monitorObjects';
import StatusBar from './StatusBar.svelte';

beforeEach(() => setLanguage('de'));
afterEach(cleanup);

function counts(over: Partial<StatusCounts>): StatusCounts {
  return {
    critical: 0,
    warning: 0,
    unknown: 0,
    info: 0,
    not_collected: 0,
    ok: 0,
    ...over,
  };
}

describe('StatusBar', () => {
  it('lays the states with objects worst first, the hidden ones last', () => {
    const { container } = render(StatusBar, {
      counts: counts({ ok: 40, warning: 2, critical: 1, not_collected: 3 }),
      hidden: 4,
    });
    const segs = [...container.querySelectorAll<HTMLElement>('.seg')];
    expect(segs.map((s) => s.dataset.st)).toEqual([
      'critical',
      'warning',
      'not_collected',
      'ok',
      'hidden',
    ]);
    expect(segs.map((s) => s.style.flexGrow)).toEqual(['1', '2', '3', '40', '4']);
    expect(segs[1].title).toBe('2 Warnung');
    expect(segs[4].title).toBe('4 ausgeblendet');
  });

  it('reads as one image with every count in its label', () => {
    const { getByRole } = render(StatusBar, {
      counts: counts({ ok: 5, critical: 1 }),
      hidden: 2,
    });
    expect(getByRole('img').getAttribute('aria-label')).toBe('1 Kritisch, 5 OK, 2 ausgeblendet');
  });

  it('takes a given label and height', () => {
    const { getByRole } = render(StatusBar, {
      counts: counts({ ok: 1 }),
      label: 'Platten',
      height: 20,
    });
    const bar = getByRole('img');
    expect(bar.getAttribute('aria-label')).toBe('Platten');
    expect(bar.style.height).toBe('20px');
    expect(bar.classList.contains('tall')).toBe(true);
  });

  it('is empty without objects', () => {
    const { container } = render(StatusBar, { counts: counts({}) });
    expect(container.querySelectorAll('.seg')).toHaveLength(0);
  });
});
