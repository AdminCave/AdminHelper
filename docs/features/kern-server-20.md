# kern-server-20 — Server: Eingaben, Rücknahme, Sperre, Audit, Härtung

Roadmap: R-1986, R-1987, R-1988, R-2113, R-2114, R-2115, R-2116, R-2117 (Projekt-Audit 2026-12-09, von Kevin
2026-12-09 angenommen).

## Problem / Motivation
- **R-1986:** `PlaybookUpdate.name` und `ConnectionUpdate.kind` sind `… | None`. Ein ausdrücklich gesendetes `null`
  landet in einer `NOT NULL`-Spalte, und die Antwort ist HTTP 500 statt 422 (`ansible/router.py:157`,
  `connections/schemas.py:190`).
- **R-1987:** `update_playbook` schreibt, löscht oder benennt die Datei vor `db.commit()` um
  (`ansible/router.py:166–186`). Scheitert der Commit, bleibt die Datei geändert und die DB-Zeile alt. Die
  Anlage-Route räumt bereits auf (`router.py:88–101`).
- **R-1988:** `delete_user` hat keine Sperre (`users/router.py:162–182`). Löschen sich zwei Admins gleichzeitig
  gegenseitig, bleibt kein Admin übrig. Die Herabstufung sperrt die Admin-Zeilen schon (`router.py:122–131`).
- **R-2113:** `GET /api/connections/export` gibt alle Verbindungen heraus und schreibt keine Audit-Zeile
  (`connections/router.py:476–486`). Ein Standard-Limit für Listen gehört nicht in diesen Zug: Es wäre eine
  Vertragsänderung, solange die Clients nicht blättern.
- **R-2114:** Der Server importiert `yaml`, aber PyYAML ist nur transitiv über `uvicorn[standard]` gepinnt
  (`requirements.in`).
- **R-2115:** Ein `SECRET_KEY` aus der Umgebung hat keine Mindestlänge (`core/config.py:92–94`).
- **R-2116:** Der Login-Benutzername geht mit `%s` in eine Log-Zeile (`core/identity.py:328`). Ein Zeilenumbruch
  darin fälscht eine Folgezeile.
- **R-2117:** Der Admin-Proxy übergibt `request.query_params` an httpx. httpx liest davon je Schlüssel nur den
  letzten Wert (`monitoring_proxy/router.py:238`).

## Ziel & Nicht-Ziele
**Ziel:**
- R-1986: 422 statt 500.
- R-1987: Datei und DB-Zeile bleiben gleich, wenn der Commit scheitert.
- R-1988: Der letzte Admin kann nicht gelöscht werden, auch nicht bei gleichzeitigen Anfragen.
- R-2113: Der Export steht im Audit-Log.
- R-2114: PyYAML ist direkt deklariert.
- R-2115: Ein kurzer Schlüssel erzeugt beim Start eine Warnung.
- R-2116: Der Benutzername wird im Log maskiert.
- R-2117: Mehrfache Query-Parameter kommen vollständig an.

**Nicht-Ziele:**
- Kein Standard-Limit für Listen.
- Kein Abbruch bei einem kurzen `SECRET_KEY`. Bestehende Installationen sollen weiter starten (Empfehlung im Audit).
  Ob später abgebrochen wird, entscheidet Kevin.
- Die Zeilen mit offener Entscheidung fahren im Zug `kern-server-21` (siehe Offene Fragen).

## Betroffene Komponenten & Dateien
Nur `server`:
- `app/modules/ansible/{schemas,router}.py`
- `app/modules/connections/{schemas,router}.py`
- `app/modules/users/router.py`
- `app/core/config.py`
- `app/core/identity.py`
- `app/modules/monitoring_proxy/router.py`
- `requirements.in`, `requirements.txt`
- Tests unter `apps/server/tests/`

## Datenmodell / API / Migrationen
Keine Migration.
- **R-1986:** 422 bei `null` auf einem Pflichtfeld; der Typ im OpenAPI bleibt gleich.
- **R-1988:** neuer 400er beim Löschen des letzten Admins (gleicher Text wie bei der Herabstufung).
- **R-2113:** neue Audit-Aktion `connections.exported` mit der Anzahl.

Kein Vertragsdrift zu Web, Desktop oder Agent.

## Externe Integrationen
- httpx `params` nimmt eine Liste von Paaren an.
- Starlette `QueryParams.multi_items()` liefert alle Paare.

Beides wird beim Bau am Dev-Venv geprüft (Versionen wie im Lockfile).

## Trade-offs & Alternativen
- **R-1987:**
  - Ablauf: erst `db.flush()`, dann die Dateioperation, dann der Commit; bei Fehlern den alten Inhalt bzw. Namen
    wiederherstellen.
  - Alternative: zuerst in eine temporäre Datei schreiben und nach dem Commit umbenennen. Das ist mehr Code und
    bringt keinen Gewinn: Die Dateioperation nach dem Commit kann selbst scheitern.
- **R-1988:**
  - Sperrreihenfolge wie bei der Herabstufung: die Admin-Zeilen mit `with_for_update`, und nur, wenn das Ziel
    Admin ist.
  - Nach der Sperre wird geprüft, dass mindestens ein weiterer Admin bleibt und der Aufrufer noch Admin ist.

## Risiken & Rollback
- Jede Task ist einzeln zurücknehmbar.
- R-1988 berührt die Sperrreihenfolge (Deadlock-Kommentar in `update_user`).
- R-2116 und R-2115 liegen auf Risikopfaden (`core/identity.py`, `core/config.py`): `security` je Task.
- Ebenso R-2117 (`monitoring_proxy/*`) und R-1988 (`users/*`).

## Doku-Impact
- `docs/admin/installation.html` und EN: die Zeile `SECRET_KEY` nennt die Warnung unter 32 Zeichen.
- `changelog.d/kern-server-20.md`.
- Die übrigen Zeilen ändern kein dokumentiertes Verhalten.

## Offene Fragen (Zug `kern-server-21`, Fragen an Kevin)
- **R-1949** `ALLOWED_IPS` sperrt `/api/internal/*`.
  - Empfehlung: Die Routen für Peers ausnehmen, die kein vertrauenswürdiger Proxy sind; sie verlangen weiter
    `X-Internal-Key`. Dazu ein Doku-Hinweis.
  - Alternative: nur Doku und Startwarnung.
- **R-1989** Import `replace` soll gültige IDs behalten (API-Verhalten).
  - Empfehlung: ja, mit UUID-Prüfung und abgelehnten Duplikaten.
- **R-1991** Längen- und Formatgrenzen für Verbindungsfelder (API-Vertrag).
  - Empfehlung: ja, mit den Grenzen aus dem Audit.
  - Bestehende Zeilen bleiben unverändert speicherbar.
- **R-2112** Passwortwechsel durch den Benutzer: neue Route und UI in Web und Desktop.
  - Empfehlung: ja, als eigener Zug mit UI.
- **R-2119** Idle-Timeout serverseitig.
  - Empfehlung: zuerst Doku, die die Leerlaufgrenze als Funktion des Panels nennt; kürzere Browser-Token erst
    später.
- **R-2118** Rollenmodell der Datenbank (Aufwand L, Install/Update/Restore).
  - Empfehlung: als Architektur-Vorhaben (`start-session.sh arch R-2118`).
