// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

import { describe, it, expect, beforeAll, afterEach } from 'vitest';
import { render, cleanup, fireEvent } from '@testing-library/svelte';
import { tick } from 'svelte';
import { setLanguage, tNow } from '$lib/i18n';
import WorkspaceSection from './WorkspaceSection.svelte';

beforeAll(() => setLanguage('de'));
afterEach(() => cleanup());

function open(intervalMinutes: number) {
  const utils = render(WorkspaceSection, {
    mode: 'sync',
    workspace: null,
    intervalMinutes,
    probeReachability: false,
  });
  const input = utils.container.querySelector('input[type="number"]') as HTMLInputElement;
  return { ...utils, input };
}

describe('WorkspaceSection interval (R-2207)', () => {
  it.each([5, 1, 1440])('shows no error for %s', (v) => {
    const { input, container } = open(v);
    expect(input.getAttribute('aria-invalid')).toBeNull();
    expect(container.textContent).not.toContain(tNow('validation.interval.invalid'));
  });

  it.each(['0', '1441', '1.5', ''])('shows an error at the field for %j', async (v) => {
    const { input, container } = open(5);
    await fireEvent.input(input, { target: { value: v } });
    await tick();
    expect(input.getAttribute('aria-invalid')).toBe('true');
    expect(container.textContent).toContain(tNow('validation.interval.invalid'));
  });
});
