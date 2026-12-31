<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-nachlese-54: Aufräumen in den frpc-Tests

## Problem (R-2684)
Tests in `apps/desktop/src-tauri/src/frpc/tests.rs` entfernen ihr Verzeichnis am Ende selbst, obwohl der Wächter aus
`scratch_dir` das beim Drop tut, auch nach einem roten Test.

## Ziel und Nicht-Ziele
Die doppelten Aufrufe streichen. Kein anderer Test, kein Produktcode.

## Risiken, Doku
Keine; reiner Testcode.
