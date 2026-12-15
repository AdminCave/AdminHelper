# kern-desktopui-2 — Desktop-UI: Dialoge, Knöpfe, Ebenen, Tabelle, Ladefehler

Roadmap: R-2066, R-2067, R-2068, R-2069, R-2071, R-2072, R-2073 (Projekt-Audit 2026-12-09, UIC-03 bis UIC-10, alle BUG,
Kevin 2026-12-09: angenommen). Alle Pfade unter `apps/desktop/ui/src/`.

## Problem

- **R-2066 (Klick auf den Hintergrund):**
  - Ein Klick auf den Hintergrund schließt jedes Formular sofort, auch mit ungespeicherten Eingaben (`ui/Modal.svelte`,
    `settings/SettingsDialog.svelte`, `infra/ServerModal.svelte`, `infra/ServerConnectionModal.svelte`,
    `infra/TunnelModal.svelte`, ebenso `ConnectionEditor.svelte` und `ansible/PlaybookModal.svelte`).
  - Ein Markier-Zug, der im Feld beginnt und auf dem Hintergrund endet, löst denselben Klick aus. Die Eingaben sind
    dann weg.
- **R-2067 (`.btn.danger`):** 13 Stellen benutzen `.btn.danger`, aber `styles/app.css` hat dafür keine Regel. Löschen-
  und Bestätigen-Knöpfe sehen deshalb neutral aus.
- **R-2068 (Ebenen):**
  - Das RDP-Vollbild hat `z-index: 1000` (`terminal/RdpSession.svelte`). Damit liegt es über Toasts (80), Dialogen
    (50/60) und der Rückfrage-Ebene (310, `App.svelte`).
  - Die Ebenen haben keine gemeinsame Skala, jede Komponente setzt ihre eigene Zahl.
- **R-2069 (Doppelklick in der Tabelle):** Ein Doppelklick auf einen Zeilenknopf (Verbinden, Stern, Bearbeiten) in
  `connections/ConnectionTable.svelte` löst zusätzlich das `ondblclick` der Zeile aus. Das ergibt bis zu drei
  Verbindungsstarts, und ein Doppelklick auf den Stern verbindet.
- **R-2071 (Ladefehler):** In `infra/tabs/ConnectionsTab.svelte`, `TunnelsTab.svelte`, `ProvisioningTab.svelte` und
  `MonitoringTab.svelte` erscheint ein Ladefehler nur als Toast. Danach zeigt der Tab den Leerzustand ("keine …"),
  ohne Fehlerzustand und ohne Wiederholen.
- **R-2072 (globale Klassen):**
  - Globale Klassenregeln in `styles/app.css` greifen in gescopte Komponenten: Die Namensvorschau erscheint in
    Versalien, `canvas.hidden` wird `display: none`.
  - Tote Altregeln (`.chip`, `.list`, `.card`, `.status`) bleiben als Quelle für Kollisionen stehen.
- **R-2073 (Rollen der Tabelle):** `ConnectionTable.svelte` setzt `role="listbox"` und `role="option"`, die Optionen
  enthalten aber Checkbox und Knöpfe. Kinder einer Option gelten als präsentational, Screenreader erreichen die Knöpfe
  nicht.

## Ziel und Nicht-Ziele

Ziele, je Zeile das sichtbare Verhalten, das der Titel als Fehler benennt:

- **Hintergrund (R-2066):**
  - Ein Klick auf den Hintergrund schließt nur, wenn Drücken und Loslassen beide auf dem Hintergrund liegen.
  - Hat ein Formular Änderungen, fragt es vorher mit dem vorhandenen `confirmDialog` („Änderungen verwerfen?“).
- **`.btn.danger` (R-2067):** Der Knopf sieht aus wie `Button variant="danger"`. Die Klasse bleibt, denn die
  E2E-Specs wählen über `.btn.danger`.
- **Ebenen (R-2068):**
  - Eine Ebenen-Skala als Tokens in `styles/app.css`. Die Overlay-Ebenen benutzen sie: Dialog, Menü, Toast,
    Rückfrage, Login, Benachrichtigungen und RDP-Vollbild.
  - Das RDP-Vollbild liegt unter Dialogen, Toasts und Rückfragen.
- **Doppelklick (R-2069):** Ein Doppelklick auf einen Zeilenknopf löst nur die Aktion des Knopfs aus.
- **Rollen (R-2073):** Die Tabelle bekommt Rollen, deren Kinder bedienbar bleiben (`grid`/`row`/`gridcell`). Die
  Tastaturbedienung bleibt.
- **Ladefehler (R-2071):** Ein Ladefehler zeigt im Tab einen Fehlerzustand mit Meldung und „Erneut versuchen“, nicht
  den Leerzustand.
- **Globale Klassen (R-2072):**
  - Globale Regeln, die gescopte Klassen treffen, werden enger gefasst.
  - Altregeln ohne Benutzer werden gelöscht, belegt mit `grep` über `src/`.

Nicht-Ziele:
- Keine Zusammenlegung der beiden Knopf-Systeme (`.btn` und `Button`).
- Keine neue Komponente für Formulare.
- Keine Ebenen-Skala für Ebenen innerhalb einer Komponente (z. B. `z-index: 1` und `2`).

## Betroffene Komponenten und Dateien

Nur `desktop-ui`, die Dateien je Task stehen im Ledger. Server, API, Rust und Migrationen sind nicht betroffen.

## Trade-offs

- **Hintergrund-Klick bei Änderungen:**
  - Gewählt: nachfragen, mit dem vorhandenen `confirmDialog`.
  - Verworfen: Hintergrund-Klicks bei Formularen ganz zu ignorieren. Das wäre ein anderes, nicht verlangtes Verhalten
    für saubere Formulare.
  - Erkennen der Änderungen: Vergleich gegen einen Schnappschuss der Felder beim Öffnen, je Formular.
- **Rollen:** `grid` statt `listbox`. Eine Option darf keine bedienbaren Kinder haben, eine Zelle schon.
  Mehrfachauswahl per Checkbox bleibt.

## Risiken und Rollback

- **E2E-Selektoren:**
  - Die Specs wählen über `.btn.danger` und Knöpfe, nicht über `role="option"` (grep über `apps/desktop/e2e/test/`).
  - Schließen per Hintergrund benutzt keine Spec.
- **Globale CSS (R-2072):**
  - Eine gelöschte Regel kann einen Benutzer außerhalb von `src/` haben, etwa `index.html`. Deshalb vor dem Löschen
    über `apps/desktop/ui/` greppen.
  - `globalcss.test.ts` sichert ab.
- **Rollback:** Revert je Task.

## Doku-Impact

- Changelog-Fragment `changelog.d/kern-desktopui-2.md`.
- Kein Abschnitt unter `docs/` beschreibt diese Details.

## Offene Fragen

Keine. Das Nachfragen vor dem Verwerfen folgt dem Titel von R-2066 (Prüfung auf Änderungen).
