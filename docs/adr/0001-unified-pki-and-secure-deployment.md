<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

# ADR 0001 — Einheitliche interne PKI + sichere Installation/Updates

- **Status:** **Implementiert (Phase A).** Default bis 0.28 permissiv; **ab 0.29.0 enforced per Default**
  (`MTLS_ENFORCE=true`), da `scripts/install.sh` dem Erst-Admin sein Cert out-of-band besorgt. Stand 2026-06-12. Umgesetzt: die
  einheitliche PKI, das mTLS-Gateway, Per-Route-Scopes, Auto-Enrollment (Agent/Desktop), Browser-
  P12-Export, der `MTLS_ENFORCE`-Enforcement-Schalter (**end-to-end verifiziert**, §7) und Backup/
  Restore inkl. CA. Die **entkoppelte Enrollment-Tür** ([ADR 0003](0003-decoupled-enrollment-door.md))
  erlaubt Onboarding auch im scharfen Modus ohne permissives Fenster. **Keine Code-Arbeit mehr offen**
  — als Betreiber-Preflight bleiben nur das tatsächliche `MTLS_ENFORCE=true` in einem Deployment und
  die manuelle GUI-Hardware-Verifikation (Windows-Desktop-Keyring, Browser-`.p12`-Import; CI-Blindspot).
- **Datum:** 2026-06-11 (Entwurf), 2026-06-12 (Phase-A-Kern umgesetzt)
- **Betrifft:** Server, ca-issuer (neu), Desktop-Client, Go-Agent, Web-Frontend, frps, Install/Update/Backup-Skripte
- **Umsetzung:** siehe [ADR 0002](0002-phase-a-task-plan.md) (Task-Plan A0–A10 mit Fortschritt)
  und den Abschnitt „Umsetzungsstand (Phase A)" unten.

---

## 0. Umsetzungsstand (Phase A) — Stand 2026-06-12

Der **Kern** dieses Entwurfs ist umgesetzt; bis 0.28 lief er per Default **permissiv** (nutzbar,
ohne dass schon ein Client ausgesperrt wird). Das Scharfschalten auf `CERT_REQUIRED` ist der
`MTLS_ENFORCE`-Schalter (A8) — umgesetzt und end-to-end verifiziert (§7), seit 0.29.0 per Default
an (Code und Compose); ein permissiver Rollout geht per `MTLS_ENFORCE=false`.

| Entscheidung | Stand |
|---|---|
| D1 Root → tunnel/access/internal | ✅ `ca-issuer` erzeugt die Hierarchie beim First-Boot |
| D2 CA-Pinning + Leaf-Rotation | ✅ Desktop pinnt die CA-Kette (hostname-agnostisch); der Agent vertraut nur seiner Kettendatei `ca.crt` (Intermediate + Root) |
| D3 mTLS-Pflicht `:443` | ✅ **enforced** per Default (ab 0.29.0, Code + Compose); Permissiv-Rollout per `MTLS_ENFORCE=false` (Schalter umgesetzt + **end-to-end verifiziert**: permissiv↔enforced↔rollback, A8) |
| D4 kurzlebige Certs, Revocation = Ablauf | ✅ native 90 d / Auto-Renew; Schnell-Widerruf pro Gerät (Zertifikats-Register) und pro Benutzer als Zeitpunkt (`revoked_identities`), R-0224 |
| D5 Cert-Laufzeit pro Zielgruppe | ✅ native kurz+auto; Browser lang (`browser=true`) + P12-Re-Import |
| D6 eigener `ca-issuer`, Server nie im Signier-Pfad | ✅ einzige Signier-Capability; Gateway hält nur ein Leaf; die alte server-eigene FRP-CA ist entfernt (F3, 0.28.0) |
| D7 Root kalt + passphrase-verschlüsselt | ✅ `root.key.enc`; `CA_ROOT_PASSPHRASE` getrennt vom Backup |
| D8 Human+Agent teilen `:443` per Scope | ✅ `access` (Mensch) / `tunnel` (Agent), Per-Route-Guards (enforced per Default ab 0.29.0; via `MTLS_ENFORCE=false` permissiv) |
| D9 keine Migration | ✅ frische Hierarchie ab Tag 1 |
| D10 ECDSA-P-256-Leaves | ✅ Agent (Go) + Desktop (rcgen) |
| D11 ein nginx-Gateway vor den HTTP-Planes; frps ausgenommen | ✅ Gateway `:443`/`:8444`; frps eigene TLS-Kante (unter `tunnel`) |

**Client-Enrollment-Stand:** Go-Agent ✅ (A4), Desktop ✅ (A5: Enroll+mTLS+Renew+P12), frps/Tunnel ✅
(A7). **Browser** bekommt sein Cert über den Desktop-P12-Export (A5c). Neue Clients können auch im
scharfen Modus ohne permissives Fenster onboarden — über die **entkoppelte Enrollment-Tür**
([ADR 0003](0003-decoupled-enrollment-door.md): ein Admin mintet ein Token, der Client enrollt
certless an `:8444` ohne Login). **Backup/Restore** inkl. CA-Kronjuwel ist umgesetzt + DR-getestet (A9).

