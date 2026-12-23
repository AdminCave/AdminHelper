# kern-desktop-15: Desktop-Dateien über Versionen hinweg, Identität fail-closed

Roadmap: R-2046 (BUG), R-2163 (REF). Kevin 2026-12-23: Empfehlungen angenommen.

## Problem

**R-2046.** Der Desktop liest `prefs.json`, `workspace.json` und `connections.local.json` streng
(`storage.rs` `read_json_or_default`, Enums in `models.rs`). Eine Datei, die eine neuere Version
geschrieben hat, scheitert nach einem Downgrade an einem unbekannten Enum-Wert ganz. Beim nächsten
Speichern entsteht sie aus den Structs neu, und Felder, die diese Version nicht kennt, gehen verloren.
Die Dateien tragen keine Schemaversion.

**R-2163.** Scheitert das Lesen der Geräte-Identität im Keyring, gibt `held_identity_with`
(`enrollment.rs`) nur `None` zurück. `is_enrolled()` meldet dann `false`, und `http_client`
baut einen Client ohne Client-Zertifikat und ohne CA-Pin. Der Nutzer sieht danach den
Zertifikatsfehler des Gateways statt der eigentlichen Ursache.

## Ziel

- Beim Schreiben bleibt erhalten, was diese Version nicht geändert hat: unbekannte Felder (auch
  verschachtelte) und Werte, die sie beim Lesen nicht verstand. Für die Verbindungen gilt das je
  Eintrag, zugeordnet über `id`. Ein Eintrag, den diese Version gar nicht lesen kann, wird
  unverändert zurückgeschrieben und in der Liste nicht gezeigt.
- Ein unbekannter Enum-Wert in `prefs.json` macht die Datei nicht mehr unlesbar: Das Feld gilt
  als Default, und sein Originalwert bleibt in der Datei, solange der Nutzer das Feld nicht ändert.
- `prefs.json` und `workspace.json` tragen `schemaVersion` (heute 1). Hat eine neuere Version
  eine höhere Zahl geschrieben, bleibt diese Zahl stehen.
- Lässt sich die Identität im Keyring nicht lesen, endet jeder Aufruf, der sie braucht, mit einer
  klaren Fehlermeldung. Es wird nicht still ohne sie gesendet.

## Nicht-Ziele

- Keine Schemaversion in den Verbindungsdateien. Sie sind JSON-Arrays, und ein Hüllobjekt
  könnte 0.48.x nicht mehr lesen. Erhalten bleiben trotzdem unbekannte Felder je Eintrag.
- Kein Migrationsrahmen: Die Version ist zunächst nur Kennzeichnung.
- Registry (`workspaces.json`), `sessions.json` und die Port-Registry bleiben unverändert.
- `Meta.kind` (Workspace-Art) bleibt streng: Eine unbekannte Art kann diese Version nicht bedienen.

## Betroffene Komponenten & Dateien

- `apps/desktop/src-tauri/src/storage.rs`:
  - ein neuer Schreibweg, der übernimmt, was diese Version nicht geändert hat
  - `save_settings_in` für `prefs.json`
  - `save_connections_in`, `load_connections_in` und `set_aside_if_unreadable` für die Verbindungen
  - nachsichtige Enum-Felder in `Prefs`
- `apps/desktop/src-tauri/src/workspace.rs`: `Meta::store` über den neuen Schreibweg
- `apps/desktop/src-tauri/src/enrollment.rs`: `held_identity` gibt den Lesefehler weiter;
  neues `enrolled_state()`
- `apps/desktop/src-tauri/src/http_client.rs`: die mTLS-Wahl nutzt `enrolled_state()?`
- Doku: `docs/developer/desktop.html` und `docs/en/developer/desktop.html`, Abschnitt Dateien;
  dazu `changelog.d/kern-desktop-15.md`

## Datenmodell / API / Migrationen

Die Dateiformate bekommen eine zusätzliche Eigenschaft `schemaVersion` in den Objektdateien.
Ältere Versionen ignorieren sie, denn kein Typ trägt `deny_unknown_fields`. Weder Tauri-IPC
noch Server-API ändern sich.

## Lösung (Kern)

Speichern als Drei-Wege-Vergleich:

- `old`: der JSON-Wert der Datei auf der Platte
- `rt`: `old`, gelesen in den Typ und wieder serialisiert
- `new`: der Wert, den diese Version schreiben will

Für jeden Schlüssel gilt:
- Hat diese Version den Wert nicht geändert (`new == rt`), wird `old` geschrieben.
- Sind `old`, `rt` und `new` an einer Stelle alle Objekte, wird rekursiv weiterverglichen.
- Hat diese Version einen Schlüssel entfernt (`rt` hat ihn, `new` nicht), bleibt er weg.

Damit gilt dieselbe Regel für unbekannte Felder und für nachsichtig gelesene Enum-Werte, ohne
Feldlisten. Arrays von Verbindungen werden je `id` gepaart.

## Trade-offs

- **Gewählt: Vergleich auf Speicherebene.** Die Alternative wäre ein `#[serde(flatten)] extra`
  in jedem Struct. Dagegen spricht:
  - `Connection` geht über die Brücke zum Webview (`types.parity.test.ts`).
  - `Meta` wird an rund 50 Stellen literal gebaut.
  - Für nachsichtig gelesene Enums hilft `extra` nicht.
- **Fail-closed (R-2163):** Fehlt der Secret Service, scheitert jeder Server-Aufruf eines
  registrierten Geräts mit klarer Meldung. Bisher kam derselbe Aufruf nur bis zum
  Zertifikatsfehler des Gateways. Ein Gerät ohne Identität ist nicht betroffen: Dort liefert
  der Keyring `None`, keinen Fehler.

## Risiken & Rollback

Ein Fehler im Vergleich könnte Werte zurückholen, die der Nutzer gelöscht hat. Dagegen stehen
Tests für Löschen, Ändern, ein unbekanntes Feld, einen unbekannten Enum-Wert und einen
unlesbaren Eintrag. Rollback heißt die Commits zurücknehmen. Die zusätzliche `schemaVersion`
stört ältere Versionen nicht.

## Doku-Impact

Entwicklerseite Desktop (DE und EN), Abschnitt Dateien: Schemaversion, die Erhalt-Regel und
die nicht gezeigten Einträge. Changelog-Fragment (Fixed).

## Offene Fragen

Keine. Beide Richtungen hat Kevin am 2026-12-23 angenommen.
