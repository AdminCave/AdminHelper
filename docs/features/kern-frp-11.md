# kern-frp-11: frps prüft auch jede neue Benutzerverbindung gegen die Policy

Roadmap: R-1317 (Kevin 2026-11-27: angenommen, Variante „frps schließt aktiv“).

## Problem

Das Plugin `frps-policy` (`apps/agent/internal/frpspolicy/`) entscheidet heute bei den Ops `Login` und `NewProxy`
(`apps/frps/frps-supervisor.sh:320`). Eine Änderung der Policy wirkt so erst bei der nächsten Anmeldung eines Proxys.
Ein schon registrierter Proxy behält seinen Zustand bis zum Reconnect seines frpc. frps selbst bietet keinen Weg, einen
Proxy von außen zu schließen.

## Ziel

- frps fragt das Plugin auch bei der Op `NewUserConn`: einmal je neuer Benutzerverbindung zu einem Proxy (frp v0.72.0,
  `server/proxy/proxy.go` `handleUserTCPConnection`, gilt für https und für stcp-Visitor).
- Das Plugin lässt die Verbindung nur zu, wenn die aktuelle Policy den Proxy für seinen Host weiter führt:
  - Der Benutzer ist ein Host der Policy.
  - Der Tunnel steht weiter bei diesem Host, mit demselben Typ.
  - Der Schlüssel des Hosts ist derselbe wie bei der Anmeldung.
- Die Prüfung des Schlüssels läuft über eine Marke. Bei der Anmeldung schreibt das Plugin die Marke `ahKeyTag` in die
  Login-Metas, die frps für die Control behält: die ersten 8 Byte von SHA-256 über `"frps-key-tag:" + keyHash`, in Hex.
  Der Schlüssel selbst bleibt draußen (`WithoutKey`).
  `NewUserConn` trägt diese Metas mit (`server/control.go` `UserInfo`, `server/service.go`: frps nimmt den Login-Inhalt
  aus der Plugin-Antwort).
- Ohne Policy lehnt das Plugin ab, wie bei den anderen Ops.

**Nicht-Ziele:**
- Offene Verbindungen trennen. frps hat dafür keinen Eingriff, sie enden mit ihrer Gegenstelle.
- Den Abgleich der Policy beschleunigen (Hook, sonst Reconcile bis 60 s). Diese Grenze bleibt.
- Geänderte Felder eines Tunnels, bei gleichem Typ, je Verbindung prüfen. `NewUserConn` trägt nur Name und Typ des
  Proxys. Ein geänderter Tunnel meldet sich mit der neuen frpc.toml über `NewProxy` neu an.

## Komponenten und Dateien

| Bereich | Dateien |
|---|---|
| agent (Plugin) | `apps/agent/internal/frpspolicy/handler.go`, `policy.go`, `handler_test.go`, `policy_test.go` |
| frps (Supervisor) | `apps/frps/frps-supervisor.sh`, `apps/server/tests/test_frps_supervisor.py`, `test_frps_supervisor_policy.py`, `test_frps_policy_live.py` |
| Doku | `docs/admin/betrieb.html`, `docs/en/admin/operations.html`, `docs/developer/server.html`, `docs/en/developer/server.html`, `changelog.d/kern-frp-11.md` |

## API und Datenmodell

- Keine Server-API, keine Migration, kein neues Feld im Policy-Format (Version 2 bleibt).
- Der Plugin-Block in der frps.toml nennt `ops = ["Login", "NewProxy", "NewUserConn"]`. Eine Kopie mit dem alten Block
  verwirft der Supervisor beim Start (`check_copy`) und baut sie neu. Plugin und Supervisor liegen im selben Image.

## Externe Formate

- frp v0.72.0, gelesen am Tag v0.72.0:
  - `pkg/plugin/server/types.go`: `NewUserConnContent` mit `user` (user, metas, run_id), `proxy_name`, `proxy_type`
    und `remote_addr`.
  - `pkg/plugin/server/manager.go` `handleMutableContent`: Eine Ablehnung oder ein Fehler des Plugins beendet die
    Verbindung.
  - `server/proxy/proxy.go:268-285`: Der Hook läuft vor der Arbeitsverbindung.
- Doku: https://github.com/fatedier/frp/blob/v0.72.0/doc/server_plugin.md (Op `NewUserConn`).

## Trade-offs

- Jede neue Benutzerverbindung kostet einen Aufruf über Loopback, bei unveränderter Policy ohne Lesen der Datei
  (`Source` liest nur bei geänderter Datei neu).
- Hängt das Plugin, scheitern auch neue Verbindungen (fail-closed). Kevin hat das mit der Variante angenommen.
- Alternative Op `Ping`: Sie wirkt mit tcpMux erst nach einer Agent-Änderung. Verworfen (Kevin 2026-11-27).

## Risiken und Rollback

- Ein Fehler in der Entscheidung sperrt Tunnel-Verbindungen. Der Live-Test fährt https und stcp über frps mit Plugin.
- Rollback: Image zurück. Der Supervisor baut den alten Block wieder.
- Pfade unter `apps/frps/` und das Plugin sind Risikopfade, `security` prüft jede Task.

## Doku-Impact

- Betrieb DE und EN: Was das Plugin bei jeder neuen Verbindung prüft und was ein Ausfall des Plugins bewirkt.
- Entwickler-Doku Server DE und EN: die Ops des Plugins und die Marke in den Login-Metas.
- `changelog.d/kern-frp-11.md`.

## Offene Fragen

- Heavy `scenario --tunnel` vor dem Merge (ask-first). Empfehlung: ja, wie bei kern-frp-10.
