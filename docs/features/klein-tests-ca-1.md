<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-tests-ca-1 — Testcode-Audit CA-Issuer (R-2256, R-2257, R-2319, R-2320, R-2321, R-2322, R-2323, R-2399)

Quelle: Testcode-Audit 2026-12-09, Zuschnitt `pki-web` (TPW-03/04/17–20/23/24). Nur pytest-Testcode unter
`apps/ca-issuer/tests/`; kein Produktcode, keine API, keine Migration.

## Problem
- **R-2256:** Der Fuzz-Kontext `verified_with_cert` legt ein selbstsigniertes Blatt vor und scheitert an der
  Identitätsprüfung (403); der Pfad dahinter bleibt ungefuzzt.
- **R-2257, R-2322:** Der Mock wirft `AssertionError`, den das `except Exception` des Produkts schluckt; der Test
  „ohne URL geloggt“ arbeitet mit einem Fehler ohne URL.
- **R-2319:** `conftest.py` setzt nur zwei von neun gelesenen Variablen; der Lifespan liest den Rest aus der Shell.
- **R-2320:** Nebenläufigkeitstests mit 10-s-Fristen und `sleep(0.5)` als Negativbeweis.
- **R-2321:** `KeyUsage` und Kritikalität prüft kein Test direkt.
- **R-2323:** Re-Mint-Schwelle nur bei 0 % und 82 %, kaputtes PEM nie; drei Verweigerungen der Rotation ohne Test.
- **R-2399:** breite 4xx-Bereiche, umask-abhängige Modi, 10-s-Frist, eine Tautologie.

## Ziel & Nicht-Ziele
Ziel: jede Zeile hat einen Test, der an der benannten Eigenschaft rot wird (Gegenprobe je Task). Nicht-Ziele:
Produktcode ändern.

## Zugeschnitten und zurückgestellt
- R-2399, `pytest-randomly`: steht in keiner Komponente; eine Abhängigkeit zu ergänzen ist Kevins Entscheidung.
- R-2323: die vierte Verweigerung (`--no-cross` bei vorhandenem Cross-Zertifikat) ist ohne Produktnaht nicht
  erreichbar (der Zustand wird vorher abgelehnt); `storage.py:78` nutzt die echte Uhr, die Tests altern das Blatt
  über `pki._now` und lesen mit der echten Uhr.
- Befund fürs Produkt: Dateimodi in `rotation._replace` hängen vom umask ab (`os.open(..., mode)` ohne `fchmod`); der
  Test pinnt umask 022.

## Betroffene Komponenten & Dateien
Komponente `ca-issuer`, nur Tests: `test_inventory.py`, `test_cli.py` (T1); `test_pki.py` (T2); `conftest.py`,
neu `test_conftest_env.py` (T3); `test_schemathesis.py` (T4); `test_db_token_store.py`, `test_enroll_renew.py`,
`test_entrypoint.py`, `test_frps_cert.py` (T5); `test_gateway_cert.py`, `test_root_rollover.py` (T6).

## Doku-Impact
Keine (nur Tests).

## Risiken & Rollback
Gering; jede Task ist ein Commit und einzeln zurücknehmbar. Offene Fragen: keine.
