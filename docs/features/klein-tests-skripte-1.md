<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-tests-skripte-1 — Testcode-Audit Skripte, Teil A (R-2273, R-2274)

Quelle: Testcode-Audit 2026-12-09, Zuschnitt `scripts-tests` (`.ah-out/audit/tests/scripts-tests.md`, lokal). Nur
Testcode in `scripts/tests/install_test.sh`; kein Produktcode, keine API, keine Migration.

## Problem
- **R-2273 (TSH-02):** Der Tamper-Test nimmt `Signatur ungueltig` oder `Checksumme` an. Die Signaturprüfung von
  `install.sh` ließe sich entfernen, ohne dass ein Test rot wird, weil die Checksummenprüfung den Fall mitfängt.
- **R-2274 (TSH-03):** Jeder Bootstrap-Test trägt `--ref vX.Y.Z`. Die Auflösung über `releases/latest` und der
  `raw_fetch`-Zweig für einen Branch-Ref laufen nie.

## Ziel & Nicht-Ziele
Ziel: beide Zeilen als Test, der grün ist und den Fund fängt (Gegenprobe je Beweis-Instrument). Nicht-Ziele:
Produktcode ändern; Fälle, die das Produkt heute verfehlt (Tag außerhalb `vX.Y.Z`, R-1980).

## Zugeschnitten und zurückgestellt
Die übrigen zehn Zeilen des Zugs sind ohne Produkt- oder Stack-Lauf nicht grün zu bauen und wandern mit
`zurückgestellt --until` zu ihren Produktzeilen:
- R-2366 (R-1979), R-2367 (R-1981), R-2370 (R-2104), R-2371 (R-2103), R-2372 (R-2097, R-2220, R-2101), R-2373 (R-2099,
  R-2098): der neue Fall wäre rot, bis die Produktzeile das Verhalten ändert.
- R-2368 (R-2108, R-1983): die Messung in `run.sh` ist eine Änderung am Lauf selbst, die zwei CI-Zeilen mitbestimmen.
- R-2272, R-2275, R-2369: nur im echten Stack bzw. auf einer VM zu verifizieren (`backup_restore_test.sh`,
  `upgrade_path_test.sh`); ohne Lauf wäre ein neues Beweis-Instrument ungeprüft.

## Betroffene Komponenten & Dateien
`scripts/tests/install_test.sh` (Komponente `scripts`).

## Trade-offs
Die Checksummen-Variante des Tamper-Falls (Tarball nach dem Signieren geändert) bleibt als eigener Fall, damit beide
Meldungen je für sich festgehalten sind. Der Branch-Ref läuft gegen `AH_RAW_BASE` mit `file://`, wie die übrigen
Fixtures gegen `AH_API_BASE` und `AH_DL_BASE`.

## Risiken & Rollback
Nur Testcode; Rollback ist ein Revert des Commits.

## Doku-Impact
Keine.

## Offene Fragen
Keine.
