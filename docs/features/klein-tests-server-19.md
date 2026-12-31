# klein-tests-server-19 — server_ids ohne festgelegte Reihenfolge

## Problem (R-2685)
`apps/server/tests/test_users.py` vergleicht die Antwort von POST/PUT/GET `/api/users` wörtlich mit dem, was
`_user_response` aus einem neu geladenen Objekt baut. Das Anlegen sortiert nach `Server.id`, die Relation
`User.servers` und die Abfrage beim Aendern haben kein `ORDER BY`; die Reihenfolge in `server_ids` ist damit zufällig. Im CI-Lauf 53003493241
(`main` bei e75cc858d) kam sie zweimal vertauscht zurück.

## Ziel und Nicht-Ziele
Der Test prüft weiter Schlüssel und Werte, `server_ids` aber als Menge (sortiert). Kein `order_by` im Produkt: die
API sagt keine Reihenfolge zu.

## Doku-Impact und Risiken
Keine Doku. Risiko: keines ausserhalb des Tests.
