# kern-web-7: Routen, Hook-Schalter, Lösch-Rückfragen, Reihenfolge, Verträge, Barrierefreiheit, E2E

Zug aus dem Projekt-Audit vom 2026-12-09 (Roadmap R-2095, R-2096, R-2213, R-2214, R-2215, R-2216,
R-2217, R-2218), nur Web-Frontend. Nicht dabei, beide in `kern-web-8`:
- **R-2092** (Cache-Control und gzip) ändert `apps/server/app/main.py`, das der offene Branch
  `feature/kern-frp-16` ebenfalls ändert.
- **R-2219** (Audit-Zeitraum, Einrichtungsformular, Versionsanzeige) braucht Server-API und damit
  `Heavy: linux-full`.

## Problem je Zeile

- **R-2216:** `resolveRoute` (`apps/web/src/lib/routeGuard.ts:25`) schlägt mit `table[current]` nach;
  `#constructor`, `#__proto__` oder `#toString` treffen Prototyp-Schlüssel und rendern einen leeren
  Inhaltsbereich statt „Seite nicht gefunden“.
- **R-2217:** `formatBytes` (`apps/web/src/modals/FrpStatusModal.svelte:58`) kennt nur B bis GB; ab
  1 TiB und für Werte unter 1 Byte steht „… undefined“.
- **R-2213:** Der Hook-Schalter ruft `POST /api/hooks/{id}/toggle`, das den Serverwert umkehrt
  (`apps/server/app/modules/hooks/router.py:436`). Ist die Liste veraltet, bewirkt der Klick das
  Gegenteil des Angezeigten. Die Web-Oberfläche setzt künftig den gewählten Zustand über
  `PUT /api/hooks/{id}` mit `enabled` (der Server kennt das Feld schon, `HookUpdate.enabled`).
- **R-2215:** `showPreview` (`apps/web/src/pages/Frp.svelte:131`) und `openEdit`
  (`apps/web/src/pages/Hooks.svelte:72`) haben keine Reihenfolge-Sicherung: eine späte Antwort öffnet
  eine schon geschlossene Vorschau mit Zugangsdaten erneut oder überschreibt das neuere Formular.
- **R-2214:** Die Lösch-Rückfragen in Users, ApiKeys und Hooks nennen das Objekt nicht.
- **R-2218:** `HOOK_EVENTS` (`apps/web/src/lib/utils/hooks.ts:7`), `FrpSupervisorStatus`
  (`apps/web/src/lib/api/frp.ts:55`) und `LOGO_MAX_BYTES` (`apps/web/src/pages/Notifications.svelte:63`)
  spiegeln Server-Werte ohne Vertragstest.
- **R-2095:** Seiten ohne Überschrift, statischer Dokumenttitel (`apps/web/index.html:9`), Zustand nur
  über Farbe, leere Spaltenköpfe, Fokus geht beim Inhaltswechsel im FRP-Status-Dialog verloren.
- **R-2096:** Der Live-Smoke (`apps/web/tests/live/smoke.live.spec.ts:13`) besucht Certificates und
  Notifications nicht; keine Journey für Abmelden und abgelaufene Sitzung; `retries: 2` in CI
  (`apps/web/playwright.config.ts:57`) lässt einen Wackler grün durch. Nur Chromium ist eine
  dokumentierte Entscheidung (`.github/workflows/ci.yml`, Kommentar zu Firefox/WebKit beim
  Browser-Download) und bleibt; der Logout-Mock antwortet schon wie der Server (200 mit `LogoutOut`,
  `apps/web/tests/e2e/mocks.ts:55`), der Teil ist erledigt.

## Doku-Impact

Keine Seite unter `docs/` beschreibt die betroffenen Einzelheiten; `changelog.d/kern-web-7.md`.

## Risiken & Rollback

Nur Web-Frontend, jede Task einzeln zurücknehmbar. Der Hook-Schalter nutzt einen bestehenden
Server-Pfad; Desktop und Server bleiben unberührt.
