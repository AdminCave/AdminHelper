// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

import '@testing-library/jest-dom/vitest';
import { configure } from '@testing-library/dom';
import { vi } from 'vitest';
// Rule in .claude/rules/testing.md ("Fristen"): wait on a condition for at least 30 s, never a short
// fixed deadline. A passing test returns as soon as the condition holds, only a hang costs the 30 s.
configure({ asyncUtilTimeout: 30_000 });
// vi.waitFor does not read asyncUtilTimeout: vitest gives it a 1 s default, so give it the same 30 s
// unless the call passes its own deadline.
const waitForWithDeadline = vi.waitFor.bind(vi);
vi.waitFor = ((callback, options) =>
  waitForWithDeadline(
    callback,
    typeof options === 'number' ? options : { timeout: 30_000, ...options },
  )) as typeof vi.waitFor;
