// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

use super::file::*;
use super::unix::*;
use super::*;
use crate::models::RdpConnectionOptions;
use crate::models::{ConnectionKind, RdpPerformanceProfile, RdpScalingMode, RdpWindowMode};
use crate::workspace::Workspace;
use std::path::Path;
use std::time::Duration;

fn conn(name: &str, trust_cert: bool) -> Connection {
    Connection {
        id: "id".into(),
        name: name.into(),
        kind: ConnectionKind::Rdp,
        host: Some("h".into()),
        port: Some(3389),
        username: Some("user".into()),
        domain: Some("dom".into()),
        key_path: None,
        url: None,
        notes: None,
        tags: vec![],
        trust_cert,
        last_used: None,
        server_id: None,
        options: None,
    }
}

#[test]
fn the_address_of_a_connection_brackets_an_ipv6_host() {
    for (host, port, address) in [
        ("2001:db8::1", None, ("[2001:db8::1]", 3389)),
        (" rdp.example.com ", Some(3390), ("rdp.example.com", 3390)),
    ] {
        let connection = Connection {
            host: Some(host.to_string()),
            port,
            ..conn("c", true)
        };
        let (host, port) = rdp_address(&connection).unwrap();
        assert_eq!((host.as_str(), port), address);
    }
    let without = Connection {
        host: None,
        ..conn("c", true)
    };
    assert!(rdp_address(&without).is_err());
}

fn opts() -> RdpOptions<'static> {
    RdpOptions {
        scaling_mode: RdpScalingMode::Normal,
        window_mode: RdpWindowMode::Fit,
        custom_size: None,
        performance_profile: RdpPerformanceProfile::Auto,
    }
}

fn own(json: serde_json::Value) -> RdpConnectionOptions {
    serde_json::from_value(json).unwrap()
}

#[test]
fn the_connections_rdp_values_override_the_global_ones_field_by_field() {
    let own = own(serde_json::json!({"windowMode": "custom", "customSize": "1280x720"}));
    let merged = opts().with_overrides(Some(&own));
    assert_eq!(merged.window_mode, RdpWindowMode::Custom);
    assert_eq!(merged.custom_size, Some("1280x720"));
    // Left out: the global value stays.
    assert_eq!(merged.scaling_mode, RdpScalingMode::Normal);
    assert_eq!(merged.performance_profile, RdpPerformanceProfile::Auto);

    let args =
        build_rdp_args(None, &conn("n", false), "h", 3389, None, merged, None, true).unwrap();
    assert!(args.iter().any(|a| a == "/size:1280x720"), "{args:?}");

    let all = own_all();
    let merged = opts().with_overrides(Some(&all));
    assert_eq!(merged.scaling_mode, RdpScalingMode::Hdpi);
    assert_eq!(merged.performance_profile, RdpPerformanceProfile::Lan);
    let untouched = opts().with_overrides(None);
    assert_eq!(untouched.window_mode, RdpWindowMode::Fit);
    assert_eq!(untouched.custom_size, None);
}

fn own_all() -> RdpConnectionOptions {
    own(serde_json::json!({
        "scalingMode": "hdpi", "windowMode": "fit", "performanceProfile": "lan",
        "drives": true, "audio": "remote", "printers": true,
        "gateway": "rdgw.example.org:443", "nla": true
    }))
}

#[test]
fn connection_args_map_every_option_for_freerdp_3_and_2() {
    assert_eq!(
        connection_args(&own_all(), true),
        vec![
            "+drives",
            "/audio-mode:1",
            "/printer",
            "/sec:nla",
            "/gateway:g:rdgw.example.org:443"
        ]
    );
    assert_eq!(
        connection_args(&own_all(), false)
            .last()
            .map(String::as_str),
        Some("/g:rdgw.example.org:443")
    );
}

