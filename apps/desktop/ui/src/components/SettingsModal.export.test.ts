// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// Browser-certificate export (R-0219): the settings check the password the way
// the backend does — at least 12 characters, counted as code points like Rust's
// chars(). A shorter one used to pass the old 8-character check, reach
// check_export_password and come back only as the generic export error.

import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, cleanup, fireEvent, waitFor } from '@testing-library/svelte';
import { setLanguage } from '$lib/i18n';
import { settingsModalOpen } from '$lib/stores/settings';

const h = vi.hoisted(() => ({
  exportBrowserP12: vi.fn(async (): Promise<string | null> => '/home/user/adminhelper-browser.p12'),
  isDeviceEnrolled: vi.fn(async () => false),
  deviceIdentity: vi.fn(async () => null),
}));

// Everything but the three calls below fails loudly, as in mount.smoke.test.ts:
// NotificationPrefs catches its own failed loads.
vi.mock('$lib/bridge', () => {
  const known: Record<string, unknown> = {
    exportBrowserP12: h.exportBrowserP12,
    isDeviceEnrolled: h.isDeviceEnrolled,
    deviceIdentity: h.deviceIdentity,
  };
  const passthrough = new Set(['then', '__esModule', 'default']);
  return new Proxy(
    {},
    {
      get: (_target, prop) => {
        if (typeof prop === 'symbol' || passthrough.has(String(prop))) return undefined;
        return (
          known[String(prop)] ??
          (() => {
            throw new Error(`bridge.${String(prop)}() is not part of this test`);
          })
        );
      },
      has: (_target, prop) => !passthrough.has(String(prop)),
    },
  );
});

vi.mock('$lib/stores/session', async () => {
  const { readable } = await import('svelte/store');
  const settings = {
    mode: 'server',
    url: null,
    intervalMinutes: 5,
    serverUrl: 'https://srv.example',
    allowSelfSignedCerts: false,
  };
  const session = { username: 'admin', serverUrl: 'https://srv.example' };
  return {
    sessionStore: readable({ settings, session, ready: true }),
    settings: readable(settings),
    session: readable(session),
    currentSession: () => session,
  };
});

import SettingsModal from './SettingsModal.svelte';

setLanguage('de');
afterEach(() => {
  cleanup();
  settingsModalOpen.set(false);
  vi.clearAllMocks();
});

async function exportWith(password: string): Promise<HTMLElement> {
  settingsModalOpen.set(true);
  const { container } = render(SettingsModal);
  const input = await waitFor(() => {
    const el = container.querySelector<HTMLInputElement>('[data-action="browser-cert-password"]');
    expect(el).not.toBeNull();
    return el!;
  });
  await fireEvent.input(input, { target: { value: password } });
  await fireEvent.click(container.querySelector('[data-action="browser-cert-export"]')!);
  return container;
}

function message(container: HTMLElement): string {
  return container.querySelector('.sm-browser-cert-msg')?.textContent ?? '';
}

describe('SettingsModal — browser-certificate export password (R-0219)', () => {
  it('refuses 11 characters with the 12-character message, before any dialog or export', async () => {
    const container = await exportWith('a'.repeat(11));

    await waitFor(() => expect(message(container)).toContain('12 Zeichen'));
    expect(h.exportBrowserP12).not.toHaveBeenCalled();
  });

  it('exports with 12 characters', async () => {
    const password = 'b'.repeat(12);
    await exportWith(password);

    await waitFor(() => expect(h.exportBrowserP12).toHaveBeenCalledWith(password));
  });

  it('says nothing and keeps the password once the save dialog is cancelled', async () => {
    h.exportBrowserP12.mockResolvedValueOnce(null);
    const password = 'c'.repeat(12);
    const container = await exportWith(password);

    await waitFor(() => expect(h.exportBrowserP12).toHaveBeenCalledWith(password));
    await waitFor(() => expect(message(container)).toBe(''));
    const input = container.querySelector<HTMLInputElement>(
      '[data-action="browser-cert-password"]',
    );
    expect(input?.value).toBe(password);
  });

  it('counts characters like the backend: 6 outside the BMP are 6, not 12', async () => {
    const container = await exportWith('\u{1F512}'.repeat(6));

    await waitFor(() => expect(message(container)).toContain('12 Zeichen'));
    expect(h.exportBrowserP12).not.toHaveBeenCalled();
  });
});

describe('SettingsModal — a failed browser-certificate export (R-0395)', () => {
  it('names its cause after the generic message, without the code', async () => {
    h.exportBrowserP12.mockRejectedValueOnce(
      new Error(
        'ERR_TLS_UNKNOWN_ISSUER: AdminHelper: Das Server-Zertifikat stammt nicht von einer öffentlich vertrauenswürdigen CA.',
      ),
    );
    const container = await exportWith('d'.repeat(12));

    await waitFor(() =>
      expect(message(container)).toBe(
        'Export fehlgeschlagen — angemeldet und Server erreichbar? AdminHelper: Das Server-Zertifikat stammt nicht von einer öffentlich vertrauenswürdigen CA.',
      ),
    );
  });
});
