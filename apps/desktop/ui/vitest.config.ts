// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

import { defineConfig } from 'vitest/config';
import { svelte } from '@sveltejs/vite-plugin-svelte';
import { svelteTesting } from '@testing-library/svelte/vite';
import path from 'node:path';

export default defineConfig({
  // svelteTesting() resolves the browser build so tests can mount real
  // components (not just SSR), enabling component-level regression tests.
  plugins: [svelte(), svelteTesting()],
  resolve: {
    alias: {
      $lib: path.resolve(__dirname, './src/lib'),
    },
  },
  test: {
    environment: 'jsdom',
    // Node >= 25 ships its own localStorage, which without --localstorage-file
    // shadows the one jsdom installs and throws on clear() (Node 26 in CI).
    execArgv: ['--no-experimental-webstorage'],
    globals: false,
    include: ['src/**/*.test.ts'],
    setupFiles: ['./vitest.setup.ts'],
    // Upper bounds, not expectations: above asyncUtilTimeout in vitest.setup.ts, so a test does not
    // end before its own wait does, and wide enough for a busy host, where mounting a large page
    // alone takes tens of seconds.
    testTimeout: 90_000,
    hookTimeout: 90_000,
    // @vitest/coverage-v8 is a devDependency but was never wired up, so the 0%-coverage blind spots
    // (connectFlow, stores) stayed invisible. `npm run test:coverage` now surfaces them. No threshold
    // gate here — enforcing one (and in CI) is a separate call once coverage is raised (6.122).
    coverage: {
      provider: 'v8',
      include: ['src/lib/**/*.ts', 'src/components/**/*.svelte'],
      exclude: ['src/lib/**/types.ts', 'src/lib/i18n/dictionaries.ts'],
    },
  },
});
