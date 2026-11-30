<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# arch-intermediate-pin — Agent und Desktop an den Zwischenzertifikaten verankern? (R-1055)

## Problem / Motivation
Agent und Desktop legen jedes Zertifikat aus dem Feld `chain` (Zwischenzertifikat ihres Scopes und jede vertraute
Root, `Intermediate.trust_bundle`, `apps/ca-issuer/app/storage.py:103`) in ihren Vertrauensspeicher. Anker ist damit
die Root (ADR 0001 D2). Jedes Leaf unter irgendeinem Zwischenzertifikat dieser Root besteht die Kettenprüfung; am
Gateway prüfen beide zusätzlich nur, dass der Aussteller ein access-Zwischenzertifikat ist, am Namen
(`apps/agent/internal/httpclient/httpclient.go:141`, `apps/desktop/src-tauri/src/enrollment.rs:1165`).

Das Runbook beschreibt die Folge (`docs/admin/betrieb.html`, „Nach einem Leck“): `rotate-intermediates --compromised`
nimmt das alte Zwischenzertifikat aus dem Vertrauen der Server (frps, `ca-trust`), Agenten und Desktops vertrauen ihm
über die Root weiter. Ganz geschlossen ist ein Leck erst mit einer neuen Root (R-1021, `stage` und
`switch --compromised` am selben Tag). ADR 0001 D1 begründet die Zwischenzertifikate je Scope dagegen mit „Kompromittierung
eines Intermediate rotiert nur dessen Scope, Root bleibt unberührt“; für das Vertrauen der Clients gilt das nicht.

R-1055 kam als Nicht-Ziel aus R-1021: Clients an den Zwischenzertifikaten verankern, damit ein Root-Wechsel ohne
Vorverteilung auskommt und ein kompromittiertes Zwischenzertifikat sofort herausfällt. Kevin 2026-11-02: nach R-1021
bewerten. R-1021 und die Vertrauensgeneration R-1054 sind gemergt. Diese Spec ist die Bewertung.

### Vertrauen heute, je Kanal
| Kanal | Vertrauen | Stelle |
|---|---|---|
| Agent → Gateway :443 (Erneuerung, `/ca/trust`, API) | Go-Pool aus `ca.crt` = `chain`, Anker Root; Aussteller des Gateway-Leafs muss „AdminHelper Access Intermediate…“ heißen | `httpclient.go:88`, `:121`, `:141` |
| Agent → :8445 (Selbst-Update) | wie :443 | `httpclient.go:108` |
| Agent apt → :8445 | apt (vor 3.0 GnuTLS, ab 3.0 OpenSSL), `/etc/apt/adminhelper-ca.crt` = Kopie von `chain` | `apps/agent/internal/enroll/enroll.go:168`, `:176` |
| Agent frpc → frps | frp baut einen Go-Pool aus `ca.crt` (`transport.tls.trustedCaFile`) | `apps/agent/internal/frpc/servertoml.go:37` |
| Install → :8444 (`--ca-fp`) | Anker ist das vorgelegte Zertifikat mit dem Fingerprint; der Desktop zeigt den der Root | `httpclient.go:185`, `:208`; `enrollment.rs:390` |
| Desktop → Gateway | rustls-Vertrauensspeicher aus jedem `chain`-Zertifikat, dazu der access-Aussteller | `enrollment.rs:1078`, `:1165`, `:1192` |
| Desktop frpc-Visitor → frps | `ca.crt` = Desktop-`chain` (access + Roots); das frps-Leaf stammt von tunnel, trägt also nur über die Root | `apps/desktop/src-tauri/src/frpc.rs:404` |
| frps → Clients | `ca.crt` = Zwischenzertifikate ohne Root (`trust_root=False`) | `storage.py:721`, `:759` |
| Gateway → Clients | `client-ca.pem` mit Root (OpenSSL), der Server prüft den Aussteller gegen `ca-trust` | `storage.py:673` |
| Browser | eigener Speicher, Root von Hand importiert | — |

## Ziel & Nicht-Ziele
Ziel: entscheiden, ob und in welcher Form Agent und Desktop an den Zwischenzertifikaten statt an der Root verankern,
und die Entscheidung so festhalten, dass sie nicht erneut aufkommt. Bewertet wird gegen den Stand mit R-1021 und
R-1054, nicht gegen den Stand bei der Anlage der Zeile.

Nicht-Ziele: Browser, apt und `--ca-fp` an andere Anker binden (sie verankern in jeder Variante an der Root, siehe
Bewertung); eine Sperrliste je Zertifikat (ADR 0001 §3.4 bleibt: kein CRL/OCSP); der Fall eines Lecks des
Root-Schlüssels (dann hilft nur eine frische Hierarchie, ADR 0001 §3.3).

## Bewertung
Die beiden Versprechen der Zeile, gegen den heutigen Stand:

