# Zug klein-nachlese-38: Reste nach P2c und eine Test-Nachlese

## Problem
- **R-2590:** Nach dem Wegfall der alten Server-Ansicht liegen Komponente, Funktionen, CSS-Klassen und ein Prop in der
  Desktop-UI, die nur noch ihre eigenen Tests benutzen.
- **R-2604:** `_free_ports` in `test_frps_supervisor_policy.py` bildet bei einer unteren Grenze des ephemeren Bereichs
  unter 12000 einen negativen Bereich; das Ledger `klein-tests-server-15` nennt eine andere Zahl als der Code.
- **R-2608:** Nits der Abschlussprüfung von P2c: Ausnahme-Dialog wählt bei „an einen Messwert binden“ die erste statt
  der schlechtesten Metrik vor; Live-Specs prüfen weniger, als ihr Titel sagt; zwei Kommentare.

## Ziel / Nicht-Ziele
Toten Code entfernen, die genannten Nits beheben. Sichtbar ändert sich nur die Vorauswahl der Metrik im
Ausnahme-Dialog (dieselbe, die Zeile und Kachel zeigen). Der Query-Test für die zwei Proxmox-Zähler aus R-2608 steht
bereits auf `main` (`test_backup_metrics_read_the_guests_left_out_and_stopped_too`).

## Doku-Impact
Keine.

## Risiken
Ein vermeintlich verwaister Name wird doch gebraucht: `npm run check`, die Suite und ein Grep fangen das. Die
Live-Specs laufen erst im Sammellauf.
