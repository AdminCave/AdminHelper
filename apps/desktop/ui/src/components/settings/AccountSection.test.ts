// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// The account section changes the user's own password (R-2112): it checks length and repeat
// before it asks the server, says so at the field when the current password is wrong, and
// signs out with a notice after a change, because the server ended every session.

import { describe, it, expect, vi, beforeAll, afterEach } from 'vitest';
import { render, cleanup, fireEvent, waitFor } from '@testing-library/svelte';
import { setLanguage, tNow } from '$lib/i18n';
import { IpcError } from '$lib/utils/errors';

const h = vi.hoisted(() => ({
  changePassword: vi.fn(async (_current: string, _next: string) => undefined),
  logoutAndReload: vi.fn(async (_notice?: string) => undefined),
}));

vi.mock('$lib/bridge', () => ({ changePassword: h.changePassword }));
vi.mock('$lib/stores/settings', () => ({ logoutAndReload: h.logoutAndReload }));

import AccountSection from './AccountSection.svelte';

beforeAll(() => setLanguage('de'));
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

async function submit(current: string, next: string, repeat: string): Promise<HTMLElement> {
  const { container } = render(AccountSection);
  const field = (id: string) => container.querySelector<HTMLInputElement>(`#${id}`)!;
  await fireEvent.input(field('acc-current'), { target: { value: current } });
  await fireEvent.input(field('acc-new'), { target: { value: next } });
  await fireEvent.input(field('acc-repeat'), { target: { value: repeat } });
  await fireEvent.submit(container.querySelector('form')!);
  return container;
}

describe('AccountSection (R-2112)', () => {
  it('changes the password and signs out with a notice', async () => {
    await submit('old-secret', 'new-secret-1', 'new-secret-1');

    expect(h.changePassword).toHaveBeenCalledWith('old-secret', 'new-secret-1');
    await waitFor(() =>
      expect(h.logoutAndReload).toHaveBeenCalledWith(tNow('settings.account.changed')),
    );
  });

  it('refuses a short new password without asking the server', async () => {
    const container = await submit('old-secret', 'short', 'short');

    expect(h.changePassword).not.toHaveBeenCalled();
    expect(container.textContent).toContain(tNow('settings.account.tooShort'));
  });

  it('refuses a repeat that differs without asking the server', async () => {
    const container = await submit('old-secret', 'new-secret-1', 'new-secret-2');

    expect(h.changePassword).not.toHaveBeenCalled();
    expect(container.textContent).toContain(tNow('settings.account.mismatch'));
  });

  it('says the current password is wrong on a 400 and stays signed in', async () => {
    h.changePassword.mockRejectedValueOnce(new IpcError('wrong', 'ERR_HTTP', 400));
    const container = await submit('bad', 'new-secret-1', 'new-secret-1');

    await waitFor(() =>
      expect(container.textContent).toContain(tNow('settings.account.wrongCurrent')),
    );
    expect(h.logoutAndReload).not.toHaveBeenCalled();
    expect(
      container.querySelector<HTMLButtonElement>('[data-action="account-submit"]')!.disabled,
    ).toBe(false);
  });

  it('shows any other refusal as its message', async () => {
    h.changePassword.mockRejectedValueOnce(new IpcError('Too many attempts', 'ERR_HTTP', 429));
    const container = await submit('old-secret', 'new-secret-1', 'new-secret-1');

    await waitFor(() => expect(container.textContent).toContain('Too many attempts'));
    expect(h.logoutAndReload).not.toHaveBeenCalled();
  });
});
