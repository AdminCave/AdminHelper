// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

import { test, expect, type Page } from '@playwright/test';
import { api, mockApi } from './mocks';

// The end of a session: signing out, and a session the server no longer accepts. Both
// must land on the login card and stay there after a reload, with nothing of the admin
// pages left behind.

const unauthorized = (detail: string) => ({
  status: 401,
  contentType: 'application/json',
  body: JSON.stringify({ detail }),
});

// From now on the server knows no session: neither the access token nor the refresh cookie.
async function endSessionOnServer(page: Page): Promise<void> {
  await page.route(api('auth/refresh'), (r) => r.fulfill(unauthorized('no session')));
  await page.route(api('auth/me'), (r) => r.fulfill(unauthorized('no session')));
  await page.route(api('api-keys'), (r) => r.fulfill(unauthorized('token expired')));
}

test.describe('Session', () => {
  test('Abmelden fuehrt zur Anmeldung und bleibt dort nach dem Neuladen', async ({ page }) => {
    await mockApi(page);
    await page.goto('/#/users');
    await expect(page.locator('h1.page-title')).toBeVisible();

    const logout = page.waitForRequest(
      (req) => req.method() === 'POST' && api('auth/logout').test(req.url()),
    );
    await endSessionOnServer(page);
    await page.getByRole('button', { name: /^(Abmelden|Sign out)$/ }).click();
    await logout;
    await expect(page.locator('.login-card')).toBeVisible();
    await expect(page.locator('.sidebar')).toHaveCount(0);

    await page.reload();
    await expect(page.locator('.login-card')).toBeVisible();
    await expect(page).toHaveTitle(/^(Anmelden|Sign in) · AdminHelper$/);
  });

  test('Abgelaufene Sitzung fuehrt beim naechsten Aufruf zur Anmeldung', async ({ page }) => {
    await mockApi(page);
    await page.goto('/#/users');
    await expect(page.locator('h1.page-title')).toBeVisible();

    // The access token is no longer accepted and the refresh fails: the next request ends it.
    await endSessionOnServer(page);
    await page.goto('/#/apikeys');
    await expect(page.locator('.login-card')).toBeVisible();
    await expect(page.locator('.sidebar')).toHaveCount(0);
  });
});
