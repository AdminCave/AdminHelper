<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-kommentare-agent-1

## Problem / Motivation
R-1883: Der Doc-Kommentar von `nextcloudAIO` in `apps/agent/internal/probe/app_nextcloud_aio.go` ist nach R-1837
unregelmaessig umbrochen (Zeilen enden mitten im Satz, eine bricht nach `t`, eine ist nach `It stats` abgeschnitten).

## Ziel & Nicht-Ziele
Ziel: der Kommentar wird neu umbrochen, Wortlaut unveraendert. Nicht-Ziel: Code oder Inhalt aendern.

## Betroffene Komponenten & Dateien
`apps/agent/internal/probe/app_nextcloud_aio.go` (nur Kommentar).

## Datenmodell / API / Migrationen
Keine.

## Externe Integrationen
Keine.

## Trade-offs & Alternativen
Keine.

## Risiken & Rollback
Keine, reine Kommentaraenderung; Revert des Commits.

## Doku-Impact
Keine (interner Kommentar).

## Offene Fragen
Keine.
