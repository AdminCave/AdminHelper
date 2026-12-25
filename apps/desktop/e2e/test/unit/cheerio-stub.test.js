// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

import { test } from 'node:test';
import assert from 'node:assert/strict';
import { realpathSync } from 'node:fs';
import { createRequire } from 'node:module';
import { fileURLToPath, pathToFileURL } from 'node:url';

const wdio = createRequire(new URL('../../node_modules/webdriverio/package.json', import.meta.url));

// The lookup starts at webdriverio: a `file:` path written straight into `overrides` resolves
// next to webdriverio and leaves a dangling link, with a clean `npm audit`.
test('the cheerio of webdriverio is the stub, and a call says so', async () => {
  const found = realpathSync(wdio.resolve('cheerio'));
  assert.equal(found, fileURLToPath(new URL('../../stubs/cheerio/index.js', import.meta.url)));
  const { load } = await import(pathToFileURL(found).href);
  assert.throws(() => load('<p></p>'), /replaces with a stub/);
});
