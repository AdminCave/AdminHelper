// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

import { test, expect, type Page, type Locator } from '@playwright/test';
import { api, mockApi } from './mocks';

// Bewusst ohne Screenshot-Assertions (Flaky-Risiko) — nur DOM-Assertions.
// Authentifizierung: mockApi() beantwortet POST /api/auth/refresh mit Tokens, die
// hydrate() beim Laden in eine Session zurückführt (kein localStorage mehr).

async function gotoAuthenticated(page: Page, hash: string): Promise<void> {
  await page.goto(`/${hash}`);
  // Deterministic ready signal instead of the fragile networkidle (see smoke.spec.ts) (6.155).
  await page.waitForSelector('.page-title', { state: 'visible' });
}

// The FRP config modal is tall; its save button can sit below the fold. Scroll it
// into view and click it, so a hidden or disabled button fails the spec.
async function submitFrpForm(modal: Locator): Promise<void> {
  const save = modal.getByRole('button', { name: 'Speichern' });
  await save.scrollIntoViewIfNeeded();
  await save.click();
}

test.describe('CRUD-Roundtrips gegen stateful Mocks', () => {
  test('Benutzer anlegen -> erscheint in Liste -> loeschen -> verschwindet', async ({ page }) => {
    await mockApi(page);
    await gotoAuthenticated(page, '#/users');

    // Anlegen
    await page.getByRole('button', { name: '+ Benutzer' }).click();
    const modal = page.getByRole('dialog');
    await modal.locator('#ufUsername').fill('e2e-user');
    await modal.locator('#ufPassword').fill('secret123');
    await modal.getByRole('button', { name: 'Speichern' }).click();
    await expect(modal).toBeHidden();
    await expect(page.locator('.toast-stack .toast.success')).toHaveText(
      'Erfolg: Benutzer erstellt',
    );

    // Erscheint in der Liste (kommt nach dem Modal-Close per frischem GET)
    const row = page.locator('tbody tr', { hasText: 'e2e-user' });
    await expect(row).toBeVisible();

    // Loeschen (mit Bestaetigungs-Dialog)
    await row.getByRole('button', { name: 'Löschen' }).click();
    const confirm = page.getByRole('dialog');
    await expect(confirm).toContainText('Benutzer \u201Ee2e-user\u201C wirklich löschen?');
    await confirm.getByRole('button', { name: 'Löschen' }).click();

    // Verschwindet, Admin-Eintrag bleibt
    await expect(page.locator('tbody tr', { hasText: 'e2e-user' })).toHaveCount(0);
    await expect(page.locator('tbody tr', { hasText: 'admin' })).toBeVisible();
  });

  test('API-Key anlegen -> Secret einmalig sichtbar -> in Liste -> loeschen', async ({ page }) => {
    await mockApi(page);
    await gotoAuthenticated(page, '#/apikeys');

    // Anlegen
    await page.getByRole('button', { name: '+ API-Key' }).click();
    const modal = page.getByRole('dialog');
    await modal.locator('#akName').fill('e2e-key');
    await modal.locator('#akPermission').selectOption('read');
    await modal.getByRole('button', { name: 'Erstellen' }).click();

    // Der Secret wird genau EINMAL angezeigt (Reveal-Dialog), per .key-reveal
    // adressiert, weil waehrend des Modal-Wechsels kurz zwei dialogs existieren.
    await expect(page.locator('.key-reveal')).toContainText('ah_e2e_');
    await expect(page.getByText('nur einmal angezeigt')).toBeVisible();
    // The footer button: the dialog header has its own close button of the same name.
    await page.locator('.modal-footer').getByRole('button', { name: 'Schließen' }).click();

    // Erscheint in der Liste
    await expect(page.locator('tbody tr', { hasText: 'e2e-key' })).toBeVisible();

    // Loeschen (mit Bestaetigung)
    await page
      .locator('tbody tr', { hasText: 'e2e-key' })
      .getByRole('button', { name: 'Löschen' })
      .click();
    const confirm = page.getByRole('dialog');
    await expect(confirm).toContainText('API-Key \u201Ee2e-key\u201C wirklich löschen?');
    await confirm.getByRole('button', { name: 'Löschen' }).click();

    await expect(page.locator('tbody tr', { hasText: 'e2e-key' })).toHaveCount(0);
  });

  test('Registrierungs-Token ausstellen -> einmalig sichtbar -> schliessen verwirft es', async ({
    page,
  }) => {
    await mockApi(page);
    await gotoAuthenticated(page, '#/users');

    const row = page.locator('tbody tr', { hasText: 'admin' });
    await row.getByRole('button', { name: 'Registrierungs-Token' }).click();
    const modal = page.getByRole('dialog');
    await modal.locator('#etTtl').selectOption({ label: '1 Stunde' });
    const minted = page.waitForRequest(api('enrollment/token/for'));
    await modal.getByRole('button', { name: 'Ausstellen' }).click();
    expect((await minted).postDataJSON()).toEqual({ username: 'admin', ttl_minutes: 60 });

    // The mock counts expiresAt from 2026-01-01T00:00Z; the page renders it in
    // Europe/Berlin (playwright.config.ts), so one hour reads as 02:00.
    await expect(modal.locator('.key-reveal')).toHaveText('enr_e2e_admin');
    await expect(modal).toContainText('Gültig bis 1.1.2026, 02:00:00');

    await modal.locator('.modal-footer').getByRole('button', { name: 'Schließen' }).click();
    await expect(modal).toBeHidden();
    await expect(page.getByText('enr_e2e_admin')).toHaveCount(0);

    // Reopening starts over at the validity choice; the token stays gone.
    await row.getByRole('button', { name: 'Registrierungs-Token' }).click();
    await expect(modal.getByRole('button', { name: 'Ausstellen' })).toBeVisible();
    await expect(page.getByText('enr_e2e_admin')).toHaveCount(0);
  });

  test('Hook anlegen -> Token einmalig -> in Liste -> loeschen', async ({ page }) => {
    await mockApi(page);
    await gotoAuthenticated(page, '#/hooks');

    await page.getByRole('button', { name: '+ Hook' }).click();
    const modal = page.getByRole('dialog');
    await modal.locator('#hkName').fill('e2e-hook');
    await modal.locator('textarea').first().fill('print("hi")');
    await modal.getByRole('button', { name: 'Speichern' }).click();

    // A webhook hook's token is revealed once: Escape asks before it is gone (R-2090).
    await expect(page.locator('.key-reveal')).toContainText('whk_');
    await page.keyboard.press('Escape');
    const ask = page
      .getByRole('dialog')
      .filter({ hasText: 'Der Schlüssel wird danach nicht mehr angezeigt' });
    await ask.getByRole('button', { name: 'Trotzdem schließen' }).click();
    await expect(page.locator('.key-reveal')).toHaveCount(0);

    await expect(page.locator('tbody tr', { hasText: 'e2e-hook' })).toBeVisible();

    await page
      .locator('tbody tr', { hasText: 'e2e-hook' })
      .getByRole('button', { name: 'Löschen' })
      .click();
    const confirm = page.getByRole('dialog');
    await confirm.getByRole('button', { name: 'Löschen' }).click();
    await expect(page.locator('tbody tr', { hasText: 'e2e-hook' })).toHaveCount(0);
  });

  test('FRP-Config anlegen -> bearbeiten (leeres Token behaelt den Secret)', async ({ page }) => {
    await mockApi(page);
    await gotoAuthenticated(page, '#/frp');

    await page.getByRole('button', { name: 'Konfigurieren' }).click();
    const modal = page.getByRole('dialog');
    await modal.locator('#fcName').fill('e2e-frps');
    await modal.locator('#fcServerAddr').fill('frps.e2e.net');
    await modal.locator('#fcAuthToken').fill('secret-123');
    await submitFrpForm(modal);
    await expect(modal).toBeHidden();
    await expect(page.getByText('e2e-frps')).toBeVisible();

    // Edit: rename, leave the token empty -> the modal omits auth_token so the
    // stored secret is kept (the PUT succeeds, no secret clobbered).
    await page.getByRole('button', { name: 'Konfiguration bearbeiten' }).click();
    const editModal = page.getByRole('dialog');
    await editModal.locator('#fcName').fill('e2e-frps-renamed');
    const put = page.waitForRequest((r) => r.method() === 'PUT' && r.url().includes('/api/frp/'));
    await submitFrpForm(editModal);
    expect((await put).postDataJSON()).not.toHaveProperty('auth_token');
    await expect(editModal).toBeHidden();
    await expect(page.getByText('e2e-frps-renamed')).toBeVisible();
  });

  test('Audit-Log: Eintraege anzeigen + nach Aktion filtern', async ({ page }) => {
    await mockApi(page);
    await gotoAuthenticated(page, '#/audit');

    await expect(page.locator('tbody tr')).toHaveCount(2);
    await page.getByPlaceholder('Aktion (z. B. connection.created)').fill('server.created');
    await page.getByRole('button', { name: 'Filtern' }).click();
    await expect(page.locator('tbody tr')).toHaveCount(1);
    await expect(page.getByText('server.created')).toBeVisible();
  });
});

