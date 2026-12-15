// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

import { describe, it, expect } from 'vitest';
import { formatBytes } from './formatBytes';

describe('formatBytes', () => {
  it('formats the everyday sizes as before', () => {
    expect(formatBytes(0)).toBe('0 B');
    expect(formatBytes(1023)).toBe('1023 B');
    expect(formatBytes(1536)).toBe('1.5 KB');
    expect(formatBytes(3 * 1024 ** 3)).toBe('3 GB');
  });

  it('names terabytes and petabytes', () => {
    expect(formatBytes(1024 ** 4)).toBe('1 TB');
    expect(formatBytes(5 * 1024 ** 5)).toBe('5 PB');
  });

  it('never ends in undefined, below one byte or beyond the largest unit', () => {
    expect(formatBytes(0.5)).toBe('0.5 B');
    expect(formatBytes(2 ** 60)).toBe('1024 PB');
  });
});
