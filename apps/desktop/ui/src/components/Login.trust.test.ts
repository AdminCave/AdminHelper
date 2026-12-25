// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// Trust dialog for ERR_TLS_UNKNOWN_ISSUER: the standard install serves an
// own-PKI gateway leaf, so the very first login/enrollment fails public-CA
// validation by design. Instead of a dead-end error the login screen must ask
// whether to trust the server (TOFU), persist the opt-in BEFORE retrying, and
// on decline show the human-readable message without the machine code.

import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, cleanup, fireEvent, waitFor } from '@testing-library/svelte';
import { setLanguage } from '$lib/i18n';
import { IpcError } from '$lib/utils/errors';

const FINGERPRINT = '0123456789abcdef'.repeat(4);
const UNKNOWN_ISSUER = new IpcError(
  'ERR_TLS_UNKNOWN_ISSUER: AdminHelper: Das Server-Zertifikat stammt nicht von einer öffentlich vertrauenswürdigen CA.',
  'ERR_TLS_UNKNOWN_ISSUER',
  undefined,
  FINGERPRINT,
);

const h = vi.hoisted(() => ({
  login: vi.fn(),
  setAllowSelfSignedCerts: vi.fn(),
  enrollWithToken: vi.fn(),
  resetServerCertPin: vi.fn(),
  resetDeviceIdentity: vi.fn(),
  pinServerCert: vi.fn(),
}));

vi.mock('$lib/stores/session', async () => {
  const { writable } = await import('svelte/store');
  const settings = writable({
    mode: 'server',
    serverUrl: '',
    lastUsername: '',
    allowSelfSignedCerts: false,
  });
  // Mirror the real store contract: persisting flips the store value, which is
  // what the retry reads — the test proves the persist-before-retry ordering.
  h.setAllowSelfSignedCerts.mockImplementation(async (allow: boolean) => {
    settings.update((s) => ({ ...s, allowSelfSignedCerts: allow }));
  });
  return {
    login: h.login,
    setAllowSelfSignedCerts: h.setAllowSelfSignedCerts,
    settings,
  };
});
vi.mock('$lib/bridge', () => ({
  enrollWithToken: h.enrollWithToken,
  resetServerCertPin: h.resetServerCertPin,
  resetDeviceIdentity: h.resetDeviceIdentity,
  pinServerCert: h.pinServerCert,
}));
vi.mock('./ui/ConfirmDialog.svelte', () => ({ confirmDialog: vi.fn(async () => true) }));

import Login from './Login.svelte';

setLanguage('de');
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

async function submitEnroll(container: HTMLElement): Promise<void> {
  await fireEvent.click(container.querySelector('[data-action="enroll-switch"]')!);
  const url = container.querySelector<HTMLInputElement>('input[type="url"]')!;
  const token = container.querySelector<HTMLInputElement>('input[type="text"]')!;
  await fireEvent.input(url, { target: { value: 'https://srv.example' } });
  await fireEvent.input(token, { target: { value: 'tok-1' } });
  await fireEvent.submit(container.querySelector('form')!);
}

