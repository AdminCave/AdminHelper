<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# kern-ca-17 — CA-Issuer: Schlüsseltyp, Erneuerungsquote, Root-Passphrase

Roadmap R-2016, R-2018, R-2019.

## Problem
- **R-2016:** `pki.sign_leaf` übernimmt den öffentlichen Schlüssel aus dem CSR, ohne Typ und Kurve zu prüfen. Alle
  Clients (Agent `internal/enroll`, Desktop `enrollment.rs`) erzeugen ECDSA P-256; der Issuer soll nur das annehmen.
- **R-2018:** Eine Erneuerung legt je Aufruf eine Zeile in `issued_certificates` an; je Gerätelinie gibt es keine
  Obergrenze.
- **R-2019:** Eine neue Root-Passphrase wird nur auf „nicht leer“ geprüft; die Terminal-Eingabe von `cli.py` wird,
  anders als die Datei (`config._secret`), nicht getrimmt.

## Ziel & Nicht-Ziele
- Ziel: CSR nur mit ECDSA P-256 (sonst 403 wie jeder andere ungültige CSR); höchstens `RENEWALS_PER_LINE` je `RENEWAL_WINDOW`
  (10) Erneuerungen je Linie in 24 h, darüber `RenewalRefused`; neue Root-Passphrasen (Erstanlage in
  `storage.ensure_hierarchy`, `rotation.stage_root`) mindestens 20 Zeichen; Terminal-Eingabe getrimmt wie die Datei.
- Nicht-Ziel: bestehende Root-Passphrasen nachträglich prüfen (laufende Installationen starten weiter); ein anderes
  Verschlüsselungsformat für `root.key.enc` (offene Frage unten); neue DB-Spalten oder Indizes.

## Betroffene Komponenten & Dateien
`apps/ca-issuer/app/pki.py` (`sign_leaf`), `app/db.py` (`DbTokenStore.renew`), `app/tokens.py`
(`InMemoryTokenStore.renew`), `app/storage.py` (`ensure_hierarchy`), `app/rotation.py` (`stage_root`), `app/cli.py`
(`_ask_passphrase`), Tests unter `apps/ca-issuer/tests/`.

## Datenmodell / API / Migrationen
Keine Migration: die Quote zählt vorhandene Zeilen (`line_id`, `created_at`). API unverändert; abgelehnte
Erneuerungen liefern den bestehenden Fehler. `init-secrets.sh` erzeugt 64 Hex-Zeichen und erfüllt die Mindestlänge.

## Trade-offs & Alternativen
- Quote statt Mindestalter: ein Mindestalter bräche die Erneuerung nach einem verlorenen Antwortpaket; zehn je Tag
  lässt Wiederholungen zu. Empfehlung: Quote.
- KDF-Stärke von `root.key.enc`: `cryptography` setzt für PKCS8/PEM keine Rundenzahl (Probe 2026-12-10:
  `encryption_builder` nur für OpenSSH und PKCS12). Ein stärkeres KDF hieße Formatwechsel mit Migration der Datei:
  Kevins Entscheidung, eigene Roadmap-Zeile.

## Risiken & Rollback
Ein Client mit anderem Schlüsseltyp würde abgelehnt (keiner bekannt). Zu enge Quote → Geräte ohne Erneuerung; 10/24 h
liegt weit über dem regulären Takt. Rollback: Revert der Task-Commits.

## Doku-Impact
`docs/admin/installation.html` + EN (Tabelle `CA_ROOT_PASSPHRASE`: Mindestlänge bei Erstanlage),
`docs/admin/betrieb.html` + `docs/en/admin/operations.html` (Root-Wechsel `stage`), `changelog.d/kern-ca-17.md`.

## Offene Fragen
- KDF-Format von `root.key.enc` (siehe Trade-offs): Kevin, eigene Zeile.
