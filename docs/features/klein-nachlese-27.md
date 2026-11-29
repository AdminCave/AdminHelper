# klein-nachlese-27 — Nachlese kern-gateway-2, klein-nachlese-24, kern-ca-15, kern-agent-29 (R-1832, R-1833, R-1842, R-1845, R-1863)

## Problem
- R-1833, `apps/web/src/pages/Hooks.svelte`: kein Seitentest prueft, dass `trigger_port` aus Anlegen und Rotieren im Token-Dialog beim curl-Beispiel ankommt (`WebhookTokenModal.test.ts` testet nur den Dialog allein).
- R-1832, `apps/web/src/modals/WebhookTokenModal.svelte`: das curl-Beispiel sagt nicht, dass der Trigger-Port mit der internen CA zeichnet; eine externe CI soll die CA pinnen (`--cacert`), nicht `-k` nehmen. Neu: ein Hinweis unter dem Beispiel (DE+EN), das Beispiel selbst bleibt.
- R-1842, `docs/admin/betrieb.html:138`, `docs/en/admin/operations.html:97`: Event-Hooks stehen "im Log des server-Dienstes"; Hooks auf `server.startup` loggen im scheduler-Dienst (`docs/developer/hooks.html:100` sagt es schon).
- R-1845, `apps/server/tests/test_server_entrypoint.py:86,94`: uvicorn-Startfrist 15 s, `testing.md` und der ca-issuer-Test nehmen 30 s.
- R-1863, `apps/agent/internal/credentials/store_windows.go:61`: Kommentarzeile ueber 100 Zeichen.

R-1844 (test_ci_workflow.py) ueberlappt `feature/ci-26` und faehrt im naechsten Zug (`klein-nachlese-28`).

## Ziel & Nicht-Ziele
Nur diese Stellen. Kein API- oder Laufzeitverhalten aendert sich; sichtbar neu ist ein Hinweissatz im Webhook-Dialog.

## Betroffene Dateien
`apps/web/src/pages/Hooks.test.ts`, `apps/web/src/modals/WebhookTokenModal.svelte` (+ `.test.ts`), `apps/web/src/lib/i18n/dictionaries.ts`, `docs/admin/betrieb.html`, `docs/en/admin/operations.html`, `apps/server/tests/test_server_entrypoint.py`, `apps/agent/internal/credentials/store_windows.go`, `changelog.d/klein-nachlese-27.md`.

## Doku-Impact
Betriebsdoku DE+EN (ein Klammersatz); Changelog-Fragment.

## Risiken & Rollback
Gering; Revert je Task. Der Hinweistext im Dialog ist die einzige sichtbare Aenderung (R-1832, von Kevin angenommen).

## Offene Fragen
Keine.
