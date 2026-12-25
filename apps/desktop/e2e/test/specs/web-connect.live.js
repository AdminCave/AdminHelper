// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// Live: open a Web connection through the GUI. The desktop calls open::that(url)
// (xdg-open) — an external launch, not the webview. The orchestrator
// (desktop_e2e_connect.sh) puts an xdg-open shim on PATH that fetches the URL, so
// it verifies from the target side via the nginx access log.

import { existsSync, readFileSync } from 'node:fs';

import { login, connectByName, waitForConnRows } from '../lib/live.js';

describe('Open a Web connection through the GUI', () => {
  it('launches the browser for the seeded web target on connect', async () => {
    await login();

    const nav = await $$('.sidebar-nav .sidebar-item'); // dashboard / connections / infrastructure
    await nav[1].click();
    await waitForConnRows();

    await connectByName('web-direct'); // -> open::that(url) -> xdg-open shim

    // The shim writes the address it was asked to open.
    const log = process.env.AH_XDG_LOG;
    if (!log) throw new Error('AH_XDG_LOG is not set: run through scripts/tests/desktop_e2e_connect.sh');
    await browser.waitUntil(
      async () => existsSync(log) && readFileSync(log, 'utf8').includes('http://127.0.0.1:8080'),
      { timeout: 30000, timeoutMsg: 'the app never asked xdg-open for the web target' },
    );
  });
});
