# Web: Abmelden über alle Tabs, unbestätigte Abmeldung — Task-Ledger
Status: erledigt · Branch: feature/kern-web-5 · Review: pro Task
Spec: docs/features/kern-web-5.md (Roadmap R-1978, R-2085)
Heavy: none — nur Web-Client (Stores, API-Wrapper), kein Stack-, Gateway-, PKI- oder Install-Pfad; Unit-Tests mit zwei Modulinstanzen als Tabs
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Unbestätigte Abmeldung sichtbar machen und nachholen (R-2085)  [x]
Komponente: web · Dateien: apps/web/src/lib/api/auth.ts, apps/web/src/lib/stores/auth.ts, apps/web/src/lib/stores/auth.test.ts, apps/web/src/lib/api/client.crosstab.test.ts, apps/web/src/lib/i18n/dictionaries.ts
Evidenz: run.sh[quick] web: 1 passed, 0 failed, 17 skipped @0e20f1606 2026-12-10T15:04:31+01:00
Review: approve (.ah-out/review/kern-web-5/T1.verdict.json)
Änderung: `logout()` meldet, ob der Server die Abmeldung beantwortet hat. Ohne Bestätigung setzt der Store einen Merker in `localStorage` und zeigt einen bleibenden Hinweis. `hydrate()` holt bei gesetztem Merker zuerst die Abmeldung nach und startet abgemeldet, ohne die Sitzung wiederherzustellen. Ein Login und eine bestätigte Abmeldung löschen den Merker.
Verify: bash scripts/dev/verify.sh web --strict -- src/lib/stores/auth.test.ts src/lib/api/client.crosstab.test.ts src/lib/i18n/i18n.test.ts
Doku: → T3

### T2 — Sitzungsende an alle Tabs melden (R-1978)  [x]
Komponente: web · Dateien: apps/web/src/lib/stores/auth.ts, apps/web/src/lib/stores/auth.test.ts, apps/web/src/lib/stores/auth.crosstab.test.ts
Evidenz: run.sh[quick] web: 1 passed, 0 failed, 17 skipped @25510e122 2026-12-10T15:15:06+01:00
Review: approve (.ah-out/review/kern-web-5/T2.verdict.json)
Änderung: `endSession()` meldet das Sitzungsende über `BroadcastChannel('adminhelper-auth')`, als Rückfall über ein `storage`-Ereignis. Der Empfänger räumt nur lokal auf (Stores, Token) und sendet weder Logout noch Refresh. Ein Signal, das älter ist als der eigene Login des Empfängers, bleibt ohne Wirkung. Neue Testdatei mit SPDX-Header.
Verify: bash scripts/dev/verify.sh web --strict -- src/lib/stores/auth.test.ts src/lib/stores/auth.crosstab.test.ts
Doku: → T3
Abhängt von: T1

### T3 — Doku: Abmelden in allen Tabs, unbestätigte Abmeldung  [x]
Komponente: web · Dateien: docs/developer/webui.html, docs/en/developer/webui.html, docs/admin/benutzer.html, docs/en/admin/users.html, changelog.d/kern-web-5.md
Evidenz: run.sh[quick] web: 1 passed, 0 failed, 17 skipped @61acfe923 2026-12-10T15:16:01+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Zeile `auth` der Store-Tabelle und der Abschnitt zur Sitzung in der Benutzer-Doku, jeweils DE und EN. Dazu das Changelog-Fragment, umlautfrei.
Verify: bash scripts/dev/verify.sh web --strict -- src/lib/stores/auth.test.ts
Doku: diese Task
Task-Review: am Ende


### T4 — Abgebrochener Login meldet sich selbst ab (R-2085)  [x]
Komponente: web · Dateien: apps/web/src/lib/stores/auth.ts, apps/web/src/lib/stores/auth.crosstab.test.ts, docs/developer/webui.html, docs/en/developer/webui.html
Evidenz: run.sh[quick] web: 1 passed, 0 failed, 17 skipped @4618d5a1a 2026-12-10T15:26:38+01:00
Review: approve (.ah-out/review/kern-web-5/T4.verdict.json)
Änderung: Endet die Sitzung in einem anderen Tab, während ein Login noch auf den Server wartet, sendet der Login-Tab danach selbst das Logout (ohne erneute Ansage an die anderen Tabs): die Login-Antwort kann ein neueres Cookie gesetzt haben als das, welches die Abmeldung des anderen Tabs gesperrt hat. Scheitert es, setzt es den Merker wie jede unbestätigte Abmeldung. Test im crosstab-Test, Kommentar und Absatz in webui.html DE und EN angepasst.
Verify: bash scripts/dev/verify.sh web --strict -- src/lib/stores/auth.test.ts src/lib/stores/auth.crosstab.test.ts
Doku: docs/developer/webui.html, docs/en/developer/webui.html

### T5 — Logout-Mocks anderer Web-Tests bestätigen die Abmeldung (R-2085)  [x]
Komponente: web · Dateien: apps/web/src/lib/components/ui/ConfirmDialog.test.ts, apps/web/src/modals/UserModal.test.ts, apps/web/src/pages/Placeholder.test.ts
Evidenz: run.sh[quick] web: 1 passed, 0 failed, 17 skipped @b73e3662b 2026-12-10T15:34:18+01:00
Review: approve (.ah-out/review/kern-web-5/T5.verdict.json)
Änderung: Aus der Abschlussprüfung: seit T1 liefert `logout()` ein `Promise<boolean>`; die Mocks dreier Testdateien gaben `undefined` zurück, das galt als unbestätigt, der Merker blieb in `localStorage` und das nächste `hydrate()` meldete ab (8 Tests rot). Die Mocks geben `true` zurück.
Verify: bash scripts/dev/verify.sh web --strict -- src/lib/components/ui/ConfirmDialog.test.ts src/modals/UserModal.test.ts src/pages/Placeholder.test.ts
Doku: keine (nur Tests)

## Entscheidungen
