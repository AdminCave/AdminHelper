<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-nachlese-35 — E2E-Haertung und Desktop-Nachlese

## Problem

- **R-2074:** Die Desktop-E2E-Specs warten an vielen Stellen kuerzer als die 30 s der Testregel, klicken ueber
  `jsClick` am Hit-Test vorbei, waehlen Elemente per Position und pruefen in zwei Specs (Web, RDP) nach einer festen
  Pause nichts.
- **R-2437:** Nachlese kern-desktop-9: tote Mocks, ein von der OpenSSH-Version abhaengiger Test, ein veralteter
  Kommentar, Leerzeilen, ein Durchreicher und ein Home-Pfad am Satzende, der im Diagnosebericht stehen bleibt. Die
  beiden Doku-Punkte sind schon nachgezogen; "Hostnamen ausserhalb TERMSRV/frpc bleiben" ist eine getroffene
  Entscheidung und bleibt.

## Ziel und Nicht-Ziele

Nur Tests, Test-Selektoren (`data-field` an Formularfeldern) und die genannten Nits. Kein sichtbares Verhalten, keine
API. Ausnahme: der Diagnosebericht ersetzt den Home-Pfad auch vor einem Satzpunkt.

## Doku-Impact

Keine Seite unter `docs/`; ein Changelog-Fragment fuer den Diagnosebericht.

## Risiken

Echte Klicks koennen Ueberdeckungen zeigen, die `jsClick` bisher verbarg; wo eine bleibt, behaelt die Stelle den
JS-Klick mit Begruendung. Nachweis ist der GUI-Teil der Desktop-E2E auf der Lane-VM vor dem Merge.
