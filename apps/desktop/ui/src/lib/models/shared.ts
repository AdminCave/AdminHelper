// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

import { tNow } from '$lib/i18n';
import { integerIn } from './portInterval';

/** Result of a form/model validation: ok, plus an optional message when not ok. */
export interface ValidationResult {
  ok: boolean;
  message?: string;
}

/** Parse a comma-separated tag string into trimmed, de-duplicated, non-empty tags.
 * The single source (audit 2.22): connection.ts's copy skipped the Set dedup, so the
 * launcher editor let you add duplicate tags while the infra hub didn't. */
export function parseTags(raw: string): string[] {
  return [
    ...new Set(
      raw
        .split(',')
        .map((tag) => tag.trim())
        .filter((tag) => tag.length > 0),
    ),
  ];
}

export interface NumberRange {
  min: number;
  max?: number;
}

/** Why a number field cannot be saved; an emptied one is null. */
export function numberError(v: number | null, { min, max }: NumberRange): string | undefined {
  if (integerIn(v, min, max ?? Infinity)) return undefined;
  return max === undefined
    ? tNow('validation.number.min', { min })
    : tNow('validation.number.range', { min, max });
}
