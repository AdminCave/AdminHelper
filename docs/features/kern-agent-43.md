<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# kern-agent-43 — Agent: Windows-Nachlese, Platten, Netzsummen, Pakete

Roadmap R-2470, R-2465, R-2464, R-2469, R-2474, R-2480, R-2492, R-2541, R-2568, R-2481, R-2484, R-2485, R-2486,
R-2487, R-2493, R-2551.

## Problem / Motivation
- **Self-Update (R-2470):** Eine Version, die ihren Health-Check einmal nicht besteht, bietet der Windows-Agent nie
  wieder an, auch wenn die Ursache vorübergehend war.
- **UrBackup-Anmeldung (R-2465):** Die Sonde prüft die Antwort auf die Anmeldung nicht streng genug.
- **lvm_thin (R-2464):** Der Kernel meldet einen Pool, dessen Status er nicht lesen kann, als `Error` allein
  (`drivers/md/dm-thin.c`, `pool_status`); die Sonde scheitert daran, statt den Pool als ausgefallen zu zählen.
- **CA-Kopie (R-2469):** Endet der Agent zwischen dem Ablegen der neuen Identität und der Kopie für apt/dnf, bleibt die
  Kopie auf dem alten Stand.
- **Absturz-Ereignisse (R-2474):** `wevtutil` schreibt Anzeigenamen außerhalb ASCII nicht als UTF-8; der Name passt dann
  nicht zu dem aus dem Service Control Manager.
- **Platten (R-2480, R-2487):** Auf Windows verwirft ein einzelnes nicht lesbares Laufwerk alle Platten, die
  Laufwerksliste hat keine Frist, und es gibt zwei Mechanismen für hängende Mounts.
- **Netzsumme (R-2492, R-2493):** Auf Azure mit beschleunigtem Netz bilden synthetische NIC und VF eine Karte; der Agent
  zählt beide.
- **frpc-Lizenz (R-2541):** Neben `frpc.exe` fehlt der Lizenztext von frp (Linux- und FreeBSD-Pakete haben ihn).
- **Allowlist (R-2568, R-2484, R-2481):** `w32tm /query /status` fehlt, `time_synchronized` kommt unter Windows nie an;
  die `sc`-Einträge haben keinen Aufrufer mehr.
- **Temperaturen (R-2481, R-2486):** Fällt der erste von zwei gleichnamigen Sensoren aus, meldet der zweite unter dessen
  Namen.
- **Discovery (R-2485):** Ein hängender Netz-Mount lässt alle Pfad-Marker unentschieden.
- **Pakete (R-2551):** Beim Upgrade behält eine abgeschaltete, aber laufende Unit das alte Binary; der Marker einer
  abgebrochenen Installation überlebt bis zum nächsten Upgrade.

## Ziel & Nicht-Ziele
Jeder Punkt oben ist behoben und mit einem Test belegt. Nicht-Ziele: der Update-Satz für Windows bleibt bei drei Dateien;
kein neues Feld im Report; keine Änderung am Health-Check selbst.

## Betroffene Komponenten & Dateien
`apps/agent/internal/{selfupdate,probe,enroll,monitor,allowlist,discovery,service}`, `apps/agent/deb`, `apps/agent/rpm`,
`apps/monitoring/app/checkers/agent.py` (nur Docstring).

## Datenmodell / API / Migrationen
Keine. Die Datei `failed` im Update-Ordner des Windows-Agents bleibt, wie sie ist (nur die Version); ihre Änderungszeit
ist die Zeit des Fehlschlags, die Zahl der Fehlschläge steht daneben in `failed-count`.

## Externe Integrationen
- [dm-thin.c](https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/drivers/md/dm-thin.c): `Fail` und
  `Error` stehen allein.
- [Azure, beschleunigtes Netz](https://learn.microsoft.com/en-us/azure/virtual-network/accelerated-networking-how-it-works):
  synthetische NIC und VF tragen dieselbe MAC; unter Linux ist die VF der synthetischen NIC untergeordnet.
- [w32tm](https://learn.microsoft.com/en-us/windows-server/networking/windows-time-service/windows-time-service-tools-and-settings):
  `/query /status` liest nur.

## Trade-offs & Alternativen
- **Self-Update:** neuer Versuch nach 24 h, danach verdoppelter Abstand, höchstens 30 Tage (Kevin 2026-12-25: 24 h mit
  wachsendem Abstand). Der Deckel hält einen Host, der lange keinen Versuch schafft, erreichbar für dieselbe Version.
- **Absturz-Ereignisse:** U+FFFD gilt als Platzhalter für mindestens ein Zeichen und zählt nur, wenn genau ein Dienst passt.
  Die Codepage von `wevtutil` in eine Pipe ist nicht dokumentiert, eine Umrechnung wäre geraten.
- **Netzsumme:** unter Linux fällt weg, wessen `master` selbst ein Gerät hat (die VF; Bond und Bridge haben keins). Unter
  Windows zählt je permanenter MAC eine Karte, je Richtung mit dem höchsten Wert.
- **Platten:** ein generischer Helfer für alle Plattformen statt zweier Mechanismen.

## Risiken & Rollback
Die Netzsumme sinkt auf betroffenen Azure-VMs einmalig; der Dienst liest einen kleineren Zähler wie nach einem Neustart.
Jede Task ist einzeln zurücknehmbar.

## Doku-Impact
`docs/admin/agent-deployment.html` und `docs/developer/agent.html` mit den englischen Fassungen, dazu die Aussage in
`docs/features/kern-agent-36.md` zum nächsten Versuch. Changelog.

## Offene Fragen
Keine.
