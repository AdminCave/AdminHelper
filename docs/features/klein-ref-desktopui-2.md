<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-ref-desktopui-2 — Kleines im Desktop-UI, Teil 2 (R-2198, R-2199, R-2200, R-2201, R-2202, R-2204, R-2205, R-2207, R-2209)

Quelle: Projekt-Audit 2026-12-09 (UIL-25, UIC-13..22, UIM-17; `.ah-out/audit/AUDIT-2026-12-09.md`, lokal). Nur
`apps/desktop/ui/`; keine API, keine Migration, kein Rust.

## Problem
- **R-2198:** Die Ansible-Seite zeigt nach einem Ladefehler nur Text, ohne Wiederholen; „Lädt“ ersetzt bei jedem Betreten die
  ganze Seite, auch wenn Daten da sind.
- **R-2199:** Die Kopfzeile von Terminal und RDP schneidet bei schmalem Fenster oder langem Ziel die rechten Knöpfe ab.
- **R-2200:** „Ablösen“ je Sitzungs-Tab steht mit `tabindex="-1"` außerhalb der Tab-Reihenfolge, ohne Tastaturweg.
- **R-2201:** „Token erzeugen“ ist während der Anfrage nicht gesperrt (Doppelklick = zwei 24-h-Token); `running` im
  Monitoring-Tab hält nur eine Check-ID.
- **R-2202:** `$modals`-Alias zeigt ins Leere, die Coverage misst nur `src/lib`, `sourcemap: true` gilt auch im Release.
- **R-2204:** 56 feste `font-size`-px-Werte in `components/{terminal,settings,connections}` (12 Stufen), Farb-Literale,
  ein Emoji als Icon des Geheimnis-Umschalters.
- **R-2205:** Sprach-`<select>` ohne zugänglichen Namen, `Tabs` ohne `aria-controls`, `Menu` ohne Kollisionsprüfung am
  Fensterrand.
- **R-2207:** Ports und das Sync-Intervall werden im Formular nicht auf Bereich geprüft; ein leeres Intervall läuft bis zum
  rohen Deserialisierungsfehler von Rust.
- **R-2209:** Ein einzelner Messpunkt zwischen zwei Lücken wird im `TimeChart` nicht gezeichnet.

## Ziel & Nicht-Ziele
Ziel: je Zeile die im Audit beschriebene Änderung, mit einem Test, der ohne sie rot wird (Gegenprobe je Task).
Nicht-Ziele (YAGNI):
- `package.json`-Version von `apps/desktop/ui` (R-2202): braucht `scripts/release/check-versions.sh`, ein Release-Pfad, den
  Kevin merged → offene Frage.
- Mindestfenstergröße in `src-tauri` (R-2199): Rust-/Tauri-Konfiguration und sichtbares Verhalten → offene Frage.
- `--sp-5` zeigt auf `--space-6` (R-2204): eine Korrektur verschiebt jede Verwendung → offene Frage.
- `ui/Tooltip.svelte` bekommt keine Kollisionsprüfung (R-2205; die Zeile nennt nur `Menu`).
- Virtualisierung und serverseitige Filter (R-2206), Mockup-Baum (R-2203), alte Monitoring-Seite (R-2208, R-2211),
  gemeinsames Check-Formular (R-2210, R-2212): siehe „Zurückgestellt“.

## Betroffene Komponenten & Dateien
Alles unter `apps/desktop/ui/` (`desktop-ui`):
- R-2198: `src/pages/Ansible.svelte`, `Ansible.test.ts`
- R-2199: `src/components/terminal/SshTerminal.svelte`, `RdpSession.svelte` (+ Tests)
- R-2200: `src/components/terminal/SessionTabs.svelte`, `SessionTabs.test.ts`
- R-2201: `src/components/infra/provisioning/ProvisioningDialog.svelte`, `infra/tabs/MonitoringTab.svelte` (+ Tests)
- R-2202: `vite.config.ts`, `vitest.config.ts`
- R-2204: `src/components/{terminal,settings,connections}/*.svelte`, `infra/TunnelModal.svelte`, `src/styles/app.css`
- R-2205: `settings/GeneralSection.svelte`, `ui/Tabs.svelte`, `ui/Menu.svelte` (+ Tests)
- R-2207: ein neues Modell `src/lib/models/…` für Port und Intervall, `infra/ServerConnectionModal.svelte`,
  `infra/TunnelModal.svelte`, `settings/WorkspaceSection.svelte`
