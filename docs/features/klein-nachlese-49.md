<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# Nachlese 49: Ausnahme-Dialog, Mute-Test, Kommentare und Spec-Sätze

## Problem je Zeile

- **R-2666:** `test_a_mute_lies_in_the_next_seven_days` legt seine Zeitpunkte beim Sammeln fest. Läuft die Suite länger
  als eine Stunde, liegt `beyond-7-days` wieder in der erlaubten Spanne und der Test ist rot.
- **R-2655:** Ist im Ausnahme-Dialog einmal eine weite Geltung gewählt, zählen auch die engen Geltungen aus der Liste
  aller Objekte. Die ist bei `OBJECT_PAGES_MAX` Seiten abgeschnitten, Objekte des Servers können darin fehlen.
- **R-2654:** Zwei Kommentare nennen den alten Ort von `TOP_KEYS` und von `start_frps`/`check_frps`.
- **R-2655, R-2667:** Zwei Spec-Sätze sagen mehr, als gilt (Nachfiltern im Client; nur Linux betroffen).

## Ziel und Nicht-Ziele

Die vier Funde beheben. Keine andere Zählung, keine neue Abfrage, kein Verhalten am Server.

## Betroffene Komponenten

server (nur Test), desktop-ui (ExceptionDialog), Kommentare in `docker-compose.yml` und
`scripts/tests/box_serverbox.sh`, zwei Specs unter `docs/features/`.

## Risiken und Rollback

Gering. Die engen Geltungen nehmen die Objekte des einen Servers, sobald sie da sind, sonst wie bisher.
Rollback per Revert.

## Doku-Impact

Keine Seite unter `docs/`, nur ein Changelog-Fragment für den Dialog.