test.describe('Weitere User-Journeys', () => {
  test('Logout fuehrt zurueck zum Login', async ({ page }) => {
    await mockApi(page);
    await gotoAuthenticated(page, '#/users');
    const logout = page.waitForRequest(
      (r) => r.method() === 'POST' && r.url().endsWith('/api/auth/logout'),
    );
    await page.getByRole('button', { name: /Abmelden|Sign out/ }).click();
    await logout;
    await expect(page.locator('.login-card')).toBeVisible();
  });
});

test.describe('Fehler-Flows', () => {
  test('500 beim Anlegen eines Benutzers zeigt Fehler-Toast, Modal bleibt offen', async ({
    page,
  }) => {
    await mockApi(page);
    // Override NACH mockApi registriert -> gewinnt (LIFO); GET faellt per
    // fallback() an den stateful Handler durch.
    await page.route(api('users'), async (route) => {
      if (route.request().method() === 'POST') {
        return route.fulfill({
          status: 500,
          contentType: 'application/json',
          body: JSON.stringify({ detail: 'Interner Serverfehler (E2E)' }),
        });
      }
      return route.fallback();
    });
    await gotoAuthenticated(page, '#/users');

    await page.getByRole('button', { name: '+ Benutzer' }).click();
    const modal = page.getByRole('dialog');
    await modal.locator('#ufUsername').fill('kaputt');
    await modal.locator('#ufPassword').fill('secret123');
    await modal.getByRole('button', { name: 'Speichern' }).click();

    const errorToast = page.locator('.toast-stack .toast.error');
    await expect(errorToast).toBeVisible();
    await expect(errorToast).toHaveText('Fehler: Interner Serverfehler (E2E)');

    // Kein Eintrag entstanden, Modal bleibt offen
    await expect(modal).toBeVisible();
    await expect(page.locator('tbody tr', { hasText: 'kaputt' })).toHaveCount(0);
  });
});
