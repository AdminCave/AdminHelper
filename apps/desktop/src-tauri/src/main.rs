// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// A release build starts without a console window of its own; a debug build keeps it for the log.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod ansible;
mod auth;
#[cfg(test)]
mod capabilities;
mod commands;
mod connection;
mod context;
mod diagnostics;
mod doc_link;
mod enrollment;
mod error;
mod frpc;
mod http_client;
mod keyring_store;
mod launcher;
mod migration;
mod models;
mod notifications;
mod password;
mod port_registry;
mod probe;
mod process;
mod proxy;
mod pty;
mod rdp_embedded;
mod renewal;
mod session;
mod sftp;
mod storage;
mod sync;
mod terminal;
#[cfg(all(test, unix))]
mod test_script;
#[cfg(test)]
mod test_tls;
mod tofu;
mod tunnel;
mod validation;
mod workspace;

use commands::{
    ansible_run, api_proxy, change_password, check_server_cert, delete_password, delete_workspace,
    device_identity, device_name, end_session, enroll_with_token, export_browser_p12,
    fetch_connections_jwt, fetch_tunnels, generate_diagnostics, is_device_enrolled, list_sessions,
    list_workspaces, load_connections, load_settings, login, logout, open_connection,
    open_connection_stored, open_doc, open_launcher, open_workspace, password_state,
    pin_server_cert, pinned_ca_fingerprint, probe_targets, refresh_tunnel, reset_device_identity,
    reset_server_cert_pin, resolve_connection, save_connections, save_password, save_settings,
    save_workspace, sftp_cancel, sftp_download, sftp_list, sftp_mkdir, sftp_upload,
    sftp_upload_dropped, start_notification_stream, start_session, start_tunnel,
    stop_notification_stream, stop_tunnel, sync_connections, terminal_ack, terminal_attach,
    terminal_broadcast, terminal_broadcast_state, terminal_close, terminal_close_all,
    terminal_detach, terminal_dock, terminal_open_ansible, terminal_open_ssh,
    terminal_open_ssh_credential, terminal_open_ssh_journal, terminal_resize,
    terminal_set_broadcast, terminal_write, tunnel_status, workspace_context, write_export_csv,
};
use context::AppContext;
use keyring_store::OsKeyring;
use std::sync::Arc;
use tauri::plugin::TauriPlugin;
use tauri::{Emitter, Manager, WebviewUrl, WebviewWindowBuilder, Wry};
use tauri_plugin_log::{Target, TargetKind};
use workspace::{Mode, Plan};

/// The window of a workspace: as large as the one window before workspaces.
const WORKSPACE_WINDOW: (f64, f64) = (1440.0, 900.0);
/// The window of the launcher: the picker needs less room.
const LAUNCHER_WINDOW: (f64, f64) = (720.0, 560.0);

/// The log of this process: with `file`, stdout and a size-rotated `<file>.log` in the OS
/// app-log dir, which the diagnostics report of the process reads back; without, stderr alone.
/// The targets replace the plugin's own: its default file, named after the app, is the
/// launcher's log.
fn log_plugin(file: Option<String>) -> TauriPlugin<Wry> {
    let targets = match file {
        Some(file) => vec![
            Target::new(TargetKind::Stdout),
            Target::new(TargetKind::LogDir {
                file_name: Some(file),
            }),
        ],
        None => vec![Target::new(TargetKind::Stderr)],
    };
    tauri_plugin_log::Builder::new()
        .targets(targets)
        .level(log::LevelFilter::Info)
        .max_file_size(10_000_000)
        .build()
}

/// rustls' `KeyLogFile`, which IronRDP's TLS configuration installs, writes the TLS session keys
/// to the file `SSLKEYLOGFILE` names. The app writes none, whatever environment it starts in.
/// Called before the first thread: changing the environment races with threads that read it.
fn remove_key_log_file_env() {
    std::env::remove_var("SSLKEYLOGFILE");
}

/// The dev server of `tauri dev`, the `devUrl` of `tauri.conf.json`.
const DEV_URL: &str = "http://localhost:1420";

