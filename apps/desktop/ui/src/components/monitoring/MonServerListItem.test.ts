// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// R-2084: one server in the overview's list: name, number of checks, a pill per state that
// occurs, the maintenance badge and the pick.

import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, cleanup, fireEvent } from '@testing-library/svelte';
import { tick } from 'svelte';
import type { Writable } from 'svelte/store';
import type { ServerGroupSummary } from '$lib/models/monitoring';

vi.mock('$lib/stores/monitoring', async () => {
  const { writable } = await import('svelte/store');
  return { maintenanceActive: writable({ global: false, servers: new Set<string>() }) };
});

import { maintenanceActive } from '$lib/stores/monitoring';
import { setLanguage } from '$lib/i18n';
import MonServerListItem from './MonServerListItem.svelte';

const maint = maintenanceActive as unknown as Writable<{ global: boolean; servers: Set<string> }>;

function group(over: Partial<ServerGroupSummary['summary']> = {}): ServerGroupSummary {
  return {
    key: 'k1',
    serverId: 's1',
    serverName: 'web-01',
    checks: [],
    summary: { total: 5, ok: 3, warning: 0, critical: 0, unknown: 0, pending: 0, info: 0, ...over },
    worst: 'ok',
  } as unknown as ServerGroupSummary;
}

setLanguage('de');
afterEach(() => {
  cleanup();
  maint.set({ global: false, servers: new Set() });
});

describe('MonServerListItem', () => {
  it('shows the name and the number of checks', () => {
    const { container } = render(MonServerListItem, {
      group: group(),
      selected: false,
      onSelect: vi.fn(),
    });
    expect(container.querySelector('.mon-srv-name')?.textContent).toContain('web-01');
    expect(container.querySelector('.mon-srv-count')?.textContent).toBe('5 Checks');
  });

  it('shows a pill only for each state that occurs, unknown and pending together', () => {
    const { container } = render(MonServerListItem, {
      group: group({ ok: 1, warning: 2, critical: 0, unknown: 1, pending: 2 }),
      selected: false,
      onSelect: vi.fn(),
    });
    const pills = [...container.querySelectorAll('.mon-srv-pills > *')].map((p) =>
      p.textContent?.trim(),
    );
    expect(pills).toEqual(['2', '1', '3']);
  });

  it('marks the selected server and hands its key to onSelect on click', async () => {
    const onSelect = vi.fn();
    const { container, rerender } = render(MonServerListItem, {
      group: group(),
      selected: false,
      onSelect,
    });
    const button = container.querySelector('button')!;
    expect(button.getAttribute('aria-current')).toBeNull();
    await fireEvent.click(button);
    expect(onSelect).toHaveBeenCalledWith('k1');
    await rerender({ group: group(), selected: true, onSelect });
    expect(button.getAttribute('aria-current')).toBe('true');
    expect(button.classList.contains('selected')).toBe(true);
  });

  it('shows the maintenance badge for a server in maintenance and for a global one', async () => {
    const { container } = render(MonServerListItem, {
      group: group(),
      selected: false,
      onSelect: vi.fn(),
    });
    expect(container.querySelector('.maint-badge')).toBeNull();
    maint.set({ global: false, servers: new Set(['s1']) });
    await tick();
    expect(container.querySelector('.maint-badge')?.textContent).toBe('Wartung');
    maint.set({ global: false, servers: new Set(['other']) });
    await tick();
    expect(container.querySelector('.maint-badge')).toBeNull();
    maint.set({ global: true, servers: new Set() });
    await tick();
    expect(container.querySelector('.maint-badge')).not.toBeNull();
  });
});
