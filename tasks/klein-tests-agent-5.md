# Testcode-Audit Agent, Teil E — Task-Ledger
Status: erledigt · Branch: feature/klein-tests-agent-5 · Review: am Ende
Spec: docs/features/klein-tests-agent-5.md (Roadmap R-2408, R-2341, R-2410)
Heavy: none — nur Go-Testcode in apps/agent, kein Stack-, Gateway-, PKI-Produkt- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — R-2408 — pvesh-Tests ohne Hostname der Testmaschine  [x]
Komponente: agent · Dateien: apps/agent/internal/monitor/plugins_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @49f83edd2 2026-12-14T10:23:28+01:00
Review: am Ende (Branch-Review)
Beweis: Testcode-Audit 2026-12-09 TGB-16 · apps/agent/internal/monitor/plugins_test.go:1039-1047 · Dedup-Key: ref:agent:plugins_test.go:testaudit-2026-12-09-tgb-16
Änderung: `stubPvesh` setzt `pveshCLI.hostname` auf einen festen Namen, `pveshNode` liefert ihn statt `os.Hostname()`; ein Test mit FQDN bleibt. Gegenprobe: `pveshCLI.hostname` im Produkt auf `os.Hostname` zurückgebogen bzw. der Stub-Name geändert ⇒ die Tests werden rot.
Verify: bash scripts/dev/verify.sh agent --strict -- ./internal/monitor/...
Doku: keine (nur Tests)

### T2 — R-2341 — Fehlende Vorbedingung ist in der CI ein Fehler, kein Skip  [x]
Komponente: agent · Dateien: apps/agent/internal/probe/peer_linux_test.go, apps/agent/internal/probe/sensor_local_linux_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @8d74bec71 2026-12-14T10:26:39+01:00
Review: am Ende (Branch-Review)
Beweis: Testcode-Audit 2026-12-09 TGB-13 · apps/agent/internal/probe/sensor_local_linux_test.go:691-696, peer_linux_test.go:23-26 · Dedup-Key: ref:agent:peer_linux_test.go:testaudit-2026-12-09-tgb-13
Änderung: busybox-Test und `connectedPair` rufen bei gesetztem `CI` `t.Fatal`, sonst `t.Skip` (Muster `guard_windows_test.go`). Gegenprobe: `CI=1` ohne busybox im PATH ⇒ rot; ohne `CI` ⇒ Skip.
Verify: bash scripts/dev/verify.sh agent --strict -- ./internal/probe/...
Doku: keine (nur Tests)

### T3 — R-2410 — Platzhalter-Adressen nach RFC 5737  [x]
Komponente: agent · Dateien: apps/agent/internal/probe/app_proxy_test.go, apps/agent/internal/probe/app_dhcp_test.go, apps/agent/internal/probe/app_vpn_test.go, apps/agent/internal/probe/app_net_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @7a3df534f 2026-12-14T10:30:07+01:00
Review: am Ende (Branch-Review)
Beweis: Testcode-Audit 2026-12-09 TGB-18 · app_proxy_test.go:66,77,136-146, app_dhcp_test.go:157 · Dedup-Key: ref:agent:app_proxy_test.go:testaudit-2026-12-09-tgb-18
Änderung: `10.0.0.5` und `10.0.0.1/.254` werden 192.0.2.5 bzw. 203.0.113.1/.254; `10.8.0.x` (OpenVPN-Tunnel) und `100.64.0.1` (Tailscale) bleiben mit Kommentar. Der Test, der die Adresse aus der Fehlermeldung ausschließt, prüft die neue Adresse. Gegenprobe: die Adresse in die Fehlermeldung des Produkts ⇒ der Test wird rot.
Verify: bash scripts/dev/verify.sh agent --strict -- ./internal/probe/...
Doku: keine (nur Tests)
