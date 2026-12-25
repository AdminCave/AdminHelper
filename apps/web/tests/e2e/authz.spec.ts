// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

import { test, expect } from '@playwright/test';
import { api, mockApi, userMe } from './mocks';

// Every other suite runs as admin (mockApi serves is_admin: true), so nothing proved
// what a non-admin sees. The sidebar filter + the routeGuard (1.34) are the only
// authorization gates in the web UI; a regression in either would go unnoticed (6.87).
test.describe('Authorization', () => {
  test('Nicht-Admin: leere Admin-Nav + Deep-Link mountet den Placeholder statt der Admin-Seite', async ({
    page,
  }) => {
    await mockApi(page);
    // Built from the same helper as the fixture table: a hand-written body here
    // would be a second description of /api/auth/me, outside the contract test.
    const member = userMe(2, 'member', false);
    await page.route(api('auth/me'), (r) =>
      r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(member) }),
    );
    await page.goto('/#/users');
    // The routeGuard falls a deep-linked admin path back to the catch-all Placeholder,
    // so the full Users page (with its "+ create" button and 403-prone data) never mounts.
    await expect(page.locator('.page-title')).toHaveText('Web-Panel nur für Admins');
    // Count only now: before the boot loader is gone there is no sidebar at all, so a
    // zero count would hold trivially. Every route is adminOnly: no nav links.
    await expect(page.locator('.sidebar')).toBeVisible();
    await expect(page.locator('.sidebar nav a')).toHaveCount(0);
  });
});