#[test]
fn a_connection_turns_the_clipboard_off_in_freerdp() {
    let off = connection_args(&own(serde_json::json!({"clipboard": false})), true);
    assert_eq!(off, vec!["-clipboard"]);
    // On is what every session starts with: nothing to pass.
    assert!(connection_args(&own(serde_json::json!({"clipboard": true})), true).is_empty());

    let general =
        build_rdp_args(None, &conn("n", false), "h", 3389, None, opts(), None, true).unwrap();
    assert!(general.iter().any(|a| a == "+clipboard"), "{general:?}");
    let args = with_connection_args(general.clone(), off);
    assert!(!args.iter().any(|a| a == "+clipboard"), "{args:?}");
    assert_eq!(args.last().map(String::as_str), Some("-clipboard"));
    let kept = with_connection_args(general.clone(), vec!["/sound".to_string()]);
    assert!(kept.iter().any(|a| a == "+clipboard"), "{kept:?}");
    assert_eq!(kept.len(), general.len() + 1);
}

#[test]
fn a_connection_turns_the_clipboard_off_for_mstsc() {
    assert_eq!(clipboard_rdp_line(None), "redirectclipboard:i:1");
    for (json, line) in [
        (serde_json::json!({}), "redirectclipboard:i:1"),
        (
            serde_json::json!({"clipboard": true}),
            "redirectclipboard:i:1",
        ),
        (
            serde_json::json!({"clipboard": false}),
            "redirectclipboard:i:0",
        ),
    ] {
        assert_eq!(clipboard_rdp_line(Some(&own(json.clone()))), line, "{json}");
    }
    // The line of the connection's own options stays the only clipboard line.
    assert!(
        !connection_rdp_lines(&own(serde_json::json!({"clipboard": false})))
            .iter()
            .any(|l| l.starts_with("redirectclipboard"))
    );
}

#[test]
fn connection_args_map_audio_nla_off_and_leave_unset_fields_out() {
    assert!(connection_args(&own(serde_json::json!({})), true).is_empty());
    // "Off" for drives and printers is FreeRDP's default: nothing to pass.
    assert!(connection_args(
        &own(serde_json::json!({"drives": false, "printers": false})),
        true
    )
    .is_empty());
    assert_eq!(
        connection_args(
            &own(serde_json::json!({"audio": "local", "nla": false})),
            true
        ),
        vec!["/sound", "/sec:tls"]
    );
    assert_eq!(
        connection_args(&own(serde_json::json!({"audio": "off"})), true),
        vec!["/audio-mode:2"]
    );
}

#[test]
fn the_rdp_client_comes_from_an_absolute_path_entry_by_its_path() {
    let case = format!("kd-rdp-path-{}", std::process::id());
    let absolute = std::env::temp_dir().join(&case);
    let relative = Path::new("target").join(&case);
    for (dir, name) in [(&absolute, "xfreerdp"), (&relative, "xfreerdp3")] {
        std::fs::create_dir_all(dir).unwrap();
        std::fs::write(dir.join(name), "").unwrap();
    }
    let path_var = std::env::join_paths([&relative, &absolute]).unwrap();

    let found = detect_rdp_binary_in(&path_var);

    std::fs::remove_dir_all(&absolute).unwrap();
    std::fs::remove_dir_all(&relative).unwrap();
    assert_eq!(found.unwrap(), absolute.join("xfreerdp"));
}

#[test]
fn freerdp_major_knows_version_3_by_the_name_of_a_path() {
    assert_eq!(
        freerdp_major(Path::new("/opt/freerdp/bin/xfreerdp3"), Duration::ZERO).unwrap(),
        3
    );
}

#[test]
fn parse_freerdp_major_reads_both_version_lines() {
    assert_eq!(
        parse_freerdp_major("This is FreeRDP version 2.11.7 (2.11.7)\n"),
        Some(2)
    );
    assert_eq!(
        parse_freerdp_major("This is FreeRDP version [/usr/bin/xfreerdp] 3.10.3 (abc)\n"),
        Some(3)
    );
    assert_eq!(
        parse_freerdp_major("noise\nThis is FreeRDP version 3.5.1 (x)\nBuild config: y\n"),
        Some(3)
    );
    assert_eq!(parse_freerdp_major(""), None);
    assert_eq!(parse_freerdp_major("xfreerdp: unknown option"), None);
    assert_eq!(
        parse_freerdp_major("This is FreeRDP version [x 3.1.0"),
        None
    );
}