- **„Kompromittiertes Zwischenzertifikat fällt sofort raus“:** Kein Anker-Modell erreicht „sofort“. Ein Client
  verwirft einen Anker erst, wenn er seine Kette über eine Erneuerung neu bekommt, und diese Erneuerung läuft über den
  Kanal, dem er bis dahin vertraut. Wer schon im Netzpfad sitzt, kann sie abfangen (das Runbook sagt das heute schon).
  Mit R-1054 erneuert ein Agent nach einem Wechsel in seinem nächsten Lauf (etwa 5 Minuten) und ein Desktop
  innerhalb einer Stunde. Das Runbook schließt ein Leck heute mit `rotate-root stage` und `switch --compromised` am
  selben Tag (R-1021): Danach trägt `chain` die alte Root nicht mehr, und jedes Gerät verwirft sie mit genau dieser
  Erneuerung. Ein Intermediate-Anker hätte für Agent und Desktop dasselbe Zeitfenster; er spart nur die Zeremonie der
  Root-Erneuerung.
- **„Root-Wechsel ohne Vorverteilung“:** Für Agent und Desktop leistet R-1021 das schon: Die Vorverteilung läuft über
  die normale Erneuerung, das Cross-Zertifikat X trägt Geräte, die noch nur R kennen, und das Register hält `finish`
  zurück, bis kein altes Leaf mehr lebt. Was am Root-Wechsel aufwendig bleibt, sind Browser (Import von Hand),
  gespeicherte `--ca-fp`-Werte (Ansible, cloud-init) und die apt-Kopie. Diese verankern in jeder Variante an der Root.

Varianten (je Kanal aus der Tabelle oben):

| | A: heute lassen | B: `chain` ohne Root | C: B mit Reserve-Zwischenzertifikaten | D: Root-Anker plus Pin auf die Zwischenzertifikate aus `chain` |
|---|---|---|---|---|
| Agent/Desktop → Gateway, frpc → frps | Leck zu nach Root-Erneuerung, Fenster bis zur Erneuerung | Leck zu nach `rotate-intermediates --compromised`, gleiches Fenster | wie B | wie B, aber nur in unserem Code: frpc (fremdes Programm) prüft weiter gegen die Root |
| apt (`/etc/apt/adminhelper-ca.crt`) | Root | bricht mit apt 3.0 (OpenSSL lehnt einen nicht selbstsignierten Anker ab) oder bleibt an der Root, dann ohne Gewinn | Root, ohne Gewinn | Root |
| `--ca-fp` (:8444) | Root | ein Fingerprint eines Zwischenzertifikats veraltet mit jeder Rotation; also Root, ohne Gewinn | Root | Root |
| Browser | Root | Root | Root | Root |
| geplante `rotate-intermediates` | einphasig, für Clients unsichtbar | zweiphasig (stagen, Abdeckung abwarten, umschalten), sonst prüft ein Gerät das neue Gateway-Leaf nicht und ist ausgesperrt | einphasig (Reserve ist schon verteilt) | zweiphasig wie B |
| Leck eines Zwischenschlüssels | Root-Erneuerung am selben Tag | Neu-Enrollment jedes Geräts, das nicht in der Lücke erneuert hat | Reserve befördern; Browser, apt, `--ca-fp` brauchen trotzdem die Root-Erneuerung | wie B |
| Vertrag `/enroll`, `/renew`, `/ca/trust` | unverändert | `chain` ändert die Bedeutung (der Agent braucht zusätzlich das access-Zwischenzertifikat), dazu ein Feld für Root und `--ca-fp`; alte Agenten schrieben die neue `chain` in die apt-Kopie | wie B, dazu neues kaltes Schlüsselmaterial je Scope mit Passphrase und eine CLI zum Befördern | neues Feld oder neue Auslegung von `chain` |

Ein vollständig geschlossenes Leck braucht in jeder Variante die Root-Erneuerung, weil Browser, apt und `--ca-fp` an
der Root hängen. B, C und D verschieben den Aufwand des Root-Wechsels also nicht weg, sondern legen einen zweiten
Vertrauenspfad daneben: Root für Browser, apt und `--ca-fp`, Zwischenzertifikate für die nativen Clients. B und D
machen dazu jede geplante Rotation der Zwischenzertifikate (alle 5 Jahre statt alle 10 für die Root) zu einem
zweiphasigen Vorgang mit Aussperr-Risiko für Geräte, die lange offline sind.

## Betroffene Komponenten & Dateien
Bei der Empfehlung (A): nur `docs/adr/0001-unified-pki-and-secure-deployment.md` (Entscheidung festhalten; D1 und der
Blast-Radius-Satz in §4 behaupten heute, ein geleaktes Zwischenzertifikat rotiere nur seinen Scope und die Root
bleibe unberührt, das Runbook sagt richtig, dass ein Leck erst die Root-Erneuerung schließt). Kein Code.

Bei B/C/D (nicht empfohlen) wären es: `apps/ca-issuer/app/{storage,issuer,rotation,root_rollover,cli,pki}.py`,
`apps/agent/internal/{httpclient,enroll,frpc}`, `apps/desktop/src-tauri/src/{enrollment,frpc}.rs`, die
Testvektoren der Generation in allen drei Komponenten, das Runbook (DE+EN), ADR 0001 und
`scripts/tests/integration_stack_test.sh`.

