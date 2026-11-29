<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-agent-31 — Agent: HTTP-Transport mit Proxy aus der Umgebung, Fehler-Body gekappt

Roadmap: R-0706 (REF). Kevin 2026-11-29: angenommen, der Agent beachtet `HTTPS_PROXY`/`NO_PROXY`.

## Problem / Motivation
- `apps/agent/internal/httpclient/httpclient.go` baut für `New`, `NewMTLS`, `NewGateway` und `NewCAFingerprint` je ein
  `&http.Transport{TLSClientConfig: tlsCfg}` (Zeilen 67, 90, 105, 187). Ein nackter Transport hat `Proxy: nil`: der
  Agent ignoriert `HTTP_PROXY`/`HTTPS_PROXY`/`NO_PROXY`, auf einem Host hinter einem Pflicht-Proxy erreicht er Server
  und Monitoring nicht. Dazu fehlen die Timeouts von `http.DefaultTransport` (Dial 30 s, TLS-Handshake 10 s, Idle 90 s),
  und mit eigener `TLSClientConfig` ohne `ForceAttemptHTTP2` versucht er kein HTTP/2.
- `Do` hängt bei einem Status ≥ 300 den ganzen Antwort-Body an den Fehler (`httpclient.go:309`, `:311`), bis
  `MaxResponseBytes` (10 MiB); der Fehler landet im Log. Ebenso `internal/enroll/trust.go:97` und
  `internal/provision/provision.go:488`.
- Der dritte Punkt des Audits (Fehler doppelt geloggt, `monitor.go:200`) besteht auf `main` nicht mehr: `monitor`
  loggt den Push-Fehler nicht mehr selbst, nur `cmd/adminhelper-agent/run.go:181`.

## Ziel & Nicht-Ziele
- Ziel: ein Transport-Bau `newTransport(tlsCfg)` auf `http.DefaultTransport.(*http.Transport).Clone()` mit der
  jeweiligen `TLSClientConfig`; damit Proxy aus der Umgebung, die Standard-Timeouts und HTTP/2.
- Ziel: der Body im Fehlertext ist auf 512 Bytes gekappt (mit Hinweis auf die Kürzung), an allen drei Stellen.
- Nicht-Ziel: eigene Proxy-Einstellung in der Agent-Config oder im Desktop; der Proxy kommt nur aus der Umgebung des
  Dienstes. Nicht-Ziel: die Sensoren (`internal/probe/guard.go`): sie sprechen lokale Ziele und dürfen nicht über einen
  Proxy gehen; ihr Transport bleibt unverändert.

## Betroffene Komponenten & Dateien
- `apps/agent/internal/httpclient/httpclient.go`, `httpclient_test.go`
- `apps/agent/internal/enroll/trust.go` (+ Test), `apps/agent/internal/provision/provision.go` (+ Test)
- Doku: `docs/admin/agent-deployment.html`, `docs/en/admin/agent-deployment.html`, `docs/developer/agent.html`,
  `docs/en/developer/agent.html`, `changelog.d/kern-agent-31.md`

## Datenmodell / API / Migrationen
Keine. Kein Wire-Format ändert sich; mTLS läuft über einen Proxy per `CONNECT` Ende-zu-Ende, die Zertifikatsprüfung
(`VerifyPeerCertificate`, `VerifyConnection`) bleibt im Agent.

## Externe Integrationen
Go `net/http` (https://pkg.go.dev/net/http#ProxyFromEnvironment): `ProxyFromEnvironment` liest `HTTP_PROXY`,
`HTTPS_PROXY`, `NO_PROXY` (auch klein; die große Schreibweise hat Vorrang, `getEnvAny`), je nach Schema der URL; `localhost` wird nie über den Proxy
geleitet; `NO_PROXY` nimmt IP-Präfixe, CIDR, Domains (mit Subdomains) und `*`
(https://pkg.go.dev/golang.org/x/net/http/httpproxy#Config). `DefaultTransport` setzt `Proxy: ProxyFromEnvironment`,
`ForceAttemptHTTP2: true` und die Timeouts oben. Hinweis: `net/http` liest die Umgebung einmal je Prozess; ein
geänderter Proxy braucht einen Neustart des Dienstes. Ob Loopback-IPs (127.0.0.1, ::1) ausgenommen sind, nennt nur
`httpproxy` ausdrücklich: im Test belegen.

## Trade-offs & Alternativen
- `Clone()` statt nur `Proxy: http.ProxyFromEnvironment` am nackten Transport: bringt Timeouts und HTTP/2 mit, ein Ort
  für alle vier Konstruktoren. Empfehlung: `Clone()`.
- Body ganz weglassen statt kappen: die erste Zeile (FastAPI-`detail`) ist für die Fehlersuche wertvoll. 512 Bytes
  reichen dafür.

## Risiken & Rollback
- Ein Host mit gesetztem `HTTPS_PROXY` in der Dienst-Umgebung, dessen Proxy den Server nicht erreicht, verliert nach dem
  Update die Verbindung. Abhilfe: `NO_PROXY` mit dem Server-Host. Die Doku nennt das. systemd-Dienste erben die
  Umgebung einer Login-Shell nicht; der Proxy wirkt nur, wenn er in der Unit (Drop-in `Environment=`) steht.
- HTTP/2 gegen nginx-Gateway: nginx spricht HTTP/2 nur, wenn es per ALPN angeboten wird; sonst HTTP/1.1 wie heute.
- Rollback: Revert des Commits.

## Doku-Impact
Agent-Installation (DE+EN): neuer Abschnitt „Proxy“ mit systemd-Drop-in und `NO_PROXY`. Entwickler-Doku Agent (DE+EN):
ein Satz zum gemeinsamen Transport. Changelog-Fragment.

## Offene Fragen
Keine (Kevin 2026-11-29: Env-Proxy ja).