#[test]
fn connection_rdp_lines_map_every_option_for_mstsc() {
    assert_eq!(
        connection_rdp_lines(&own_all()),
        vec![
            "drivestoredirect:s:*",
            "audiomode:i:1",
            "redirectprinters:i:1",
            "enablecredsspsupport:i:1",
            "gatewayhostname:s:rdgw.example.org:443",
            "gatewayusagemethod:i:1",
            "gatewayprofileusagemethod:i:1",
        ]
    );
    assert_eq!(
        connection_rdp_lines(&own(serde_json::json!({
            "drives": false, "audio": "local", "printers": false, "nla": false
        }))),
        vec![
            "drivestoredirect:s:",
            "audiomode:i:0",
            "redirectprinters:i:0",
            "enablecredsspsupport:i:0",
        ]
    );
    assert_eq!(
        connection_rdp_lines(&own(serde_json::json!({"audio": "off"}))),
        vec!["audiomode:i:2"]
    );
    assert!(connection_rdp_lines(&own(serde_json::json!({}))).is_empty());
}

#[test]
fn trust_cert_pins_the_first_certificate_and_never_ignores_it() {
    let without =
        build_rdp_args(None, &conn("n", false), "h", 3389, None, opts(), None, true).unwrap();
    assert!(
        !without.iter().any(|a| a.starts_with("/cert")),
        "no trust_cert keeps the full TLS check: {without:?}"
    );
    let with = build_rdp_args(None, &conn("n", true), "h", 3389, None, opts(), None, true).unwrap();
    let cert: Vec<_> = with.iter().filter(|a| a.starts_with("/cert")).collect();
    assert_eq!(
        cert,
        ["/cert:tofu"],
        "trust_cert -> /cert:tofu only: {with:?}"
    );
}

#[test]
fn window_title_is_sanitized() {
    let args = build_rdp_args(
        None,
        &conn("evil; rm -rf $HOME", false),
        "h",
        3389,
        None,
        opts(),
        None,
        true,
    )
    .unwrap();
    let title = args
        .iter()
        .find(|a| a.starts_with("/title:"))
        .expect("has a /title: arg");
    assert!(
        !title.contains(';') && !title.contains('$'),
        "title metacharacters not sanitized: {title}"
    );
}

/// The title of the window of the connection `name` in the process of `workspace`.
fn title_in(workspace: Option<&Workspace>, name: &str) -> Option<String> {
    build_rdp_args(
        workspace,
        &conn(name, false),
        "h",
        3389,
        None,
        opts(),
        None,
        true,
    )
    .unwrap()
    .into_iter()
    .find_map(|a| a.strip_prefix("/title:").map(str::to_string))
}

fn workspace(name: &str) -> Workspace {
    Workspace {
        name: name.to_string(),
        ..Workspace::for_test("kunde-a")
    }
}

#[test]
fn per_process_rdp_title_without_a_workspace_is_the_connection_name() {
    assert_eq!(title_in(None, "Web 01").as_deref(), Some("Web 01"));
    assert_eq!(
        title_in(None, ";$").as_deref(),
        None,
        "nothing left, no title"
    );
}

#[test]
fn per_process_rdp_title_starts_with_the_workspace_name() {
    let ws = Some(&workspace("Kunde A"));
    assert_eq!(title_in(ws, "Web 01").as_deref(), Some("[Kunde A] Web 01"));
    assert_eq!(
        title_in(ws, ";$").as_deref(),
        Some("[Kunde A]"),
        "the workspace alone still names the window"
    );
}

