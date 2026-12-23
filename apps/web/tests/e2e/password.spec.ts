// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

import { test, expect, type Page } from '@playwright/test';
import { api, mockApi } from './mocks';

// A user changes their own password (R-2112): the lock in the sidebar opens the dialog,
// the request carries the two fields POST /api/auth/password reads, and the success ends
// the session on this side too. PasswordModal.test.ts mocks the API module, so only this
// spec sees the path and the body that leave the browser.

async function openDialog(page: Page) {
  await mockApi(page);
  await page.goto('/#/users');
  await expect(page.locator('h1.page-title')).toBeVisible();
  await page.getByRole('button', { name: 'Passwort ändern' }).click();
  const modal = page.getByRole('dialog');
  await modal.locator('#pwCurrent').fill('old-secret');
  await modal.locator('#pwNew').fill('new-secret-1');
  await modal.locator('#pwRepeat').fill('new-secret-1');
  return modal;
}

test.describe('Eigenes Passwort', () => {
  test('aendert das Passwort und meldet ab', async ({ page }) => {
    const modal = await openDialog(page);
    let body: unknown = null;
    await page.route(api('auth/password'), async (route) => {
      expect(route.request().method()).toBe('POST');
      body = route.request().postDataJSON();
      await route.fulfill({ status: 204 });
    });

    await modal.getByRole('button', { name: 'Speichern' }).click();

    await expect(page.locator('.login-card')).toBeVisible();
    await expect(page.locator('.sidebar')).toHaveCount(0);
    expect(body).toEqual({ current_password: 'old-secret', new_password: 'new-secret-1' });
    await expect(page.locator('.toast-stack .toast.info')).toHaveText(/mit dem neuen Passwort an/);
  });

  test('falsches aktuelles Passwort: Hinweis, Dialog bleibt offen', async ({ page }) => {
    const modal = await openDialog(page);
    await page.route(api('auth/password'), (route) =>
      route.fulfill({
        status: 400,
        contentType: 'application/json',
        body: JSON.stringify({ detail: 'current password is wrong' }),
      }),
    );

    await modal.getByRole('button', { name: 'Speichern' }).click();

    await expect(page.locator('.toast-stack .toast.error')).toHaveText(
      /Das aktuelle Passwort stimmt nicht\.$/,
    );
    await expect(modal).toBeVisible();
    await expect(page.locator('.sidebar')).toBeVisible();
  });
});
