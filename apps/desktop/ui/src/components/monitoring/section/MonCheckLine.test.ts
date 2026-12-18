// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// R-0439: the action buttons ran their action on keydown Enter AND on the click
// the browser makes of Enter on a <button>, so Enter fired twice and the toggle
// undid itself. jsdom makes no click of a keydown, so the pin is: a keydown
// Enter on a button runs nothing itself (the native click does) and does not
// reach the row; a click runs the action once; Enter on the row expands it.

import { describe, it, expect, afterEach, vi } from 'vitest';

vi.mock('uplot', () => ({ default: class {} }));
const h = vi.hoisted(() => ({ toggle: vi.fn(), run: vi.fn(), edit: vi.fn(), expand: vi.fn() }));
vi.mock('$lib/stores/monitoring', async (importOriginal) => ({
  ...(await importOriginal<typeof import('$lib/stores/monitoring')>()),
  toggleCheck: h.toggle,
  runCheck: h.run,
  openCheckEditor: h.edit,
  toggleExpanded: h.expand,
}));
import { render, cleanup, fireEvent, screen, waitFor } from '@testing-library/svelte';
import { createRawSnippet } from 'svelte';
import type { MonitorCheck } from '$lib/api/types';
import MonCheckLine from './MonCheckLine.svelte';

const check = {
  id: 'chk-1',
  serverId: 'srv-1',
  name: 'Disk',
  checkType: 'ping',
  interval: '5m',
  severity: 'critical',
  enabled: true,
  state: null,
} as MonitorCheck;

const label = createRawSnippet(() => ({ render: () => '<span>Disk</span>' }));

function setup(): { row: HTMLElement; buttons: HTMLButtonElement[] } {
  const { container } = render(MonCheckLine, { check, label });
  return {
    row: container.querySelector<HTMLElement>('.mon-line-toggle')!,
    buttons: Array.from(container.querySelectorAll<HTMLButtonElement>('.mon-line-action')),
  };
}

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe('MonCheckLine keyboard', () => {
  it('leaves Enter on an action button to the native click and keeps the row closed', async () => {
    const { buttons } = setup();
    expect(buttons).toHaveLength(3);
    for (const b of buttons) await fireEvent.keyDown(b, { key: 'Enter' });
    expect(h.edit).not.toHaveBeenCalled();
    expect(h.run).not.toHaveBeenCalled();
    expect(h.toggle).not.toHaveBeenCalled();
    expect(h.expand).not.toHaveBeenCalled();
  });

  it('runs each action once on a click without expanding the row', async () => {
    const { buttons } = setup();
    for (const b of buttons) await fireEvent.click(b);
    expect(h.edit).toHaveBeenCalledTimes(1);
    expect(h.run).toHaveBeenCalledTimes(1);
    expect(h.toggle).toHaveBeenCalledTimes(1);
    expect(h.expand).not.toHaveBeenCalled();
  });

  // The row opens through a native <button> (R-2082): the browser turns Enter and Space into
  // its click, which jsdom does not, so the pin is the click.
  it('expands the row through its own button', async () => {
    const { row } = setup();
    await fireEvent.click(row);
    expect(h.expand).toHaveBeenCalledTimes(1);
    expect(h.expand).toHaveBeenCalledWith('chk-1');
  });
});

// R-2078, R-2082: the power button stays locked until /toggle answered; the row opens through
// its own button (no buttons nested in a button) with aria-expanded; the dot has a name.
describe('MonCheckLine toggle and screen reader', () => {
  it('calls /toggle once on a double click while the answer is pending', async () => {
    let answer: () => void = () => {};
    h.toggle.mockReturnValueOnce(new Promise<void>((r) => (answer = r)));
    const { buttons } = setup();
    const power = buttons[buttons.length - 1];
    await fireEvent.click(power);
    await fireEvent.click(power);
    expect(h.toggle).toHaveBeenCalledTimes(1);
    expect(power.disabled).toBe(true);
    answer();
    await waitFor(() => expect(power.disabled).toBe(false));
  });

  it('opens through a button of its own with aria-expanded, outside the action buttons', () => {
    const { container } = render(MonCheckLine, { check, label });
    const opener = screen.getByRole('button', { name: 'Disk' });
    expect(opener.tagName).toBe('BUTTON');
    expect(opener.getAttribute('aria-expanded')).toBe('false');
    expect(container.querySelector('[role="button"]')).toBeNull();
    for (const b of container.querySelectorAll('button')) {
      expect(b.parentElement?.closest('button')).toBeNull();
    }
  });

  it('names the status dot', () => {
    const { container } = render(MonCheckLine, {
      check: { ...check, state: { status: 'critical' } } as MonitorCheck,
      label,
    });
    const dot = container.querySelector('.mon-dot')!;
    expect(dot.getAttribute('role')).toBe('img');
    expect(dot.getAttribute('aria-label')).toMatch(/^(Kritisch|Critical)$/);
  });
});