#[test]
fn per_process_rdp_title_sanitizes_the_workspace_name_before_the_brackets() {
    // A bracket in either name would let it forge the prefix of another workspace.
    let ws = Some(&workspace("Kunde] [B; $x"));
    assert_eq!(
        title_in(ws, "[Kunde C] Web").as_deref(),
        Some("[Kunde B x] Kunde C Web")
    );
}

// A name of only emoji or symbols leaves nothing after sanitizing; the windows of two such
// workspaces still tell apart by the id.
#[test]
fn per_process_rdp_title_without_a_sanitized_workspace_name_takes_the_workspace_id() {
    let ws = Some(&workspace("🚀 ;$"));
    assert_eq!(title_in(ws, "Web 01").as_deref(), Some("[kunde-a] Web 01"));
    assert_eq!(title_in(ws, ";$").as_deref(), Some("[kunde-a]"));
}

#[test]
fn password_never_in_argv() {
    // build_rdp_args takes no password; the secret is fed via stdin (feed_password_stdin).
    // The whole list is pinned, so an argument that carried a secret (under any switch, not
    // only `/p:`) would show as a difference here.
    let fullscreen = RdpOptions {
        window_mode: RdpWindowMode::Fullscreen,
        ..opts()
    };
    let args = build_rdp_args(
        None,
        &conn("n", false),
        "h",
        3389,
        None,
        fullscreen,
        Some("de"),
        true,
    )
    .unwrap();
    let mut expected = vec!["/v:h:3389", "/f", "/u:user", "/d:dom"];
    #[cfg(target_os = "linux")]
    expected.push("/kbd:layout:0x00000407,lang:0x0407");
    expected.extend(["+clipboard", "/title:n", "/network:auto", "+compression"]);
    assert_eq!(args, expected);
}

#[cfg(target_os = "linux")]
#[test]
fn the_keyboard_layout_takes_the_form_of_the_major_version() {
    let kbd = |freerdp3| -> Vec<String> {
        build_rdp_args(
            None,
            &conn("n", false),
            "h",
            3389,
            None,
            opts(),
            Some("de"),
            freerdp3,
        )
        .unwrap()
        .into_iter()
        .filter(|arg| arg.starts_with("/kbd"))
        .collect()
    };
    assert_eq!(kbd(true), ["/kbd:layout:0x00000407,lang:0x0407"]);
    // FreeRDP 2 reads /kbd as one number or name and ends at the form of version 3.
    assert_eq!(kbd(false), ["/kbd:0x00000407", "/kbd-lang:0x0407"]);
}

#[test]
fn lan_and_broadband_take_remotefx_from_a_client_built_without_h264() {
    // From `xfreerdp /buildconfig` of Ubuntu 24.04 (2.11.5) and Debian 12 (2.11.7).
    let off = || "WITH_FFMPEG=OFF WITH_GFX_H264=OFF WITH_GSM=OFF".to_string();
    let on = || "WITH_FFMPEG=TRUE WITH_GFX_H264=ON WITH_GSM=OFF".to_string();
    for (profile, avc) in [
        (RdpPerformanceProfile::Lan, "/gfx:avc444"),
        (RdpPerformanceProfile::Broadband, "/gfx:avc420"),
    ] {
        let gfx = |args: Vec<String>| -> Vec<String> {
            args.into_iter().filter(|a| a.starts_with("/gfx")).collect()
        };
        assert_eq!(gfx(fit_gfx(performance_args(profile), off)), ["/gfx:rfx"]);
        assert_eq!(gfx(fit_gfx(performance_args(profile), on)), [avc]);
        // A client that says nothing about it keeps AVC.
        assert_eq!(gfx(fit_gfx(performance_args(profile), String::new)), [avc]);
    }
}

#[test]
fn a_profile_without_h264_does_not_ask_the_client_for_its_build() {
    for profile in [RdpPerformanceProfile::Auto, RdpPerformanceProfile::Low] {
        let args = performance_args(profile);
        assert_eq!(fit_gfx(args.clone(), || panic!("asked")), args);
    }
}

