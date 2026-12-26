# klein-nachlese-42 — Nits aus klein-nachlese-40 (Roadmap R-2628)

## Problem
- Die CI/CD-Seite nennt den zweiten Versuch für Image-Pull und Image-Build nicht.
- Der Test des Image-Pulls lässt nur den ersten Pull scheitern; ein zweiter Pull ohne Wiederholung fiele nicht auf.
- Die Test-Factory des Monitorings läuft mit `autoflush=True`, die Anwendung mit `autoflush=False`; ein fehlendes
  `flush` bleibt in den Tests grün.
- Der Hook-Test liest die PID vor den Asserts; ein früh gescheiterter Worker meldet `FileNotFoundError` statt des
  Ergebnisses.

## Ziel & Nicht-Ziele
Die vier Punkte beheben. Die Image-Bezüge in `pkg-repo` und `gateway-config` bekommen keinen zweiten Versuch: dort
ist kein Ausfall belegt.

## Doku
`docs/developer/cicd.html` DE und EN.

## Risiken & Rollback
Nur Tests und Doku; ein Commit je Task.
