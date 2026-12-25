// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// Stands in for cheerio (package.json `overrides`), see "Dependencies" in ../../README.md.
export function load() {
  throw new Error(
    'getHTML() needs cheerio, which this suite replaces with a stub (apps/desktop/e2e/README.md)',
  );
}
