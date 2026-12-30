// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

/// <reference types="node" />

import { describe, it, expect, beforeEach, afterEach, vi, type MockInstance } from 'vitest';
import { readFileSync, readdirSync, statSync } from 'fs';
import { fileURLToPath } from 'url';
import { dirname, join } from 'path';
import { get } from 'svelte/store';
import { t, language, setLanguage, resolveLanguage, tNow } from './index';
import { translations } from './dictionaries';
import type { RdpEndCode } from '../bridge/types';

// src/lib/i18n -> src
const SRC_DIR = join(dirname(fileURLToPath(import.meta.url)), '..', '..');
// Keys assembled at runtime from a suffix (t(`prefix.${x}`)); grep can't see them.
const DYNAMIC_PREFIXES = [
  'notifPrefs.scope.',
  'notifPrefs.sev.',
  // The channel settings (NotificationPrefs.svelte): notifPrefs.channel.${ch}, .target.${ch},
  // .targetLabel.${ch}, .row.${row}, .cat.${cat}, .digest.${d}.
  'notifPrefs.channel.',
  'notifPrefs.target.',
  'notifPrefs.targetLabel.',
  'notifPrefs.row.',
  'notifPrefs.cat.',
  'notifPrefs.digest.',
  'settings.mode.',
  // Weekday labels resolved via template literal (monitoring.maint.day.${d}).
  'monitoring.maint.day.',
  // The kind of a palette entry (CommandPalette.svelte, palette.kind.${entry.kind}).
  'palette.kind.',
  // Tab and period labels of the history panel (HistoryPanel.svelte, monitoring.history.tab.${name}).
  'monitoring.history.tab.',
  'monitoring.history.period.',
  'monitoring.compare.metric.',
  // The cross views (fleet/CrossView.svelte): monitoring.cross.view.${id}, .hint.${id}, .empty.${id}.
  'monitoring.cross.view.',
  'monitoring.cross.hint.',
  'monitoring.cross.empty.',
  // The states of the cross view "Backups" (fleet/BackupsCross.svelte).
  'monitoring.backups.state.',
  'monitoring.backups.badge.',
  // Bell and center (NotificationBell.svelte, pages/Notifications.svelte): notifications.empty.${tab},
  // notifications.day.${g.bucket}, notifications.severity.${n.severity}, notifications.mailbox.${m}.
  'notifications.empty.',
  'notifications.day.',
  'notifications.severity.',
  'notifications.mailbox.',
  // Labels from the vocabulary and the incident history (models/notifications.ts,
  // NotificationDetail.svelte): notifications.category.${c}, .channel.${c}, .history.${e.kind}.
  'notifications.category.',
  'notifications.channel.',
  'notifications.history.',
  // The embedded RDP session (RdpSession.svelte): rdp.end.${code}, rdp.performance.${value}.
  'rdp.end.',
  'rdp.performance.',
  // The provisioning dialog (ProvisioningDialog.svelte): infra.prov.platform.${id},
  // .reason.${reason}, .action.${action}, .port.${purpose} from the server's catalog;
  // .stage.${id}, .stageState.${state} of its progress (ProvisioningProgress.svelte).
  'infra.prov.platform.',
  'infra.prov.reason.',
  'infra.prov.action.',
  'infra.prov.port.',
  'infra.prov.stage.',
  'infra.prov.stageState.',
];

// Literal keys handed to t, $t, tNow or tr (R-2063), the names the code gives the translator; a template literal with ${…} does not match.
function collectCalledKeys(dir: string, acc: Map<string, string>): void {
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry);
    if (statSync(full).isDirectory()) collectCalledKeys(full, acc);
    else if (
      (entry.endsWith('.svelte') || entry.endsWith('.ts')) &&
      !entry.includes('.test.') &&
      entry !== 'dictionaries.ts'
    ) {
      const text = readFileSync(full, 'utf8');
      for (const m of text.matchAll(
        /(?<![\w$.])(?:\$t|tNow|tr|t)\(\s*['"`]([a-zA-Z][\w.-]*)['"`]/g,
      )) {
        acc.set(m[1], full.slice(SRC_DIR.length + 1));
      }
    }
  }
}

function collectUsedStrings(dir: string, acc: Set<string>): void {
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry);
    if (statSync(full).isDirectory()) collectUsedStrings(full, acc);
    else if ((entry.endsWith('.svelte') || entry.endsWith('.ts')) && entry !== 'dictionaries.ts') {
      for (const m of readFileSync(full, 'utf8').matchAll(/['"`]([a-zA-Z][a-zA-Z0-9._-]*)['"`]/g)) {
        acc.add(m[1]);
      }
    }
  }
}

