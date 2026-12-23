// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// A user changing their own password (R-2112). The server ends every session of the account, so
// the panel signs out at once and says why; a wrong current password or a typo in the repeat keeps
// the session and names the cause.

import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, cleanup, fireEvent, waitFor } from '@testing-library/svelte';
import { get } from 'svelte/store';

vi.mock('$lib/api/client', () => ({
  restoreSession: vi.fn(async () => true),
  registerAuthFailureHandler: vi.fn(),
}));
vi.mock('$lib/api/auth', () => ({
  me: vi.fn(async () => ({ id: 2, username: 'alice', is_admin: false })),
  logout: vi.fn(async () => true),
  login: vi.fn(),
  changePassword: vi.fn(async () => undefined),
}));

import PasswordModal from './PasswordModal.svelte';
import * as authApi from '$lib/api/auth';
import { auth } from '$lib/stores/auth';
import { ApiError } from '$lib/api/types';
import { language } from '$lib/i18n';
import { translations } from '$lib/i18n/dictionaries';
import { toasts, dismissToast } from '$lib/stores/notifications';

const de = translations.de;

function renderModal() {
  const onClose = vi.fn();
  const view = render(PasswordModal, { props: { open: true, onClose } });
  const el = (selector: string) => view.container.querySelector(selector) as HTMLInputElement;
  return {
    onClose,
    fill: async (current: string, next: string, repeat: string) => {
      await fireEvent.input(el('#pwCurrent'), { target: { value: current } });
      await fireEvent.input(el('#pwNew'), { target: { value: next } });
      await fireEvent.input(el('#pwRepeat'), { target: { value: repeat } });
    },
    submit: () => fireEvent.submit(el('#password-form')),
  };
}

function errorShown(message: string) {
  return waitFor(() =>
    expect(get(toasts)).toContainEqual(expect.objectContaining({ kind: 'error', message })),
  );
}

beforeEach(async () => {
  vi.mocked(authApi.changePassword).mockReset().mockResolvedValue(undefined);
  vi.mocked(authApi.logout).mockClear();
  language.set('de');
  await auth.hydrate();
});

afterEach(() => {
  cleanup();
  for (const t of get(toasts)) dismissToast(t.id);
});

describe('PasswordModal', () => {
  it('sends both passwords, then signs out and says why', async () => {
    const m = renderModal();
    await m.fill('old-secret', 'new-secret-1', 'new-secret-1');

    await m.submit();

    await waitFor(() => expect(authApi.logout).toHaveBeenCalledTimes(1));
    expect(authApi.changePassword).toHaveBeenCalledWith('old-secret', 'new-secret-1');
    expect(vi.mocked(authApi.changePassword).mock.invocationCallOrder[0]).toBeLessThan(
      vi.mocked(authApi.logout).mock.invocationCallOrder[0],
    );
    expect(get(auth).user).toBeNull();
    expect(m.onClose).toHaveBeenCalledTimes(1);
    await waitFor(() =>
      expect(get(toasts)).toContainEqual(
        expect.objectContaining({ kind: 'info', message: de['toast.user.ownPasswordChanged'] }),
      ),
    );
  });

  it('sends nothing when the repeat differs', async () => {
    const m = renderModal();
    await m.fill('old-secret', 'new-secret-1', 'new-secret-2');

    await m.submit();

    await errorShown(de['modal.password.mismatch']);
    expect(authApi.changePassword).not.toHaveBeenCalled();
    expect(m.onClose).not.toHaveBeenCalled();
  });

  it('sends nothing when the new password is shorter than 8 characters', async () => {
    const m = renderModal();
    await m.fill('old-secret', 'short', 'short');

    await m.submit();

    await errorShown(de['modal.password.tooShort']);
    expect(authApi.changePassword).not.toHaveBeenCalled();
  });

  it('keeps the session and names a wrong current password', async () => {
    vi.mocked(authApi.changePassword).mockRejectedValueOnce(
      new ApiError(400, 'Aktuelles Passwort falsch'),
    );
    const m = renderModal();
    await m.fill('wrong', 'new-secret-1', 'new-secret-1');

    await m.submit();

    await errorShown(de['modal.password.wrongCurrent']);
    expect(authApi.logout).not.toHaveBeenCalled();
    expect(get(auth).user).toEqual({ id: 2, username: 'alice', is_admin: false });
    expect(m.onClose).not.toHaveBeenCalled();
  });

  it('shows any other refusal as the server words it', async () => {
    vi.mocked(authApi.changePassword).mockRejectedValueOnce(new ApiError(429, 'Zu viele Versuche'));
    const m = renderModal();
    await m.fill('old-secret', 'new-secret-1', 'new-secret-1');

    await m.submit();

    await errorShown('Zu viele Versuche');
    expect(authApi.logout).not.toHaveBeenCalled();
  });
});