/// Whether `url` is the app itself: `tauri://localhost` (Linux, macOS) or `tauri.localhost` over
/// http(s) (Windows), and in a dev build also the dev server. Anything else would load a foreign
/// page into a window that holds the app's IPC.
pub(crate) fn app_origin(url: &tauri::Url, dev: bool) -> bool {
    let host = url.host_str();
    match url.scheme() {
        // A port leaves the app's own scheme handler for whatever listens there.
        "tauri" => host == Some("localhost") && url.port().is_none(),
        // Elsewhere that name is a page like any other.
        "http" | "https"
            if cfg!(any(windows, target_os = "android")) && host == Some("tauri.localhost") =>
        {
            url.port().is_none()
        }
        _ => dev && url.origin() == tauri::Url::parse(DEV_URL).unwrap().origin(),
    }
}

/// The navigation guard of every window.
pub(crate) fn stay_on_app(url: &tauri::Url) -> bool {
    app_origin(url, cfg!(dev))
}

fn main() {
    remove_key_log_file_env();

    // Route panics through the log sink (file + stdout) so a crash leaves a
    // trace in the diagnostics log, while keeping the default stderr/backtrace.
    let default_panic = std::panic::take_hook();
    std::panic::set_hook(Box::new(move |info| {
        log::error!("panic: {info}");
        default_panic(info);
    }));

    let mode = match Mode::from_args(std::env::args_os().skip(1)) {
        Ok(mode) => mode,
        Err(e) => {
            // No log yet: arguments that name no workspace name no log either.
            eprintln!("{e}");
            std::process::exit(workspace::EXIT_UNKNOWN);
        }
    };
    let launcher = mode == Mode::Launcher;

    let frpc_state = frpc::new_frpc_state();
    let frpc_state_exit = frpc_state.clone();
    let stream_state = notifications::new_stream_state();
    let stream_state_exit = stream_state.clone();

    let mut builder = tauri::Builder::default();
    if launcher {
        // Registered first so a second launch hands over and exits before any other
        // plugin or the setup runs. On Linux this needs `enableGTKAppId: false`:
        // with a GTK app id, GApplication forwards the launch itself and makes this
        // instance re-run its setup, which aborts on the existing `main` window.
        // Only in the launcher: a workspace runs in a process of its own beside the
        // others, and its lock keeps it in one.
        #[cfg(desktop)]
        {
            builder = builder.plugin(tauri_plugin_single_instance::init(|app, _args, _cwd| {
                if let Some(window) = app.get_webview_window("main") {
                    let _ = window.unminimize();
                    let _ = window.show();
                    let _ = window.set_focus();
                }
            }));
        }
        // A log file has one writer. The plugin above lets one launcher run, so its log is
        // its own from the start; a workspace process opens its log in `setup`, once it holds
        // the workspace.
        builder = builder.plugin(log_plugin(Some(mode.log_name())));
    }

    builder
        .plugin(tauri_plugin_shell::init())
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_notification::init())
        .manage(frpc_state)
        .manage(frpc::RefreshLock::default())
        .manage(stream_state)
        .manage(renewal::new_state())
        .manage(session::SessionState::default())
        .manage(pty::PtyRegistry::default())
        .manage(rdp_embedded::RdpSessions::default())
        .manage(sftp::Picks::default())
        .manage(sftp::Transfers::default())
        .on_window_event(|window, event| {
            commands::on_detached_window_event(window, event);
            rdp_embedded::window::on_window_event(window, event);
            commands::on_main_window_event(window, event);
        })
        .setup(move |app| {
            let base = storage::app_data_dir(app.handle()).map_err(|e| e.to_string())?;
            let local_base = app.path().app_local_data_dir()?;
            // The migration, the workspace's lock, then the workspace: nothing before this
            // touches a workspace, whose context is made below.
            let plan = workspace::startup(mode, &base, workspace::acquire);
            if !launcher {
                // A workspace process that did not get its workspace writes stderr alone: the
                // log of that workspace may be another process's.
                app.handle().plugin(log_plugin(plan.log_name()))?;
            }
            // What this process serves, for the commands and everything `setup` starts.
            let context = |workspace| {
                AppContext::new(
                    workspace,
                    base.clone(),
                    local_base.clone(),
                    Arc::new(OsKeyring),
                )
            };
            let (title, (width, height)) = match plan {
                Plan::Exit { code, line } => {
                    log::error!("{line}");
                    log::logger().flush();
                    std::process::exit(code);
                }
                Plan::Purge(held, meta) => {
                    // The workspace of this process, as for its window: its keyring prefix is
                    // the one the purge deletes behind. Its exit code tells the launcher how
                    // the device identity went.
                    let id = held.workspace.id.clone();
                    let ctx = context(Some(held.workspace.clone()));
                    let code = match launcher::purge(&ctx, meta.as_ref(), |url| {
                        tauri::async_runtime::block_on(enrollment::reset_identity(&ctx, url))
                    }) {
                        Ok(outcome) => {
                            log::info!("the workspace {id} is deleted ({outcome:?})");
                            launcher::purge_exit_code(outcome)
                        }
                        Err(e) => {
                            // The purge names a file that does not load and where it breaks;
                            // serde would quote the value it rejects, and no value from a file
                            // goes to the log.
                            let reason = match &e {
                                error::AppError::Json(_) => workspace::failure(&e),
                                _ => e.to_string(),
                            };
                            log::error!("the workspace {id} was not deleted: {reason}");
                            workspace::EXIT_FAILED
                        }
                    };
                    log::logger().flush();
                    std::process::exit(code);
                }
                Plan::Launcher => {
                    // After the migration, which hands the entries from before workspaces on.
                    if let Err(e) = launcher::drop_orphans(&base) {
                        log::warn!(
                            "the registry or the port map keeps what removed workspaces left: {}",
                            workspace::failure(&e)
                        );
                    }
                    app.manage(context(None));
                    (workspace::LAUNCHER_TITLE.to_string(), LAUNCHER_WINDOW)
                }
                Plan::Workspace(held) => {
                    let title = held.workspace.window_title();
                    app.manage(context(Some(held.workspace.clone())));
                    workspace::set_current(held).map_err(|e| e.to_string())?;
                    // Off the setup: stopping a frpc left behind waits for its admin port.
                    let handle = app.handle().clone();
                    tauri::async_runtime::spawn(async move {
                        let ctx = handle.state::<AppContext>();
                        let state = handle.state::<frpc::FrpcState>();
                        let lock = handle.state::<frpc::RefreshLock>();
                        if let Err(e) = frpc::clean_at_start(&ctx, &state, &lock).await {
                            log::warn!("[frpc] the cleanup at start failed: {e}");
                        }
                    });
                    tauri::async_runtime::spawn_blocking(|| {
                        ansible::sweep_left_behind_run_dirs(&std::env::temp_dir())
                    });
                    #[cfg(unix)]
                    tauri::async_runtime::spawn(frpc::stop_on_signal(
                        app.handle().clone(),
                        app.state::<frpc::FrpcState>().inner().clone(),
                    ));
                    (title, WORKSPACE_WINDOW)
                }
            };
            // The session lives in the process now; drop what earlier versions left in the
            // keyring. Off the main thread: a keyring that hangs must not hold the window.
            let ctx = app.state::<AppContext>().inner().clone();
            tauri::async_runtime::spawn_blocking(move || auth::forget_keyring_session(&ctx));
            // A renewal that fails ends the session; the webview hears of it through this event.
            let handle = app.handle().clone();
            app.state::<session::SessionState>().on_expiry(move || {
                let _ = handle.emit("session-expired", ());
            });
            // A sign-in, a sign-out and a failed renewal end the frpc of the sign-in before, here
            // and not only through the UI. The stop retires its generation, so a reconciliation
            // under way for that sign-in starts nothing (`frpc::reconcile`).
            let frpc_state = app.state::<frpc::FrpcState>().inner().clone();
            app.state::<session::SessionState>()
                .on_sign_in_change(move || {
                    let _ = frpc::stop_frpc(&frpc_state);
                });
            // The window last, so its title is right from the first frame and a process that
            // does not start never shows one.
            let mut window = WebviewWindowBuilder::new(app, "main", WebviewUrl::default())
                .on_navigation(stay_on_app)
                .title(title)
                .inner_size(width, height)
                .resizable(true);
            // Ensure a concrete runtime window icon in dev and production.
            if let Ok(icon) = tauri::image::Image::from_bytes(include_bytes!("../icons/icon.png")) {
                window = window.icon(icon)?;
            }
            window.build()?;
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            load_connections,
            load_settings,
            save_settings,
            password_state,
            save_password,
            delete_password,
            sync_connections,
            save_connections,
            open_connection,
            open_connection_stored,
            start_session,
            end_session,
            list_sessions,
            device_name,
            login,
            logout,
            change_password,
            fetch_connections_jwt,
            start_tunnel,
            refresh_tunnel,
            stop_tunnel,
            tunnel_status,
            fetch_tunnels,
            generate_diagnostics,
            resolve_connection,
            api_proxy,
            check_server_cert,
            reset_server_cert_pin,
            pin_server_cert,
            is_device_enrolled,
            device_identity,
            pinned_ca_fingerprint,
            open_doc,
            reset_device_identity,
            enroll_with_token,
            export_browser_p12,
            write_export_csv,
            probe_targets,
            ansible_run,
            start_notification_stream,
            stop_notification_stream,
            workspace_context,
            list_workspaces,
            save_workspace,
            delete_workspace,
            open_workspace,
            open_launcher,
            terminal_open_ssh,
            terminal_open_ssh_credential,
            terminal_open_ssh_journal,
            terminal_write,
            terminal_ack,
            terminal_broadcast,
            terminal_set_broadcast,
            terminal_broadcast_state,
            terminal_resize,
            terminal_close,
            terminal_close_all,
            terminal_attach,
            terminal_detach,
            terminal_dock,
            terminal_open_ansible,
            sftp_list,
            sftp_mkdir,
            sftp_upload,
            sftp_upload_dropped,
            sftp_download,
            sftp_cancel,
            rdp_embedded::tofu::rdp_trust_certificate,
            rdp_embedded::rdp_session_start,
            rdp_embedded::rdp_session_stop,
            rdp_embedded::openh264_remove,
            rdp_embedded::rdp_session_screenshot,
            rdp_embedded::rdp_session_info,
            rdp_embedded::rdp_session_attach,
            rdp_embedded::window::rdp_detach,
            rdp_embedded::window::rdp_dock
        ])
        .build(tauri::generate_context!())
        .expect("error while building tauri application")
        .run(move |app, event| {
            if let tauri::RunEvent::Exit = event {
                // No ssh of the embedded terminal outlives the app, and no run directory of a tab.
                app.state::<pty::PtyRegistry>()
                    .shutdown(std::time::Duration::from_secs(2));
                app.state::<rdp_embedded::RdpSessions>().stop_all();
                let _ = frpc::stop_frpc(&frpc_state_exit);
                notifications::stop(&stream_state_exit);
                // A `TERMSRV/…` entry whose time has not come goes now, not with the logon
                // session: its timer ends with the process.
                #[cfg(windows)]
                password::remove_pending_termsrv();
            }
        });
}

