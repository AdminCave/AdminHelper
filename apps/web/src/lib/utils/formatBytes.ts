// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

const UNITS = ['B', 'KB', 'MB', 'GB', 'TB', 'PB'];

export function formatBytes(bytes: number): string {
  if (bytes === 0) return '0 B';
  // Clamped both ways: below one byte the log is negative, beyond PB there is no unit left.
  const i = Math.min(Math.max(Math.floor(Math.log(bytes) / Math.log(1024)), 0), UNITS.length - 1);
  return parseFloat((bytes / Math.pow(1024, i)).toFixed(1)) + ' ' + UNITS[i];
}
