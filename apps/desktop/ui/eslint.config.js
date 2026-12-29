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
    ignores: ['dist/**', 'node_modules/**', 'public/**'],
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
      // Svelte-5-Runes: nackte Ausdrücke in $effect (z. B. `activePeriod;`)
      // registrieren reaktive Dependencies. ESLint erkennt das nicht und
      // meldet sie fälschlich als unused-expression.
      '@typescript-eslint/no-unused-expressions': 'warn',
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
  // tests and mockups: a describe block is one function.
  {
    ignores: ['**/*.test.ts', 'src/test/**', 'src/mockups/**'],
    rules: {
      'max-lines': ['error', { max: 1292 }], // terminals.ts
      'max-lines-per-function': ['error', { max: 85 }], // MonChart.svelte
      complexity: ['error', { max: 51 }], // ExceptionDialog.svelte
    },
  },
  {
    // Data, not logic: one line per string or field.
    files: ['src/lib/i18n/dictionaries.ts', 'src/lib/api/types.ts'],
    rules: { 'max-lines': 'off' },
  },
];
