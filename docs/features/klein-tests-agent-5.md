<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-tests-agent-5 — Testcode-Audit Agent, Teil E (R-2408, R-2341, R-2410)

Quelle: Testcode-Audit 2026-12-09, Zuschnitt `agent-b` (`.ah-out/audit/tests/`, lokal). Nur Testcode unter
`apps/agent/internal/`; kein Produktcode, keine API, keine Migration.

## Problem
- **R-2408 (TGB-16):** `pveshNode` in `monitor/plugins_test.go` liest `os.Hostname()` der Testmaschine; rund 55
  Aufrufer bauen daraus ihre pvesh-Pfade. Der Produktcode hat die Naht `pveshCLI.hostname`, `stubPvesh` setzt sie nicht.
- **R-2341 (TGB-13):** Der busybox-Test (`probe/sensor_local_linux_test.go`) und `connectedPair`
  (`probe/peer_linux_test.go`) überspringen sich, wenn die Vorbedingung fehlt; die CI-Summary zählt das als grün.
- **R-2410 (TGB-18):** Platzhalter-Adressen außerhalb RFC 5737 (`10.0.0.5`, `10.0.0.1/254`) in `app_proxy_test.go`
  und `app_dhcp_test.go`.

## Ziel & Nicht-Ziele
Ziel: jede Zeile als Test, der grün ist und den Fund fängt. Nicht-Ziele: Produktcode, `.github/workflows/`
(Kevin merged), Dateien, die ein offener Branch ändert.

## Zugeschnitten und verschoben
Sechs Zeilen überlappen offene Branches und fahren in `klein-tests-agent-6` (wartet auf deren Merge):
R-2407, R-2411, R-2409 (`feature/kern-agent-37`: `report_golden_test.go`, `loadgate_test.go`,
`scmevents_windows_test.go`); R-2406, R-2340, R-2339 (`feature/kern-agent-38`: `app_pm2_unix_test.go`,
`winviews_test.go`).

## Umfang der Zeilen
- R-2408: `stubPvesh` setzt `pveshCLI.hostname` auf einen festen Namen, `pveshNode` liefert denselben; ein Test mit
  FQDN bleibt (der Golden-Test setzt ihn schon selbst).
- R-2341: nach dem Muster aus `guard_windows_test.go`: ist `CI` gesetzt, ist eine fehlende Vorbedingung ein
  `t.Fatal`, sonst bleibt der Skip. Ob der Runner busybox mitbringt, ist nicht verifiziert; fehlt es, ist die
  PR-CI rot und der Zusatz im Workflow Kevins Entscheidung (Workflow-PR), nicht dieser Zug.
- R-2410: RFC-5737-Adressen (192.0.2.x, 203.0.113.x). `10.8.0.x` (OpenVPN-Tunnelnetz) und `100.64.0.1` (Tailscale)
  sind echte Produkt-Formen und bleiben mit Kommentar.

## Betroffene Komponenten & Dateien
`monitor/plugins_test.go` (T1); `probe/peer_linux_test.go`, `probe/sensor_local_linux_test.go` (T2);
`probe/app_proxy_test.go`, `probe/app_dhcp_test.go`, `probe/app_vpn_test.go`, `probe/app_net_test.go` (T3).
Komponente `agent`.

## Trade-offs
T2: `CI` als Schalter statt Pflicht-Env: wie `guard_windows_test.go`, keine neue Konvention.

## Doku-Impact
Keine (nur Tests).

## Risiken & Rollback
Nur Testcode; Rollback ist ein Revert. T2 kann die PR-CI rot machen, wenn der Runner busybox oder `::` nicht hat;
dann gehört das in eine Zeile für Kevin, nicht in einen Skip.