#[cfg(test)]
mod tests {
    use std::process::Command;

    use super::{app_origin, DEV_URL};

    const CHILD: &str = "AH_TEST_KEY_LOG_CHILD";

    #[test]
    fn the_webview_config_closes_objects_bases_forms_frames_and_shell_open() {
        let config: serde_json::Value =
            serde_json::from_str(include_str!("../tauri.conf.json")).unwrap();
        let csp = config["app"]["security"]["csp"].as_str().unwrap();
        let directives: Vec<&str> = csp.split(';').map(str::trim).collect();
        for directive in [
            "object-src 'none'",
            "base-uri 'none'",
            "form-action 'none'",
            "frame-ancestors 'none'",
        ] {
            assert!(
                directives.contains(&directive),
                "{directive} missing: {csp}"
            );
        }
        // Left out, the shell plugin enables `open` with its default pattern.
        assert_eq!(config["plugins"]["shell"]["open"], serde_json::json!(false));
        assert_eq!(config["build"]["devUrl"], serde_json::json!(DEV_URL));
    }

    #[test]
    fn the_frpc_license_text_ships_with_frpc() {
        // frpc is Apache-2.0 (R-1985): the bundle carries its text. The Windows release
        // asset is checked by scripts/tests/agent_package_license_test.sh: release.yml is
        // outside what rust-windows runs on (test_ci_changes.py).
        let config: serde_json::Value =
            serde_json::from_str(include_str!("../tauri.conf.json")).unwrap();
        let resources = config["bundle"]["resources"].as_object().unwrap();
        let source = "../../../third_party/frp/LICENSE";
        assert_eq!(
            resources[source],
            serde_json::json!("licenses/frpc-LICENSE")
        );
        let path = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join(source);
        let text = std::fs::read_to_string(&path).unwrap();
        assert!(text.contains("Apache License"), "{}", path.display());
    }