Die mit `[zu verifizieren]` markierten Punkte des Entwurfs sind alle geklärt (§7 „Verifikation").

---

## 1. Kontext & Ziel

AdminHelper soll **einfach installierbar/aktualisierbar** *und* **sehr sicher** sein.
Heute existieren zwei unabhängige Vertrauenssysteme:

1. **Web-TLS** (`./certs`, self-signed, im `docker-entrypoint.sh` erzeugt) — Vertrauen
   per **TOFU-Pinning** (Desktop pinnt das Leaf, Agent pinnt die Server-Identität).
2. **FRP-mTLS-PKI** (`apps/server/app/modules/frp/pki.py`) — eine echte interne CA
   (CA-Key + Server-Cert + per-Agent/Visitor-Client-Certs), Master im server-only
   Volume `frp-pki`, publizierte Teilmenge im `frp-config`-Volume (GHSA-rv39-Split:
   CA-Key kommt nie in den internet-zugewandten frps).

Daneben (kein PKI, aber Identität): `SECRET_KEY` (JWT), `MONITOR_API_KEY`
(Shared Secret Server↔Monitoring), API-/Agent-Keys (Bearer).

**Entscheidung:** Diese fragmentierte Landschaft wird durch **eine** einheitliche,
gehärtete interne PKI ersetzt, die Maschinen- *und* (verpflichtend) menschliche
Client-Identität trägt — als Fundament für mTLS-Pflicht über alle Zugänge.

---

## 2. Getroffene Entscheidungen (verbindlich)

| # | Entscheidung | Begründung |
|---|---|---|
| D1 | **Eigene interne PKI**: Root → gescopte Intermediates (`tunnel`, `access`, `internal`) | Blast-Radius eindämmen: Serverseitig folgt das Vertrauen dem Scope, ein Leck eines Intermediate rotiert dort nur dessen Scope. Agent, Desktop, apt und Browser verankern an der Root: ganz geschlossen ist ein Leck erst mit der Root-Erneuerung (§3.3, Intermediate-Anker R-1055 verworfen) |
| D2 | **CA + TOFU kombiniert**: Clients **pinnen die CA** und validieren alle Leaves dagegen | Vereint Pinning-Härte (nur *diese* CA, selbst eine unterwanderte Public-CA prallt ab) mit freier Leaf-Rotation |
| D3 | **mTLS-Pflicht auf der Datenebene `:443` — für ALLE, inkl. Browser** | Handshake-Tor: Scanner/Brute-Force/Probing prallen ab, bevor App-Code läuft; Geräte-Cert als zweiter Faktor neben Passwort/JWT. Nachtrag 2026-10 (R-0223): Der zweite Faktor gehört zum angemeldeten Benutzer: Bei verifizierter Identität müssen der Scope `access` und als CN der Username gelten (`require_cert_user`, `app/core/identity.py`). Gebunden sind Login, Refresh und Bootstrap (dort der neu anzulegende Username), die Anfragen, deren Benutzer aus dem JWT kommt (`get_current_user` und der Bearer-Zweig von `ApiKeyOrUser`, darunter die Zertifikats-Ausgabe), und das Öffnen des Benachrichtigungs-Streams; nicht gebunden sind Logout und Zugänge, bei denen der API-Key entscheidet (ein API-Key gehört keinem Benutzer) |
| D4 | **Kurzlebige Certs** (native: 30–90 d, Auto-Renew) — **Revocation = Ablauf**, kein CRL | Einfachste robuste Sperre; frp-CRL-Support ohnehin unklar |
| D5 | **Cert-Laufzeit pro Zielgruppe**: native kurz+auto; **Browser lang (6–12 Mon.), manueller Re-Import** | Browser kann nicht auto-erneuern (F1); langer Zyklus + serverseitiges Deprovision als eigentlicher Hebel |
| D6 | **Eigener `ca-issuer`-Container** als einzige PKI-Schiene; **Server nie im Signier-Pfad** | Isoliert die Signier-*Capability* aus der exponierten App (F3): Server-Kompromittierung ⇏ Cert-Minting |
| D7 | **Root-Key kalt + passphrase-verschlüsselt**; online-Intermediates im Issuer unbeaufsichtigt nutzbar | Root nur bei Intermediate-Rotation angefasst; Renewals laufen unbeaufsichtigt (F6) |
| D8 | **Human + Agent teilen `:443`**, getrennt durch **Cert-Scope + Per-Route-Authz** (kein separater Agent-Port) | Cert-Scoping erzwingt die Autorisierung bereits; ein dritter öffentlicher Port wäre Over-Engineering (Capability- statt Zielgruppen-Trennung) |
| D9 | **Keine Migration** — frische Hierarchie ab Tag 1 | Es gibt noch keine produktiven Server/Agenten (F4 entfällt) |
| D10 | **ECDSA-P-256-Leaves** (statt RSA-2048) | Schlüssel und Leaf passen in das 2560-Byte-Limit des Windows Credential Manager (V4), modern, ideal für kurzlebige Certs; Ketten teilt der Desktop dort in mehrere Einträge (§7, V4) |
| D11 | **Ein nginx TLS/mTLS-Gateway** vor den **HTTP-Planes** (`server` + `ca-issuer`); **frps ausgenommen** | uvicorn reicht Client-Certs nicht nativ durch (V1) → Gateway terminiert TLS+mTLS zentral und reicht die verifizierte Identität als Header weiter. frp spricht ein eigenes Protokoll mit eingebackener mTLS → kann nicht generisch geproxt werden, bleibt eigene Kante |

---

## 3. Architektur

### 3.1 Vertrauensmodell (Trust)

```
Root CA  (kalt, passphrase-verschlüsselt, nur zum Intermediate-Rotieren und zur Root-Erneuerung)
   │   ← Clients PINNEN diese CA beim Enrollment (TOFU-Moment über token-gesicherten Kanal)
   ├─ Intermediate "tunnel"    → frps-Server-Cert + Agent/Visitor-mTLS-Certs
   ├─ Intermediate "access"    → Server-Leaf (:443) + Client-Certs (Desktop/Browser)
   └─ Intermediate "internal"  → (Phase B) Dienst-zu-Dienst-mTLS, z.B. Server↔Monitoring
```

- Clients trauen **ausschließlich** der gepinnten Root (eigener Trust-Store, nicht der
  System-Store). Server-Leaves werden gegen die gepinnte Root validiert → Leaf-Rotation
  jederzeit ohne Re-Pinning.

### 3.2 Topologie (Container / Planes)

```
ÖFFENTLICH                                          INTERN (kein Host-Port)
─────────                                           ──────────────────────
gateway (nginx)  :443    TLS/mTLS-Terminierung      server     (plain HTTP)
                         • :443  ssl_verify_client ON  → Datenebene (Mensch+Agent, Cert-Scope)
                         • enroll-Listener: Token, KEIN Cert  → ca-issuer (plain HTTP, signiert)
                         • setzt X-Client-Cert-* aus verif. Cert   monitoring (via Server-Proxy)
                         • streift eingehende X-Client-* ab         victoria / postgres / redis

frps             :7xxx   EIGENE TLS-Kante (frp-Protokoll, mTLS) — NICHT hinter dem Gateway
```

- **`gateway` (nginx, D11)** — einzige öffentliche TLS/mTLS-Instanz für die HTTP-Planes.
  Hält das `access`-Leaf (Terminierung) + CA-*Certs* (public, Client-Verifikation), **keinen
  Signier-Schlüssel**. Pro Listener eigene Client-Auth-Policy (Datenebene `CERT_REQUIRED`,
  Enroll certless+Token). Natürlicher Ort für späteres ACME (Phase C).
- **`server`** — die Anwendung, lauscht **nur intern plain-HTTP**, nie öffentlich. Signiert
  **nie** Zertifikate. Liest die verifizierte Identität aus dem vom Gateway gesetzten Header.
- **`ca-issuer`** — minimal, lauscht **nur intern**; einzige Signier-Capability; `/enroll`
  (Token) + `/renew` (Cert). Liest intern Token-/Deprovision-Liste (DB). Root-Key verschlüsselt
  daneben (kalt).
- **`frps`** — bleibt eigene TLS-Kante (siehe D11-Begründung); direkt auf seinen Ports.

**Gateway-Sicherheitsbedingungen (nicht verhandelbar):** (1) `server`/`ca-issuer` nur im
internen Docker-Netz, kein Host-Port — sonst ist der Identitäts-Header umgehbar; (2) Gateway
**streift eingehende `X-Client-*`-Header ab** und setzt sie ausschließlich aus dem real
verifizierten Cert — sonst Header-Spoofing; (3) Gateway hält keinen Signier-Schlüssel → die
Capability-Isolation (D6) bleibt erhalten, ein kompromittiertes Gateway bedroht die
Header-Integrität der Datenebene, nicht die CA.
- **`ca-issuer`** — eigener, minimaler Container, der **alles rund ums Zertifikat** macht
  und **selbst** autorisiert (Türsteher-Prinzip): kein Client und nicht der Server kann
  ihn zum freien Signieren bringen.
- **`frps`** — bestehende separate Tunnel-Schiene; ihre CA wird Teil der neuen Hierarchie
  (`tunnel`-Intermediate), von Anfang an.

### 3.3 Zertifikats-Lebenszyklus

**Enrollment (erstes Cert)** — über `ca-issuer/enroll`:
- Auth = **Einmal-Token** (kurze TTL, single-use, rate-limited, in DB) — dieselbe Primitive
  wie die heutigen Provisioning-/Bootstrap-Token.
- Native Clients (Desktop/Agent): erzeugen **on-device** ein Schlüsselpaar + CSR, der Issuer
  signiert. **Privater Key verlässt das Gerät nie.** Cert+Key → OS-Keyring (Desktop) bzw.
  0600-Datei (Agent); Root-CA wird lokal gepinnt.
- **Leaf-Schlüssel = ECDSA P-256** (verifiziert, siehe §7/V4): RSA-2048 PEM (Key+Cert)
  sprengt das Windows-Credential-Manager-Limit von 2560 Bytes; ECDSA P-256 (~1 KB) passt,
  ist modern und für kurzlebige Certs ohnehin die bessere Wahl. Was trotzdem nicht in einen
  Eintrag passt (die Ketten), legt der Desktop unter Windows in Teilen ab (§7, V4).
- Browser: kann nicht programmatisch CSR erzeugen → P12 wird bereitgestellt. Bevorzugt
  **vom Desktop-Client erzeugt+exportiert** (Key entsteht auf einem kontrollierten Gerät);
  Fallback: Issuer erzeugt das P12 für token-basiertes Browser-Enroll (Key issuer-seitig
  geboren, über die TOFU-vertraute Enrollment-TLS ausgeliefert). Einmaliger Import.

**Renewal (Folge-Certs)** — über `ca-issuer/renew`:
- Auth = **das aktuelle, noch gültige Cert** (rein kryptografisch vom Issuer prüfbar:
  von unserem Intermediate signiert + nicht abgelaufen). **Ohne Server.**
- Native: automatisch bei ~50 % Laufzeit + Überlappung → ein kurzzeitig nicht erreichbarer
  Issuer sperrt niemanden aus; nach einer Rotation schon vorher (Vertrauensgeneration, unten).
  Browser: manuell zum Ablauf (D5).

**Root-Erneuerung (R-1021, 2026-11-02)** — `python -m app.cli rotate-root stage|switch|finish`,
Runbook `docs/admin/betrieb.html#root-renewal`:
- `stage` legt eine neue Root N mit eigenem Schlüssel neben die alte R; R signiert weiter.
  Enrollment und Renewal geben im Feld `chain` das Zwischenzertifikat und jede Root aus, der der
  Client vertrauen soll, die zu pinnende zuletzt (`I(R) N R`): jeder native Client trägt N nach
  seiner nächsten Erneuerung.
- `switch` stellt die Intermediates unter N aus, lässt R ein Cross-Zertifikat X für N signieren
  (Subject, Schlüssel und SKI von N, Aussteller R, `pathLen 1`) und löscht danach den Schlüssel
  von R. Gateway (`:443`, `:8445`) und frps präsentieren bis `finish` die Kette über X zu R,
  `:8444` dazu N; `chain` wird `I(N) R N`. So erreichen Clients, die nur R kennen, den Server
  weiter. `--compromised <scope>` nimmt die abgelösten Intermediates des Scopes aus dem Vertrauen
  und R aus `chain` (Leck eines Intermediate-Schlüssels).
- `finish` nimmt R, X und die Intermediates unter R aus allen Bündeln. Gesperrt aus dem
  Zertifikats-Register (§3.4), solange ein aktives Gerät nur ein Zertifikat von vor dem ersten
  Start des Issuers unter N hat, ohne DB ebenfalls; `--force` übergeht die Sperre.
- Agent und Desktop ändern sich nicht: sie übernehmen `chain` bei jeder Erneuerung, und der
  Desktop zeigt als `--ca-fp` die letzte Root der Kette. Ein Leck des Root-Schlüssels deckt das
  nicht ab: Dann hilft nur eine frische Hierarchie mit Neu-Enrollment.

**Vertrauensgeneration (R-1054, 2026-11-09)** — `GET /ca/trust` auf `:443` (mTLS, Gateway →
ca-issuer `/trust`), Runbook `docs/admin/betrieb.html#trust-generation`:
- Antwort `{"generation":"<hex>"}`: SHA-256 über das DER der Zertifikate, die Enrollment und
  Renewal für den Scope des vorgelegten Zertifikats im Feld `chain` ausgeben, in dieser Reihenfolge
  aneinandergehängt. Sie ändert sich mit `rotate-intermediates` und mit jedem Schritt von
  `rotate-root`, sobald der Issuer neu gestartet ist, sonst nicht.
- Agent (bei jedem Lauf) und Desktop (bei der Anmeldung, danach stündlich, solange sie besteht)
  rechnen dieselbe Generation aus ihrem gehaltenen `chain` (`ca.crt` bzw. Keyring-Eintrag
  `enroll|ca`) und erneuern bei einer Abweichung sofort über `/renew`, nicht erst bei ~50 %.
  Höchstens eine Erneuerung je Prüfung; weicht die Generation danach weiter ab, warnt der Client,
  statt in jedem Lauf zu erneuern.
- Ein Server ohne die Route antwortet `404` oder hinter dem Gateway mit der Web-Oberfläche (`200`,
  `text/html`): Beides heißt „keine Generation“, kein Fehler, es bleibt bei ~50 %. Jede andere
  Antwort (`429`, `403`, `5xx`, kaputtes JSON) ist ein Fehler mit Warnung, der Lauf geht weiter.
  Server und Web ändern sich nicht.
- Der Issuer prüft das Zertifikat wie bei `/renew` (Kette, Laufzeit, Scope), aber nicht gegen das
  Register (§3.4): Die Route signiert nichts und nennt nur den Hash öffentlicher Zertifikate, die
  jeder Client des Scopes ohnehin erhält. Ein widerrufenes, zeitlich noch gültiges Zertifikat
  erfährt die Generation also weiter; seine Erneuerung verweigert `/renew` (`403`) wie bisher,
  nach einer Rotation dann in jedem Lauf. Hingenommen.
- Die Übernahme von `chain` als neue gepinnte Kette stützt sich wie bei der Root-Erneuerung (oben)
  auf den gepinnten Kanal der Erneuerung; die Generation löst sie früher aus, an dieser Annahme
  ändert sie nichts.
- Der Desktop folgt Weiterleitungen wie jede Anfrage seines mTLS-Clients (gleiches Pinning für
  jedes Ziel); der Agent wertet eine `3xx` als Fehler.
- Das Gateway liest `client-ca.pem` nur beim Start. Unter derselben Root (Rotation der
  Intermediates) kommt ein im Fenster bis zum Gateway-Neustart erneuertes Zertifikat durch, belegt
  im Stack-Test; nach `switch` endet seine Kette an N, die das laufende Gateway noch nicht kennt.
  Das Runbook macht den Gateway-Neustart deshalb zum Pflichtschritt direkt nach dem healthy Issuer.

**Intermediate-Anker (R-1055, 2026-11-30) — verworfen.** Geprüft wurde, Agent und Desktop an den
Intermediates statt an der Root zu verankern, damit ein geleaktes Intermediate ohne Root-Erneuerung
aus dem Vertrauen fällt und ein Root-Wechsel ohne Vorverteilung auskommt. Bewertung:
`docs/features/arch-intermediate-pin.md`.
- Kein Zeitgewinn: Ein Client verwirft einen Anker erst mit seiner nächsten Erneuerung, über den
  Kanal, dem er bis dahin vertraut. Das ist dasselbe Fenster, das `rotate-root stage` und
  `switch --compromised` am selben Tag mit der Vertrauensgeneration (oben) schon liefern. Wer im
  Netzpfad sitzt, kann diese Erneuerung in jedem Anker-Modell abfangen.
- Den Root-Wechsel ohne Vorverteilung leistet für Agent und Desktop schon die Root-Erneuerung
  (oben). Browser, die apt-Kopie (`/etc/apt/adminhelper-ca.crt`) und `--ca-fp` verankern in jeder
  Variante an der Root; ein ganz geschlossenes Leck braucht also weiter die Root-Erneuerung.
- Kosten: `chain` ohne Root sperrt bei jeder `rotate-intermediates` jedes Gerät aus, das nach dem
  Umschalten erneuert, ohne das neue Intermediate zu kennen. Eine zweite Phase (das neue
  Intermediate erst verteilen, dann umschalten) begrenzt das auf Geräte, die lange offline waren; apt 3.0
  (OpenSSL) lehnt ein Intermediate als Anker ab; `/enroll`, `/renew` und die Generation ändern
  ihren Vertrag. Kalte Reserve-Intermediates je Scope sparten nur die Zeremonie, bräuchten neues
  Schlüsselmaterial und ließen Browser, apt und `--ca-fp` trotzdem an der alten Root.
- Wieder aufzunehmen erst, wenn im Leck-Fall eine Root-Erneuerung nicht in Frage kommt; dann die
  Reserve-Intermediates als eigenes Vorhaben.

### 3.4 Deprovisionierung ohne CRL (wichtige Präzisierung zu D4)

„Revocation = Ablauf" wirkt auf der **TLS-Schicht**. Für *sofortiges* Kappen eines
kompromittierten/ausgemusterten Geräts **vor** Ablauf gibt es zwei App-Ebenen-Hebel
(**beide umgesetzt**, F1; seit R-0224 pro Zertifikat):
1. **Renewal-Verweigerung**: Der Issuer prüft beim `/renew` das vorgelegte Zertifikat gegen das
   Zertifikats-Register (Regel unten) → ein gesperrtes Cert wird nicht erneuert und stirbt zum Ablauf.
2. **Aktiv-Prüfung pro Request**: Der Server prüft das Zertifikat einer Anfrage gegen dieselbe
   Regel, wo es zählt: im Scope-Guard und überall, wo ein Benutzer aus JWT oder Zugangsdaten kommt
   (JWT-Routen samt Enrollment-Token-Ausgabe, Login, Refresh, Bootstrap, Öffnen und Reauth des
   Streams) → `403 ERR_CERT_REVOKED`, ohne auf den TLS-Ablauf zu warten, auch bei
   `MTLS_ENFORCE=false`.

**Das Register** (`device_lines`, `issued_certificates`): Der Issuer hält jede Ausstellung mit
Fingerprint (SHA-256 über DER) fest, auf einer **Geräte-Linie**: Enrollment öffnet eine Linie,
ein Renew bleibt auf ihr. Ein Zertifikat gilt, wenn seine Linie nicht gesperrt ist, zu CN und Scope
passt und es nicht unter den Widerruf seiner Identität fällt.
- **Widerruf einer Identität als Zeitpunkt** (`revoked_identities.revoked_at`): gesperrt ist jedes
  Cert dieses CN und Scopes mit `notBefore <= revoked_at`. Befüllt beim Löschen eines Users
  (CN = Username, `access`) bzw. Servers (CN = `server_id`, `tunnel`); ein erneuter Widerruf zieht den
  Zeitpunkt nach. Das Neuanlegen eines Users räumt nichts mehr: Die Certs des früheren Namensvetters
  bleiben gesperrt, die neuen des neuen Users gelten.
- **Widerruf eines Geräts** (Linie): Neu-Registrieren nennt das vorige Cert (`replaces`, nur bei
  gleichem Subjekt und Scope), „Geräte-Identität zurücksetzen“ widerruft per
  `POST /api/enrollment/self/revoke` mit dem eigenen Cert, ein Admin per
  `DELETE /api/users/{id}/devices/{device_id}`, Neu-Provisionieren eines Agents per `replaces`.
- **Übergang:** Ein Cert, das vor der Installation des Registers ausgestellt wurde und nicht erfasst
  ist, wird beim ersten Kontakt (Server oder `/renew`) auf einer `legacy`-Linie übernommen, 90 Tage
  ab der Installation (`certificate_register_state.installed_at`). Danach und für jedes nicht
  erfasste Cert, das später ausgestellt wurde, gilt: gesperrt.

**Grenze:** Server und Issuer prüfen pro Zertifikat; der TLS-Handshake am Gateway und frps prüfen
weiter nur die Kette (frp kennt keine CRL, siehe V2). Ein gesperrtes, noch nicht abgelaufenes Cert
besteht dort den TLS-Teil bis zum Ablauf. Auf der App-Ebene nicht an das Zertifikat gebunden sind
Logout, Zugänge, bei denen ein API-Key auf einer Route ohne Scope-Guard entscheidet, und im
permissiven Modus ein Zertifikat mit falschem Scope (es trägt dort nichts zur Anmeldung bei). Das ist
der praktische Schnell-Widerruf ohne CRL-Maschinerie.

---

## 4. Sicherheits-Eigenschaften (warum dieses Design)

- **Handshake-Tor (D3):** `:443` ist `CERT_REQUIRED` — keine Ausnahme, keine Per-Route-
  Lücke. (Eine Per-Route-Ausnahme würde den Listener auf `CERT_OPTIONAL` zwingen und das
  Tor entwerten — deshalb die separate Schiene statt eines „Lochs".)
- **Capability-Isolation (D6):** Der Signier-Schlüssel liegt nur im `ca-issuer`, und nur
  *er* löst Signaturen aus (nach eigener Prüfung). Server-Kompromittierung ⇏ Cert-Minting.
- **Blast-Radius (D1/D7):** Root kalt+verschlüsselt. Serverseitig folgt das Vertrauen dem
  Scope: Nach `rotate-intermediates --compromised` und dem Neustart lehnen frps und Server die
  Zertifikate des alten Intermediate ab. Agent, Desktop, apt und Browser verankern an der Root;
  für sie schließt erst die Root-Erneuerung ein Leck (§3.3, R-1055).
- **Pinning + Rotation (D2):** Selbst eine unterwanderte öffentliche CA wird nicht
  akzeptiert; gleichzeitig sind Server-Leaves frei tauschbar.

---

## 5. Betrieb: Backup / Restore / Disaster Recovery

**Backup-Kronjuwel** ist die Identität, nicht die Datenbank:

| State | Mechanismus | Verlust = |
|---|---|---|
| `ca-issuer`-Keys (Root + Intermediates) | tar des Volumes (Root bleibt verschlüsselt) | **gesamtes Vertrauen weg → alles neu enrollen** |
| `./certs` (Web-Leaf, TOFU-gepinnt) | Datei-Kopie | Desktop/Agent-Pins brechen → alle neu pinnen |
| `.env` (Secrets) | Datei-Kopie 0600 | DB nicht entschlüsselbar / Login kaputt |
| `postgres` (beide DBs) | `pg_dump` (logisch, portabel) | Config/User/Inventar weg (rekonstruierbar) |
| `monitoring-data` | tar | kleiner lokaler State |
| `victoria-data` | tar (**optional**, groß) | nur Metrik-Historie |

- **Root-Passphrase getrennt** vom verschlüsselten Root-Key aufbewahren (Passwortmanager,
  nicht im Backup-Tarball) — sonst ist die Verschlüsselung wertlos (F6).
- **Root-Erneuerung** (§3.3): Backup nach jedem Schritt. Ein Restore von vor `switch` nimmt die
  Erneuerung zurück (Geräte mit Zertifikaten unter N enrollen neu); nach `switch` ist der
  Schlüssel von R nur noch in älteren Backups.
- Backup-FIRST bei jedem Update; Restore = Volumes + `.env` + `./certs` zurück, dann
  `pg_restore`, dann `up -d` (App re-publiziert frps-Materials aus dem Issuer + DB).

---

## 6. Phasen

- **Phase A (Kern):** Root + `access`/`tunnel`-Intermediates; `ca-issuer`-Container mit
  `/enroll`+`/renew`; `:443` auf mTLS-Pflicht; Per-Route-Cert-Scope (Human vs Agent);
  Desktop-/Agent-Auto-Enrollment; Browser-P12-Export; vollständiges Backup inkl. CA.
- **Phase B (Härtung):** Intermediate `internal`; Server↔Monitoring von `MONITOR_API_KEY`
  auf mTLS umstellen. Die **entkoppelte Enrollment-Tür** ([ADR 0003](0003-decoupled-enrollment-door.md))
  ist als Phase-B-Baustein bereits umgesetzt; `internal`/Monitoring-mTLS stehen noch aus.
- **Phase C (optional/später):** öffentliches ACME (Let's Encrypt) als *zusätzlicher*
  Browser-Trust-Pfad, falls je nötig; ggf. separate Agent-Ingest-Schiene **nur** bei
  belegter Last/Assurance-Anforderung.

**Bewusst NICHT (jetzt):** separater Agent-Port (D8), CRL/OCSP (D4), Offline-Root,
HSM/Vault, Migration (D9).

---

## 7. Verifikation (abgeschlossen 2026-06-11, gegen offizielle Quellen)

- **V1 — uvicorn/Starlette mTLS: TLS-Ebene ✅, App-Durchreichung ⚠️.**
  `--ssl-cert-reqs 2` (= `ssl.CERT_REQUIRED`) + `--ssl-ca-certs` erzwingen Client-Certs am
  Handshake — bestätigt. **Aber:** Starlette legt das verifizierte Cert *nicht* nativ in den
  Request-Scope (offener uvicorn-Issue #745, FastAPI #2224/#7176). **Konsequenz:** Per-Route-
  Cert-Authz (D8) braucht entweder fragiles Transport-Extrahieren *oder* — empfohlen — einen
  **Reverse-Proxy** (nginx) zur mTLS-Terminierung + Header-Weitergabe. Siehe §3.2 + offene Frage.
- **V2 — frp-mTLS ✅, CRL bestätigt NICHT vorhanden ✅ (validiert D4).**
  `transport.tls.certFile/keyFile/trustedCaFile` unterstützen bidirektionale Verifikation
  (frps prüft frpc-Certs gegen die CA). CRL wird beim Handshake **nicht** erzwungen (offener
  frp-Issue #4592) → unsere Entscheidung „Revocation = Ablauf, kein CRL" ist nicht nur Wahl,
  sondern bei frp ohnehin die einzige verlässliche Option. Intermediate-Kette: CA-Datei muss
  die Kette enthalten (Mechanismus vorhanden, praktischer Test in Phase A).
- **V3 — reqwest ✅.** Client-Cert via `identity(Identity)` (PEM/PKCS12), ausschließlicher
  Custom-Root via `tls_certs_only()` (deaktiviert System-Roots) — beides offiziell, rustls-Feature.
- **V4 — Windows-Keyring-Limit bestätigt: 2560 Bytes** (`CRED_MAX_CREDENTIAL_BLOB_SIZE = 5*512`).
  → **ECDSA-P-256-Leaves** (passen, ~1 KB) statt RSA-2048. In §3.3 verankert.
  **Korrektur 2026-12-14 (R-1948):** Gemessen war nur Schlüssel plus ein Leaf in ASCII. Der
  Windows-Zweig des Keyrings speichert jeden Wert als UTF-16, das Limit liegt also bei 1280
  Zeichen; `enroll|cert` (Leaf + Intermediate) und `enroll|ca` (Intermediate + Root, bei einer
  Root-Erneuerung zwei Roots) sind größer, das Enrollment scheiterte unter Windows nach dem
  Einlösen des Tokens. Seitdem gehen Werte über 1280 UTF-16-Einheiten in nummerierte Teile
  (`<key>|part|…`); der Haupteintrag trägt die Teilezahl und wird zuletzt geschrieben, ein
  fehlender Teil ist ein Lesefehler. Linux und macOS speichern unverändert einen Eintrag.
- **V5 — Browser-Extension (entfallen, 2026-06-12).** Die frühere Extension rief den Server im
  Browser-Kontext per `fetch(..., {headers:{'X-API-Key'}})` und hätte unter mTLS-Pflicht ein
  Host-Client-Cert im OS/Browser-Store gebraucht (nicht programmatisch wählbar). Sie wurde
  **vollständig aus dem Projekt entfernt** (`apps/extension/` gelöscht, CI-/Release-Jobs raus) —
  die mTLS-Kompatibilitätsfrage entfällt damit ersatzlos. Menschliche Browser-Nutzung läuft über
  das vom Desktop exportierte P12 (A5c).

Quellen: uvicorn.org/settings, github.com/fastapi/fastapi#2224 + Kludex/uvicorn#745,
gofrp.org/en/docs/features/common/network/network-tls + fatedier/frp#4592,
docs.rs/reqwest ClientBuilder, Microsoft Learn wincred.h (CREDENTIALW).

### Spike-Ergebnisse (A0, lokal verifiziert 2026-06-11)

Mit echter ECDSA-Test-PKI (Root → `access`-Intermediate → Server-/Client-Leaf):

- **Spike 1 — nginx mTLS + Header (V1 bestätigt):** `ssl_verify_client on` +
  `ssl_verify_depth 2` + `ssl_client_certificate=root+intermediate`. Gültiges Client-Cert →
  Upstream erhält `X-Client-Cert-CN: CN=test-agent-01` und `X-Client-Verify: SUCCESS`. Ohne
  Cert → **HTTP 400, Upstream nie erreicht** (nginx beantwortet mit 400 statt Handshake-Abbruch
  — Schutz hält, App unerreichbar). Vom Client gespoofter `X-Client-Cert-CN` wird durch
  `proxy_set_header` mit der echten DN **überschrieben** (Header-Hygiene bestätigt).
- **Spike 2 — Intermediate-Kette (V2 bestätigt):** mutual TLS mit Intermediate-signierten
  Leaves beidseitig, `CAfile=root+intermediate`, `-Verify 2` → `Verify return code: 0 (ok)`.
  Die `tunnel`-Intermediate-Kette für frps trägt also (CA-Datei = Kette, depth 2).
- **D10 bestätigt:** ECDSA-P-256 Key+Cert in PEM = **858 Bytes** (< 2560 Windows-Keyring-Limit;
  RSA-2048 wäre ~3 KB gewesen). Das gilt für Schlüssel und Leaf in ASCII, nicht für die Ketten
  in UTF-16; siehe die Korrektur unter V4.

### A8-Enforcement: End-to-End am laufenden Stack (lokal verifiziert 2026-06-12)

Der `MTLS_ENFORCE`-Schalter wurde nicht nur per `nginx -t` (beide Modi), sondern **end-to-end gegen
den hochgefahrenen Stack** (postgres/redis/ca-issuer/server/gateway, lokal gebaute Images) geprüft:

| Modus | certloser `GET /` (`:443`) | certloser `POST /enroll` (`:8444`) |
|---|---|---|
| **permissiv** (Default) | `200` — erreicht die App | — |
| **enforced** (`MTLS_ENFORCE=true`) | `400` „No required SSL certificate was sent" — am TLS-Handshake abgewiesen | `403` — Plane erreichbar (Handshake gelang), Issuer lehnt Bogus-Token ab |
| **Rollback** (Flag zurück + Gateway-Neustart) | `200` — permissiv sofort wiederhergestellt |

Der Gateway-Log bestätigt den Modus beim Start (`mTLS ENFORCED (CERT_REQUIRED)` / `mTLS permissive`).
Die certlose `400`-Abweisung reproduziert die A0-Spike-1-Beobachtung gegen das **echte** Gateway-Image;
der „gültiger Cert → Upstream erreicht"-Pfad ist durch Spike 1 (identische `ssl_verify_client on`-
Direktive) belegt. **Offen bleibt** nur die manuelle GUI-Verifikation (Windows-Desktop-Enrollment,
Browser-`.p12`-Import) — nicht automatisierbar.

---

## 8. Bezug zum Install/Update-Plan

Das Install-Skript erzeugt die CA **nicht** — der `ca-issuer` tut das selbst beim ersten
Start. Aufgaben des Skripts: Container/Volumes anlegen (Isolation `frp-pki` ⇏ frps
bewahren, Compose verbatim aus dem Release), `init-secrets.sh`, `DOMAIN` setzen, ersten
Enrollment-/Bootstrap-Token ausgeben. Bezug über **verify-then-run** (Download + SHA256
+ `sudo bash`), versions-**gepinnt**. Update = Backup-first (inkl. CA) → pinned pull →
Alembic-Migration → Healthcheck → Restore-Hinweis. (Details: separater Install/Update-Plan.)
