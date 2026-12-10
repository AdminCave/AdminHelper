<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-tests-desktop-9 — Testcode-Audit Desktop-Backend, Teil 9 (R-2262, R-2263, R-2342)

Quelle: Testcode-Audit 2026-12-09, Zuschnitt `desktop-rs` (`.ah-out/audit/tests/`, lokal). Nur Rust-Testcode unter
`apps/desktop/src-tauri/src/`; kein Produktcode, keine API, keine Migration.

## Problem
- **R-2262 (TRS-02):** `redeem` (die HTTP-Stufe des Enrollments) hat keinen Test gegen einen Stub-Server; der einzige
  Aufruf von `enroll_with_token` endet vor dem HTTP-Schritt.
- **R-2263 (TRS-04):** `password_never_in_argv` ist tautologisch (`build_rdp_args` bekommt gar kein Passwort); die
  Argumente von `check_rdp_auth` samt stdin prüft kein Test.
- **R-2342 (TRS-06):** Die Host-Sperrliste ist mit fünf von vielen Zeichen belegt, ein Wert in Klammern
  (`[-oProxyCommand=…]`) und die `@`-Regel von `validate_proxy_path` sind nicht festgeschrieben. Der UNC-Fall von
  `keyPath` ist seit R-1969 abgedeckt (`a_key_path_is_a_local_file`).

## Ziel & Nicht-Ziele
Ziel: jede Zeile hat einen Test, der an der benannten Eigenschaft rot wird (Gegenprobe je Task). Nicht-Ziele:
Produktcode ändern.

## Zugeschnitten und zurückgestellt
- R-2240: Windows-Credential-Manager, nur auf Windows beweisbar.
- R-2264: `write_rdp_file` ist `cfg(windows)`.
- R-2343: `write_browser_p12` hat inzwischen einen Test; der Rest braucht AppHandle-Aufrufer bzw. eine Produktfrage.
- R-2344, R-2345: Produktfragen (Löschen vorhandener Workspaces; Verhalten bei „remove gelingt, rename scheitert“).

## Betroffene Komponenten & Dateien
Komponente `desktop-rs`: `validation.rs` (T1), `connection/rdp.rs` (T2), `enrollment.rs` (T3).

## Trade-offs
- T3: `redeem` nimmt den Endpunkt selbst, daher genügt der vorhandene Loopback-Helfer `answer_once`;
  `enroll_with_token` ist an Port 8444 gebunden und bliebe ohne Produktänderung unerreichbar.
- T2: `spawn_rdp_with_password` braucht ein Tauri-`AppHandle` und bleibt ungetestet; `check_rdp_auth` trägt dieselbe
  Passwort-über-stdin-Eigenschaft und läuft gegen ein Skript als xfreerdp.

## Risiken & Rollback
Nur Testcode; Rollback ist `git revert` der Task-Commits.

## Doku-Impact
Keiner (nur Tests).

## Offene Fragen
Keine.
