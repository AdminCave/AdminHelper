# klein-nachlese-45 — Länge des Clusternamens

## Problem
R-2609: `apps/monitoring/app/routers/agent.py` `_cluster` kappt den Clusternamen aus dem Report bei 500 Zeichen, das
Attribut `cluster` des Objekts bei 200 (`app/objects.py`). Eine Cluster-Ausnahme wird mit dem Attributwert angelegt
und trifft bei einem längeren Namen nicht.

## Ziel
Beide Stellen kürzen gleich, auf 200 Zeichen.

## Doku-Impact
Keiner: keine Seite nennt die Länge.

## Risiken
Keine Migration; eine Ausnahme mit mehr als 200 Zeichen Clusternamen konnte über die Oberfläche nicht entstehen.
