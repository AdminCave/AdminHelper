<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-agent-29 — Agent: Paket securefs, ein atomarer Schreibweg

Zug aus R-0704 (REF).

## Problem / Motivation

Das Paket `apps/agent/internal/config` trägt neben KV-Parser, typisierten Configs, URL-Prüfung und Pfaden die
NT-API-ACL-Engine (`securedir_windows.go`, 878 Zeilen). Das Eigentümer-Prädikat steht zweimal:
`config.trustedOwner` (`internal/config/securedir.go:21`) und `enroll.lockOwnerAllowed`
(`internal/enroll/lock.go:105`) prüfen dieselben zwei SIDs.

Dateien schreibt der Agent auf vier Wegen:
- `config.WriteFile` (`internal/config/config.go:85`) schreibt in place mit `os.WriteFile`, ohne fsync. So schreibt
  er auch Dateien mit Geheimnissen (`adminhelper.conf`, `monitor.conf`, Plan, Report-State). Ein Abbruch zwischen
  Truncate und Write lässt eine leere oder halbe Datei zurück.
- `applyConfig` (`internal/frpc/sync.go:303`) und das Leeren der Tunnel (`sync.go:550`) schreiben über einen festen
  Namen `frpc.toml.tmp` und benennen dann um, ohne fsync.
- `credentials.write` (`internal/credentials/store.go:191`) schreibt richtig: CreateTemp, fsync, Eigentümer, und
  `replace` (`store_windows.go:149`) wiederholt unter Windows bei Sharing-Fehlern.
- `enroll.writeTemp` (`internal/enroll/enroll.go:375`) legt die Identität ab: drei Dateien gestaged, gemeinsam
  aktiviert.

## Ziel & Nicht-Ziele

Ziel:
- Ein neues Paket `internal/securefs` nimmt die ACL-Engine aus `config` auf: `EnsureSecureDir`,
  `OwnByAdministrators`, `WriteFileOwnedByAdministrators` und ein exportiertes `TrustedOwner`, das beide Prädikate
  ersetzt.
- `securefs.WriteFileAtomic(path, data, perm)` ist der eine Schreibweg für eine einzelne Datei:
  1. eine eigene Temp-Datei im Zielordner anlegen,
  2. schreiben, fsync, chmod,
  3. den Administratoren zuweisen,
  4. ersetzen; unter Windows mit dem Retry aus `credentials.replace`.

  `config.WriteFile` delegiert dorthin, damit alle heutigen Aufrufer atomar schreiben. `applyConfig`, das Leeren der
  Tunnel und `credentials.write` verlieren ihren eigenen Temp-Weg.

Nicht-Ziele:
- `enroll.writeTemp`/`stageIdentity` bleiben, wie sie sind: sie stagen drei Dateien und aktivieren sie gemeinsam.
  Das ist eine andere Semantik als eine einzelne Datei.
- Kein eigenes Unterpaket `winacl`. Die Engine liegt plattformgetrennt in `securefs` (`*_windows.go`). Ein zweites
  Paket brächte nur einen Import mehr (YAGNI).
- `EnsureDataDir` und `EnsureLogDir` bleiben in `config`, weil sie die Pfad-Politik kennen (`MonitorDir`, `LogDir`).
  Sie rufen `securefs.EnsureSecureDir` auf. So entsteht kein Import-Zyklus, und ihre Aufrufer bleiben unverändert.
- Weder ein Dateiformat noch ein Pfad noch ein Wire-Format ändert sich.

## Betroffene Komponenten & Dateien

Nur `apps/agent`.
- `internal/config/securedir*.go` → `internal/securefs/` (verschoben mit `git mv`, Paketname, Exporte).
- Aufrufer von `EnsureSecureDir`, `OwnByAdministrators` und `WriteFileOwnedByAdministrators`:
  `internal/service/service_windows.go`, `internal/selfupdate/apply_windows.go`, `internal/enroll/enroll.go`,
  `internal/credentials/store.go`.
- `internal/enroll/lock.go`, `lock_windows.go`, `lock_test.go` nutzen `securefs.TrustedOwner`.
- `internal/config/config.go` (WriteFile), `internal/frpc/sync.go`, `internal/credentials/store*.go`;
  Tests `internal/securefs/*_test.go`, `internal/frpc/apply_test.go`, `internal/credentials/store_windows_test.go`.

## Datenmodell / API / Migrationen

Keine. Das Paket ist intern im Agent; Server, Web und Desktop sehen nichts.

## Externe Integrationen

Keine. Zu Windows-`MoveFileEx` und POSIX-Rename steht die Begründung schon in `credentials.replace` (os.Root.Rename,
`FILE_RENAME_POSIX_SEMANTICS`); sie wandert mit.

## Trade-offs & Alternativen

- **`config.WriteFile` behalten und delegieren** oder alle 20 Aufrufer auf `securefs` umstellen: Delegieren ist der
  kleinere Diff, und `config.WriteKeyValue` bleibt, wo es ist. Empfehlung: delegieren.
- **Atomar auch für Hash- und Marker-Dateien** (`.config-hash`, `checked-by`): Ein halber Hash löst nur einen
  zusätzlichen Sync aus. Ein Weg für alle Dateien ist trotzdem einfacher als zwei. Empfehlung: alle über
  `WriteFileAtomic`.
- **Unter Linux den Ordner fsyncen** (wie `enroll.syncDir`): Erst das macht die Umbenennung dauerhaft. Ein Aufruf
  mehr je Schreibvorgang ist billig. Empfehlung: ja, mit Fehlertoleranz wie `syncDir`.

## Risiken & Rollback

- **Unter Windows ersetzen statt überschreiben:**
  - Hält ein anderer Prozess die Zieldatei ohne Delete-Share offen (Scanner, Indexer), scheitert die Umbenennung.
  - `os.WriteFile` hat in diesem Fall noch geschrieben.
  - Der Retry aus `credentials.replace` (2 s) deckt das ab, so wie für die Credentials seit R-1823.
  - Belegt wird das über die Windows-Jobs der PR-CI (`agent-windows`).
- **Temp-Reste nach einem Absturz:** `.<name>.*.tmp` bleibt im Datenordner liegen. Er gehört dem Agent, und
  `EnsureSecureDir` lässt ihn stehen. Die Reste wachsen nur bei einem Absturz genau zwischen Create und Rename.
  Akzeptiert, wie bei `credentials`.
- **Rollback:** Jede Task ist ein Commit; `git revert`.

## Doku-Impact

`docs/developer/agent.html` (DE+EN, Abschnitt zu den geschützten Verzeichnissen) nennt `config.EnsureSecureDir` und
`config.WriteFile`. Das wird auf `securefs` und den atomaren Schreibweg umgestellt. Ein Changelog-Fragment unter
`### Changed`: Konfigurations- und Statusdateien des Agents werden atomar geschrieben.

## Offene Fragen

Keine. Kevin hat die Zeile am 2026-11-28 angenommen; der Vorschlag der Zeile ist der Plan.
