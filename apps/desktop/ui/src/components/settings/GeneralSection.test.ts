// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// The language select of the general settings has an accessible name (R-2205).
import { describe, it, expect, beforeAll, afterEach } from 'vitest';
import { render, cleanup, screen } from '@testing-library/svelte';
import { setLanguage, tNow } from '$lib/i18n';
import GeneralSection from './GeneralSection.svelte';

beforeAll(() => setLanguage('de'));
afterEach(() => cleanup());

describe('GeneralSection', () => {
  it('finds the language select by its name', () => {
    render(GeneralSection, {
      mode: 'local',
      language: 'en',
      storePasswords: false,
      allowSelfSignedCerts: false,
    });
    const select = screen.getByRole<HTMLSelectElement>('combobox', {
      name: tNow('settings.section.language'),
    });
    expect(select.value).toBe('en');
  });
});
