// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// Live: open an RDP connection through the GUI. On Linux the desktop always shows
// a password prompt for RDP first (this also exercises that journey); confirming
// it runs the preflight + spawns xfreerdp3 to the target. The desktop launches
// xfreerdp3 as an external process, so the orchestrator (desktop_e2e_connect.sh)
// verifies from the target side via the xrdp log.

import { existsSync } from 'node:fs';
import { join } from 'node:path';

import { login, connectByName, waitForConnRows, click } from '../lib/live.js';

describe('Open an RDP connection through the GUI', () => {
  it('launches xfreerdp3 to the target after the password prompt', async () => {
    await login();

    await $('.sidebar-nav [data-nav="connections"]').click();
    await waitForConnRows();

    await connectByName('rdp-direct'); // -> RDP password prompt

    await $('.pw-panel').waitForExist({ timeout: 30000 });
    await $('.pw-panel input[type="password"]').setValue('e2e');
    await click(await $('.pw-panel .btn.primary')); // Verbinden -> preflight + xfreerdp3

    // The orchestrator's watcher sets the mark once the session client reached xrdp; the app's
    // reachability probe and its credential check do not set it.
    const marks = process.env.AH_RDP_MARKS;
    if (!marks) {
      throw new Error('AH_RDP_MARKS is not set: run through scripts/tests/desktop_e2e_connect.sh');
    }
    await browser.waitUntil(async () => existsSync(join(marks, 'client')), {
      timeout: 30000,
      interval: 500,
      timeoutMsg: 'the session client of the app never reached xrdp',
    });
  });
});
