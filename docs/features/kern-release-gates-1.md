# kern-release-gates-1: rote Prüfungen vor dem Release

Roadmap: R-2514, R-2527, R-2569.

## Problem / Motivation
- **R-2514:** Der wöchentliche Dependency Audit ist rot. Im npm-Teil trägt nur noch das Lockfile der Desktop-E2E-Suite
  hohe Funde. Sie hängen alle an `cheerio` 1.2.0 (`domutils`, `parse5`, `css-what`, `css-select`), das `webdriverio`
  10.2.0 mitbringt. Von beiden gibt es keine neuere Version, und die behobenen Unterpakete passen nicht zu `cheerio`
  1.2.0 (belegt: `domutils` 4 und `css-select` 7 brechen `cheerio.load()`).
- **R-2527:** `test_a_server_writes_at_most_the_capped_number_of_names_per_kind` zählt alle Log-Einträge. Schreibt der
  HTTP-Client des Tests einen INFO-Eintrag mit, ist der Test rot; so im Sammellauf auf der warmen Box.
- **R-2569:** `pkg_repo_build_test.sh` scheitert auf der warmen Box an `apt-get install`, die Ausgabe von dpkg fehlt.
  Ursache: `No space left on device`. Von 30 GiB belegt `apps/desktop/src-tauri/target` 14 GiB, weil die Box über
  Wochen lebt und cargo alte Stände nie löscht; frei waren 757 MiB.

## Ziel & Nicht-Ziele
Ziel: `npm audit --audit-level=high` im E2E-Lockfile ohne Fund, beide Sammellauf-Schritte auf der warmen Box grün.
Nicht-Ziele: ein Wechsel der webdriverio-Hauptversion; eine größere Platte der VM-Vorlage; die Image-Scans des Audits
(das Gateway-Image hebt kern-gateway-4, ein weiteres Image wartet auf seine Basis).

## Betroffene Komponenten & Dateien
`apps/desktop/e2e/` (Lockfile, Platzhalter), `apps/monitoring/tests/test_agent_report.py`,
`scripts/tests/pkg_repo_build_test.sh`, `scripts/vm/iter.sh`, neu `scripts/vm/box_space.sh`.

## Datenmodell / API / Migrationen
Keine.

## Externe Integrationen
npm `overrides` mit `$name`-Verweis auf eine direkte Abhängigkeit:
https://docs.npmjs.com/cli/v11/configuring-npm/package-json#overrides

## Trade-offs & Alternativen
- **Platzhalter statt `cheerio` (gewählt):** `webdriverio` lädt `cheerio` erst in `getHTML()` mit Shadow-DOM und nur in
  einer BiDi-Sitzung; keine Suite ruft das auf, und WebKitWebDriver spricht kein BiDi. Der Platzhalter wirft mit einem
  klaren Satz, falls es doch jemand tut. Verworfen: `webdriverio` 8 (großer Rückschritt), Overrides auf die
  Unterpakete (brechen `cheerio`), eine Ausnahme im Audit (Fund bliebe).
- **Platz schaffen, wenn er fehlt (gewählt):** `iter.sh` löscht `target` auf der Box nur unter 5 GiB frei; der nächste
  Build ist dann einmal kalt. Verworfen: `target` vor jedem Lauf löschen (jede Nacht ein kalter Build).

## Risiken & Rollback
Rein in Tests und Test-Infrastruktur, je Task ein Commit, einzeln zurücknehmbar.

## Doku-Impact
`apps/desktop/e2e/README.md` (Platzhalter) und `DEVELOPMENT.md` (Platz auf der warmen Box). Keine Nutzer-Doku.

## Offene Fragen
Keine.
