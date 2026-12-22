<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# kern-ca-19 — Root-Passphrase nach der Installation

Roadmap: R-2014.

## Problem / Motivation
`init-secrets.sh` erzeugt bei einer frischen Installation `CA_ROOT_PASSPHRASE` und schreibt sie in `.env`. Die
Passphrase braucht der `ca-issuer` nur beim ersten Start; danach soll sie aus `.env` verschwinden und getrennt
aufbewahrt werden (`.env.example`, `docs/admin/betrieb.html`). Die Zusammenfassung am Ende von `install.sh` sagt das
nicht, also bleibt die Passphrase in der Regel dauerhaft in `.env` und als Secret-Datei im laufenden `ca-issuer`.

## Ziel & Nicht-Ziele
- Ziel: Steht nach der Installation ein Wert für `CA_ROOT_PASSPHRASE` in `.env`, nennt die Zusammenfassung die drei
  Schritte: Passphrase getrennt sichern (Passwortmanager), den Wert in `.env` leeren (die Zeile bleibt), `docker
  compose up -d`.
- Nicht-Ziel: die Passphrase automatisch entfernen oder an einen anderen Ort schreiben (offene Frage 1).
- Nicht-Ziel: Hinweise in `update.sh` (ein Update erzeugt keine neue Passphrase).

## Betroffene Komponenten & Dateien
- `scripts/install.sh` (Abschnitt „Zusammenfassung“ am Ende).
- `scripts/tests/install_test.sh` (Fall 1 prüft die Zusammenfassung; die Stub-Version von `init-secrets.sh` schreibt
  dafür einen Wert).
- Doku: `docs/admin/installation.html`, `docs/en/admin/installation.html`, `changelog.d/kern-ca-19.md`.

## Datenmodell / API / Migrationen
Keine.

## Externe Integrationen
Keine (Compose-Secret aus der Umgebung wie bisher).

## Trade-offs & Alternativen
- Hinweis in der Zusammenfassung (empfohlen): ändert nichts am Betrieb; der Admin entscheidet, wann er die
  Passphrase sichert.
- Automatisch leeren nach dem ersten gesunden Start: Die Passphrase stünde dann nur noch in der Ausgabe des
  Installationslaufs; geht sie verloren, ist keine Rotation der Zwischenzertifikate und kein Root-Wechsel mehr möglich.
  Nicht empfohlen.

## Risiken & Rollback
Nur Text am Ende eines erfolgreichen Laufs; Rollback per Revert.

## Doku-Impact
Die Installationsanleitung (DE + EN) nennt den Schritt nach der Installation; Changelog-Fragment.

## Offene Fragen
1. Soll `install.sh` die Passphrase später selbst aus `.env` entfernen? Empfehlung: nein (siehe Trade-offs).
