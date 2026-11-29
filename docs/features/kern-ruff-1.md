<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-ruff-1 — ruff: die Standardregeln seit 0.16 übernehmen

Roadmap: R-1189 (REF)

## Problem / Motivation
`ruff.toml` hält mit `select = ["E4", "E7", "E9", "F", "I"]` den Regelsatz bis ruff 0.15 fest (ci-5). Seit 0.16 umfasst
der Standard rund 400 Regeln; mit 0.17.4 treffen sie 1732 Stellen in 41 Regeln (Messung 2026-11-29 über `apps/server`,
`apps/monitoring`, `apps/ca-issuer`, `apps/pycommon`, `scripts`). Die Zeile verlangt, jede Regel zu bewerten.

## Ziel & Nicht-Ziele
- Ziel: `ruff.toml` nimmt den Standard von ruff (kein `select`) mit einer begründeten `ignore`-Liste; der Code ist
  unter diesem Satz sauber. Neue Standardregeln eines späteren ruff kommen dann mit dessen Pin-Update auf den Tisch.
- Nicht-Ziel: Regeln über den Standard hinaus; Verhalten ändern. Die Fixes sind mechanisch (sichere Autofixes) oder
  kleine Umformungen ohne andere Semantik.

## Bewertung je Regel (Treffer 2026-11-29)
Übernommen, sicherer Autofix: UP045 (341), UP017 (201), UP007 (144), FURB167 (57), PLR0402 (50), UP035 (49),
RUF100 (25), UP041 (4), UP037 (3), PYI041, FURB188, PIE804, UP012, RET501, PLR1711 (je 1).
Übernommen, von Hand: RUF059 (22), C408 (25), SIM102 (7), SIM117 (4), PIE810 (3), RUF015 (3), SIM401,
SIM103, SIM115, S110 (je 2), B017, PLC0206, SIM223, FURB162, B023, RUF024, UP047, EXE001, C402 (je 1).
B008 (305) übernommen mit `lint.flake8-bugbear.extend-immutable-calls` für `fastapi.Depends`,
`fastapi.params.Depends`, `app.core.identity.require_scope` und `app.core.identity.require_scope_brief`: das ist das
FastAPI-Muster (296 `Depends`, 8 Scope-Prüfer), übrig bleibt ein echter Treffer (`x509.DNSName`).
Nicht übernommen (`ignore`, je mit Grund in `ruff.toml`):
- UP031 (255, kein sicherer Fix): `%`-Formatierung ist in den Skripten durchgängiger Stil, die Umstellung bringt
  keinen Fehlerschutz.
- PLW1510 (95): `subprocess.run` ohne `check=` ist bei uns Absicht, die Aufrufer werten `returncode` aus; ein
  erzwungenes `check=False` wäre nur Rauschen.
- BLE001 (48): die breiten `except Exception` stehen an Grenzen (Collector, Probe, Hintergrund-Job), die einen
  Fehler melden statt den Lauf zu beenden.
- ISC004 (33): implizite String-Verkettung in Listen ist bei uns gewollter Zeilenumbruch langer Texte.
- RUF012 (30): Klassen-Attribute in Pydantic- und SQLAlchemy-Modellen; die Frameworks kopieren die Defaults.
- TRY004 (5): Pydantic-Validatoren müssen `ValueError` werfen; ein `TypeError` würde zum 500 statt zum 422.

## Prüfbefehl während des Baus
Bis T5 gilt im Repo der alte Satz. Je Task ist der Pfad sauber unter dem Zielsatz:
`ruff check --isolated --config "line-length=100" --config "target-version='py313'" --config
"lint.isort.known-first-party=['app','ah_common']" --config "lint.flake8-bugbear.extend-immutable-calls=['fastapi.Depends','fastapi.params.Depends','app.core.identity.require_scope','app.core.identity.require_scope_brief']"
--extend-ignore UP031,PLW1510,BLE001,ISC004,RUF012,TRY004 --exclude docs,data <pfad>`, danach `ruff format --check`.

## Betroffene Komponenten & Dateien
Python unter `apps/server` (mit `apps/pycommon`), `apps/monitoring`, `apps/ca-issuer`, `scripts` (ohne Harness), dazu
`ruff.toml`, `DEVELOPMENT.md`. Harness-Pfade (`scripts/dev/`, `scripts/vm/`, `scripts/tests/run.sh`, `heavy.sh`)
nur auf Kevins Wort (T4).

## Datenmodell / API / Migrationen
Keine. `Optional[X]` → `X | None` ändert weder das OpenAPI-Schema noch SQLAlchemy-Mappings (Python 3.13+);
`test_openapi_snapshot` steht im Verify der Server-Task. Alembic-Revisionen bleiben unberührt (ihr Inhalt ist
eingefroren, Autofixes dort nur Typ-Annotationen und Importe).

## Externe Integrationen
ruff 0.17.4 (gepinnt), Regel-Doku https://docs.astral.sh/ruff/rules/.

## Trade-offs & Alternativen
- Standard + `ignore` statt einer ausdrücklichen Liste der übernommenen Regeln: der Standard deckt auch die rund 370
  Regeln ab, die heute nichts treffen; eine Liste würde sie verlieren. Preis: ein Pin-Update von ruff kann neue
  Treffer bringen, das zeigt dann sein PR.
- Per Komponente eine Task: gemeinsam testbar, einzeln rücknehmbar, und der Prüfer sieht einen lesbaren Diff.

## Risiken & Rollback
Ein Autofix ändert Semantik nur bei unsicheren Fixes; die bleiben aus (`--fix` ohne `--unsafe-fixes`), Handfixes
prüft der Reviewer je Task. UP017 (`datetime.UTC`) ist dasselbe Objekt wie `timezone.utc`. Rollback: Revert je Task.

## Doku-Impact
`DEVELOPMENT.md` (Abschnitt Python-Lint) nennt den Regelsatz; kein Produktverhalten. Kein Changelog-Eintrag (intern).

## Offene Fragen
- T4: Die Harness-Pfade tragen 21 Treffer. Bereinigen (Kevins Wort nötig) oder per `per-file-ignores` beim alten
  Satz lassen? Empfehlung: bereinigen, die Fixes sind dieselben mechanischen wie sonst.
