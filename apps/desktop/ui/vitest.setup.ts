// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

import '@testing-library/jest-dom/vitest';
import { configure } from '@testing-library/dom';
// Rule in .claude/rules/testing.md ("Fristen"): wait on a condition for at least 30 s, never a short
// fixed deadline. A passing test returns as soon as the condition holds, only a hang costs the 30 s.
configure({ asyncUtilTimeout: 30_000 });