    #[test]
    fn every_window_gets_the_navigation_guard() {
        for (file, text) in [
            ("main.rs", include_str!("main.rs")),
            ("commands.rs", include_str!("commands.rs")),
            (
                "rdp_embedded/window.rs",
                include_str!("rdp_embedded/window.rs"),
            ),
        ] {
            let code = text.replace("\r\n", "\n");
            let code = code.split("#[cfg(test)]\nmod tests").next().unwrap();
            let builders = code.matches("WebviewWindowBuilder::new(").count();
            let guards = code.matches("on_navigation(").count();
            assert!(builders > 0, "{file}: no window builder");
            assert_eq!(
                builders, guards,
                "{file}: a window without the navigation guard"
            );
        }
    }

    #[test]
    fn the_navigation_guard_keeps_a_window_on_the_app() {
        let url = |text: &str| tauri::Url::parse(text).unwrap();
        for app in [
            "tauri://localhost/",
            "tauri://localhost/index.html#/detached/3",
        ] {
            assert!(app_origin(&url(app), false), "{app}");
        }
        for windows_only in [
            "http://tauri.localhost/index.html",
            "https://tauri.localhost/",
        ] {
            assert_eq!(
                app_origin(&url(windows_only), false),
                cfg!(windows),
                "{windows_only}"
            );
        }
        for foreign in [
            "https://example.com/",
            "http://localhost:1420/",
            "http://tauri.localhost.example.com/",
            "tauri://example.com/",
            "tauri://localhost:1234/",
            "http://tauri.localhost:8080/",
            "https://tauri.localhost:8443/",
            "file:///etc/passwd",
            "about:blank",
        ] {
            assert!(!app_origin(&url(foreign), false), "{foreign}");
        }
        assert!(app_origin(&url("http://localhost:1420/index.html"), true));
        assert!(!app_origin(&url("http://localhost:1421/"), true));
    }

