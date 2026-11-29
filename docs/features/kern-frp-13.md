<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-frp-13 — FRP-Live-Test: die run_id des Plugins hält

Zug aus R-1811 (REF, Testlücke).

## Problem / Motivation

Das Plugin `frps-policy` gibt einem zugelassenen Login eine run_id unter dem Präfix seines Users
(`BoundRunID`, `apps/agent/internal/frpspolicy/policy.go:246`), und frps übernimmt den Login-Inhalt der
Plugin-Antwort. Belegt ist das heute nur durch `TestBoundRunID` und die Lesung des frps-Quelltexts (v0.72.0). Kein
Live-Test zeigt, dass frps die vergebene run_id wirklich nimmt und dass ein Login, der die run_id eines verbundenen
Hosts nennt, dessen Steuerverbindung nicht ersetzt.

## Ziel & Nicht-Ziele

Ziel: zwei Live-Fälle in `apps/server/tests/test_frps_policy_live.py` gegen das frps-Image, wie die übrigen:
1. Ein Host meldet sich an; frpc loggt die run_id, die er bekommt (`login to server success, get run id [...]`). Sie
   liegt unter dem Präfix seines Users (`sha256("frps-run-id:" + user)[:8]`, hex, `-`).
2. Der Host bleibt verbunden; ein zweiter Login als Nicht-Host-User (wie `_visitor`) nennt die run_id des Hosts. Die
   Antwort trägt eine run_id unter dem Präfix des zweiten Users, und der Host bleibt angemeldet: frpc des Hosts
   meldet keine neue Anmeldung und keinen Verbindungsabbruch, frps keine ersetzte Steuerverbindung.

frpc kann keine run_id aus der Konfiguration nennen, nur die seiner letzten Anmeldung (frp v0.72.0,
`client/service.go` `loopLoginUntilSuccess`, `client/control_session.go` `buildLoginMsg`). Fall 2 braucht deshalb
einen kleinen Login-Client im Test: TCP im Netz-Namensraum von frps, TLS mit dem Agent-Zertifikat der Fixture
`pki`, yamux, ein Stream, eine Login-Nachricht im Format v1, die LoginResp lesen, schließen.

Nicht-Ziele: kein Produktcode, kein Arbeitsverbindungs-Fall (die run_id-Geheimhaltung als Schranke bleibt, wie in
R-1317 festgehalten), kein allgemeiner frp-Client.

## Betroffene Komponenten & Dateien

`apps/server/tests/test_frps_policy_live.py` (Fälle und der Login-Client).

## Datenmodell / API / Migrationen

Keine.

## Externe Integrationen

frp v0.72.0, gelesen am 2026-11-29:
- `pkg/msg/msg.go`: `TypeLogin = 'o'`, `TypeLoginResp = '1'`; Login-Felder `version`, `user`, `privilege_key`,
  `timestamp`, `run_id`, `metas`, `pool_count` …; LoginResp `version`, `run_id`, `error`.
- golib v0.8.2 `msg/json/pack.go`: ein Typ-Byte, die Länge als int64 big-endian, dann JSON (Wire-Protokoll v1, der
  Standard).
- `pkg/util/util/util.go` `GetAuthKey`: `privilege_key` = hex(md5(token + dezimaler Unix-Zeitstempel)).
- `pkg/config/v1/client.go`: TLS an, `disableCustomTLSFirstByte` standardmäßig an (kein Byte 0x17 vor TLS),
  `tcpMux` an; `client/connector.go`: yamux-Client (Fork `fatedier/yamux` v0.3.0), Login auf dem ersten Stream.
- yamux-Rahmen (12 Byte: Version, Typ, Flags, Stream-ID, Länge): vor dem Bau in der Spezifikation des Forks
  nachlesen (`spec.md`), nicht verifiziert.

## Trade-offs & Alternativen

- **Eigener Login-Client im Test** oder ein gepatchtes frpc-Image: Das Image müsste gebaut und gepinnt werden; der
  Client ist rund 60 Zeilen Python und prüft genau den einen Login. Empfehlung: Client im Test.
- **Gegenprobe:** Den Fall gegen ein frps ohne die Login-Op des Plugins zu fahren, zeigte den Ersatz der
  Steuerverbindung; das kostet einen zweiten frps-Container. Empfehlung: als Gegenprobe des Prüfers einmal von Hand,
  nicht als dauerhafter Fall.

## Risiken & Rollback

Ein Live-Test mehr in der Server-Suite (Docker), wenige Sekunden. Rollback: `git revert`.

## Doku-Impact

Keine (Test).

## Offene Fragen

Keine. Kevin hat die Zeile am 2026-11-27 angenommen.
