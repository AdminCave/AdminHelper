<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-server-26 — Login-Limit auch je Benutzername

**Problem (R-0902):** Das Login-Limit zählt nur je Client-IP.

**Ziel:** Ein zweites Limit je Benutzername. Es verzögert Antworten, das Konto wird nie gesperrt.

**Verhalten**, nach dem IP-Limit und der Zertifikatsprüfung, vor der Benutzersuche (unbekannte Namen verhalten sich
also gleich):
- Name und Adresse zusammen: 5 Versuche je 60 s, darüber 429. Nur eine Anmeldung unter diesem Namen von dieser
  Adresse setzt den Zähler zurück.
- Name über alle Adressen, von denen er sich in den letzten 30 Tagen nicht angemeldet hat: 5 Versuche je 60 s frei,
  danach warten die Antworten 1,5 s je weiterem Versuch, höchstens 7,5 s. Eine Anmeldung setzt diesen Zähler nicht
  zurück. Eine bekannte Adresse zählt und wartet hier nicht.

**Nicht-Ziele:** `/password`, `/refresh` und `/bootstrap` (nur IP-Limit); IPv6-Präfixe; neue Einstellungen.

**Bauform:** Zähler über das vorhandene `increment()` (Redis, sonst In-Memory), Schlüssel mit SHA-256 des Namens, weil
das Modul Schlüssel loggt. Das Zählen läuft in einer synchronen Dependency im Threadpool, das Warten in einer
asynchronen: kein Thread und keine DB-Verbindung sind dabei gebunden.

**API:** keine neue Antwort (429 gibt es schon), keine Migration.

**Grenzen:** 7,5 s liegen unter den Zeitlimits der Clients (Web 15 s, Desktop 45 s). Ohne Persistenz in Redis gilt nach
dessen Neustart jede Adresse bis zur nächsten Anmeldung als unbekannt. Rollback: Revert.

**Offene Frage:** Soll der Name ab dem elften Versuch je Minute aus unbekannten Adressen mit 429 antworten (T2)?
Empfehlung: ja; bekannte Adressen melden sich weiter an.

**Doku-Impact:** `docs/developer/server.html`, `docs/developer/api-reference.html`, je DE+EN.
