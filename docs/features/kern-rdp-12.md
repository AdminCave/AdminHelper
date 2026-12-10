<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# Eingebettetes RDP: Tunnelweg, Desktopgröße, Bild-WebSocket (kern-rdp-12)

Roadmap: R-2053, R-2054, R-2055 (Kern-Zug, neutral geplant; Einzelheiten nur in der privaten Roadmap).

## Problem / Motivation

- **R-2053:** Für eine Verbindung mit STCP-Zuordnung meldet `tunnel::resolve_connection`
  (`apps/desktop/src-tauri/src/tunnel.rs:86-121`) `via_tunnel: true`, auch wenn kein Visitor des laufenden frpc
  hinter dem Ziel steht (`via_visitor: false`); das Ziel bleibt dann der gespeicherte Host. Die eingebettete
  RDP-Sitzung (`prepare`, `rdp_embedded/mod.rs:272`) verbindet sich so direkt, die Verbindungsinfo
  (`session_info`, `mod.rs:164-187`) nennt trotzdem den Tunnel, und die Pin-Identität (`tofu::pin_identity`,
  `rdp_embedded/tofu.rs:47-69`) trägt die Tunnel-ID. Für Ansible lehnt die UI genau diesen Fall ab
  (`apps/desktop/ui/src/lib/models/ansible.ts:62-67`, R-1202).
- **R-2054:** Die App begrenzt nur die Größe, die sie selbst anfragt (`rdp_embedded/session.rs:49-50`); die
  Größe, die der Server meldet, legt den Bildpuffer (`Framebuffer::apply`, `rdp_embedded/frame_ws.rs:659-671`)
  und jedes Vollbild an. Nur der Fork begrenzt sie (32766 je Seite).
- **R-2055:** Der Bild-WebSocket (`FrameServer::serve`/`login`, `frame_ws.rs:228-320`) nimmt jede Verbindung an
  und prüft erst das Token; Verbindungen über dem Anmelde-Limit warten in der Annahme-Warteschlange, statt
  sofort zu enden, und der Handshake prüft den Ursprung nicht.

## Ziel & Nicht-Ziele

Ziel:
- Eine eingebettete RDP-Sitzung über eine STCP-Zuordnung startet nur, wenn ein Visitor des laufenden frpc das
  Ziel bedient; sonst endet der Start mit einer Meldung, die den Tunnel nennt und sagt, dass er erst laufen muss.
- Eine vom Server gemeldete Desktopgröße über der Fläche von zwei Monitoren je 8192 x 8192 beendet die Sitzung mit
  eigener Meldung, bevor die App Puffer dafür anlegt.
- Der Bild-WebSocket nimmt im Handshake nur den Ursprung der eigenen Webviews an und schließt Verbindungen über dem
  Anmelde-Limit sofort.

Nicht-Ziele:
- SSH, externes RDP und Web ohne laufenden Visitor (dieselbe Frage, anderer Weg): eigene Roadmap-Zeile, wenn Kevin
  sie annimmt.
- Eine Grenze im Fork `AdminCave/IronRDP` (er legt sein Bild vor unserem Code an): hängt an R-1285, eigene Zeile.

## Betroffene Komponenten & Dateien

- **desktop** (`apps/desktop/src-tauri/`):
  - `src/rdp_embedded/mod.rs`: `prepare` lehnt `via_tunnel && tunnel_type == "stcp" && !via_visitor` ab; der Test
    `session_info_shows_the_tunnel_prepare_resolved` pinnt heute genau die abgelehnte Kombination (leere
    `bindings`) und bekommt eine Bindung, dazu ein neuer Ablehnungs-Test.
  - `src/rdp_embedded/frame_ws.rs`: Größenprüfung vor dem Anlegen des Puffers; der Weg, auf dem die Sitzung
    endet, entscheidet der Bau (der Aufrufer in `session.rs`). Handshake mit Header-Callback
    (`accept_hdr_async_with_config`), der den `Origin` gegen die erlaubten Ursprünge prüft und sonst mit 403
    antwortet; `accept` nicht mehr am Zähler gegated, überzählige Verbindungen werden geschlossen.
  - `src/rdp_embedded/session.rs`: nur falls der Abbruch dort gemeldet wird.

## Datenmodell / API / Migrationen

Keine. Kein neuer Tauri-Befehl; `AppError`-Varianten bestehen.

## Externe Integrationen

- Tauri 2: Ursprung der Webviews je Plattform (`tauri://localhost` auf Linux/macOS, `http://tauri.localhost`
  auf Windows, `devUrl` im Debug-Build) vor dem Bau in der offiziellen Doku nachlesen; bevorzugt den Ursprung
  zur Laufzeit aus der URL des Webviews ableiten statt ihn fest zu schreiben.
- tungstenite: `accept_hdr_async_with_config` und die Callback-Signatur aus der Doku der verwendeten Version.

## Trade-offs & Alternativen

- R-2053: Ablehnen statt still direkt verbinden (Empfehlung) — wie Ansible (R-1202); die Alternative, direkt zu
  verbinden und die Anzeige auf „direkt“ zu ändern, ließe eine gleich adressierte Maschine im lokalen Netz zu.
- R-2054: Flächengrenze `SCREENS * 8192 * 8192` statt Seitenlänge, damit nebeneinander oder übereinander liegende
  Monitore passen.
- R-2055: Fehlt der `Origin`, lehnt der Handshake ab (Webviews senden ihn immer); ein lokaler Prozess kann ihn
  fälschen, dagegen schützt weiter das Einmal-Token.

## Risiken & Rollback

- Ein falscher Ursprung sperrt das eingebettete RDP ganz: der Live-Test `rdp-embedded.live.js` (Sammellauf) und
  der CI-Job gegen xrdp zeigen es auf Linux; Windows nur über die Doku, daher Ableitung zur Laufzeit.
- Rollback: Revert der jeweiligen Task.

## Doku-Impact

`docs/admin/frp-tunnel.html` (Fehlerbilder, DE+EN): die neue Meldung, wenn eine eingebettete RDP-Sitzung über
einen STCP-Tunnel ohne laufenden Visitor startet. `docs/developer/desktop.html` (Bild-WebSocket und Sitzung,
DE+EN): Ursprungsprüfung, sofortiges Schließen über dem Anmelde-Limit, Grenze der Desktopgröße. Dazu
`changelog.d/kern-rdp-12.md`.

## Offene Fragen

- Keine aus Kevins Bereich; die Ablehnung in R-2053 folgt dem Ansible-Vorbild (R-1202).
