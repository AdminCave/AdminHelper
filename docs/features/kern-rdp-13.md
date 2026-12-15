<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# kern-rdp-13 — Desktop: Sitzungsende, Broadcast, Pin-Bestätigung, Host-Form, OpenH264-I/O

Zug aus dem Projekt-Audit 2026-12-09 (Roadmap R-2180, R-2181, R-2183, R-2185, R-2186). R-1971, R-2056
und R-2182 überschneiden sich mit offenen Desktop-Branches, R-2184 wartet auf eine Frage an Kevin: alle vier
fahren in `kern-rdp-14`.

## Problem je Zeile

- **R-2180:** `PtyRegistry::close` (`apps/desktop/src-tauri/src/pty.rs`) beendet das Programm unter Unix nur
  mit SIGHUP. Ein Programm, das SIGHUP ignoriert, läuft samt Sitzungseintrag und zwei Threads weiter.
- **R-2181:** `PtyRegistry::broadcast` schreibt seriell und ohne Frist. Eine Sitzung, deren Programm nicht
  liest, hält alle folgenden und den Aufrufer auf.
- **R-2183:** `rdp_trust_certificate` (`rdp_embedded/tofu.rs`) speichert jeden Fingerabdruck für jede
  RDP-Identität des Workspaces, ohne Bezug zu einem Zertifikat, das eine Sitzung gemeldet hat.
- **R-2185:** Ein Host der Form `name:3390` gilt in `session_info` und `prepare` (`rdp_embedded/mod.rs`) als
  IPv6-Adresse; die Sitzung scheitert mit einem Auflösungsfehler statt mit einem Hinweis.
- **R-2186:** `openh264::ensure` prüft (SHA-256), entpackt (bzip2) und schreibt auf einem async-Worker.

## Ziel und Nicht-Ziele

Ziel: Jede Zeile ist mit einem Test belegt (Bug: erst rot). Nicht-Ziel: Gegendruck der Terminal-Ausgabe
(R-1971), Upload-Ersatz (R-2056), RDP-Ende im Backend (R-2182), Schalter für die Zwischenablage (R-2184).

## Betroffene Dateien

`apps/desktop/src-tauri/src/pty.rs`, `rdp_embedded/tofu.rs`, `rdp_embedded/mod.rs`, `rdp_embedded/openh264.rs`.
Kein Tauri-Command ändert seine Signatur, kein Typ in `bridge/types.ts`.

## Entwurf

- **R-2180:** `close` sendet wie bisher SIGHUP; endet das Programm nicht binnen einer Schonfrist (einige
  Sekunden), folgt SIGKILL an denselben Prozess, solange er nicht abgeholt ist (dieselbe Grenze wie heute
  beim Killer). Windows unverändert.
- **R-2181:** Der Broadcast schreibt je Sitzung ohne gegenseitiges Warten und zählt nur, was binnen einer Frist
  angekommen ist; eine Sitzung, die nicht liest, kostet die übrigen nichts.
- **R-2183:** Der Prozess merkt sich je Identität den zuletzt gemeldeten Fingerabdruck (`CertReport` beim
  Melden); `rdp_trust_certificate` nimmt nur dieses Paar an, genau einmal.
- **R-2185:** Ein Host mit genau einem `:` ist kein IPv6: `prepare` lehnt ihn mit einer klaren Meldung ab
  (Port gehört ins Port-Feld); IPv6 mit und ohne Klammern bleibt.
- **R-2186:** Prüfen, Entpacken und Schreiben laufen in `spawn_blocking`.

## Doku-Impact

Admin-Handbuch DE+EN (Broadcast: eine Sitzung, die nicht liest, hält die übrigen nicht auf);
`docs/features/arch-ssh-terminal.md` (Sitzungsende: SIGHUP, dann SIGKILL). CHANGELOG über
`changelog.d/kern-rdp-13.md`.

## Risiken und Rollback

R-2183 ändert, was die Bestätigung annimmt: Die UI sendet heute genau das gemeldete Paar
(`stores/terminals.ts`), der Weg bleibt. R-2180 schickt SIGKILL nur an ein nicht abgeholtes Kind. Jede Task ist
ein eigener Commit und einzeln zurücknehmbar.

## Offene Fragen

Keine in diesem Zug (R-2184 in `kern-rdp-14`).
