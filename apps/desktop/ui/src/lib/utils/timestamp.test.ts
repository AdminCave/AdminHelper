// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

import { describe, it, expect } from 'vitest';
import { parseServerTime, withZone } from './timestamp';

describe('parseServerTime', () => {
  const utc = Date.UTC(2026, 0, 2, 3, 4, 5);

  it('reads a timestamp without a zone as UTC', () => {
    expect(parseServerTime('2026-01-02T03:04:05').getTime()).toBe(utc);
  });

  it('keeps Z and numeric offsets', () => {
    expect(parseServerTime('2026-01-02T03:04:05Z').getTime()).toBe(utc);
    expect(parseServerTime('2026-01-02T03:04:05+00:00').getTime()).toBe(utc);
    expect(parseServerTime('2026-01-02T05:04:05+02:00').getTime()).toBe(utc);
    expect(parseServerTime('2026-01-02T05:04:05+0200').getTime()).toBe(utc);
  });

  it('adds Z only where no zone is there', () => {
    expect(withZone('2026-01-02T03:04:05')).toBe('2026-01-02T03:04:05Z');
    expect(withZone('2026-01-02T03:04:05+00:00')).toBe('2026-01-02T03:04:05+00:00');
  });

  it('gives an invalid date for garbage', () => {
    expect(Number.isNaN(parseServerTime('nope').getTime())).toBe(true);
  });
});