describe('i18n engine', () => {
  beforeEach(() => {
    setLanguage('de');
  });

  it('translates known keys', () => {
    expect(get(t)('nav.dashboard')).toBe('Dashboard');
    expect(get(t)('settings.mode.local')).toBe('Lokal');
  });

  it('resolves correctly after switching language', () => {
    setLanguage('en');
    expect(get(t)('settings.mode.local')).toBe('Local');
  });

  it('replaces {placeholder} tokens with provided vars', () => {
    const translate = get(t);
    expect(translate('page.connections.count', { count: 5 })).toBe('5 Verbindung');
  });

  it('returns key itself when not found in any dict', () => {
    expect(get(t)('definitely.nonexistent.key.xyz')).toBe('definitely.nonexistent.key.xyz');
  });

  it('switches language reactively via the store', () => {
    const deLabel = get(t)('settings.mode.server');
    setLanguage('en');
    const enLabel = get(t)('settings.mode.server');
    expect(deLabel).toBe('Server');
    expect(enLabel).toBe('Server');
    // both are "Server" but the engine should not throw and store should update
    expect(get(language)).toBe('en');
  });

  it('normalizes unknown language to en', () => {
    setLanguage('fr-FR');
    expect(get(language)).toBe('en');
  });

  it('tNow resolves with current language', () => {
    setLanguage('de');
    expect(tNow('nav.dashboard')).toBe('Dashboard');
    setLanguage('en');
    expect(tNow('nav.dashboard')).toBe('Dashboard');
  });
});

describe('language without a stored value (R-0660)', () => {
  let systemLanguageSpy: MockInstance<() => string> | null = null;

  function stubSystemLanguage(value: string): void {
    systemLanguageSpy = vi.spyOn(navigator, 'language', 'get').mockReturnValue(value);
  }

  afterEach(() => {
    systemLanguageSpy?.mockRestore();
    systemLanguageSpy = null;
  });

  it('follows a German system', () => {
    stubSystemLanguage('de-DE');
    expect(setLanguage(null)).toBe('de');
    expect(get(language)).toBe('de');
    expect(resolveLanguage(null)).toBe('de');
    expect(resolveLanguage('en')).toBe('en');
    // A stored language this app does not have counts as none.
    expect(resolveLanguage('fr')).toBe('de');
  });

  it('follows an English system', () => {
    stubSystemLanguage('en-US');
    expect(setLanguage(null)).toBe('en');
    expect(get(language)).toBe('en');
  });

  it('falls back to English on any other system', () => {
    stubSystemLanguage('fr-FR');
    expect(setLanguage(null)).toBe('en');
    expect(get(language)).toBe('en');
  });

  it('starts in English on any other system before the settings load', async () => {
    stubSystemLanguage('fr-FR');
    vi.resetModules();
    const fresh = await import('./index');
    expect(get(fresh.language)).toBe('en');
  });

  it('starts in German on a German system before the settings load', async () => {
    stubSystemLanguage('de-AT');
    vi.resetModules();
    const fresh = await import('./index');
    expect(get(fresh.language)).toBe('de');
  });
});

describe('dictionary parity', () => {
  it('de and en dictionaries have exactly the same keys', () => {
    const deKeys = new Set(Object.keys(translations.de));
    const enKeys = new Set(Object.keys(translations.en));
    const missingInEn = [...deKeys].filter((k) => !enKeys.has(k)).sort();
    const missingInDe = [...enKeys].filter((k) => !deKeys.has(k)).sort();
    expect(missingInEn).toEqual([]);
    expect(missingInDe).toEqual([]);
  });

  // RdpSession.svelte shows rdp.end.${code} for every code but `closed`; the Record makes the
  // type checker name a code added to RdpEndCode without a text here.
  it('has a text in both languages for every RDP end code', () => {
    const codes: Record<Exclude<RdpEndCode, 'closed'>, true> = {
      tls: true,
      auth: true,
      logon: true,
      watchdog: true,
      redirect: true,
      desktop: true,
      panic: true,
      connect: true,
      server: true,
      network: true,
    };
    const missing = Object.keys(codes).flatMap((code) =>
      (['de', 'en'] as const)
        .filter((lang) => !translations[lang][`rdp.end.${code}`])
        .map((lang) => `${lang}:${code}`),
    );
    expect(missing).toEqual([]);
  });

  // R-2063: a missing key shows the raw key in the UI; parity alone does not see it.
  it('has a text in both languages for every literal key the code asks for', () => {
    const called = new Map<string, string>();
    collectCalledKeys(SRC_DIR, called);
    // The scan must see the code, or an empty result would pass.
    expect(called.size).toBeGreaterThan(500);
    expect(called.get('notifications.state.resolved')).toBe('lib/models/notifications.ts');
    const missing = [...called]
      .filter(([k]) => !(k in translations.de) || !(k in translations.en))
      .map(([k, file]) => `${file}: ${k}`);
    expect(missing).toEqual([]);
  });

  // Guards against re-accumulating dead keys from the web frontend (audit 2.21).
  it('has no unused translation keys', () => {
    const used = new Set<string>();
    collectUsedStrings(SRC_DIR, used);
    const dead = Object.keys(translations.de).filter(
      (k) => !used.has(k) && !DYNAMIC_PREFIXES.some((p) => k.startsWith(p)),
    );
    expect(dead).toEqual([]);
  });
});