#[test]
fn an_unreadable_version_counts_as_3_except_behind_a_gateway() {
    let unreadable = || Err(AppError::Connection("no version".to_string()));
    assert!(!freerdp3_syntax(Ok(2), false).unwrap());
    assert!(!freerdp3_syntax(Ok(2), true).unwrap());
    assert!(freerdp3_syntax(Ok(3), true).unwrap());
    assert!(freerdp3_syntax(unreadable(), false).unwrap());
    assert!(freerdp3_syntax(unreadable(), true).is_err());
}

#[test]
fn trust_cert_adds_exactly_the_pin_and_nothing_else() {
    let fullscreen = RdpOptions {
        window_mode: RdpWindowMode::Fullscreen,
        ..opts()
    };
    let plain = build_rdp_args(
        None,
        &conn("n", false),
        "h",
        3389,
        None,
        fullscreen,
        None,
        true,
    )
    .unwrap();
    let pinned = build_rdp_args(
        None,
        &conn("n", true),
        "h",
        3389,
        None,
        fullscreen,
        None,
        true,
    )
    .unwrap();
    let mut rest = pinned.clone();
    rest.retain(|a| a != "/cert:tofu");
    assert_eq!(rest, plain, "{pinned:?}");
    assert_eq!(pinned.len(), plain.len() + 1);
}

#[test]
fn a_blank_username_and_domain_add_no_switch() {
    let mut connection = conn("n", false);
    connection.username = Some("  ".into());
    connection.domain = None;
    let args = build_rdp_args(None, &connection, "h", 3389, None, opts(), None, true).unwrap();
    assert!(
        !args
            .iter()
            .any(|a| a.starts_with("/u:") || a.starts_with("/d:")),
        "{args:?}"
    );
}

/// Runs `check_rdp_auth` against a stub that records its argv and stdin; returns both.
fn run_auth_probe(trust_cert: bool, username: &str, domain: &str) -> (String, String) {
    let stub = super::tests::stub_rdp_binary(
        &format!("probe-{trust_cert}-{}", username.len() + domain.len()),
        "d=\"$(dirname \"$0\")\"; printf '%s\\n' \"$@\" > \"$d/args\"; cat > \"$d/stdin\"; exit 0",
    );
    check_rdp_auth(
        &stub,
        "192.0.2.10",
        3390,
        username,
        domain,
        trust_cert,
        "s3cret pw",
        Duration::from_secs(30),
    )
    .unwrap();
    let dir = stub.parent().unwrap().to_path_buf();
    let args = std::fs::read_to_string(dir.join("args")).unwrap();
    let stdin = std::fs::read_to_string(dir.join("stdin")).unwrap();
    let _ = std::fs::remove_dir_all(dir);
    (args, stdin)
}

#[test]
fn check_rdp_auth_hands_over_its_switches_and_the_password_only_on_stdin() {
    let (args, stdin) = run_auth_probe(true, "user", "dom");
    assert_eq!(
        args.lines().collect::<Vec<_>>(),
        [
            "/v:192.0.2.10:3390",
            "+auth-only",
            "/from-stdin:force",
            "/log-level:ERROR",
            "/cert:tofu",
            "/u:user",
            "/d:dom"
        ]
    );
    assert_eq!(stdin, "s3cret pw\n");
    assert!(!args.contains("s3cret"), "{args}");
}

#[test]
fn check_rdp_auth_without_trust_username_or_domain_adds_none_of_their_switches() {
    let (args, stdin) = run_auth_probe(false, "", "");
    assert_eq!(
        args.lines().collect::<Vec<_>>(),
        [
            "/v:192.0.2.10:3390",
            "+auth-only",
            "/from-stdin:force",
            "/log-level:ERROR"
        ]
    );
    assert_eq!(stdin, "s3cret pw\n");
}
