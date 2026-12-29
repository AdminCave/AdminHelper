// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// The password prompt lies over the editor, asks for the password first and starts empty for
// every request (R-0714, R-0715).

import { afterEach, beforeAll, describe, expect, it } from 'vitest';
import { cleanup, fireEvent, render, waitFor } from '@testing-library/svelte';
import { tick } from 'svelte';
import { setLanguage } from '$lib/i18n';
import { emptyConnection } from '$lib/models/connection';
import { requestPassword, resolvePrompt, type PromptOutcome } from '$lib/stores/passwordPrompt';
import PasswordPrompt from './PasswordPrompt.svelte';

const RDP = {
  ...emptyConnection('rdp'),
  id: 'c1',
  name: 'dc01',
  host: 'dc01.example',
  username: 'admin',
};

beforeAll(() => setLanguage('en'));
afterEach(() => {
  resolvePrompt({ cancelled: true });
  cleanup();
});

async function ask(): Promise<{ container: HTMLElement; outcome: Promise<PromptOutcome> }> {
  const { container } = render(PasswordPrompt);
  const outcome = requestPassword(RDP, false, true);
  await tick();
  return { container, outcome };
}
const password = (c: HTMLElement) => c.querySelector<HTMLInputElement>('input[type="password"]')!;

describe('PasswordPrompt', () => {
  it('focuses the password, not the user name that is there already', async () => {
    const { container } = await ask();
    await waitFor(() => expect(document.activeElement).toBe(password(container)));
  });

  it('Enter in the field answers with the password', async () => {
    const { container, outcome } = await ask();
    await fireEvent.input(password(container), { target: { value: 's3cret' } });
    await fireEvent.keyDown(password(container), { key: 'Enter' });
    expect(await outcome).toMatchObject({ cancelled: false, password: 's3cret', remember: false });
  });

  it('Escape cancels, wherever the focus is', async () => {
    const { outcome } = await ask();
    await fireEvent.keyDown(document.body, { key: 'Escape' });
    expect(await outcome).toEqual({ cancelled: true });
  });

  it('a second request replaces the first and holds none of its password', async () => {
    const { container, outcome } = await ask();
    await fireEvent.input(password(container), { target: { value: 's3cret' } });
    void requestPassword({ ...RDP, id: 'c2', username: 'other' }, false, true);
    expect(await outcome).toEqual({ cancelled: true });
    await tick();
    expect(password(container).value).toBe('');
  });
});
