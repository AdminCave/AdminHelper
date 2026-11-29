# klein-nachlese-27 — Task-Ledger
Status: erledigt · Branch: feature/klein-nachlese-27 · Review: pro Task
Spec: docs/features/klein-nachlese-27.md (Roadmap R-1832, R-1833, R-1842, R-1845, R-1863)
Heavy: none — Web-Test und -Hinweis, Doku, Testfrist, Kommentar
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Web: Seitentest trigger_port, CA-Hinweis im Webhook-Dialog (R-1833, R-1832)  [x]
Komponente: web · Dateien: apps/web/src/pages/Hooks.test.ts, apps/web/src/modals/WebhookTokenModal.svelte, apps/web/src/modals/WebhookTokenModal.test.ts, apps/web/src/lib/i18n/dictionaries.ts
Evidenz: run.sh[quick] web: 1 passed, 0 failed, 17 skipped @3b2c384a1 2026-11-29T19:37:26+01:00
Review: approve (.ah-out/review/klein-nachlese-27/T1.verdict.json)
Beweis: reviewer kern-gateway-2 2026-11-27 (Nit); security kern-gateway-2 2026-11-27 (Einordnung)
Dedup-Key: ref:web:hooks-trigger-port-test
Änderung: `Hooks.test.ts` bekommt Fälle, in denen Rotieren (und Anlegen, soweit ohne grosse Formularmechanik machbar) den `trigger_port` der Antwort in das curl-Beispiel des Token-Dialogs bringt; der Dialog zeigt unter dem Beispiel einen Hinweis (DE+EN, `hook.webhookToken.caHint`): der Port zeichnet mit der internen CA, eine externe CI pinnt sie mit `--cacert`, statt `-k` zu nehmen; ein Test im Dialogtest pinnt den Hinweis.
Verify: bash scripts/dev/verify.sh web --strict -- src/pages/Hooks.test.ts src/modals/WebhookTokenModal.test.ts
Doku: keine (UI-Hinweistext; der Changelog-Eintrag steht in T5)

### T2 — Betriebsdoku: Log-Dienst der server.startup-Hooks (R-1842)  [x]
Komponente: scripts · Dateien: docs/admin/betrieb.html, docs/en/admin/operations.html
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @cee9f3faa 2026-11-29T19:39:50+01:00
Review: am Ende (nur Doku, Branch-Review)
Task-Review: am Ende
Beweis: reviewer klein-nachlese-24 2026-11-27
Dedup-Key: ref:docs:betrieb.html:hook-log-service
Änderung: die Zeile zu `app.core.events` nennt die Ausnahme: Hooks auf `server.startup` loggen im `scheduler`-Dienst (Wortlaut wie `docs/developer/hooks.html:100`); DE und EN.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: die Dateien selbst

### T3 — Server-Entrypoint-Test: Startfrist 30 s (R-1845)  [x]
Komponente: server · Dateien: apps/server/tests/test_server_entrypoint.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @805f31195 2026-11-29T19:40:42+01:00
Review: approve (.ah-out/review/klein-nachlese-27/T3.verdict.json)
Änderung: Frist und Meldung von 15 s auf 30 s, wie `testing.md` und der ca-issuer-Test.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_server_entrypoint.py
Doku: keine (Testkonstante)

### T4 — Agent: Kommentarbreite in store_windows.go (R-1863)  [x]
Komponente: agent · Dateien: apps/agent/internal/credentials/store_windows.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @4baf8de83 2026-11-29T19:43:27+01:00
Review: approve (.ah-out/review/klein-nachlese-27/T4.verdict.json)
Änderung: der Kommentar ueber `openWhenFree` wird auf hoechstens 100 Zeichen je Zeile umbrochen, Wortlaut bleibt.
Verify: bash scripts/dev/verify.sh agent --strict
Doku: keine (Kommentar)

### T5 — Changelog  [x]
Komponente: scripts · Dateien: changelog.d/klein-nachlese-27.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @5ce612036 2026-11-29T19:45:49+01:00
Review: am Ende (nur Doku, Branch-Review)
Task-Review: am Ende
Änderung: Fragment: `### Changed` (Hinweis im Webhook-Dialog zur CA, interne Nachlese).
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: die Datei selbst

## Entscheidungen
