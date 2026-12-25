<!--
SPDX-FileCopyrightText: 2026 Kevin Stenzel

SPDX-License-Identifier: GPL-3.0-or-later
-->

# Third-Party Licenses

AdminHelper ist als Ganzes unter **GPL-3.0-or-later** lizenziert
(Copyright © 2026 Kevin Stenzel). Diese Datei listet die
Drittanbieter-Abhängigkeiten je Sprache/Komponente mit ihrer jeweiligen Lizenz
auf. Gelistet ist, was in die **ausgelieferten Artefakte** einfließt
(Laufzeit-/Build-gelinkte Abhängigkeiten); reine Entwickler-Werkzeuge
(pytest, ruff, vite, eslint …) werden nicht ausgeliefert und daher nicht geführt.

Alle hier gelisteten Lizenzen sind mit GPL-3.0-or-later kompatibel. Die Auflagen
einzelner Lizenzen (NOTICE-Pflicht bei Apache-2.0, Mitlieferung des
LGPL-Quelltexts bei psycopg, Lizenztext bei MPL-2.0/Unicode-3.0) sind im
Abschnitt **„Auflagen & Hinweise"** am Ende zusammengefasst.

> **Erzeugung:** die Paket-Tabellen werden aus dem echten Dependency-Stand
> generiert — `scripts/gen-third-party-licenses.sh` (pip-licenses × Server/
> Monitoring/CA-Issuer, go-licenses für Linux + Windows, cargo-license,
> license-checker × Frontends). Stand **2026-09-03** (Rust: 2026-11-06). Die Auflagen-Abschnitte
> sind manuell kuratiert. Transitive Abhängigkeiten können sich bei einem
> erneuten Lock verschieben — dann das Skript erneut laufen lassen.

---

## 1. Python — Server, Monitoring, CA-Issuer

Erzeugt mit `pip-licenses` aus je einer frischen venv mit **nur** der
`requirements.txt` des Dienstes (Spalten **S** = Server, **M** = Monitoring,
**C** = CA-Issuer).

| Paket | Version | Lizenz | S | M | C |
|---|---|---|:-:|:-:|:-:|
| bcrypt | 5.0.0 | Apache-2.0 | x |  |  |
| opentelemetry-api | 1.45.2 | Apache-2.0 | x | x | x |
| tzdata | 2026.6 | Apache-2.0 | x |  |  |
| cryptography | 50.0.2 | Apache-2.0 OR BSD-3-Clause | x | x | x |
| uvloop | 0.23.0 | Apache-2.0 OR MIT | x | x |  |
| click | 8.5.0 | BSD-3-Clause | x | x | x |
| httpcore | 1.0.9 | BSD-3-Clause | x | x |  |
| httpx | 0.28.1 | BSD-3-Clause | x | x |  |
| idna | 3.20 | BSD-3-Clause | x | x | x |
| MarkupSafe | 3.0.4 | BSD-3-Clause | x | x |  |
| pycparser | 3.12 | BSD-3-Clause | x | x | x |
| python-dotenv | 1.2.4 | BSD-3-Clause | x | x |  |
| starlette | 1.10.0 | BSD-3-Clause | x | x | x |
| uvicorn | 0.54.0 | BSD-3-Clause | x | x | x |
| websockets | 17.4 | BSD-3-Clause | x | x |  |
| dnspython | 2.9.2 | ISC |  | x |  |
| psycopg | 3.3.7 | LGPL-3.0-only | x | x | x |
| psycopg-binary | 3.3.7 | LGPL-3.0-only | x | x | x |
| alembic | 1.20.1 | MIT | x | x |  |
| annotated-doc | 0.0.5 | MIT | x | x | x |
| annotated-types | 0.8.0 | MIT | x | x | x |
| anyio | 4.16.0 | MIT | x | x | x |
| APScheduler | 3.11.3 | MIT | x | x |  |
| cffi | 2.1.1 | MIT | x | x | x |
| fastapi | 0.162.0 | MIT | x | x | x |
| h11 | 0.16.0 | MIT | x | x | x |
| httptools | 0.9.0 | MIT | x | x |  |
| Mako | 1.4.3 | MIT | x | x |  |
| pydantic | 2.14.2 | MIT | x | x | x |
| pydantic_core | 2.50.2 | MIT | x | x | x |
| PyJWT | 2.15.1 | MIT | x |  |  |
| PyYAML | 6.0.3 | MIT | x | x |  |
| redis | 8.1.0 | MIT | x |  |  |
| SQLAlchemy | 2.1.8 | MIT | x | x | x |
| typing-inspection | 0.4.4 | MIT | x | x | x |
| tzlocal | 5.4.5 | MIT | x | x |  |
| watchfiles | 1.3.0 | MIT | x | x |  |
| certifi | 2026.10.23 | MPL-2.0 | x | x |  |
| typing_extensions | 4.16.0 | PSF-2.0 | x | x | x |

