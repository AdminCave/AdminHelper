// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// A zone at the end: Z, +hh:mm, -hh:mm or +hhmm.
const ZONE = /(Z|[+-]\d\d:?\d\d)$/;

/** The timestamp with a zone: services before R-0202 send UTC without one, which `new Date`
 *  would read as local time; one with a zone (Z or an offset) is kept as it is. */
export function withZone(iso: string): string {
  return ZONE.test(iso) ? iso : `${iso}Z`;
}

export function parseServerTime(iso: string): Date {
  return new Date(withZone(iso));
}