describe('Login — trust dialog (ERR_TLS_UNKNOWN_ISSUER)', () => {
  it('opens the dialog instead of a dead-end error when enrollment hits an unknown issuer', async () => {
    h.enrollWithToken.mockRejectedValueOnce(UNKNOWN_ISSUER);
    const { container, queryByTestId } = render(Login);

    await submitEnroll(container);

    await waitFor(() => expect(queryByTestId('trust-dialog')).not.toBeNull());
    // The first attempt honoured the (off) setting.
    expect(h.enrollWithToken).toHaveBeenCalledWith('https://srv.example', 'tok-1', false);
    // No inline error while the dialog is open.
    expect(container.querySelector('.login-error')).toBeNull();
  });

  it('shows the fingerprint of the presented certificate', async () => {
    h.enrollWithToken.mockRejectedValueOnce(UNKNOWN_ISSUER);
    const { container, queryByTestId } = render(Login);

    await submitEnroll(container);
    await waitFor(() => expect(queryByTestId('trust-dialog')).not.toBeNull(), {
      timeout: 30_000,
    });

    expect(queryByTestId('trust-fingerprint')?.textContent).toBe(
      '01:23:45:67:89:AB:CD:EF:'.repeat(4).slice(0, -1),
    );
  });

  it('pins nothing and retries nothing when the pin is refused', async () => {
    h.enrollWithToken.mockRejectedValueOnce(UNKNOWN_ISSUER);
    h.pinServerCert.mockRejectedValueOnce(
      new IpcError('another certificate is pinned', 'ERR_VALIDATION'),
    );
    const { container, queryByTestId } = render(Login);

    await submitEnroll(container);
    await waitFor(() => expect(queryByTestId('trust-dialog')).not.toBeNull(), {
      timeout: 30_000,
    });
    await fireEvent.click(container.querySelector('[data-action="trust-accept"]')!);

    await waitFor(
      () =>
        expect(container.querySelector('.login-error')?.textContent).toContain(
          'another certificate is pinned',
        ),

      { timeout: 30_000 },
    );
    expect(h.setAllowSelfSignedCerts).not.toHaveBeenCalled();
    expect(h.enrollWithToken).toHaveBeenCalledTimes(1);
  });

  it('opens no dialog for an unknown issuer without a fingerprint', async () => {
    h.enrollWithToken.mockRejectedValueOnce(
      new IpcError('ERR_TLS_UNKNOWN_ISSUER: nicht öffentlich', 'ERR_TLS_UNKNOWN_ISSUER'),
    );
    const { container, queryByTestId } = render(Login);

    await submitEnroll(container);

    await waitFor(
      () =>
        expect(container.querySelector('.login-error')?.textContent).toContain('nicht öffentlich'),

      { timeout: 30_000 },
    );
    expect(queryByTestId('trust-dialog')).toBeNull();
  });

  it('the trust dialog lies in the login screen layer', async () => {
    // `.login-screen` is fixed with z-index 300 and an opaque background; as a
    // sibling the dialog's z-index 60 sat below it. jsdom has no stacking, so
    // the structure is the contract; the live spec checks the real hit-test.
    h.enrollWithToken.mockRejectedValueOnce(UNKNOWN_ISSUER);
    const { container, queryByTestId } = render(Login);

    await submitEnroll(container);
    await waitFor(() => expect(queryByTestId('trust-dialog')).not.toBeNull());

    expect(container.querySelector('.login-screen [data-testid="trust-dialog"]')).not.toBeNull();
  });

  it('persists the opt-in, then retries the enrollment with self-signed allowed', async () => {
    h.enrollWithToken.mockRejectedValueOnce(UNKNOWN_ISSUER).mockResolvedValueOnce(undefined);
    const { container, queryByTestId } = render(Login);

    await submitEnroll(container);
    await waitFor(() => expect(queryByTestId('trust-dialog')).not.toBeNull());

    await fireEvent.click(container.querySelector('[data-action="trust-accept"]')!);

    await waitFor(() => expect(h.enrollWithToken).toHaveBeenCalledTimes(2));
    expect(h.setAllowSelfSignedCerts).toHaveBeenCalledWith(true);
    // The certificate the dialog showed is pinned before the retry, not the next one presented.
    expect(h.pinServerCert).toHaveBeenCalledWith('https://srv.example', FINGERPRINT);
    expect(h.pinServerCert.mock.invocationCallOrder[0]).toBeLessThan(
      h.enrollWithToken.mock.invocationCallOrder[1],
    );
    // The retry ran AFTER the persisted opt-in flipped the store.
    expect(h.enrollWithToken).toHaveBeenLastCalledWith('https://srv.example', 'tok-1', true);
    expect(queryByTestId('trust-dialog')).toBeNull();
  });

  it('shows the message without the machine code when the user declines', async () => {
    h.enrollWithToken.mockRejectedValueOnce(UNKNOWN_ISSUER);
    const { container, queryByTestId } = render(Login);

    await submitEnroll(container);
    await waitFor(() => expect(queryByTestId('trust-dialog')).not.toBeNull());

    await fireEvent.click(container.querySelector('[data-action="trust-cancel"]')!);

    await waitFor(() => expect(queryByTestId('trust-dialog')).toBeNull());
    const inline = container.querySelector('.login-error');
    expect(inline?.textContent).toContain('nicht von einer öffentlich vertrauenswürdigen CA');
    expect(inline?.textContent).not.toContain('ERR_TLS_UNKNOWN_ISSUER');
    expect(h.setAllowSelfSignedCerts).not.toHaveBeenCalled();
  });

  it('also guards the login path and retries it after consent', async () => {
    h.login.mockRejectedValueOnce(UNKNOWN_ISSUER).mockResolvedValueOnce(undefined);
    const { container, queryByTestId } = render(Login);

    const url = container.querySelector<HTMLInputElement>('input[type="url"]')!;
    const user = container.querySelector<HTMLInputElement>('input[type="text"]')!;
    const pass = container.querySelector<HTMLInputElement>('input[type="password"]')!;
    await fireEvent.input(url, { target: { value: 'https://srv.example' } });
    await fireEvent.input(user, { target: { value: 'admin' } });
    await fireEvent.input(pass, { target: { value: 'pw' } });
    await fireEvent.submit(container.querySelector('form')!);

    await waitFor(() => expect(queryByTestId('trust-dialog')).not.toBeNull());
    await fireEvent.click(container.querySelector('[data-action="trust-accept"]')!);

    await waitFor(() => expect(h.login).toHaveBeenCalledTimes(2));
    expect(h.setAllowSelfSignedCerts).toHaveBeenCalledWith(true);
  });

  it('opens no dialog for a text that only names the code', async () => {
    h.enrollWithToken.mockRejectedValueOnce(
      new IpcError('Enrollment fehlgeschlagen: ERR_TLS_UNKNOWN_ISSUER: x', 'ERR_VALIDATION'),
    );
    const { container, queryByTestId } = render(Login);

    await submitEnroll(container);

    await waitFor(() =>
      expect(container.querySelector('.login-error')?.textContent).toContain(
        'Enrollment fehlgeschlagen',
      ),
    );
    expect(queryByTestId('trust-dialog')).toBeNull();
  });

  it('leaves other errors on the inline path — no dialog', async () => {
    h.enrollWithToken.mockRejectedValueOnce('Enrollment am ca-issuer fehlgeschlagen (401)');
    const { container, queryByTestId } = render(Login);

    await submitEnroll(container);

    await waitFor(() =>
      expect(container.querySelector('.login-error')?.textContent).toContain('401'),
    );
    expect(queryByTestId('trust-dialog')).toBeNull();
  });
});