    /// R-2182: neither a sign-out nor the end of the app relies on the UI to end the RDP sessions.
    #[test]
    fn sign_out_and_exit_end_the_rdp_sessions() {
        let main = include_str!("main.rs").replace("\r\n", "\n");
        let exit = main
            .split("if let tauri::RunEvent::Exit = event {")
            .nth(1)
            .expect("the exit handler");
        let exit = &exit[..exit.find("\n            }\n").expect("its end")];
        assert!(exit.contains("app.state::<rdp_embedded::RdpSessions>().stop_all();"));

        let commands = include_str!("commands.rs").replace("\r\n", "\n");
        let logout = commands
            .split("pub async fn logout(")
            .nth(1)
            .expect("logout");
        let logout = &logout[..logout.find("\n}\n").expect("its end")];
        assert!(logout.contains("crate::rdp_embedded::window::close_all_of("));
        assert!(logout.contains("pty::MAIN,"));
    }

    #[test]
    fn release_build_has_no_console() {
        let source = include_str!("main.rs").replace("\r\n", "\n");
        let first_attribute = source
            .lines()
            .find(|line| line.starts_with("#!"))
            .expect("an inner attribute");
        assert_eq!(
            first_attribute,
            r#"#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]"#
        );
    }

    /// Runs in a process of its own with `SSLKEYLOGFILE` set: the other tests of this binary run
    /// on threads that may read the environment while this one changes it.
    #[test]
    fn main_starts_without_a_tls_key_log_file() {
        if std::env::var_os(CHILD).is_some() {
            assert!(std::env::var_os("SSLKEYLOGFILE").is_some());
            super::remove_key_log_file_env();
            assert!(std::env::var_os("SSLKEYLOGFILE").is_none());
            return;
        }
        let output = Command::new(std::env::current_exe().expect("test binary"))
            .args([
                "--exact",
                "tests::main_starts_without_a_tls_key_log_file",
                "--test-threads=1",
            ])
            .env(CHILD, "1")
            .env("SSLKEYLOGFILE", "keys.log")
            .output()
            .expect("run the test binary");
        let stdout = String::from_utf8_lossy(&output.stdout);
        assert!(output.status.success(), "{stdout}");
        assert!(stdout.contains("1 passed"), "{stdout}");
    }
}
