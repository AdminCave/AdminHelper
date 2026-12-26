# klein-nachlese-43 — Desktop- und Test-Nachlese (Roadmap R-2629, R-2633, R-2624, R-2632)

## Problem
- R-2629: `/home/al-.` am Satzende bleibt im Diagnosebericht stehen.
- R-2633: `port_registry_takes_the_server_port_when_it_is_free` wackelt: ein paralleler Test kann den freigegebenen
  Port belegen, bevor `assign` ihn prüft.
- R-2624: ein Testtitel nennt noch `cardStatus`.
- R-2632: Test-Factories des Monitorings laufen mit `autoflush=True`, die Anwendung mit `False`; der neue Halbsatz in
  der CI/CD-Seite liest sich wie Teil der Aufzählung.

## Ziel & Nicht-Ziele
Die vier Punkte beheben. Umgestellt werden nur die Factories in Testdateien, die `get_db` ersetzen.

## Doku
`docs/developer/cicd.html` DE und EN (Klammern); `changelog.d/klein-nachlese-43.md` für R-2629.

## Risiken & Rollback
Eine Zeile Produktcode (Muster der Anonymisierung), sonst Tests und Doku; ein Commit je Task.
