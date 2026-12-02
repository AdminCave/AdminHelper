### Fixed

- **Desktop: Ansible startet ueber einen laufenden STCP-Tunnel:** Bekam der Visitor lokal denselben Port wie auf dem Server (die Standardvergabe), brach der Start mit „der Tunnel laeuft nicht“ ab, obwohl die SSH-Sitzung ueber denselben Tunnel ging. Die Pruefung vor dem Start fragt jetzt den Desktop, ob ein laufender Visitor das Ziel stellt, statt aus einem unveraenderten Ziel auf einen fehlenden Visitor zu schliessen (R-1926).
