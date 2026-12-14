<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# klein-tests-monitoring-8 — Katalog-Testhelfer teilen — Task-Ledger
Status: erledigt · Branch: feature/klein-tests-monitoring-8 · Review: pro Task
Spec: docs/features/klein-tests-monitoring-8.md (Roadmap R-2397)
Heavy: none — nur pytest-Testcode unter apps/monitoring/tests, hermetisch
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — R-2397 — Gemeinsames Modul _catalog_helpers mit block, unit, bind  [x]
Komponente: monitoring · Dateien: apps/monitoring/tests/_catalog_helpers.py, apps/monitoring/tests/test_catalog_helpers.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @bdd095b46 2026-12-14T13:33:09+01:00
Review: approve (.ah-out/review/klein-tests-monitoring-8/T1.verdict.json)
Beweis: Testcode-Audit 2026-12-09 TMB-18 · test_catalog_zammad.py:28-111 (Muster) · Dedup-Key: ref:monitoring:test_catalog_zammad.py:testaudit-2026-12-09-tmb-18
Änderung: Neues Modul mit `block(containers=(), units=())`, `unit(name, state="active")` und `bind(module, found, block, key)`, Körper wortgleich zu den Kopien (`T0` wie dort); SPDX-Header; ein Test prüft die Form von `block`/`unit` und dass `bind` an einer echten Katalog-Instanz (zammad) je Check den Zielnamen oder den Grund liefert. Gegenprobe: `block` ohne `partial` bzw. `bind` mit falschem Zielfeld macht den Test rot.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_catalog_helpers.py
Doku: keine (nur Tests)

### T2 — R-2397 — _unit aus dem gemeinsamen Modul (19 Dateien)  [x]
Komponente: monitoring · Dateien: apps/monitoring/tests/test_catalog_backup.py, apps/monitoring/tests/test_catalog_collabora.py, apps/monitoring/tests/test_catalog_db.py, apps/monitoring/tests/test_catalog_gitea.py, apps/monitoring/tests/test_catalog_gitlab.py, apps/monitoring/tests/test_catalog_jitsi.py, apps/monitoring/tests/test_catalog_keycloak.py, apps/monitoring/tests/test_catalog_mattermost.py, apps/monitoring/tests/test_catalog_nextcloud.py, apps/monitoring/tests/test_catalog_odoo.py, apps/monitoring/tests/test_catalog_onlyoffice.py, apps/monitoring/tests/test_catalog_openldap.py, apps/monitoring/tests/test_catalog_rocketchat.py, apps/monitoring/tests/test_catalog_synapse.py, apps/monitoring/tests/test_catalog_unifi.py, apps/monitoring/tests/test_catalog_vaultwarden.py, apps/monitoring/tests/test_catalog_wordpress.py, apps/monitoring/tests/test_catalog_zammad.py, apps/monitoring/tests/test_discovery_match.py
Evidenz: run.sh[quick] monitoring: 4 passed, 0 failed, 14 skipped @3530c2e5b 2026-12-14T13:43:09+01:00
Review: approve (.ah-out/review/klein-tests-monitoring-8/T2.verdict.json)
Änderung: Die wortgleiche `_unit`-Kopie wird gelöscht, die Datei importiert `unit as _unit` aus `._catalog_helpers`; sonst nichts. Mehr als acht Dateien, weil derselbe mechanische Schnitt; ein Verify. Gegenprobe: `unit` in `_catalog_helpers` mutieren (`sub`), die Gruppe wird rot, zurück.
Verify: bash scripts/dev/verify.sh monitoring --strict --  tests/test_catalog_backup.py tests/test_catalog_collabora.py tests/test_catalog_db.py tests/test_catalog_gitea.py tests/test_catalog_gitlab.py tests/test_catalog_jitsi.py tests/test_catalog_keycloak.py tests/test_catalog_mattermost.py tests/test_catalog_nextcloud.py tests/test_catalog_odoo.py tests/test_catalog_onlyoffice.py tests/test_catalog_openldap.py tests/test_catalog_rocketchat.py tests/test_catalog_synapse.py tests/test_catalog_unifi.py tests/test_catalog_vaultwarden.py tests/test_catalog_wordpress.py tests/test_catalog_zammad.py tests/test_discovery_match.py
Doku: keine (nur Tests)
Abhängt von: T1

