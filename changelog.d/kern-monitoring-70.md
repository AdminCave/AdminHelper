### Fixed
- Monitoring, Ausnahme fuer einen Dienst: *Pruefen, nicht bewerten* wirkt jetzt auch bei einem Check im Modus `list`.
  Bitte einmal unter *Ausgeblendet* pruefen: Im Modus `list` wirkten bisher auch Ausnahmen nicht, die seit 0.48.0 aus
  einem Eintrag unter `ignore` entstanden sind oder die du nach der Uebernahme bestaetigt oder geaendert hast. Sie
  gelten ab diesem Update. Neue Eintraege unter `ignore` werden im Modus `list` keine Ausnahme mehr (R-1538).
