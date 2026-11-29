<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-agent-31 — Agent: HTTP-Transport mit Proxy aus der Umgebung — Task-Ledger
Status: erledigt · Branch: feature/kern-agent-31 · Review: am Ende
Spec: docs/features/kern-agent-31.md (Roadmap R-0706)
Heavy: linux-full — apps/agent (Sammellauf)
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

## Entscheidungen
- Kevin 2026-11-29 R-0706: angenommen, der Agent beachtet HTTPS_PROXY/NO_PROXY aus der Umgebung.
- Der Teilbefund „Fehler doppelt geloggt“ besteht auf main nicht mehr (monitor loggt den Push-Fehler nicht selbst); entfällt.

### T1 — R-0706: gemeinsamer Transport auf DefaultTransport.Clone(), Fehler-Body gekappt  [x]
Komponente: agent · Dateien: apps/agent/internal/httpclient/httpclient.go, apps/agent/internal/httpclient/httpclient_test.go, apps/agent/internal/enroll/trust.go, apps/agent/internal/provision/provision.go, apps/agent/internal/httpclient/transport_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @4c0528cb8 2026-11-29T18:21:16+01:00
Review: am Ende (Branch-Review)
Änderung: `newTransport(tlsCfg)` klont `http.DefaultTransport` und setzt die `TLSClientConfig`; `New`, `NewMTLS`, `NewGateway`, `NewCAFingerprint` nutzen ihn. Ein Helfer kappt den Body im Fehlertext auf 512 Bytes (`Do`, `trust.go`, `provision.go`). Tests: jeder Konstruktor hat `Proxy` gesetzt und `ForceAttemptHTTP2`; ein Request über einen Test-Proxy (CONNECT) erreicht einen TLS-Server mit gepinnter CA; ein 500 mit 10 KiB Body ergibt einen Fehler unter 1 KiB.
Verify: bash scripts/dev/verify.sh agent --strict
Doku: → T2

### T2 — Doku und Changelog  [x]
Komponente: scripts · Dateien: docs/admin/agent-deployment.html, docs/en/admin/agent-deployment.html, docs/developer/agent.html, docs/en/developer/agent.html, changelog.d/kern-agent-31.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @ebcc5f3d4 2026-11-29T18:35:35+01:00
Review: am Ende (Branch-Review)
Änderung: Agent-Installation DE+EN: Abschnitt Proxy (systemd-Drop-in mit `Environment=HTTPS_PROXY=…` und `NO_PROXY`, Neustart nötig). Entwickler-Doku DE+EN: ein gemeinsamer Transport. Changelog-Fragment (umlautfrei).
Verify: bash scripts/dev/verify.sh scripts --strict
Doku: diese Task
Task-Review: am Ende
Abhängt von: T1

### T3 — Funde der Abschlussprüfung: Vorrang der Variablen, englischer Kürzungstext, Test-Timeout, Doku-Grenzen  [x]
Komponente: agent · Dateien: apps/agent/internal/httpclient/httpclient.go, apps/agent/internal/httpclient/transport_test.go, docs/admin/agent-deployment.html, docs/en/admin/agent-deployment.html, docs/features/kern-agent-31.md
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @68a125d5e 2026-11-29T18:44:48+01:00
Review: am Ende (Branch-Review)
Änderung: Doku und Spec: die großgeschriebene Variable hat Vorrang (`getEnvAny("HTTPS_PROXY","https_proxy")` in Gos httpproxy), die kleine gilt nur, wenn die große leer ist; Ende-zu-Ende-Prüfung nur mit gepinnter CA (`--cacert`/`--ca-fingerprint` oder nach dem Enrollment), sonst gelten die Systemwurzeln; Windows liest nur Umgebungsvariablen, nicht die Proxy-Einstellung von Windows; `sudo` verwirft die Variablen (`--preserve-env`). Kürzungstext englisch (`(N bytes truncated)`). Kind-Prozess im Proxy-Test mit 30 s Obergrenze (testing.md).
Verify: bash scripts/dev/verify.sh agent --strict
Doku: diese Task