- R-2209: `src/components/charts/TimeChart.svelte` (+ Test)

## Datenmodell / API / Migrationen
Keine. Kein Vertrags-Drift: die Server-API bleibt unberührt, die Grenzen für Port und Intervall (Audit: 1..65535 und 1..1440) liest T7 gegen
`apps/server` und `src-tauri` nach, statt sie zu übernehmen.

## Externe Integrationen
Tauri 2: Name der Env-Variable für Debug-Builds in `vite.config.ts` (R-2202). Das Audit nennt `TAURI_ENV_DEBUG`
„nicht nachgelesen“; T5 liest es in der Tauri-Doku nach, bevor es die Zeile übernimmt.

## Trade-offs & Alternativen
- R-2200: Kürzel `Umschalt+D` im Tab-`onkeydown` (Audit-Vorschlag, der Fokus liegt auf dem Tab, nicht im Terminal) statt
  Kontextmenü je Tab: kleiner, kein neues Muster. Das Kürzel steht im `title` des Ablösen-Knopfs.
- R-2204: Zwischengrößen auf die nächste `--text-*`-Stufe; das verschiebt Texte um höchstens einen halben Pixel. Ein
  Quelltext-Test (kein px-`font-size`, kein Hex-/rgb-Literal in den drei Verzeichnissen, mit Erlaubnisliste) hält es.
  Auf der Dev-Box ist kein Display: die Optik ist nicht abgenommen, das nennt der PR.
- R-2207: ein gemeinsamer Prüfer statt dreimal `Number(v)`; Feldfehler über `FormField` wie in `ExceptionDialog`.

## Risiken & Rollback
Reine UI-Änderungen, je Task einzeln zurücknehmbar. Risiko R-2204 (Halbpixel), R-2202 (Release-Builds ohne Sourcemaps
fehlen in Diagnosen). `kern-rdp-12` ändert `lib/i18n/dictionaries.ts` und `lib/bridge/types.ts`: neue Schlüssel (R-2205,
R-2207) können dort beim Merge von `origin/main` konfligieren → vor dem Push `git merge-tree` prüfen.

## Doku-Impact
Keine Doku-Seite beschreibt Kürzel oder diese Details (`grep` über `docs/` ohne Treffer); ein Eintrag in
`changelog.d/klein-ref-desktopui-2.md` (T10). Keine DE/EN-Seite.

## Zurückgestellt (Entscheidung oder Abhängigkeit, Roadmap-Notiz trägt den Grund)
- R-2203 (Mockup-Baum löschen): der Zeitpunkt ist Kevins Entscheidung, das Mockup dient P2c (`arch-monitoring-neu-p2c`)
  als Vorlage → `zurückgestellt` bis R-1886 abgeschlossen.
- R-2206 (Virtualisierung, serverseitige Filter): ändert Tastaturnavigation und evtl. die Server-API → Frage an Kevin.
- R-2208, R-2211: betreffen nur die alte Monitoring-Seite, die R-1886 ablöst → `zurückgestellt` bis R-1886.
- R-2210, R-2212: das Audit verlangt, sie mit R-0715/R-0716 zu bauen („sonst doppelt“) → `zurückgestellt` bis R-0716.

## Offene Fragen (Kevin)
1. R-2202: `apps/desktop/ui/package.json` auf die App-Version bringen und in `check-versions.sh` aufnehmen (Release-Pfad,
   Kevin merged) oder auf `0.0.0` festlegen? Empfehlung: eigene Zeile, `0.0.0` (kein Release-Pfad).
2. R-2199: Mindestfenstergröße in `src-tauri/tauri.conf.json` setzen (Wert?) — Empfehlung 800×600, nicht Teil dieses Zugs.
3. R-2204: `--sp-5` auf `--space-5` korrigieren? Empfehlung: nein, erst die Verwendungen zählen (eigene Zeile).
