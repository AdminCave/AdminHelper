<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-tests-server-13 — Testcode-Audit Server, Teil B (R-2246, R-2250, R-2285, R-2290, R-2291, R-2292, R-2392)

Quelle: Testcode-Audit 2026-12-09, Zuschnitt `server-b` (`.ah-out/audit/tests/server-b.md`, lokal). Nur Tests und ein
Testhelfer; kein Produktcode, keine API, keine Migration.

## Problem
- **R-2246 (TSB-01):** 21 Admin-Routen (FRP-Konfiguration, `frps.toml`/`frpc.toml`/Bulk-ZIP, Hook lesen, ändern,
  ausführen, rotieren, Provision-Token, Playbooks) haben keinen 403-Test für Nicht-Admins; das Struktur-Gate zählt
  jeden Auth-Marker als Schutz, `get_current_user` statt `get_current_admin` fiele nicht auf.
- **R-2250 (TSB-05):** Kein Test löst ein abgelaufenes Provision-Token ein; `ProvisionToken.is_valid` kann die
  Fristprüfung verlieren, ohne dass ein Test rot wird.
- **R-2285 (TSB-06):** SMTP ist nur `MagicMock` oder eine handgeschriebene Klasse; kein SMTP-Dialog, keine
  Fehlerantwort des Relays.
- **R-2290 (TSB-11):** Die Windows-Schritte in `test_ci_workflow.py` prüfen Teilstrings, ein Schritt-`if` oder ein
  `if: ${{ false }}` bliebe grün.
- **R-2291 (TSB-12):** Rund 25 Wanduhr-Grenzen und Fristen unter 30 s in neun Dateien, darunter zwei CPU-Grenzen von
  1,0 s, entgegen `.claude/rules/testing.md` (Fristen).
- **R-2292 (TSB-13):** Verkehrs- und Verbindungsfelder des frps-Dashboards stehen nur im selbst geschriebenen Mock; der
  Live-Test liest nur `name` und `status`.
- **R-2392 (TSB-15):** Zwei Tests schreiben dokumentierte Restrisiken (FRP-02, FRP-06) als Soll fest, ohne Verweis auf
  die Roadmap-Zeile.

## Ziel & Nicht-Ziele
Ziel: jede Zeile als Test, der grün ist und den Fund fängt (Gegenprobe je neuem Beweis-Instrument). Nicht-Ziele:
Produktcode ändern, API-Grenzen festlegen, neue Test-Abhängigkeiten (`aiosmtpd`), den Windows-Job in `ci.yml` oder
dessen PowerShell auslagern (Harness, Kevins Bereich).

**Nicht in diesem Zug (zurückgestellt, `--until` die Produkt-Zeile):** R-2247 (R-1954), R-2248 (R-1946, R-1950),
R-2249 (R-1951), R-2286 (R-1997), R-2287 (R-1998), R-2288 (R-1993), R-2289 (R-1994), R-2391 (R-2146). Ihre Tests wären bis
zur Produkt-Korrektur rot, und ein roter Stand wird nicht committet (CLAUDE.md §7); sie bauen nach der Korrektur.

## Betroffene Komponenten & Dateien
Nur `apps/server/tests/`: neu `test_admin_routes_reject_non_admins.py`, `smtp_peer.py`, `test_email_smtp_dialog.py`;
geändert `test_provisioning.py`, `test_ci_workflow.py`, `test_frp_input_hardening.py`, `test_notification_channels.py`,
`test_hook_isolation.py`, `test_hooks.py`, `test_gateway_container.py`, `test_images_exec_only.py`,
`test_frps_supervisor_policy.py`, `test_frps_supervisor.py`, `test_frps_policy_live.py`.

## Entscheidungen im Zuschnitt
- R-2246: die Routen kommen aus dem Routenbaum (Sammellogik von `test_route_auth_gate.py`), dazu eine feste Liste der
  Routen mit Geheimnissen, die im Baum vorkommen müssen (fällt eine Route aus der Admin-Menge, ist das rot).
- R-2285: ein kleiner Loopback-SMTP-Server im Test (Thread, STARTTLS mit Wegwerf-CA über `SMTP_CA_FILE`), keine neue
  Abhängigkeit; er schreibt den Dialog mit und lehnt wahlweise ab.
- R-2290: nur der `if`-Teil des Vorschlags; das Auslagern der PowerShell ändert den Szenario-Lauf und ist Harness.
- R-2291: CPU-Grenzen werden Verhältnis-Messungen, Bedingungswarten unter 30 s steigen auf 30 s, Tests, die die Frist
  selbst prüfen, sagen das im Kommentar.

## Doku-Impact
Keine (nur Testcode).

## Risiken & Rollback
Gering: reine Tests. Der SMTP-Peer ist neuer Testcode und braucht eine Gegenprobe, sonst testet er sich selbst; die
Umstellung der CPU-Grenzen auf Verhältnisse braucht eine Aufwärmrunde. Rollback je Task `git revert`.

## Offene Fragen
Keine.
