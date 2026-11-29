<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-ruff-1 — ruff: die Standardregeln seit 0.16 übernehmen — Task-Ledger
Status: aktiv · Branch: feature/kern-ruff-1 · Review: pro Task
Spec: docs/features/kern-ruff-1.md (Roadmap R-1189)
Heavy: linux-full — Server, Monitoring und CA-Issuer geändert (Sammellauf)
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

## Entscheidungen
- Kevin 2026-11-09: R-1189 nach 0.47.0 als eigener Zug; 2026-11-26: eigener Zug kern-ruff-1.
- Regelbewertung in der Spec (Abschnitt „Bewertung je Regel“): Standard plus `ignore` für UP031, PLW1510, BLE001,
  ISC004, RUF012; B008 mit `extend-immutable-calls` für das FastAPI-Muster.
- Kevin 2026-11-29: Harness-Pfade scripts/dev und scripts/vm bereinigen (T4), keine per-file-ignores.
- TRY004 kommt in die `ignore`-Liste: Pydantic-Validatoren müssen `ValueError` werfen, ein `TypeError` würde zum 500 statt zum 422.

### T1 — R-1189: apps/server und apps/pycommon unter dem Zielsatz  [x]
Komponente: server · Dateien: apps/pycommon/ah_common/mail_template.py, apps/pycommon/ah_common/time.py, apps/server/alembic/versions/0494a8f377ef_rename_frp_provision_tokens_to_.py, apps/server/alembic/versions/1d8276d3aa26_initial_schema.py, apps/server/alembic/versions/3f9c2a7e5b1d_add_certificate_register.py, apps/server/alembic/versions/6a4e9feea1c5_server_os_type_platform.py, apps/server/alembic/versions/8bdf9641a51f_fill_empty_stcp_secrets.py, apps/server/alembic/versions/9aa48c0eaecb_add_enrollment_tokens_revoked_identities.py, apps/server/alembic/versions/a258973bb7fd_add_fk_indexes.py, apps/server/alembic/versions/a4b6c8d0e2f4_notification_quiet_escalation_digest.py, apps/server/alembic/versions/a7c3e9d1f5b2_add_connection_options.py, apps/server/alembic/versions/a7c3efba142a_add_notification_tables.py, apps/server/alembic/versions/a7c9e1b3d5f2_outbox_text.py, apps/server/alembic/versions/b1c3d5e7f9a1_server_hostname_follows_name.py, apps/server/alembic/versions/b4d6f8a0c2e1_add_infra_certificates.py, apps/server/alembic/versions/b7c9d1e3f5a7_server_frp_key_generation.py, apps/server/alembic/versions/c1a7e3f5b9d2_notification_categories.py, apps/server/alembic/versions/c2d4e6f8a0b2_connection_derived_names.py, apps/server/alembic/versions/c3a7e1f50b2d_add_server_id_to_api_keys.py, apps/server/alembic/versions/c3e5a7b9d1f2_expire_stale_outbox.py, apps/server/alembic/versions/c4d8e2f1a6b9_utc_naive_timestamp_defaults.py, apps/server/alembic/versions/c4e8a1f2b3d5_notify_channel_config.py, apps/server/alembic/versions/c8e2f4a6b0d1_add_connection_sessions.py, apps/server/alembic/versions/d3b5f7a9c1e4_notification_incidents.py, apps/server/alembic/versions/d3e5f7a9b1c3_tunnel_derived_names.py, apps/server/alembic/versions/d5b9f2c84e10_add_tokens_valid_after_to_users.py, apps/server/alembic/versions/d7b2e4c6a8f0_notify_mail_template.py, apps/server/alembic/versions/e5f7a1b3c9d0_drop_connections_scaling_mode.py, apps/server/alembic/versions/e7b3c1a9d2f4_add_audit_log.py, apps/server/alembic/versions/f1a2b3c4d5e6_uniq_frp_tunnel_visitor_port.py, apps/server/alembic/versions/f3a5c7e9b1d2_notification_settings.py, apps/server/app/core/auth.py, apps/server/app/core/events.py, apps/server/app/model_registry.py, apps/server/app/modules/ansible/schemas.py, apps/server/app/modules/api_keys/schemas.py, apps/server/app/modules/audit/schemas.py, apps/server/app/modules/audit/service.py, apps/server/app/modules/connections/models.py, apps/server/app/modules/connections/router.py, apps/server/app/modules/connections/schemas.py, apps/server/app/modules/connections/storage.py, apps/server/app/modules/enrollment/models.py, apps/server/app/modules/enrollment/schemas.py, apps/server/app/modules/frp/proxy_status.py, apps/server/app/modules/frp/schemas.py, apps/server/app/modules/frp/supervisor_status.py, apps/server/app/modules/frp/supervisor_watch.py, apps/server/app/modules/frp/tunnel_router.py, apps/server/app/modules/hooks/router.py, apps/server/app/modules/hooks/scheduler.py, apps/server/app/modules/hooks/schemas.py, apps/server/app/modules/hooks/script_runner.py, apps/server/app/modules/notifications/admin_router.py, apps/server/app/modules/notifications/incidents.py, apps/server/app/modules/notifications/outbox.py, apps/server/app/modules/notifications/quiet.py, apps/server/app/modules/notifications/router.py, apps/server/app/modules/notifications/schemas.py, apps/server/app/modules/notifications/sender.py, apps/server/app/modules/notifications/service.py, apps/server/app/modules/notifications/stream.py, apps/server/app/modules/notifications/stream_hub.py, apps/server/app/modules/provisioning/helpers.py, apps/server/app/modules/provisioning/models.py, apps/server/app/modules/provisioning/schemas.py, apps/server/app/modules/servers/schemas.py, apps/server/app/modules/users/schemas.py, apps/server/tests/shard_weights.py, apps/server/tests/test_audit.py, apps/server/tests/test_audit_api.py, apps/server/tests/test_auth.py, apps/server/tests/test_auth_token_lifecycle.py, apps/server/tests/test_blacklist_cleanup.py, apps/server/tests/test_bootstrap.py, apps/server/tests/test_cert_user_binding.py, apps/server/tests/test_cli.py, apps/server/tests/test_compose_frps.py, apps/server/tests/test_config_generator.py, apps/server/tests/test_core_time.py, apps/server/tests/test_db_session_utc.py, apps/server/tests/test_device_api.py, apps/server/tests/test_email_sender.py, apps/server/tests/test_enrollment_cleanup.py, apps/server/tests/test_event_whitelist.py, apps/server/tests/test_events_after_commit.py, apps/server/tests/test_frp_extra_config.py, apps/server/tests/test_frp_input_hardening.py, apps/server/tests/test_frp_policy.py, apps/server/tests/test_frp_provision_sync.py, apps/server/tests/test_frp_proxy_key.py, apps/server/tests/test_frp_status.py, apps/server/tests/test_frp_supervisor_status.py, apps/server/tests/test_frp_supervisor_watch.py, apps/server/tests/test_frp_toml_roundtrip.py, apps/server/tests/test_frp_tunnel_access.py, apps/server/tests/test_frp_tunnels.py, apps/server/tests/test_frps_policy_image.py, apps/server/tests/test_frps_policy_live.py, apps/server/tests/test_frps_supervisor.py, apps/server/tests/test_frps_supervisor_policy.py, apps/server/tests/test_gateway_container.py, apps/server/tests/test_hooks.py, apps/server/tests/test_identity_header_contract.py, apps/server/tests/test_identity_revocation.py, apps/server/tests/test_identity_source.py, apps/server/tests/test_images_exec_only.py, apps/server/tests/test_log_hygiene.py, apps/server/tests/test_log_request_path.py, apps/server/tests/test_monitoring_proxy_lifespan.py, apps/server/tests/test_naive_utc_writes.py, apps/server/tests/test_notification_bridge.py, apps/server/tests/test_notification_channels.py, apps/server/tests/test_notification_digest.py, apps/server/tests/test_notification_escalation.py, apps/server/tests/test_notification_incident_api.py, apps/server/tests/test_notification_incident_locks.py, apps/server/tests/test_notification_incident_migration.py, apps/server/tests/test_notification_incidents.py, apps/server/tests/test_notification_quiet.py, apps/server/tests/test_notifications.py, apps/server/tests/test_notify_mail_template.py, apps/server/tests/test_outbox.py, apps/server/tests/test_outbox_expiry_migration.py, apps/server/tests/test_provision_cleanup.py, apps/server/tests/test_provisioning.py, apps/server/tests/test_rate_limit.py, apps/server/tests/test_release_images.py, apps/server/tests/test_response_shapes.py, apps/server/tests/test_scheduler_cron.py, apps/server/tests/test_scheduler_schema_gate.py, apps/server/tests/test_scheduler_timezone.py, apps/server/tests/test_secret_key_file.py, apps/server/tests/test_server_docs.py, apps/server/tests/test_ssrf_pin.py, apps/server/tests/test_stream_reconnect.py, apps/server/tests/test_time_utc.py, apps/server/tests/test_token_uid.py, apps/server/tests/test_user_token_watermark.py, apps/server/tests/test_web_session_max.py, apps/server/tests/trust_ca.py
Evidenz: run.sh[quick] server: 4 passed, 0 failed, 14 skipped @e12a9cf49 2026-11-29T15:25:40+01:00
Review: approve (.ah-out/review/kern-ruff-1/T1.verdict.json)
Änderung: Sichere Autofixes (`ruff check --fix` mit dem Prüfbefehl der Spec), danach die Handfixes der übernommenen Regeln; `ruff format`. Mehr als acht Dateien: mechanische Umformung, ein Regelsatz. Der Prüfbefehl der Spec ist für beide Pfade sauber.
Verify: bash scripts/dev/verify.sh server --strict
Doku: → T5

