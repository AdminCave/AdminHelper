// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

export const PORT_MIN = 1;
export const PORT_MAX = 65535;
export const INTERVAL_MIN = 1;
export const INTERVAL_MAX = 1440;

export function integerIn(value: unknown, min: number, max: number): value is number {
  return typeof value === 'number' && Number.isInteger(value) && value >= min && value <= max;
}

// The server takes 1..65535 for every port (Port in frp/schemas.py, connections/schemas.py).
export function isValidPort(value: unknown): value is number {
  return integerIn(value, PORT_MIN, PORT_MAX);
}

// Rust takes any u32; 1..1440 (one day) is the range the settings field has always offered.
export function isValidInterval(value: unknown): value is number {
  return integerIn(value, INTERVAL_MIN, INTERVAL_MAX);
}