`fastapi` ist in allen drei Diensten auf `0.162.0` gepinnt; es zieht
`opentelemetry-api` mit (ohne SDK, sendet nichts).

**Auflagen-relevant:** Apache-2.0 (NOTICE) — `bcrypt`, `opentelemetry-api`,
`tzdata`;
LGPL-3.0 — `psycopg`, `psycopg-binary`; MPL-2.0 — `certifi`. `cryptography`
(Apache OR BSD) und `uvloop` (Apache OR MIT) sind dual — es wird der
permissive Zweig geführt (siehe „Auflagen & Hinweise").

## 2. Go — Agent (`apps/agent/`)

Erzeugt mit `go-licenses` je Zielplattform (`//go:build`-Tags ziehen andere
Pakete). Der Agent-eigene Code steht unter GPL-3.0-or-later.

### In allen Builds gelinkt

| Paket | Lizenz |
|---|---|
| github.com/spf13/cobra | Apache-2.0 |
| github.com/spf13/pflag | BSD-3-Clause |
| github.com/go-sql-driver/mysql | MPL-2.0 |
| filippo.io/edwards25519 | BSD-3-Clause |
| github.com/shirou/gopsutil/v4 | BSD-3-Clause |
| github.com/tklauser/numcpus | Apache-2.0 |
| gopkg.in/natefinch/lumberjack.v2 | MIT |
| golang.org/x/sys | BSD-3-Clause |
| golang.org/x/term | BSD-3-Clause |

### Nur Linux

| Paket | Lizenz |
|---|---|
| github.com/tklauser/go-sysconf | BSD-3-Clause |

### Nur Windows

| Paket | Lizenz |
|---|---|
| github.com/inconshreveable/mousetrap | Apache-2.0 |
| github.com/go-ole/go-ole | MIT |
| github.com/yusufpapurcu/wmi | MIT |
| golang.org/x/crypto (blake2b, Self-Update) | BSD-3-Clause |

**Auflagen-relevant:** Apache-2.0 (NOTICE) — `cobra`, `numcpus`, `mousetrap`; MPL-2.0 — `go-sql-driver/mysql`.

## 3. Rust — Desktop-Client (`apps/desktop/src-tauri/`, Tauri 2)

### Direkte Abhängigkeiten (`Cargo.toml`)

`serde`, `serde_json`, `tauri`, `reqwest`, `futures-util`, `tokio`, `url`,
`open`, `keyring-core`, `zbus-secret-service-keyring-store` (Linux), `apple-native-keyring-store` (macOS), `tauri-plugin-shell`, `tauri-plugin-dialog`,
`tauri-plugin-notification`, `tauri-plugin-log`,
`tauri-plugin-single-instance` (nur Desktop-Ziele), `windows` (nur Windows), `log`, `chrono`, `regex`,
`rustls`, `sha2`, `ring`, `rcgen`, `base64` (Renew-Nachweis, `MIT OR Apache-2.0`), `rustls-pki-types`, `webpki-roots`, `x509-parser`, `p12`,
`toml`, `zeroize`, `portable-pty` (eingebettetes Terminal), `ironrdp-client`, `ironrdp-tls`, `ironrdp-pdu`,
`ironrdp-connector`, `ironrdp-session` und `ironrdp-rdpdr-native` (eingebettetes RDP, Git-Revision des Forks
`github.com/AdminCave/IronRDP`, Upstream `github.com/Devolutions/IronRDP`), `tokio-tungstenite`, `gethostname` (`Apache-2.0`, siehe NOTICE unten),
`russh-sftp` (SFTP-Kanal des Terminals, `Apache-2.0`), `png` (Screenshot der eingebetteten RDP-Sitzung, `MIT OR Apache-2.0`),
`ironrdp-egfx` mit `openh264-libloading` und `bzip2` (nur Linux, H.264 über Ciscos OpenH264-Binary, siehe unten) —
überwiegend `Apache-2.0 OR MIT` bzw. `MIT`.

> Hinweis: `rustls-pemfile` ist **nicht** mehr direkte Abhängigkeit — das
> Paket ist seit Aug. 2025 archiviert, seine PEM-Parser wanderten in die
> `PemObject`-API von `rustls-pki-types` (bereits über `rustls` im Graphen).

### Lizenzverteilung über den gesamten Crate-Graphen

Erzeugt mit `cargo-license`, Stand **2026-11-09** (764 Fremd-Crates; das App-Crate `adminhelper`
selbst ist GPL-3.0-or-later und hier nicht mitgezählt).

| Lizenz(-Ausdruck) | Crates |
|---|--:|
| Apache-2.0 OR MIT | 494 |
| MIT | 148 |
| Apache-2.0 OR MIT OR Zlib | 29 |
| Unicode-3.0 | 18 |
| MIT OR Unlicense | 12 |
| Apache-2.0 | 8 |
| BSD-3-Clause | 6 |
| MPL-2.0 | 5 |
| ISC | 5 |
| Apache-2.0 OR Apache-2.0 WITH LLVM-exception OR MIT | 5 |
| Apache-2.0 OR ISC OR MIT | 3 |
| Apache-2.0 OR BSD-2-Clause OR MIT | 3 |
| Apache-2.0 OR BSD-3-Clause | 3 |
| Zlib | 2 |
| Apache-2.0 OR BSD-3-Clause OR MIT | 2 |
| Apache-2.0 OR LGPL-2.1-or-later OR MIT | 2 |
| BSD-2-Clause | 2 |
| CDLA-Permissive-2.0 | 2 |
| übrige (je 1) | 15 |

Die „übrigen" Einzelfälle: `0BSD OR Apache-2.0 OR MIT`, `BSD-3-Clause AND MIT`,
`BSD-3-Clause OR MIT`, `Apache-2.0 AND MIT`, `Apache-2.0 OR CC0-1.0 OR MIT-0`,
`(Apache-2.0 OR MIT) AND BSD-3-Clause`, `Apache-2.0 AND ISC`,
`Apache-2.0 OR BSL-1.0`, `Apache-2.0 OR BSD-2-Clause`, `Apache-2.0 WITH LLVM-exception`,
`(Apache-2.0 OR MIT) AND Unicode-3.0`, `Apache-2.0 OR BSD-1-Clause OR MIT`, `bzip2-1.0.6` (`libbz2-rs-sys`),
`(Apache-2.0 OR ISC) AND ISC` (`aws-lc-rs`) und ein zusammengesetzter Ausdruck aus `Apache-2.0`,
`BSD-3-Clause`, `ISC` und `MIT` (`aws-lc-sys`).

`aws-lc-rs` und `aws-lc-sys` zählt `cargo-license` mit, weil `cargo metadata` das Default-Feature
`aws-lc-rs` von `sspi` (CredSSP für IronRDP) ohne dessen Bedingung auflöst: es greift nur, wenn
`sspi` selbst `rustls` einbindet, und das tut es hier nicht. Gebaut werden beide nicht; der Test
`rdp_embedded::license_gate` prüft es mit `cargo tree -i` (ebenso: `openh264-sys2` nur ohne sein Feature
`source`, also ohne die C-Quellen von OpenH264).

**Auflagen-relevant:**

- **Apache-2.0 (NOTICE), unvermeidbar** (pur oder als `AND`-Anteil):
  `cpal`, `cryptoki`, `cryptoki-sys`, `dpi`, `flagset`, `gethostname`, `ring`, `russh-sftp`,
  `sync_wrapper`, `tao`, `target-lexicon`.
- **BSD-3-Clause, mitgebaut:** `libopus_sys` (selbst `MIT`, Audio des eingebetteten RDP) bringt
  die C-Quelle von libopus mit und linkt sie statisch; ihre Lizenz (`BSD-3-Clause`, Xiph.Org und
  andere, `opus/COPYING` im Crate) sieht `cargo-license` nicht, ihr Copyright-Hinweis gehört in
  die Distribution.
- **MPL-2.0:** `cssparser`, `cssparser-macros`, `dtoa-short`, `option-ext`,
  `selectors`.
- **Unicode-3.0:** die ICU-/Zerovec-Familie (`icu_*`, `litemap`, `tinystr`,
  `writeable`, `yoke`, `zerofrom`, `zerotrie`, `zerovec`, `potential_utf`).

Der einzige `LGPL`-Treffer (`r-efi`) ist dual `Apache-2.0 OR LGPL-2.1 OR MIT`
→ permissiver Zweig, keine LGPL-Auflage.

## 4. JavaScript / TypeScript — Frontends

Erzeugt mit `license-checker --production` (nur ausgelieferte Laufzeit-Deps).

### `apps/desktop/ui/` (in den Desktop-Client gebündelt)

| Paket | Version | Lizenz |
|---|---|---|
| @fontsource-variable/geist | 5.3.0 | OFL-1.1 |
| @fontsource-variable/geist-mono | 5.3.0 | OFL-1.1 |
| @lucide/svelte | 1.68.0 | ISC |
| @tauri-apps/api | 2.12.4 | Apache-2.0 OR MIT |
| @tauri-apps/plugin-dialog | 2.8.4 | MIT OR Apache-2.0 |
| @tauri-apps/plugin-notification | 2.8.0 | MIT OR Apache-2.0 |
| @tauri-apps/plugin-shell | 2.6.0 | MIT OR Apache-2.0 |
| uplot | 1.6.32 | MIT |
| @xterm/addon-fit | 0.11.0 | MIT |
| @xterm/addon-search | 0.16.0 | MIT |
| @xterm/xterm | 6.0.0 | MIT |

Alle `@tauri-apps/*`-Pakete sind dual MIT/Apache → es wird der MIT-Zweig
geführt (keine NOTICE-Pflicht).

### `apps/web/` (Admin-Panel) und `apps/desktop/e2e/`

| Paket | Version | Lizenz |
|---|---|---|
| @fontsource-variable/geist | 5.3.0 | OFL-1.1 |
| @fontsource-variable/geist-mono | 5.3.0 | OFL-1.1 |
| @lucide/svelte | 1.68.0 | ISC |

Das Admin-Panel ist eine reine Svelte-Anwendung — Svelte kompiliert zur
Build-Zeit weg, und `apps/web` deklariert keine Laufzeit-`dependencies`
(Vite/Svelte/ESLint sind `devDependencies` = Build-Werkzeuge). Ausnahme sind die
Icons und Schriften: `@lucide/svelte` und die Geist-Schriften stehen als
`devDependency` im Manifest, die genutzten Icons und die Schriftdateien landen
aber im ausgelieferten Bundle. `apps/desktop/e2e/` ist ein reines
Test-Harness und wird nicht ausgeliefert.

## 5. Mitgelieferte Binaries — frp (`frpc`)

| Programm | Version | Lizenz | Ausgeliefert in |
|---|---|---|---|
| frp (`frpc`) | 0.72.0 | Apache-2.0 | Agent-deb und -rpm, FreeBSD-pkg, Release-Asset `frpc-windows-x86_64.exe`, Windows-Update-Satz, Desktop-Bundles (Sidecar) |

`frpc` ist das unveränderte Client-Binary aus dem frp-Release (github.com/fatedier/frp,
Version laut `FRP_VERSION` in `.github/workflows/release.yml`). Der Lizenztext liegt
unverändert unter `third_party/frp/LICENSE` und geht mit den Artefakten mit (siehe
„Auflagen & Hinweise“).

---

## Auflagen & Hinweise

### Apache-2.0 — NOTICE-Pflicht

§ 4(d) der Apache-2.0 verlangt, alle mitgelieferten `NOTICE`-Dateien der
betreffenden Projekte in der Distribution weiterzugeben. Zwingend
Apache-lizenziert (pur oder als `AND`-Anteil) sind:

- **Python:** `bcrypt`, `tzdata`
- **Go:** `cobra`, `numcpus`, `mousetrap`
- **Rust:** `cpal`, `cryptoki`, `cryptoki-sys`, `dpi`, `flagset`, `gethostname`, `ring`,
  `russh-sftp`, `sync_wrapper`, `tao`, `target-lexicon`

Sofern diese Projekte eine `NOTICE`-Datei mitliefern, gehört deren Inhalt
unverändert in die Distribution. Bei allen **dual** MIT/Apache lizenzierten
Paketen (`cryptography`↔BSD, `uvloop`↔MIT, die `@tauri-apps/*`, der Großteil
des Rust-Graphen) wird der **permissive Zweig (MIT bzw. BSD)** geführt, um die
NOTICE-Pflicht zu vermeiden.

### Apache-2.0 — frp (`frpc`)

§ 4(a) der Apache-2.0 verlangt, jedem Empfänger eine Kopie der Lizenz zu geben.
frp liefert keine `NOTICE`-Datei mit, § 4(d) greift also nicht. Den Text aus
`third_party/frp/LICENSE` tragen:

- **Agent-deb:** `/usr/share/doc/adminhelper-agent/frpc-LICENSE`, dazu `copyright`
  im Debian-Format mit `usr/bin/frpc` unter Apache-2.0.
- **Agent-rpm:** `%license frpc-LICENSE`, `License: GPL-3.0-or-later AND Apache-2.0`.
- **Agent-pkg (FreeBSD):** `/usr/local/share/doc/adminhelper-agent/frpc-LICENSE`, im Manifest
  `licenses: [GPLv3+, APACHE20]` mit `licenselogic: and`.
- **Windows-Release:** das Asset `frpc-windows-x86_64.LICENSE.txt` neben `frpc-windows-x86_64.exe`. Der signierte
  Windows-Update-Satz bleibt bei genau drei Dateien; dafür trägt der Agent den Text eingebettet und legt ihn bei
  jeder Installation und jedem Update als `LICENSE-frpc.txt` neben `frpc.exe`.
- **Desktop-Bundle:** die Ressource `licenses/frpc-LICENSE` (`bundle.resources` in `tauri.conf.json`).

Bei einem frp-Update wird der Text mit der Version abgeglichen
(`scripts/tests/agent_package_license_test.sh` pinnt seine SHA-256).

### LGPL-3.0 — psycopg

`psycopg` und `psycopg-binary` stehen unter **LGPL-3.0-only** (in allen drei
Python-Diensten). Kompatibel mit GPL-3.0-or-later. Auflage: Der unveränderte
LGPL-lizenzierte Quelltext muss mitgeliefert oder per schriftlichem Angebot
zugänglich gemacht werden, und Endnutzer müssen die psycopg-Komponente durch
eine eigene Version ersetzen können (bei dynamischem Bezug über PyPI gegeben).

### OFL-1.1 — Geist-Schriften

Die Geist-Schriften (`@fontsource-variable/geist`, `-mono`) stehen unter der SIL
Open Font License 1.1: die Schriftdateien dürfen gebündelt weitergegeben werden,
nicht aber einzeln verkauft werden; Copyright-Vermerk und Lizenztext (`LICENSE` im
jeweiligen Paket) gehören zur Distribution.

### MPL-2.0

`MPL-2.0` betrifft `certifi` (Python, Server + Monitoring), im Agent
`github.com/go-sql-driver/mysql` (Go) sowie im Rust-Graphen `cssparser`, `cssparser-macros`, `dtoa-short`, `option-ext` und
`selectors`. Auflage: Der jeweilige MPL-Quelltext (unverändert) bzw. der
Verweis darauf ist in der Distribution mitzuführen; die MPL-Dateien bleiben
unter MPL, ohne die GPL-Gesamtlizenz zu berühren.

### Unicode-3.0 / BSD / ISC / Zlib

Die `Unicode-3.0`-Crates (ICU-/Zerovec-Familie im Rust-Graphen), die
statisch gelinkte libopus (`BSD-3-Clause`, über `libopus_sys`) sowie die
diversen `BSD`-/`ISC`-/`Zlib`-/`MIT`-Lizenzen sind GPL-3.0-kompatibel. Es
genügt, den jeweiligen Lizenztext bzw. Copyright-Hinweis in der Distribution
mitzuführen.

### OpenH264 von Cisco — Binary, zur Laufzeit geladen (nur Linux)

Die Crates `openh264` und `openh264-sys2` (`BSD-2-Clause`) laden unter Linux Ciscos OpenH264-Binary zur
Laufzeit; die C-Quellen von OpenH264 werden nicht gebaut (Gate oben). Das Binary liegt nicht im Paket: Der
Desktop lädt es mit dem Schalter *H.264 (OpenH264)* (Standard an) von `ciscobinary.openh264.org` und prüft die
gepinnte SHA-256; *aus* löscht es. Cisco trägt dafür die Patentlizenz für H.264. Hinweis und voller Lizenztext
stehen am Schalter in den Einstellungen (Bedingungen 3 und 4); der Text, Stand v1.0, abgerufen 2026-11-09 von
<https://www.openh264.org/BINARY_LICENSE.txt>:

```text
-------------------------------------------------------
About The Cisco-Provided Binary of OpenH264 Video Codec
-------------------------------------------------------

Cisco provides this program under the terms of the BSD license.

Additionally, this binary is licensed under Cisco’s AVC/H.264 Patent Portfolio License from MPEG LA, at no cost to you, provided that the requirements and conditions shown below in the AVC/H.264 Patent Portfolio sections are met.

As with all AVC/H.264 codecs, you may also obtain your own patent license from MPEG LA or from the individual patent owners, or proceed at your own risk.  Your rights from Cisco under the BSD license are not affected by this choice.

For more information on the OpenH264 binary licensing, please see the OpenH264 FAQ found at http://www.openh264.org/faq.html#binary

A corresponding source code to this binary program is available under the same BSD terms, which can be found at http://www.openh264.org

-----------
BSD License
-----------

Copyright © 2014 Cisco Systems, Inc.

All rights reserved.

Redistribution and use in source and binary forms, with or without modification, are permitted provided that the following conditions are met:

1. Redistributions of source code must retain the above copyright notice, this list of conditions and the following disclaimer.

2. Redistributions in binary form must reproduce the above copyright notice, this list of conditions and the following disclaimer in the documentation and/or other materials provided with the distribution.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS “AS IS” AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE DISCLAIMED.  IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.

-----------------------------------------
AVC/H.264 Patent Portfolio License Notice
-----------------------------------------

The binary form of this Software is distributed by Cisco under the AVC/H.264 Patent Portfolio License from MPEG LA, and is subject to the following requirements, which may or may not be applicable to your use of this software:

THIS PRODUCT IS LICENSED UNDER THE AVC PATENT PORTFOLIO LICENSE FOR THE PERSONAL USE OF A CONSUMER OR OTHER USES IN WHICH IT DOES NOT RECEIVE REMUNERATION TO (i) ENCODE VIDEO IN COMPLIANCE WITH THE AVC STANDARD (“AVC VIDEO”) AND/OR (ii) DECODE AVC VIDEO THAT WAS ENCODED BY A CONSUMER ENGAGED IN A PERSONAL ACTIVITY AND/OR WAS OBTAINED FROM A VIDEO PROVIDER LICENSED TO PROVIDE AVC VIDEO.  NO LICENSE IS GRANTED OR SHALL BE IMPLIED FOR ANY OTHER USE.  ADDITIONAL INFORMATION MAY BE OBTAINED FROM MPEG LA, L.L.C. SEE HTTP://WWW.MPEGLA.COM

Accordingly, please be advised that content providers and broadcasters using AVC/H.264 in their service may be required to obtain a separate use license from MPEG LA, referred to as "(b) sublicenses" in the SUMMARY OF AVC/H.264 LICENSE TERMS from MPEG LA found at http://www.openh264.org/mpegla

---------------------------------------------
AVC/H.264 Patent Portfolio License Conditions
---------------------------------------------

In addition, the Cisco-provided binary of this Software is licensed under Cisco's license from MPEG LA only if the following conditions are met:

1. The Cisco-provided binary is separately downloaded to an end user’s device, and not integrated into or combined with third party software prior to being downloaded to the end user’s device;

2. The end user must have the ability to control (e.g., to enable, disable, or re-enable) the use of the Cisco-provided binary;

3. Third party software, in the location where end users can control the use of the Cisco-provided binary, must display the following text:

       "OpenH264 Video Codec provided by Cisco Systems, Inc."

4.  Any third-party software that makes use of the Cisco-provided binary must reproduce all of the above text, as well as this last condition, in the EULA and/or in another location where licensing information is to be presented to the end user.



                          v1.0
```

### AGPL-3.0 — Redis-Server (Container-Image)

Der Stack startet den Redis-Server aus dem offiziellen Image `redis:8-alpine`
(`docker-compose.yml`, Dienst `redis`). Redis ab Version 8 steht wahlweise unter
RSALv2, SSPLv1 oder **AGPLv3** (redis.io/legal/licenses); AdminHelper nutzt ihn
unter AGPLv3. Das Image wird nicht mitgeliefert, sondern beim Start aus der
Registry gezogen und unverändert betrieben. Auflage: Wer den Redis-Server selbst
ändert und über ein Netz anbietet, muss den geänderten Quelltext bereitstellen
(AGPLv3 §13). Die Python-Client-Bibliothek `redis` (Abschnitt 1, MIT) ist davon
getrennt.

---

## Reproduktion

Die Paket-Tabellen dieser Datei werden aus dem echten Dependency-Stand
generiert:

```sh
scripts/gen-third-party-licenses.sh   # -> ./third-party-inventory/
```

Das Skript legt je Komponente eine maschinenlesbare Datei ab
(`python-*.csv`, `go-*.csv`, `rust.json`, `js-*.json`) und benötigt beim
ersten Lauf Netzzugang (installiert `pip-licenses` / `go-licenses` /
`cargo-license` / `license-checker` bei Bedarf). Die Auflagen-Abschnitte oben
sind manuell kuratiert und bei größeren Dependency-Änderungen zu prüfen.
