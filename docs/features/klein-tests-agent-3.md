<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-tests-agent-3 — Testcode-Audit Agent, Teil 1 (R-2258, R-2326, R-2327, R-2329, R-2330, R-2401, R-2404, R-2405)

Quelle: Testcode-Audit 2026-12-09, Zuschnitt `agent-a` (`.ah-out/audit/tests/agent-a.md`, lokal). Nur Tests und ein
Testhelfer; kein Produktcode, keine API, keine Migration.

## Problem
- **R-2258 (TGA-01):** Jeder Issuer-Fake in `enroll` und `provision` antwortet mit Platzhaltertext (`"leaf+int"`,
  `"fullchain"` …, 17 Stellen) statt PEM; `TestRenewSwapsIdentity` zählt eine funktionierende Identität, die durch
  Nicht-PEM ersetzt wird, als Erfolg. Kein Test lädt die gespeicherte Identität nach `Store`/`Renew` wieder.
- **R-2326 (TGA-04):** `TestFetchMissingSignature` scheitert schon an der fehlenden `SHA256SUMS`; der Fall „oversized
  file“ hält die Größengrenze nicht fest; die Ablehnungstests prüfen keine Ursache.
- **R-2327 (TGA-05):** Die deb-Maintainer-Skripte werden nur auf Exit 0 ohne systemd geprüft, nicht auf Zustand oder
  Aufrufe wie die rpm- und pkg-Skripte.
- **R-2401 (TGA-06):** Die Sandbox der deb-Skripte (`rm -rf` in `postrm`) ist ein Textersatz von `/etc/`; ein Wächter
  gegen nicht umgelenkte Pfade fehlt (der pkg-Test hat ihn).
- **R-2329 (TGA-08):** Über die zwölf Stellen von R-2027 hinaus: ein Zeitvergleich mit 100 ms Spielraum, sechs
  Wartestellen mit 1–1,5 s, weitere mit 2–10 s, entgegen der 30-s-Regel (`.claude/rules/testing.md`).
- **R-2330 (TGA-09):** Der Rückgabevertrag von `runOnce` (dauerhafter Fehler ⇒ Fehler, vorübergehender ⇒ nil) ist
  ungetestet; jeder Aufruf verwirft den Rückgabewert.
- **R-2404 (TGA-15):** `1.2.3.4` als Platzhalteradresse (15 Stellen in `frpc`) statt RFC 5737.
- **R-2405 (TGA-16):** Kein Fuzz-Test; drei Parser nehmen Text von außerhalb des Hosts entgegen
  (`checkServerConfig`/`withFrpsTLSName`, `Verify`/`parseSums`/`ParseVersion`, Login-Handler und `Parse` des
  frps-Plugins).

## Ziel & Nicht-Ziele
Ziel: die genannten Tests sagen, was sie behaupten, und sind auf heutigem Verhalten grün. Nicht-Ziele (YAGNI):
- Kein Test, der erst mit einem Produktfix grün wird: ein roter Stand wird nicht committet. Die Negativfälle zu
  AGT-01 (Blatt passt nicht zum Schlüssel, Kette prüft das Blatt nicht, `Renew` lässt die alte Identität stehen) und
  der Aufrufprotokoll-Test zu AGT-02 (`prerm upgrade` stoppt `frpc.service` nicht) gehören in den Zug `kern-agent-36`
  (R-1960, R-2021) und entstehen dort rot-zuerst; der Helfer aus T1 liefert die Basis.
- Kein neuer Produktcode, keine Nähte in Produktdateien.
- Fuzz-Funde sind Produktbefunde und werden eigene Roadmap-Zeilen (kein Fix in diesem Zug).

## Nicht in diesem Zug
Sieben Zeilen des Zuges fahren nicht mit (Begründung je Zeile in der Roadmap-Notiz): R-2324, R-2328, R-2331, R-2402
(Tests würden Produktverhalten festschreiben oder brauchen eine Naht im Produktcode, das erst R-2022, R-2023, R-1953,
R-2149 entscheiden), R-2332 (Workflow und Harness: Kevins Bereich), R-2325 (nur auf Windows lauffähig, Naht im
Produktcode nötig) und R-2403 (baut auf T1 auf: bestehende Test-PKIs auf `testpki` umstellen).

## Betroffene Komponenten & Dateien
`apps/agent` (nur `*_test.go` und das neue Test-Paket `internal/testpki`):
- T1/T2: `internal/testpki/testpki.go` (neu, SPDX), `internal/enroll/{enroll,renew,enroll_windows}_test.go`,
  `internal/provision/provision_test.go`.
- T3: `internal/selfupdate/fetch_test.go`.
- T4: `cmd/adminhelper-agent/run_test.go`, `internal/enroll/{renew,lock}_test.go`, `internal/frpc/{sync_flow,lock}_test.go`.
- T5: `cmd/adminhelper-agent/packaging_deb_test.go`.
- T6: `internal/frpc/{sync_flow,apply}_test.go`.
- T7: je eine neue `*_fuzz_test.go` in `internal/frpc`, `internal/selfupdate`, `internal/frpspolicy`.

## Datenmodell / API / Migrationen
Keine. `testpki` importiert `enroll` nicht (Importzyklus bei internen Tests) und liefert drei PEM-Strings; die Tests
bauen daraus ihre `IssueResponse`.

## Externe Integrationen
Keine. `go test -fuzz`-Verhalten (Seed-Korpus läuft als normaler Test): <https://go.dev/doc/security/fuzz/>.

## Trade-offs & Alternativen
- T1/T2 trennen den Helfer samt `enroll` von `provision`, weil beide Dateien groß sind und `provision` zusätzlich ein
  echtes Blatt über „fullchain“ legt (`provisionedOnce`): dort fällt Hilfscode weg. Empfehlung: zwei Tasks.
- Fristen in T4 auf 30 s anheben statt injizierter Uhr: die Wartestellen enden im Gutfall sofort; nur die zwei
  Zeitvergleiche bekommen einen in der Goroutine genommenen Zeitpunkt.
- Fuzz in der PR-CI nur als Seed-Lauf; ein zeitlich begrenzter Fuzz-Lauf im Wochenlauf wäre Harness (Kevins Bereich).

## Risiken & Rollback
Nur Testcode. Zwei Risiken: Echte ECDSA-Schlüssel je Test kosten Laufzeit (gering); `enroll_windows_test.go` ist
nur in `agent-windows` lauffähig und bleibt lokal „nicht verifiziert“ (Ergebnis in der PR-CI). Jede Task ist einzeln
zurücknehmbar.

## Doku-Impact
Keine (nur Tests).

## Offene Fragen
Keine.