### T2 — R-1189: apps/monitoring unter dem Zielsatz  [ ]
Komponente: monitoring · Dateien: apps/monitoring
Änderung: wie T1 für `apps/monitoring`.
Verify: bash scripts/dev/verify.sh monitoring --strict
Doku: → T5

### T3 — R-1189: apps/ca-issuer und scripts ohne Harness unter dem Zielsatz  [ ]
Komponente: ca-issuer · Dateien: apps/ca-issuer
Änderung: wie T1 für `apps/ca-issuer`. Unter `scripts/` trifft außerhalb des Harness nur `scripts/tests/upgrade_exceptions.py` (PIE810); das fixt T5 mit.
Verify: bash scripts/dev/verify.sh ca-issuer --strict
Doku: → T5

### T4 — R-1189: Harness-Pfade unter dem Zielsatz  [ ]
Komponente: scripts · Dateien: scripts/dev, scripts/vm
Änderung: Die 21 Treffer unter `scripts/dev/` und `scripts/vm/` wie T1 beheben (FURB167, RUF100, UP037 per Autofix; PIE810, EXE001, C402, RUF015, S110, SIM117 von Hand).
Verify: bash scripts/dev/verify.sh scripts --strict
Doku: keine (intern)

### T5 — R-1189: ruff.toml auf den Standard, Doku  [ ]
Komponente: scripts · Dateien: ruff.toml, DEVELOPMENT.md, scripts/tests/upgrade_exceptions.py
Änderung: `select` entfällt; `ignore` mit den fünf Regeln und je einem Grund, `lint.flake8-bugbear.extend-immutable-calls`; ohne T4 `per-file-ignores` für `scripts/dev/**` und `scripts/vm/**` mit den dort treffenden Regeln. PIE810 in `upgrade_exceptions.py`. `DEVELOPMENT.md` nennt den Regelsatz. `ruff check` über alle fünf Pfade ist sauber.
Verify: bash scripts/dev/verify.sh scripts --strict
Doku: DEVELOPMENT.md
Abhängt von: T1, T2, T3
