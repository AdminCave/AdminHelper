# klein-nachlese-46 — `scope_value` einer Cluster-Ausnahme

## Problem
R-2639: Monitoring-Stack und API-Referenz nennen als `scope_value` den Clusternamen, wie der Agent ihn meldet. Über
200 Zeichen gilt der gekürzte Wert, den das Objekt im Attribut `cluster` zeigt.

## Doku-Impact
`docs/developer/monitoring.html` und `api-reference.html`, DE und EN.

## Risiken
Keine (nur Doku).