## Datenmodell / API / Migrationen
A: keine Änderung. B/C/D: Vertragsänderung an `/enroll`, `/renew` (Bedeutung von `chain` oder neues Feld) und an der
Generation von `/ca/trust`, also Kevins Entscheidung (CLAUDE.md §2); keine Alembic-Migration.

## Externe Integrationen
In der Planung geprüft (Quelle gelesen und lokal geprobt, ohne Dateien im Repo):
- **Go `crypto/x509`** (Go 1.27): Ein nicht selbstsigniertes Zertifikat in `VerifyOptions.Roots` ist ein Anker, die
  Kette endet dort; seine Laufzeit wird geprüft (`verify.go`, `isValid` für jeden Kandidaten). Doku:
  https://pkg.go.dev/crypto/x509#VerifyOptions
- **rustls / rustls-webpki** (0.23 / 0.103): Ein Anker besteht nur aus Subject, SPKI und Name Constraints, die
  Laufzeit des Ankers prüft webpki nicht. Doku: https://docs.rs/rustls-pki-types/latest/rustls_pki_types/struct.TrustAnchor.html
- **frp v0.69.1** `transport.tls.trustedCaFile`: `pkg/transport/tls.go` legt jedes PEM der Datei in einen Go-Pool
  (`RootCAs` bei frpc, `ClientCAs` bei frps); es gilt die Go-Semantik. https://github.com/fatedier/frp/blob/v0.69.1/pkg/transport/tls.go
- **apt 3.0 (OpenSSL)** lehnt einen Server ab, dessen Kette an einem nicht selbstsignierten Anker endet
  (`apt-helper download-file` mit `Acquire::https::CAInfo` = Zwischenzertifikat: `certificate verify failed`, mit
  der Root: geladen); `openssl verify` braucht dafür `-partial_chain`. `gnutls-cli` 3.8.9 nimmt denselben Anker an.
- Nicht verifiziert: apt-Versionen vor 3.0 auf den unterstützten Distributionen, Browser und der
  Windows-Zertifikatsspeicher mit einem Zwischenzertifikat als Anker.

## Trade-offs & Alternativen
**Empfehlung: A, R-1055 nicht bauen.** Für Agent und Desktop bringt keine Variante ein kürzeres Zeitfenster als die
Root-Erneuerung am selben Tag, und Browser, apt und `--ca-fp` hängen in jeder Variante an der Root. B und D kosten
jede geplante Rotation eine zweite Phase und bergen ein Aussperr-Risiko für Geräte, die lange offline sind; B bricht
dazu apt 3.0, wenn die apt-Kopie der neuen `chain` folgt (alte Agenten tun das wörtlich). C spart allein die
Zeremonie der Root-Erneuerung bei einem Leck, braucht dafür neues kaltes Schlüsselmaterial je Scope, eine Vertragsänderung
und einen zweiten Vertrauenspfad, und schließt das Leck für Browser, apt und `--ca-fp` trotzdem nicht.

Trade-off von A: Ein Leck eines Zwischenschlüssels kostet weiter die volle Root-Erneuerung (Passphrasen, Import der
neuen Root in Browser, neue `--ca-fp`-Werte). Das ist hinnehmbar, weil Browser diesen Schritt in jeder Variante
brauchen. Das Restrisiko bleibt das, das Kevin mit R-1021 hingenommen hat (`arch-ca-root-renewal.md`, „Risiken“):
Ein Gerät schließt die Lücke erst mit seiner nächsten Erneuerung, und wer im Netzpfad sitzt, kann sie abfangen.

## Risiken & Rollback
A ändert nur Doku; Rollback ist ein Revert. Das Risiko liegt in der Entscheidung selbst: Kommt ein Fall, in dem eine
Root-Erneuerung nicht in Frage kommt (etwa ohne Zugriff auf die Passphrasen), bleibt das Leck für die nativen Clients
offen, bis die Root erneuert ist. Dafür wäre C der Weg, als eigene neue Zeile.

## Doku-Impact
ADR 0001: Abschnitt „Intermediate-Anker (R-1055) — verworfen“ mit der Begründung oben, dazu D1 und der
Blast-Radius-Satz in §4 so, wie das Runbook es beschreibt (für die Server folgt das Vertrauen dem Scope, Clients
verankern an der Root, ein Leck schließt erst die Root-Erneuerung). ADRs sind einsprachig; Runbook und Entwickler-Doku
sagen schon das Richtige. Kein `changelog.d`-Fragment (kein Verhalten ändert sich).

## Offene Fragen
1. **Kevin:** R-1055 nicht bauen und die Bewertung in ADR 0001 festhalten (Empfehlung), oder Variante C als neue
   IDEE-Zeile (neues Schlüsselmaterial, Vertragsänderung, Restrisiko „Browser, apt und `--ca-fp` bis zur
   Root-Erneuerung offen“), oder B trotzdem bauen?
