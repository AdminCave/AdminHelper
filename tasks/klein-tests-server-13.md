<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-tests-server-13 — Testcode-Audit Server, Teil B — Task-Ledger
Status: erledigt · Branch: feature/klein-tests-server-13 · Review: pro Task
Spec: docs/features/klein-tests-server-13.md (Roadmap R-2246, R-2250, R-2285, R-2290, R-2291, R-2292, R-2392)
Heavy: none — nur Python-Testcode unter apps/server/tests, kein Stack-, Gateway-, PKI-Produkt- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — R-2246 — 403-Test für jede Admin-Route (TSB-01)  [x]
Komponente: server · Dateien: apps/server/tests/test_admin_routes_reject_non_admins.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @568ebfb1e 2026-12-09T20:51:59+01:00
Review: approve (.ah-out/review/klein-tests-server-13/T1.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TSB-01 · apps/server/tests/test_hooks.py:118 · Dedup-Key: bug:server:test_hooks.py:testaudit-2026-12-09-tsb-01
Änderung: Neue Datei (SPDX): ein Lauf über alle `/api`-Routen, deren Abhängigkeitsbaum `get_current_admin` enthält (Sammellogik aus `test_route_auth_gate`), je Route als Nicht-Admin 403; dazu eine feste Liste der Routen mit Geheimnissen, die in der Admin-Menge stehen müssen, und ein Probe-Test, dass der Lauf eine Nutzer-Route nicht als Admin-Route zählt. Gegenprobe: `get_current_admin` an `POST /api/hooks/{id}/run` gegen `get_current_user` getauscht ⇒ rot, danach zurückgesetzt.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_admin_routes_reject_non_admins.py
Doku: keine (nur Tests)

### T2 — R-2250 — abgelaufenes Provision-Token wird abgelehnt (TSB-05)  [x]
Komponente: server · Dateien: apps/server/tests/test_provisioning.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @53aeff807 2026-12-09T20:57:27+01:00
Review: approve (.ah-out/review/klein-tests-server-13/T2.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TSB-05 · apps/server/tests/test_provisioning.py:219 · Dedup-Key: bug:server:test_provisioning.py:testaudit-2026-12-09-tsb-05
Änderung: Routentest in `TestProvisionActivate`: Token mit `expires_at` in der Vergangenheit (einmal weit, einmal eine Sekunde) an `activate` ⇒ 401, kein `ApiKey` für den Server. Gegenprobe: `and now < expires` aus `ProvisionToken.is_valid` gestrichen ⇒ rot (Probe-Worktree oder sofort zurückgesetzt).
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_provisioning.py
Doku: keine (nur Tests)

### T3 — R-2285 — SMTP-Dialog gegen einen Loopback-Relay (TSB-06)  [x]
Komponente: server · Dateien: apps/server/tests/smtp_peer.py, apps/server/tests/test_email_smtp_dialog.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @3e3238ce2 2026-12-09T21:04:37+01:00
Review: approve (.ah-out/review/klein-tests-server-13/T3.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TSB-06 · apps/server/tests/test_email_sender.py:52 · Dedup-Key: ref:server:test_email_sender.py:testaudit-2026-12-09-tsb-06
Änderung: Zwei neue Dateien (SPDX): `smtp_peer.py` ist ein Mini-SMTP-Server im Thread (EHLO mit/ohne STARTTLS, STARTTLS mit Wegwerf-Zertifikat, AUTH PLAIN, MAIL/RCPT/DATA, Antworten je Befehl einstellbar, schreibt die Befehle mit); der Test fährt `sender.send_email` mit `SMTP_CA_FILE` darauf: Zustellung (Reihenfolge EHLO, STARTTLS, AUTH, MAIL, RCPT, DATA, Empfänger und Kopfzeilen), abgelehnter Empfänger (550 ⇒ `SMTPRecipientsRefused`), Relay ohne STARTTLS (`StartTlsNotSupported`, kein AUTH gesehen), Relay mit nicht vertrauter CA. Gegenprobe: STARTTLS hinter AUTH gestellt oder RCPT-Antwort ignoriert ⇒ rot.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_email_smtp_dialog.py
Doku: keine (nur Tests)

### T4 — R-2290 — Windows-Schritte: Schritt-`if` ist rot (TSB-11)  [x]
Komponente: server · Dateien: apps/server/tests/test_ci_workflow.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @ffbab06f2 2026-12-09T21:06:28+01:00
Review: approve (.ah-out/review/klein-tests-server-13/T4.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TSB-11 · apps/server/tests/test_ci_workflow.py:331 · Dedup-Key: ref:server:test_ci_workflow.py:testaudit-2026-12-09-tsb-11
Änderung: Kein Schritt des Jobs `agent-windows` trägt ein `if` oder `continue-on-error` (neuer Test über alle Schritte, nicht nur die drei Windows-Installationsschritte); die bestehenden Teilstring-Pins bleiben unverändert. Gegenprobe: dem Schritt in `ci.yml` ein `if: ${{ false }}` geben (im Test an einer Kopie des geladenen YAML) ⇒ rot. Das Auslagern der PowerShell bleibt draußen (Harness).
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_ci_workflow.py
Doku: keine (nur Tests)

### T5 — R-2291 — CPU-Grenzen als Verhältnis, Fristen-Tests gekennzeichnet (TSB-12, Teil 1)  [x]
Komponente: server · Dateien: apps/server/tests/test_frp_input_hardening.py, apps/server/tests/test_notification_channels.py, apps/server/tests/test_hook_isolation.py, apps/server/tests/test_hooks.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @33ef662cf 2026-12-09T21:19:52+01:00
Review: approve (.ah-out/review/klein-tests-server-13/T5.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TSB-12 · apps/server/tests/test_frp_input_hardening.py:777 · Dedup-Key: ref:server:test_notification_channels.py:testaudit-2026-12-09-tsb-12
Änderung: Die zwei CPU-Grenzen (`< 1.0` s für 20 000 Schlüssel) werden Verhältnis-Messungen (Minimum aus drei Läufen, Aufwärmrunde, `große < 8 × kleine`); Obergrenzen unter 30 s, die ein Warten auf eine Bedingung sind, steigen auf 30 s; Tests, die die Frist selbst prüfen, sagen das im Kommentar. Gegenprobe: ein künstlich quadratischer Prüfer ⇒ das Verhältnis wird rot.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_frp_input_hardening.py tests/test_notification_channels.py tests/test_hook_isolation.py tests/test_hooks.py
Doku: keine (nur Tests)

### T6 — R-2291 — Bedingungswarten auf 30 s (TSB-12, Teil 2)  [x]
Komponente: server · Dateien: apps/server/tests/test_gateway_container.py, apps/server/tests/test_images_exec_only.py, apps/server/tests/test_provisioning.py, apps/server/tests/test_frps_supervisor_policy.py, apps/server/tests/test_frps_supervisor.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @29ed8f84e 2026-12-09T22:00:06+01:00
Review: approve (.ah-out/review/klein-tests-server-13/T6.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TSB-12 · apps/server/tests/test_gateway_container.py:63 · Dedup-Key: ref:server:test_notification_channels.py:testaudit-2026-12-09-tsb-12
Änderung: Bedingungswarten mit 10, 15 oder 20 s Obergrenze und feste Pausen vor einer Assertion in diesen Dateien: Abfrage in kurzen Abständen mit Obergrenze 30 s statt fester Pause, wo die Bedingung benennbar ist; Frist-Tests tragen den Kommentar „prüft die Frist selbst“. Kein Verhalten ändert sich.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_gateway_container.py tests/test_images_exec_only.py tests/test_provisioning.py tests/test_frps_supervisor_policy.py tests/test_frps_supervisor.py
Doku: keine (nur Tests)
Abhängt von: T5

### T7 — R-2292 — frps-Dashboard: Verkehrsfelder gegen das echte frps (TSB-13)  [x]
Komponente: server · Dateien: apps/server/tests/test_frps_policy_live.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @5f3c59f48 2026-12-09T22:03:47+01:00
Review: approve (.ah-out/review/klein-tests-server-13/T7.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TSB-13 · apps/server/tests/test_frp_status.py:103 · Dedup-Key: ref:server:test_frp_status.py:testaudit-2026-12-09-tsb-13
Änderung: Der Live-Test liest aus der echten Dashboard-Antwort für `stcp` und `https` die Feldnamen, die `status_router` liest (`name`, `status`, `curConns`, `todayTrafficIn`, `todayTrafficOut`, `lastStartTime`, `lastCloseTime`), und vergleicht sie mit der Menge. Gegenprobe: ein Feldname im erwarteten Satz geändert ⇒ rot.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_frps_policy_live.py
Doku: keine (nur Tests)

### T8 — R-2392 — Restrisiko-Tests verweisen auf ihre Roadmap-Zeile (TSB-15)  [x]
Komponente: server · Dateien: apps/server/tests/test_frps_policy_live.py, apps/server/tests/test_provisioning.py, docs/features/klein-tests-server-13.md
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @d0871704f 2026-12-09T22:08:01+01:00
Review: approve (.ah-out/review/klein-tests-server-13/T8.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TSB-15 · apps/server/tests/test_frps_policy_live.py:380 · Dedup-Key: ref:server:test_frps_policy_live.py:testaudit-2026-12-09-tsb-15
Änderung: Je ein Kommentar an `test_a_user_that_is_no_host_logs_in_without_a_key` (R-1953) und `test_two_activations_hand_out_the_keys_of_one_of_them` (R-1999): neutral, nur der Verweis „hält das heutige Verhalten fest; ändert sich mit R-nnnn“, ohne Beschreibung des Risikos (CLAUDE.md §11). Kein Verhalten ändert sich.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_frps_policy_live.py tests/test_provisioning.py
Doku: keine (nur Tests)
Abhängt von: T7

## Entscheidungen
- klein-tests-server-13 T4: Der Vorschlag "Pins tokenweise statt zeilenpaargenau" entfällt. Der Pin auf `Restart-Service …` prüft den Text, den das Schritt-`if` nicht verändert; der Fund ist das fehlende Schritt-`if`-Gate, das der neue Test schließt. Ein Vergleich nach Tokens würde Formatänderungen im PowerShell-Skript rot machen, ohne etwas zu beweisen.
