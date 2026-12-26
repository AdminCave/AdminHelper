# klein-nachlese-37 — Nits der Kern-Zuege vom 2026-12-25

Roadmap R-2598.

## Problem
Die Branch-Pruefungen der Kern-Zuege liessen sieben Nits ohne Risikopfad offen: zwei Hook-Beispiele versprechen mit
`raise` eine Meldung, die der Webhook-Aufrufer nicht mehr bekommt; ein Test-Docstring ist unvollstaendig; die
`keyPath`-Regel fehlt in der Hook-Anleitung; zwei Agent-Tests haben eine knappe oder unkommentierte Frist; ein
englischer Doku-Satz ist verdreht und ein Changelog-Fragment ohne Titel; `serverName` der Aktivierung ist ungetestet.

## Doku-Impact
`docs/developer/hooks.html` und EN (keyPath-Regel), `docs/en/developer/server.html` (Wortstellung).

## Risiken
Keine: Beispiele, Doku, Tests.
