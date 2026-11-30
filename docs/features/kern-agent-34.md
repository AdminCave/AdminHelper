# kern-agent-34 — Fehlertexte des Agents aus Server-Antworten

Roadmap: R-1868, R-1869 (Nachlese aus kern-agent-31).

## Problem / Motivation
- **R-1868:** Der Agent übernimmt die ersten 512 Bytes einer Fehlerantwort in seinen Fehlertext
  (`httpclient.ErrorBody`), der im Journal landet. Eine 422-Antwort des Servers (FastAPI, gemeinsamer Handler
  `apps/pycommon/ah_common/errors.py:validation_error`) trägt in jedem Eintrag von `detail` das Feld `input`; dessen
  Inhalt gehört nicht in das Journal des Hosts.
- **R-1869:** Die Kappung ist nur an `httpclient.Do` getestet, nicht an den beiden Aufrufern, die `ErrorBody` selbst
  rufen (`enroll/trust.go:97`, `provision/provision.go:488`).

## Ziel & Nicht-Ziele
- Ziel: `ErrorBody` lässt aus einer JSON-Antwort mit einer `detail`-Liste das Feld `input` jedes Eintrags weg, bevor
  es kappt; jede andere Antwort bleibt wie heute. `loc`, `msg` und `type` bleiben, sie helfen dem Operator.
- Ziel: Tests an `enroll` und `provision`, dass deren Fehlertext gekappt ist und kein `input` trägt.
- Nicht-Ziel: den 422 des Servers ändern (API-Vertrag, Web-Formulare lesen ihn).

## Betroffene Komponenten & Dateien
- `apps/agent/internal/httpclient/httpclient.go:305` (`ErrorBody`), Tests in `transport_test.go`.
- `apps/agent/internal/enroll/trust_test.go`, `apps/agent/internal/provision/provision_test.go`.
- `docs/developer/agent.html`, `docs/en/developer/agent.html` (Satz zu `ErrorBody`), `changelog.d/kern-agent-34.md`.

## Datenmodell / API / Migrationen
Keine. Kein Vertrag berührt; der Agent liest die Antwort nur für den Fehlertext.

## Externe Integrationen
FastAPI-Fehlerform `{"detail": [{"type", "loc", "msg", "input", …}]}` (pydantic v2,
https://docs.pydantic.dev/latest/errors/errors/), am Handler im Repo nachgelesen.

## Trade-offs & Alternativen
- Im Agent filtern gegen den Server ändern: der Server-422 ist Vertrag für Web und Desktop; der Agent ist der
  einzige, der Fehlertexte ins Journal schreibt. Empfehlung: im Agent.
- Nur `detail` als Ganzes ausgeben gegen `input` weglassen: `msg` und `loc` sagen dem Operator, welches Feld falsch
  ist. Empfehlung: nur `input` weglassen.

## Risiken & Rollback
Gering: nur der Fehlertext ändert sich; jede Task einzeln zurücknehmbar.

## Doku-Impact
`docs/developer/agent.html` und `docs/en/developer/agent.html`: der Satz zu `ErrorBody` nennt das weggelassene
Feld; `changelog.d/kern-agent-34.md`.

## Offene Fragen
Keine.
