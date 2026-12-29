// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

import js from '@eslint/js';
import svelte from 'eslint-plugin-svelte';
import tseslint from 'typescript-eslint';
import globals from 'globals';
import svelteParser from 'svelte-eslint-parser';

export default [
  {
    ignores: ['dist/**', 'node_modules/**', 'playwright-report/**', 'test-results/**', 'public/**'],
  },
  js.configs.recommended,
  ...tseslint.configs.recommended,
  ...svelte.configs['flat/recommended'],
  {
    languageOptions: {
      globals: {
        ...globals.browser,
        ...globals.node,
      },
    },
  },
  {
    files: ['**/*.svelte'],
    languageOptions: {
      parser: svelteParser,
      parserOptions: {
        parser: tseslint.parser,
        extraFileExtensions: ['.svelte'],
      },
    },
  },
  {
    rules: {
      // error, nicht warn: eine Warnung, die niemand liest, ist kein Gate — und
      // ein verwaister Import oder eine tote Variable ist der billigste Fund,
      // den ein Werkzeug liefern kann — erster Baustein der Finder-Werkzeugschicht
      // (Stufe 9 F0), gebaut in Stufe 1. Der _-Präfix entschuldigt nur
      // ungenutzte Argumente, keine Variablen: modul-private Stores heissen hier
      // ebenfalls _store, und ein toter _store soll der Regel auffallen.
      '@typescript-eslint/no-unused-vars': ['error', { argsIgnorePattern: '^_' }],
      '@typescript-eslint/no-explicit-any': 'error',
      'no-empty': ['warn', { allowEmptyCatch: true }],
      'no-undef': 'off',
      'svelte/valid-compile': 'error',
      // {@html} bypasses Svelte's escaping; a place that needs it disables the rule
      // on that line, with the reason why its input is safe.
      'svelte/no-at-html-tags': 'error',
    },
  },
  // Size and complexity as a ratchet (R-0726): each limit is today's largest value. Whoever
  // splits the largest one lowers the limit; raise one only with the reason beside it. Not for
  // tests: a describe block is one function.
  {
    ignores: ['**/*.test.ts', 'tests/**'],
    rules: {
      'max-lines': ['error', { max: 625 }], // Notifications.svelte
      'max-lines-per-function': ['error', { max: 61 }], // idle.ts
      complexity: ['error', { max: 18 }], // FrpConfigModal.svelte
    },
  },
  {
    // Data, not logic: one line per string.
    files: ['src/lib/i18n/dictionaries.ts'],
    rules: { 'max-lines': 'off' },
  },
  {
    files: ['tests/**/*.ts', 'playwright.config.ts'],
    languageOptions: {
      globals: { ...globals.node },
    },
  },
];
