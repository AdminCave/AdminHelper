// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

import { describe, it, expect } from 'vitest';
import { isValidPort, isValidInterval } from './portInterval';

describe('isValidPort (R-2207)', () => {
  it.each([1, 22, 65535])('accepts %s', (v) => expect(isValidPort(v)).toBe(true));
  it.each([null, undefined, 0, -1, 65536, 1.5, NaN, Infinity, '22'])('rejects %s', (v) =>
    expect(isValidPort(v)).toBe(false),
  );
});

describe('isValidInterval (R-2207)', () => {
  it.each([1, 5, 1440])('accepts %s', (v) => expect(isValidInterval(v)).toBe(true));
  it.each([null, undefined, 0, -1, 1441, 1.5, NaN, Infinity, '5'])('rejects %s', (v) =>
    expect(isValidInterval(v)).toBe(false),
  );
});
