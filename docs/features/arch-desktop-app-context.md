<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# arch-desktop-app-context — Desktop: Workspace und Keyring als expliziter `AppContext`

Roadmap R-0710. Stand des Codes: `main@91e4c38b3`; Rust-Pfade relativ zu `apps/desktop/src-tauri/src/`.

## Problem / Motivation
Zwei Dinge, an denen fast jeder Pfad des Desktop-Backends hängt, sind prozessweite Globals, die der Code sich selbst
holt, statt sie zu bekommen:

1. **Der Workspace.** `workspace::current()` (`workspace.rs:668`) liest ein `OnceLock` (`:650`), 24 Aufrufe in elf
   Modulen des Produktionscodes. Keine Signatur sagt, dass eine Funktion einen Workspace braucht.
2. **Der Keyring.** `keyring_store::{set,try_get,delete}` (`keyring_store.rs:44`, `:66`, `:86`) sprechen den OS-Speicher
   direkt an. Darauf sitzen drei prozessweite Caches: die gelesene Geräte-Identität (`enrollment.rs:245`), der
   HTTP-Client (`http_client.rs:21`) und die TOFU-Pins samt Sperren (`tofu.rs:151`, `:157`).

Tests ersetzen beides durch thread-lokale Nähte (`workspace::enter`, `keyring_store::memory`), und die reichen in den
Produktionscode hinein:
- `workspace::current`, `keyring_store::{set,try_get,delete}`, `enrollment::with_cell` (`:244`, `:255`) und
  `enrollment::off_worker` (`:703`) haben je einen eigenen Testpfad. Getestet wird also nicht der Code, der läuft;
  `off_worker` etwa fährt in Tests nie über den Blocking-Pool.
- Produktionscode richtet sich nach Test-Threads: `frpc::assign_ports` (`frpc.rs:1426`) liest den Workspace vor dem
  `spawn_blocking`, „the workspace of a test lives on its own thread“.
- Code in `spawn_blocking` oder auf einem zweiten Worker sieht im Test den Launcher und keinen Keyring; ein
  `multi_thread`-Test verliert den Guard still und prüft dann den falschen Fall. Deshalb gibt es Hilfen wie
  `tofu::seed_cached_pin` (`tofu.rs:587`).
- Tests teilen sich den Client-Cache und die Pins des Prozesses.

## Ziel
Ein Wert `AppContext` trägt, was zum Prozess eines Workspace gehört, wird einmal in `setup` gebaut, liegt als Managed
State und geht als `&AppContext` durch die Aufrufe. Danach gibt es im Rust-Backend weder `workspace::current` noch
freie Keyring-Funktionen noch einen Testpfad, der sie ersetzt; ein Test baut seinen Kontext selbst und gibt ihn mit,
auf welchem Thread der Code auch läuft.

**Nicht-Ziele:**
- Kein geändertes Verhalten: Fehlertexte, Dateien, Keyring-Schlüssel, IPC-Namen und -Argumente bleiben.
- Prozessweite Sperren, die keine Identität tragen, bleiben Statics (`storage::META_LOCK`, `SAVING_CONNECTIONS`,
  `password::INDEX_LOCK`, `enrollment::RENEWING`, `launcher::REGISTRY_GUARD`, `DELETING`, `sessions::FILE_LOCK`),
  ebenso `storage::SEEN_PREFS` (wird schon als Parameter gereicht) und `rdp_embedded::tofu::REPORTED`.
- Keine Dateien aufteilen (R-0729), kein Dependency-Injection-Gerüst, kein Trait für den Kontext.

## Entwurf
Neue Datei `context.rs`:

```rust
/// Billig zu klonen (ein Arc): ein Command gibt einen Klon an `spawn_blocking`.
#[derive(Clone)]
pub struct AppContext(Arc<Inner>);

struct Inner {
    held: Option<Held>,             // None im Launcher; hält die Sperre des Workspace
    base: PathBuf,                  // App-Datenverzeichnis
    local_base: PathBuf,            // unter Windows das nicht wandernde, sonst dasselbe
    secrets: Arc<dyn SecretStore>,
    identity: Mutex<IdentityCell>,  // bisher enrollment::with_cell
    clients: ClientCache,           // bisher http_client::CLIENT_CACHE
    pins: Arc<PinCache>,            // bisher tofu::cache() und identity_locks()
}
```

- `ctx.workspace() -> Result<&Workspace, AppError>` mit dem Fehler von heute („no workspace in this process
  (launcher)“): was am Workspace hängt, scheitert im Launcher weiter geschlossen.
- `keyring_store::SecretStore` ist ein Trait mit `set`, `try_get`, `delete`. In Produktion `OsKeyring` (heutige
  `os_*`-Funktionen, eine Verbindung je Aufruf), im Test `MemoryKeyring` (Einträge, Sperre, `DAMAGED`/`REFUSED`) und
  `NoKeyring` (kein Speicher, wie heute ohne Guard). `OsKeyring` nennt nur `main.rs`: kein Test erreicht den Speicher
  des Systems (R-0327), ein Quelltext-Test hält das fest.
