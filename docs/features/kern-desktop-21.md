<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# kern-desktop-21 — Desktop: Zurücksetzen am Login-Bildschirm bei beschädigter Geräte-Identität

Roadmap R-2636.

## Problem
Ist ein Eintrag der Geräte-Identität im Schlüsselspeicher beschädigt, scheitert die Anmeldung mit `ERR_KEYRING`. Der
Login-Bildschirm zeigt nur den Text; das Zurücksetzen gibt es erst in den Einstellungen nach der Anmeldung. Ist der
CA-Eintrag beschädigt, scheitert auch die Registrierung mit Token.

## Ziel
Der Login-Bildschirm bietet in diesem Fall in beiden Formularen das vorhandene Zurücksetzen mit Rückfrage an. Bei einem
gesperrten Schlüsselspeicher (`ERR_KEYRING`) nicht: Dort hilft Entsperren, und ein Zurücksetzen verlöre die Identität.

## Komponenten und Vertrag
`apps/desktop/src-tauri/src/error.rs`: `AppError::KeyringDamaged` bekommt den eigenen Code `ERR_KEYRING_DAMAGED`, den nur der
Client vergibt (`CLIENT_CODES`). `apps/desktop/ui/src/components/Login.svelte`, `lib/i18n/dictionaries.ts`.

## Risiken und Rollback
Kein Datenpfad außer dem vorhandenen Zurücksetzen. Rollback: Revert der Commits.

## Doku-Impact
`docs/admin/troubleshooting.html`, `docs/developer/desktop.html`, je DE und EN; CHANGELOG-Fragment.

## Offene Fragen
Keine.
