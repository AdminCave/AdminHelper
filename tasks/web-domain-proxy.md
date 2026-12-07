# Monitoring web_domain hinter TLS-Proxy — Task-Ledger
Status: erledigt · Branch: feature/web-domain-proxy · Review: pro Task
Spec: docs/features/web-domain-proxy.md (Roadmap R-1925)
Heavy: linux-full — Agent-Probe und Monitoring-Bewertung (apps/agent, apps/monitoring); Sammellauf
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Agent meldet den Fingerabdruck des ausgelieferten Zertifikats  [x]
Komponente: agent · Dateien: apps/agent/internal/probe/web_vhost_cert.go, apps/agent/internal/probe/web_vhost_cert_linux_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @c891fcd76 2026-12-07T11:41:57+01:00
Review: approve (.ah-out/review/web-domain-proxy/T1.verdict.json)
Änderung: webVhostCert gibt zusätzlich `served_sha256` (SHA-256 des Leaf-DER, Hex klein) zurück, auch ohne bekannte Zertifikatsdatei. Test: der Wert entspricht dem Abdruck des Testzertifikats.
Beweis: R-1925 · apps/agent/internal/probe/web_vhost_cert.go (Handshake lokal, kein Abdruck) · Dedup-Key: BUG:monitoring:web_domain.py:certificate
Verify: bash scripts/dev/verify.sh agent --strict -- ./internal/probe/
Doku: → T4

### T2 — certificate: verschiedene Abdrücke innen/außen bewerten höchstens info  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/web_proxy.py (neu, SPDX), apps/monitoring/app/routers/agent.py, apps/monitoring/app/checkers/probe.py, apps/monitoring/tests/test_web_proxy.py (neu, SPDX), apps/agent/internal/probe/web_vhost_cert.go
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @8c3a8af54 2026-12-07T11:47:10+01:00
Review: approve (.ah-out/review/web-domain-proxy/T2.verdict.json)
Änderung: Für den Check `certificate` von `web_domain` setzt der Agent-Router `_fingerprints` (served aus dem rohen Probe-Ergebnis, public aus dem frischen Zustand von `outside` derselben Instanz). Der ProbeChecker speichert sie in den Details und deckelt bei verschiedenen Abdrücken auf `info`, mit Grund in der Meldung. Gleich oder fehlend: unverändert. Erst der rote Test (Backend-Zertifikat mit hostname_ok=false hinter anderem Außen-Zertifikat ist heute kritisch).
Beweis: R-1925 · apps/monitoring/app/catalog/modules/web_domain.py (hostname_ok critical) · Dedup-Key: BUG:monitoring:web_domain.py:certificate
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_web_proxy.py tests/test_probe_checker.py tests/test_probe_when.py
Doku: → T4

### T3 — outside: im Proxy-Fall bewertet die Prüfung von außen den Ablauf (14/3 Tage)  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/web_proxy.py, apps/monitoring/app/check_engine.py, apps/monitoring/app/checkers/context.py, apps/monitoring/app/checkers/central.py, apps/monitoring/app/central/tls.py, apps/monitoring/tests/test_web_proxy.py, apps/monitoring/tests/test_central_tls.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @f94be167c 2026-12-07T11:52:36+01:00
Review: approve (.ah-out/review/web-domain-proxy/T3.verdict.json)
Änderung: `_load_context` gibt einem `outside`-Check von `web_domain` den frischen Abdruck innen (`inside_sha256`) aus den Details von `certificate`. `tls.probe`/`judge`: ist `expiry` aus und der eigene Abdruck verschieden, gelten 14 Tage Warnung, 3 Tage oder abgelaufen kritisch, `details.proxy = true`. Gleich oder fehlend: unverändert. Erst der rote Test (öffentliches Zertifikat mit 2 Tagen Rest hinter Proxy ist heute ok).
Beweis: R-1925 · apps/monitoring/app/catalog/modules/web_domain.py (outside expiry=False) · Dedup-Key: BUG:monitoring:web_domain.py:certificate
Abhängt von: T2
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_web_proxy.py tests/test_central_tls.py tests/test_check_engine_context.py tests/test_central_config.py tests/test_central_checker.py
Doku: → T4

### T4 — Doku: web_domain hinter einem TLS-Proxy  [x]
Komponente: scripts · Dateien: docs/admin/monitoring.html, docs/en/admin/monitoring.html, changelog.d/web-domain-proxy.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @62fa86deb 2026-12-07T11:57:37+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Zeile `web_domain` DE+EN um den Proxy-Fall ergänzen (Vergleich der Abdrücke, certificate höchstens info, outside mit 14/3 Tagen, schwache Hinweise als Erklärung); CHANGELOG-Fragment `### Fixed`, umlautfrei.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: docs/admin/monitoring.html DE+EN · changelog.d/web-domain-proxy.md
Task-Review: am Ende

### T5 — Entwicklerdoku: served_sha256, _fingerprints, inside_sha256  [x]
Komponente: scripts · Dateien: docs/developer/agent.html, docs/en/developer/agent.html, docs/developer/monitoring.html, docs/en/developer/monitoring.html, docs/admin/monitoring.html, docs/en/admin/monitoring.html
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @34e923ce5 2026-12-07T12:20:24+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Abschlussprüfung 2026-12-07 (wichtig): agent.html nennt `served_sha256` bei `web_vhost_cert`; monitoring.html nennt `config["_fingerprints"]` samt Deckel auf info und `CheckContext.inside_sha256` (dazu das fehlende `disk_rules`); admin/monitoring.html verweist in der Zeile des Fühlers `tls` auf die Ausnahme hinter einem Proxy (nit).
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: die genannten Seiten DE+EN
Task-Review: am Ende

## Entscheidungen
