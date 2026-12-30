# Skript-Tests aus dem Audit, Teil 3

## Problem
- R-0596: `desktop_e2e_connect.sh` merkt sich einen Container erst nach `docker run` zum Aufraeumen; bricht der Lauf
  dazwischen ab, bleibt der Container stehen.
- R-2367: Der Abgleich der Geheimnis-Namen mit `SECRET_KEYS` liest `.env.example`, nicht `docker-compose.yml`.
- R-2371: Der Deinstaller-Test akzeptiert das Projekt-Label an irgendeinem Aufruf statt an jedem.

## Ziel und Nicht-Ziele
Nur die drei Luecken; kein Produktcode. Die uebrigen Zeilen des Zugs sind abgedeckt oder zurueckgestellt.

## Doku-Impact
Keine.

## Risiken
R-0596 liegt in einer schweren Suite (Sammellauf); die Aenderung verschiebt nur vier Zeilen.