### T3 — R-2397 — _block aus dem gemeinsamen Modul (16 + 7 Dateien)  [x]
Komponente: monitoring · Dateien: apps/monitoring/tests/test_catalog_collabora.py, apps/monitoring/tests/test_catalog_db.py, apps/monitoring/tests/test_catalog_gitea.py, apps/monitoring/tests/test_catalog_gitlab.py, apps/monitoring/tests/test_catalog_jitsi.py, apps/monitoring/tests/test_catalog_keycloak.py, apps/monitoring/tests/test_catalog_mattermost.py, apps/monitoring/tests/test_catalog_nextcloud.py, apps/monitoring/tests/test_catalog_odoo.py, apps/monitoring/tests/test_catalog_onlyoffice.py, apps/monitoring/tests/test_catalog_openldap.py, apps/monitoring/tests/test_catalog_rocketchat.py, apps/monitoring/tests/test_catalog_synapse.py, apps/monitoring/tests/test_catalog_vaultwarden.py, apps/monitoring/tests/test_catalog_wordpress.py, apps/monitoring/tests/test_catalog_zammad.py, apps/monitoring/tests/test_catalog_bitwarden.py, apps/monitoring/tests/test_catalog_bookstack.py, apps/monitoring/tests/test_catalog_frigate.py, apps/monitoring/tests/test_catalog_home_assistant.py, apps/monitoring/tests/test_catalog_moodle.py, apps/monitoring/tests/test_catalog_uptime_kuma.py, apps/monitoring/tests/test_catalog_wikijs.py
Evidenz: run.sh[quick] monitoring: 4 passed, 0 failed, 14 skipped @c9390bd9f 2026-12-14T13:51:59+01:00
Review: approve (.ah-out/review/klein-tests-monitoring-8/T3.verdict.json)
Änderung: Die beiden wortgleichen `_block`-Gruppen (mit und ohne `units`) werden durch `block as _block` ersetzt; die Gruppe ohne `units` ruft es wie bisher ohne. Die drei übrigen Fassungen (`opnsense`/`storage`/`linux_extras`, `bigbluebutton`/`threecx`, Einzelfälle) bleiben. Gegenprobe: ein Feld in `block` ändern, beide Gruppen werden rot, zurück.
Verify: bash scripts/dev/verify.sh monitoring --strict --  tests/test_catalog_collabora.py tests/test_catalog_db.py tests/test_catalog_gitea.py tests/test_catalog_gitlab.py tests/test_catalog_jitsi.py tests/test_catalog_keycloak.py tests/test_catalog_mattermost.py tests/test_catalog_nextcloud.py tests/test_catalog_odoo.py tests/test_catalog_onlyoffice.py tests/test_catalog_openldap.py tests/test_catalog_rocketchat.py tests/test_catalog_synapse.py tests/test_catalog_vaultwarden.py tests/test_catalog_wordpress.py tests/test_catalog_zammad.py  tests/test_catalog_bitwarden.py tests/test_catalog_bookstack.py tests/test_catalog_frigate.py tests/test_catalog_home_assistant.py tests/test_catalog_moodle.py tests/test_catalog_uptime_kuma.py tests/test_catalog_wikijs.py
Doku: keine (nur Tests)
Abhängt von: T1

### T4 — R-2397 — _bind aus dem gemeinsamen Modul (19 Dateien)  [x]
Komponente: monitoring · Dateien: apps/monitoring/tests/test_catalog_bitwarden.py, apps/monitoring/tests/test_catalog_bookstack.py, apps/monitoring/tests/test_catalog_collabora.py, apps/monitoring/tests/test_catalog_gitea.py, apps/monitoring/tests/test_catalog_gitlab.py, apps/monitoring/tests/test_catalog_home_assistant.py, apps/monitoring/tests/test_catalog_keycloak.py, apps/monitoring/tests/test_catalog_mattermost.py, apps/monitoring/tests/test_catalog_nextcloud.py, apps/monitoring/tests/test_catalog_odoo.py, apps/monitoring/tests/test_catalog_onlyoffice.py, apps/monitoring/tests/test_catalog_openldap.py, apps/monitoring/tests/test_catalog_rocketchat.py, apps/monitoring/tests/test_catalog_synapse.py, apps/monitoring/tests/test_catalog_uptime_kuma.py, apps/monitoring/tests/test_catalog_vaultwarden.py, apps/monitoring/tests/test_catalog_wikijs.py, apps/monitoring/tests/test_catalog_wordpress.py, apps/monitoring/tests/test_catalog_zammad.py
Evidenz: run.sh[quick] monitoring: 4 passed, 0 failed, 14 skipped @0247e9f38 2026-12-14T14:00:42+01:00
Review: approve (.ah-out/review/klein-tests-monitoring-8/T4.verdict.json)
Änderung: Die wortgleiche `_bind(block, key)`-Kopie wird durch `_bind = partial(bind, MODULE, _found)` ersetzt. `test_catalog_nextcloud.py` trägt denselben Körper mit einem Docstring und fährt mit (der Docstring entfällt). Die vier abweichenden Fassungen (`nextcloud_aio`, `adminhelper`, `db`, `jitsi`) bleiben, weil Rückgabewert oder Signatur anders sind. Gegenprobe: `bind` im Modul auf das falsche Zielfeld mutieren, die Gruppe wird rot, zurück.
Verify: bash scripts/dev/verify.sh monitoring --strict --  tests/test_catalog_bitwarden.py tests/test_catalog_bookstack.py tests/test_catalog_collabora.py tests/test_catalog_gitea.py tests/test_catalog_gitlab.py tests/test_catalog_home_assistant.py tests/test_catalog_keycloak.py tests/test_catalog_mattermost.py tests/test_catalog_nextcloud.py tests/test_catalog_odoo.py tests/test_catalog_onlyoffice.py tests/test_catalog_openldap.py tests/test_catalog_rocketchat.py tests/test_catalog_synapse.py tests/test_catalog_uptime_kuma.py tests/test_catalog_vaultwarden.py tests/test_catalog_wikijs.py tests/test_catalog_wordpress.py tests/test_catalog_zammad.py
Doku: keine (nur Tests)
Abhängt von: T1

## Entscheidungen
- Nur die wortgleichen Gruppen wandern ins Modul; `_status`, `_found`, `_container` und die abweichenden Fassungen bleiben „bei Gelegenheit“ (Session, 2026-12-14).