- **Die drei Caches gehören in den Kontext, nicht nur Workspace und Keyring:** Identität, Client und Pins sind Abbilder
  des Keyrings. Blieben sie global, antwortete der Cache eines Kontexts für einen anderen.
- Der TOFU-Verifier läuft im Handshake auf einem Thread der Runtime. Er bekommt den Speicher und die Pins des Kontexts
  als `Arc` mit und braucht keinen Zugriff von außen.
- `storage`-Funktionen nehmen `&AppContext` statt `&AppHandle`; die doppelten `*_in(base)`-Fassungen, die es nur für
  Tests gibt, entfallen.
- `main.rs` baut den Kontext nach `workspace::startup` und vor dem ersten Task und dem Fenster (`app.manage`). Die
  Purge baut denselben Kontext und braucht keinen Managed State.

## Betroffene Komponenten & Dateien
`apps/desktop/src-tauri/src/`: neu `context.rs`; `main.rs`, `workspace.rs`, `keyring_store.rs`, `storage.rs`,
`commands.rs`, `diagnostics.rs`, `password.rs`, `connection/{mod,rdp}.rs`, `rdp_embedded/{mod,tofu}.rs`, `tofu.rs`,
`http_client.rs`, `enrollment.rs`, `auth.rs`, `session.rs`, `sync.rs`, `proxy.rs`, `notifications.rs`, `renewal.rs`,
`tunnel.rs`, `ansible.rs`, `frpc.rs`, `launcher.rs`.

## Datenmodell / API / Migrationen
Keine. Die Commands bekommen `State<'_, AppContext>` dazu; Tauri füllt den Parameter, die Webview sendet nichts anderes
(`ipc.inventory.test.ts` prüft die Argumente gegen die Signaturen).

## Externe Integrationen
Tauri Managed State: `app.manage` in `setup`, Zugriff in Commands über `State<'_, T>`
(https://v2.tauri.app/develop/state-management/). Ein Command auf einen nicht registrierten State scheitert zur
Laufzeit; das Fenster entsteht erst am Ende von `setup`, also nach `manage`.

## Trade-offs & Alternativen
| Weg | Urteil |
|---|---|
| **Expliziter Parameter `&AppContext`** (gewählt) | Jede Abhängigkeit steht in der Signatur, Tests sind auf jedem Thread gleich. Preis: rund 60 Signaturen und 290 Teststellen ändern sich einmal mechanisch. |
| `SessionState` trägt den Kontext | Weniger Parameter in der HTTP-Schicht, aber ein versteckter zweiter Weg zum Workspace; Identität und TOFU brauchen ihn auch ohne Sitzung. |
| `tokio::task_local` statt `thread_local` | Heilt nur async-Code, nicht `spawn_blocking` und nicht den Handshake; das Global bleibt. |
| Globals lassen, nur die Test-Nähte verbessern | Der Produktionscode behielte seine Testpfade. |

Übergang in fünf Tasks, jede für sich grün: Bis zur letzten bestehen `workspace::current` und die freien
Keyring-Funktionen weiter, `OsKeyring` und der Test-Speicher greifen solange auf dieselben Daten zu. So wandert Modul
für Modul, ohne dass ein Zwischenstand zwei Wahrheiten hat.

## Risiken & Rollback
- **Identität, Pins, mTLS** sind der heikle Teil: ein falsch verdrahteter Cache könnte einen Client ohne Zertifikat
  oder mit altem Pin liefern. Dagegen: Generationen und Invalidierung wandern unverändert, die vorhandenen Tests zu
  R-0644, R-2163, 5.1 und 3.60 bleiben mit ihren Assertions, `security` prüft T1, T3, T4 und T5.
- **Lock-Lebensdauer:** Die Sperre des Workspace lag in einem Static und liegt danach im Managed State. Der lebt bis zum
  Prozessende; die Purge hält ihren Kontext bis `exit`.
- **Windows-Code** (`start_mstsc`, `load_password_for_mstsc`, `open_rdp_windows`) baut lokal nicht; Beweis ist der
  CI-Job `rust-windows`.
- **Überlappung:** `feature/klein-nachlese-44` ändert Tests in `connection/rdp.rs`; nach dessen Merge wird `main`
  hineingemergt, falls es Konflikte gibt.
- Rollback: Revert des Merge-Commits; keine Daten betroffen.

## Doku-Impact
`docs/developer/desktop.html` und `docs/en/developer/desktop.html`: `context.rs` im Architektur-Baum und ein Absatz,
wie ein Command an Workspace und Keyring kommt. Kein CHANGELOG-Eintrag (nichts Sichtbares).

## Offene Fragen
Keine: kein sichtbares Verhalten, kein API-Vertrag, keine Migration.
