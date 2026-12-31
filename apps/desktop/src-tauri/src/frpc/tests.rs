// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

use std::cell::{Cell, RefCell};
use std::net::{Ipv4Addr, TcpListener};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU32, Ordering};
use std::sync::{Arc, Mutex, MutexGuard};
use std::time::Duration;

use super::config::{
    bundle_from, carries_bundle, fetch_visitor_bundle, frpc_config, named_server_toml,
    remap_visitors, rewrite_identity_paths, validate_visitor_toml, visitor_names, with_local_head,
    LocalHead, VisitorBundle, FRPS_TLS_NAME, NO_IDENTITY_HINT,
};
use super::files::{runtime_dir, write_visitor_config};
use super::process::{
    login_after, request_reload, stop_left_behind, Applied, FrpcProcess, Sidecar,
};
use super::reconcile::{clean_left_behind, plan_refresh, reconcile, RefreshPlan};
use super::{bindings_for, stop_frpc, tunnel_status, FrpcState, VISITOR_CONFIG};
use crate::context::AppContext;
use crate::error::AppError;
use crate::keyring_store::{MemoryKeyring, SecretStore};
use crate::models::VisitorBinding;
use crate::models::{RefreshOutcome, TunnelLogin};
use crate::port_registry::{PortRegistry, FALLBACK_PORTS};
use crate::session::{SessionState, SignedIn};

const LEGIT_VISITOR: &str = r#"
serverAddr = "frps.example.net"
serverPort = 7000
user = "ops-admin"
auth.method = "token"
auth.token = "sekret"

[transport.tls]
certFile = "/x/cert.pem"

[[visitors]]
name = "db-visitor"
type = "stcp"
serverName = "db"
serverUser = "srv-a"
secretKey = "s3cr3t"
bindAddr = "127.0.0.1"
bindPort = 6000
"#;

#[test]
fn no_identity_hint_names_the_one_time_token_not_a_login() {
    // ADR 0003: the login does not enroll, so the hint must not send anyone there.
    assert!(NO_IDENTITY_HINT.contains("one-time enrollment token from your administrator"));
    let lower = NO_IDENTITY_HINT.to_lowercase();
    for login in ["log in", "login", "sign in", "anmelden"] {
        assert!(
            !lower.contains(login),
            "hint asks for a login: {NO_IDENTITY_HINT}"
        );
    }
}

#[test]
fn validate_visitor_toml_accepts_legit_stcp() {
    assert!(validate_visitor_toml(LEGIT_VISITOR).is_ok());
}

#[test]
fn validate_visitor_toml_rejects_proxies_block() {
    // A server-injected [[proxies]] block (e.g. a static_file plugin) is refused.
    let evil = format!("{LEGIT_VISITOR}\n[[proxies]]\nname = \"x\"\ntype = \"tcp\"\n");
    assert!(validate_visitor_toml(&evil).is_err());
}

#[test]
fn validate_visitor_toml_rejects_visitor_plugin() {
    let evil = concat!(
        "serverAddr = \"f\"\nserverPort = 7000\n\n",
        "[[visitors]]\nname = \"x\"\ntype = \"stcp\"\nsecretKey = \"s\"\n",
        "plugin.type = \"static_file\"\n",
    );
    assert!(validate_visitor_toml(evil).is_err());
}

#[test]
fn validate_visitor_toml_rejects_non_stcp_visitor() {
    let evil = concat!(
        "serverAddr = \"f\"\nserverPort = 7000\n\n",
        "[[visitors]]\nname = \"x\"\ntype = \"xtcp\"\nsecretKey = \"s\"\n",
    );
    assert!(validate_visitor_toml(evil).is_err());
}

#[test]
fn validate_visitor_toml_rejects_unknown_top_key() {
    let evil = format!("{LEGIT_VISITOR}\nevilKey = \"boom\"\n");
    assert!(validate_visitor_toml(&evil).is_err());
}

#[test]
fn validate_visitor_toml_accepts_every_form_the_server_generates() {
    let no_visitors = &SERVER_TOML[..SERVER_TOML.find("\n[[visitors]]").unwrap()];
    for (case, form) in [
        ("TLS block and two visitors", SERVER_TOML.to_string()),
        ("without the TLS block", server_toml_with(TLS_BLOCK, "")),
        (
            "a visitor without serverUser",
            server_toml_with("serverUser = \"srv-a\"\n", ""),
        ),
        ("no visitors", no_visitors.to_string()),
    ] {
        assert!(validate_visitor_toml(&form).is_ok(), "rejected: {case}");
        let config = frpc_config(&form, "/data/app/identity", &head(7400, "c0ffee"));
        assert!(config.is_ok(), "frpc_config rejected: {case}");
    }
}

#[test]
fn validate_visitor_toml_rejects_any_other_key_under_auth_and_transport() {
    let auth = "auth.token = \"sekret\"\n";
    let auth_lines = "auth.method = \"token\"\nauth.token = \"sekret\"\n";
    let tls = "keyFile = \"{{IDENTITY_DIR}}/key.pem\"\n";
    let without_tls = server_toml_with(TLS_BLOCK, "");
    let plus = |at: &str, extra: &str| server_toml_with(at, &format!("{at}{extra}\n"));
    let plus_without_tls = |extra: &str| without_tls.replacen(auth, &format!("{auth}{extra}\n"), 1);
    for (case, evil) in [
        (
            "auth.additionalScopes",
            plus(auth, "auth.additionalScopes = [\"HeartBeats\"]"),
        ),
        ("auth.oidc", plus(auth, "auth.oidc.clientID = \"x\"")),
        (
            "transport.protocol",
            plus(auth, "transport.protocol = \"tcp\""),
        ),
        ("transport.poolCount", plus(auth, "transport.poolCount = 5")),
        (
            "transport.tls.serverName",
            plus(tls, "serverName = \"frps\""),
        ),
        (
            "transport.tls.disableCustomTLSFirstByte",
            plus(tls, "disableCustomTLSFirstByte = true"),
        ),
        (
            "auth as a value",
            server_toml_with(auth_lines, "auth = \"sekret\"\n"),
        ),
        (
            "transport as a value",
            plus_without_tls("transport = \"tcp\""),
        ),
        (
            "transport.tls as a value",
            plus_without_tls("transport.tls = true"),
        ),
    ] {
        // The TOML itself is valid: only the allow-list may refuse it.
        parse(&evil);
        assert!(validate_visitor_toml(&evil).is_err(), "accepted: {case}");
    }
}

#[test]
fn validate_visitor_toml_rejects_an_auth_method_other_than_token() {
    for method in ["\"oidc\"", "\"Token\"", "\"\"", "1"] {
        let evil = server_toml_with(
            "auth.method = \"token\"",
            &format!("auth.method = {method}"),
        );
        parse(&evil);
        assert!(
            validate_visitor_toml(&evil).is_err(),
            "accepted: auth.method = {method}"
        );
    }
}

#[test]
fn validate_visitor_toml_admits_only_loopback_as_bind_addr() {
    let loopback = "bindAddr = \"127.0.0.1\"";
    let last = SERVER_TOML.rfind(loopback).unwrap();
    for bind_addr in [
        "\"0.0.0.0\"",
        "\"::\"",
        "\"127.0.0.2\"",
        "\"localhost\"",
        "\"\"",
        "1",
    ] {
        let other = format!("bindAddr = {bind_addr}");
        let mut second = SERVER_TOML.to_string();
        second.replace_range(last..last + loopback.len(), &other);
        for (visitor, evil) in [
            ("the first visitor", server_toml_with(loopback, &other)),
            ("the second visitor", second),
        ] {
            parse(&evil);
            assert!(
                validate_visitor_toml(&evil).is_err(),
                "accepted {other} in {visitor}"
            );
            assert!(
                frpc_config(&evil, "/data/app/identity", &head(7400, "c0ffee")).is_err(),
                "frpc_config accepted {other} in {visitor}"
            );
        }
    }
}

#[test]
fn visitor_toml_parse_error_names_line_and_column_not_the_line() {
    // The ü puts the column in characters one before the column in bytes.
    let secret = "ünique-secret-5e1d";
    let broken = server_toml_with(
        "secretKey = \"s3cr3t\"",
        &format!("secretKey = \"{secret}\" junk"),
    );
    // The parser's own text quotes the line: the instrument can fail.
    let parser = toml::from_str::<toml::Value>(&broken)
        .unwrap_err()
        .to_string();
    assert!(parser.contains(secret), "{parser}");
    assert!(
        parser.starts_with("TOML parse error at line 19, column 34\n"),
        "{parser}"
    );

    let message = validate_visitor_toml(&broken).unwrap_err().to_string();
    assert!(!message.contains(secret), "{message}");
    assert_eq!(message, "visitor.toml does not parse (line 19, column 34)");
}

#[test]
fn rewrites_identity_placeholder_to_absolute() {
    let mut config = parse(
        "[transport.tls]\n\
         certFile = \"{{IDENTITY_DIR}}/cert.pem\"\n\
         keyFile = \"{{IDENTITY_DIR}}/key.pem\"\n\
         trustedCaFile = \"{{IDENTITY_DIR}}/ca.crt\"\n\
         [[visitors]]\n\
         serverName = \"{{IDENTITY_DIR}}/in-an-array\"\n",
    );
    rewrite_identity_paths(&mut config, "/data/app/identity");
    assert_eq!(
        tls_paths(&config),
        [
            Some("/data/app/identity/cert.pem"),
            Some("/data/app/identity/key.pem"),
            Some("/data/app/identity/ca.crt"),
        ]
    );
    // Only the three TLS paths take the identity dir; anywhere else the placeholder stays.
    assert_eq!(
        config["visitors"][0]["serverName"].as_str(),
        Some("{{IDENTITY_DIR}}/in-an-array")
    );

    // A placeholder that stays is a `{{` frp would render as a template: frpc never runs it.
    for (from, to) in [
        (
            "serverName = \"db\"",
            "serverName = \"{{IDENTITY_DIR}}/db\"",
        ),
        (
            "auth.token = \"sekret\"",
            "auth.token = \"{{IDENTITY_DIR}}\"",
        ),
    ] {
        let elsewhere = server_toml_with(from, to);
        assert!(validate_visitor_toml(&elsewhere).is_ok(), "{to}");
        assert!(
            frpc_config(&elsewhere, "/data/app/identity", &head(7400, "c0ffee")).is_err(),
            "frpc_config accepted {to}"
        );
    }
}

/// The three TLS paths of `config` as frpc reads them.
fn tls_paths(config: &toml::Value) -> [Option<&str>; 3] {
    let tls = &config["transport"]["tls"];
    ["certFile", "keyFile", "trustedCaFile"].map(|key| tls[key].as_str())
}

/// `identity_dir` filled into SERVER_TOML parses back to exactly `<identity_dir>/cert.pem`
/// and so on, both in the server TOML and in the config frpc runs.
fn assert_identity_path_round_trips(identity_dir: &str) {
    let expected = ["cert.pem", "key.pem", "ca.crt"].map(|file| format!("{identity_dir}/{file}"));
    let expected = expected.each_ref().map(|path| Some(path.as_str()));

    let mut rewritten = parse(SERVER_TOML);
    rewrite_identity_paths(&mut rewritten, identity_dir);
    let rewritten = toml::to_string(&rewritten).unwrap();
    let rewritten = toml::from_str::<toml::Value>(&rewritten)
        .unwrap_or_else(|e| panic!("{identity_dir:?}: server TOML does not parse: {e}"));
    assert_eq!(
        tls_paths(&rewritten),
        expected,
        "server TOML: {identity_dir:?}"
    );

    let config = frpc_config(SERVER_TOML, identity_dir, &head(7400, "c0ffee"))
        .unwrap_or_else(|e| panic!("{identity_dir:?}: frpc_config refused: {e}"));
    assert_eq!(
        tls_paths(&parse(&config)),
        expected,
        "frpc config: {identity_dir:?}"
    );
}

#[test]
fn identity_path_from_windows_app_data_round_trips() {
    // `\U` and `\O` are an invalid and a reserved escape in a basic string; the `'` rules out
    // a literal string.
    assert_identity_path_round_trips(
        r"C:\Users\O'Brien Test\AppData\Roaming\com.admincave.adminhelper\identity",
    );
}

#[test]
fn identity_path_with_quote_space_or_control_character_round_trips() {
    for identity_dir in [
        "/home/o\"brien test/.local/share/com.admincave.adminhelper/identity",
        "/data/tab\there/del\u{7f}and\u{1}soh/identity",
    ] {
        assert_identity_path_round_trips(identity_dir);
    }
}

#[test]
fn remap_visitors_binds_every_visitor_on_loopback_at_the_local_port() {
    // The second visitor without bindAddr: frp binds it on 127.0.0.1 too, the rewrite says so.
    let loopback = "bindAddr = \"127.0.0.1\"\n";
    let last = SERVER_TOML.rfind(loopback).unwrap();
    let mut server = SERVER_TOML.to_string();
    server.replace_range(last..last + loopback.len(), "");
    let mut config = validate_visitor_toml(&server).unwrap();
    let asked = RefCell::new(Vec::new());

    let bindings = remap_visitors(&mut config, &|name, server_port| {
        asked.borrow_mut().push((name.to_string(), server_port));
        if name == "db-visitor" {
            23005
        } else {
            23000
        }
    });

    assert_eq!(
        *asked.borrow(),
        [
            ("db-visitor".to_string(), 6000),
            ("web-visitor".to_string(), 6001)
        ]
    );
    assert_eq!(
        bindings,
        [
            VisitorBinding {
                name: "db-visitor".to_string(),
                server_port: 6000,
                local_port: 23005,
            },
            VisitorBinding {
                name: "web-visitor".to_string(),
                server_port: 6001,
                local_port: 23000,
            },
        ]
    );
    // Names and every other key as the server sent them; only the ports moved.
    let expected = SERVER_TOML
        .replacen("bindPort = 6000", "bindPort = 23005", 1)
        .replacen("bindPort = 6001", "bindPort = 23000", 1);
    assert_eq!(config, parse(&expected));

    let no_visitors = &SERVER_TOML[..SERVER_TOML.find("\n[[visitors]]").unwrap()];
    let mut config = validate_visitor_toml(no_visitors).unwrap();
    assert!(remap_visitors(&mut config, &|_, _| 23000).is_empty());
    assert_eq!(config, parse(no_visitors));
}

#[test]
fn remap_visitors_gets_only_visitors_with_a_name_and_a_port_from_1_to_65535() {
    for port in ["1", "65535"] {
        let edge = server_toml_with("bindPort = 6000", &format!("bindPort = {port}"));
        assert!(validate_visitor_toml(&edge).is_ok(), "rejected {port}");
    }

    let mut evil = Vec::new();
    for other in [
        "bindPort = 0",
        "bindPort = -1",
        "bindPort = 65536",
        "bindPort = \"6000\"",
        "bindPort = 6000.0",
        "",
    ] {
        for (visitor, port) in [("first", "bindPort = 6000"), ("second", "bindPort = 6001")] {
            evil.push((
                format!("{other:?} in the {visitor} visitor"),
                server_toml_with(port, other),
            ));
        }
    }
    for (case, other) in [("no name", ""), ("a name that is no string", "name = 1\n")] {
        evil.push((
            case.to_string(),
            server_toml_with("name = \"db-visitor\"\n", other),
        ));
    }
    for (case, evil) in evil {
        // The TOML itself is valid: only the allow-list may refuse it.
        parse(&evil);
        assert!(validate_visitor_toml(&evil).is_err(), "accepted {case}");
        assert!(
            frpc_config(&evil, "/data/app/identity", &head(7400, "c0ffee")).is_err(),
            "frpc_config accepted {case}"
        );
    }
}

#[test]
fn remap_visitors_config_with_a_windows_identity_path_is_valid_toml() {
    // The rewritten value goes to frpc as text: serialized, then the identity dir filled in.
    let identity_dir = r"C:\Users\O'Brien Test\AppData\Roaming\com.admincave.adminhelper\identity";
    let mut config = validate_visitor_toml(SERVER_TOML).unwrap();
    remap_visitors(&mut config, &|_, server_port| server_port + 17000);
    let rewritten = toml::to_string(&config).unwrap();

    let frpc = frpc_config(&rewritten, identity_dir, &head(7400, "c0ffee"))
        .unwrap_or_else(|e| panic!("frpc_config refused: {e}"));

    let frpc = parse(&frpc);
    let expected = ["cert.pem", "key.pem", "ca.crt"].map(|file| format!("{identity_dir}/{file}"));
    assert_eq!(
        tls_paths(&frpc),
        expected.each_ref().map(|path| Some(path.as_str()))
    );
    let ports: Vec<_> = frpc["visitors"]
        .as_array()
        .unwrap()
        .iter()
        .map(|visitor| visitor["bindPort"].as_integer())
        .collect();
    assert_eq!(ports, [Some(23000), Some(23001)]);
}

#[cfg(unix)]
#[test]
fn a_secret_written_over_an_open_file_is_the_owners_alone() {
    use std::os::unix::fs::PermissionsExt;
    let dir = scratch_dir("secret-mode");
    std::fs::create_dir_all(&dir).unwrap();
    let path = dir.join("key.pem");
    std::fs::write(&path, b"old").unwrap();
    std::fs::set_permissions(&path, std::fs::Permissions::from_mode(0o644)).unwrap();

    super::files::write_secret(&path, b"new").unwrap();

    let mode = std::fs::metadata(&path).unwrap().permissions().mode() & 0o777;
    assert_eq!(mode, 0o600, "{mode:o}");
    assert_eq!(std::fs::read(&path).unwrap(), b"new");
    std::fs::remove_dir_all(&dir).unwrap();
}

#[cfg(unix)]
#[test]
fn a_secret_is_not_written_through_a_symbolic_link() {
    let dir = scratch_dir("secret-link");
    std::fs::create_dir_all(&dir).unwrap();
    let target = dir.join("elsewhere");
    std::fs::write(&target, b"untouched").unwrap();
    let path = dir.join("key.pem");
    std::os::unix::fs::symlink(&target, &path).unwrap();

    assert!(super::files::write_secret(&path, b"secret").is_err());

    assert_eq!(std::fs::read(&target).unwrap(), b"untouched");
    std::fs::remove_dir_all(&dir).unwrap();
}

#[cfg(windows)]
#[test]
fn a_secret_carries_one_entry_for_the_current_user_alone() {
    use std::os::windows::ffi::OsStrExt;
    use windows::core::PCWSTR;
    use windows::Win32::Foundation::{LocalFree, HLOCAL};
    use windows::Win32::Security::Authorization::{GetNamedSecurityInfoW, SE_FILE_OBJECT};
    use windows::Win32::Security::{
        AclSizeInformation, EqualSid, GetAce, GetAclInformation, ACCESS_ALLOWED_ACE, ACL,
        ACL_SIZE_INFORMATION, DACL_SECURITY_INFORMATION, PSECURITY_DESCRIPTOR, PSID, TOKEN_USER,
    };

    let dir = scratch_dir("secret-dacl");
    std::fs::create_dir_all(&dir).unwrap();
    let path = dir.join("key.pem");
    std::fs::write(&path, b"old").unwrap();

    super::files::write_secret(&path, b"new").unwrap();

    let user = super::files::current_user().unwrap();
    let wide: Vec<u16> = path.as_os_str().encode_wide().chain([0]).collect();
    unsafe {
        let me = (*user.as_ptr().cast::<TOKEN_USER>()).User.Sid;
        let mut dacl: *mut ACL = std::ptr::null_mut();
        let mut descriptor = PSECURITY_DESCRIPTOR::default();
        GetNamedSecurityInfoW(
            PCWSTR(wide.as_ptr()),
            SE_FILE_OBJECT,
            DACL_SECURITY_INFORMATION,
            None,
            None,
            Some(&mut dacl),
            None,
            &mut descriptor,
        )
        .ok()
        .unwrap();
        let mut size = ACL_SIZE_INFORMATION::default();
        GetAclInformation(
            dacl,
            (&mut size as *mut ACL_SIZE_INFORMATION).cast(),
            std::mem::size_of::<ACL_SIZE_INFORMATION>() as u32,
            AclSizeInformation,
        )
        .unwrap();
        assert_eq!(size.AceCount, 1);
        let mut ace: *mut core::ffi::c_void = std::ptr::null_mut();
        GetAce(dacl, 0, &mut ace).unwrap();
        let ace = ace.cast::<ACCESS_ALLOWED_ACE>();
        let sid = PSID(std::ptr::addr_of_mut!((*ace).SidStart).cast());
        assert!(EqualSid(sid, me).is_ok());
        let _ = LocalFree(Some(HLOCAL(descriptor.0)));
    }
    assert_eq!(std::fs::read(&path).unwrap(), b"new");
    std::fs::remove_dir_all(&dir).unwrap();
}

/// A fresh directory for one test case under the system temp dir.
fn scratch_dir(case: &str) -> std::path::PathBuf {
    let dir = std::env::temp_dir().join(format!("ah-frpc-{case}-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&dir);
    dir
}

#[test]
fn remap_visitors_config_exports_the_identity_whenever_the_checked_table_has_tls() {
    let dotted = server_toml_with(
        TLS_BLOCK,
        "transport.tls.enable = true\n\
         transport.tls.trustedCaFile = \"{{IDENTITY_DIR}}/ca.crt\"\n\
         transport.tls.certFile = \"{{IDENTITY_DIR}}/cert.pem\"\n\
         transport.tls.keyFile = \"{{IDENTITY_DIR}}/key.pem\"\n",
    );
    let inline = server_toml_with(
        TLS_BLOCK,
        "transport = { tls = { enable = true, certFile = \"{{IDENTITY_DIR}}/cert.pem\" } }\n",
    );
    let without_tls = server_toml_with(TLS_BLOCK, "");
    // A value that spells the header does not make a TLS table.
    let header_in_a_value = without_tls.replacen(
        "secretKey = \"s3cr3t\"",
        "secretKey = \"[transport.tls]\"",
        1,
    );
    assert_ne!(
        header_in_a_value, without_tls,
        "fixture lacks the secretKey"
    );
    assert_eq!(
        parse(&dotted)["transport"],
        parse(SERVER_TOML)["transport"],
        "the dotted keys are the same table"
    );

    let (ctx, keyring) = enrolled(Path::new(""), migrated());
    for (case, server, exports) in [
        ("header", SERVER_TOML, true),
        ("dotted", dotted.as_str(), true),
        ("inline", inline.as_str(), true),
        ("without-tls", without_tls.as_str(), false),
        ("header-in-a-value", header_in_a_value.as_str(), false),
    ] {
        let dir = scratch_dir(&format!("identity-{case}"));

        write_visitor_config(&ctx, &dir, server, &head(7400, "c0ffee"))
            .unwrap_or_else(|e| panic!("{case}: {e}"));

        assert!(dir.join(VISITOR_CONFIG).is_file(), "{case}");
        let key = std::fs::read_to_string(dir.join("identity").join("key.pem")).ok();
        assert_eq!(key.as_deref(), exports.then_some("the key"), "{case}");
        std::fs::remove_dir_all(&dir).unwrap();
    }

    // Without an enrolled identity a TLS table in dotted keys stops the start with the hint.
    keyring.delete("enroll|key").unwrap();
    // Deleted past enrollment, which holds what it read: read the keyring again.
    crate::enrollment::reload_identity(&ctx);
    let dir = scratch_dir("identity-missing");
    let error = write_visitor_config(&ctx, &dir, &dotted, &head(7400, "c0ffee")).unwrap_err();
    assert!(
        matches!(&error, AppError::Validation(hint) if hint == NO_IDENTITY_HINT),
        "{error}"
    );
    assert!(!dir.join(VISITOR_CONFIG).exists());

    // A locked keyring is no missing certificate: enrolling again would not help.
    keyring.lock();
    crate::enrollment::reload_identity(&ctx);
    let error = write_visitor_config(&ctx, &dir, &dotted, &head(7400, "c0ffee")).unwrap_err();
    assert_eq!(error.code(), "ERR_KEYRING", "{error}");
    assert!(!dir.join(VISITOR_CONFIG).exists());
    let _ = std::fs::remove_dir_all(&dir);
}

// The lines of frp v0.72.0's login loop (client/service.go:369, :380, :389), with the
// prefix frpc's console log puts before them.
const TRY: &str = "2026-11-27 09:00:00.000 [I] [client/service.go:369] try to connect to server...";
const REFUSED: &str = "2026-11-27 09:00:00.100 [W] [client/service.go:380] connect to server error: dial tcp 192.0.2.1:7000: connect: connection refused";
const SUCCESS: &str = "2026-11-27 09:00:01.000 [I] [client/service.go:389] [3f2a] login to server success, get run id [3f2a]";

#[test]
fn the_log_of_frpc_tells_the_sign_in() {
    use TunnelLogin::*;
    let walk = |lines: &[&str]| lines.iter().fold(Connecting, |now, l| login_after(now, l));
    assert_eq!(walk(&[TRY]), Connecting);
    assert_eq!(walk(&[TRY, SUCCESS]), LoggedIn);
    assert_eq!(walk(&[TRY, REFUSED]), NoContact);
    // Every retry starts with "try to connect": no contact stays until one succeeds.
    assert_eq!(walk(&[TRY, REFUSED, TRY]), NoContact);
    assert_eq!(walk(&[TRY, REFUSED, TRY, SUCCESS]), LoggedIn);
    // A lost sign-in: frpc logs in again.
    assert_eq!(walk(&[TRY, SUCCESS, TRY]), Connecting);
    assert_eq!(
        walk(&[TRY, SUCCESS, "admin server listen on 127.0.0.1:7400"]),
        LoggedIn
    );
}

#[test]
fn only_the_log_of_the_current_frpc_counts() {
    let mut p = FrpcProcess::new();
    p.generation = 2;
    p.login = Some(TunnelLogin::Connecting);
    p.observe_log(1, SUCCESS);
    assert_eq!(p.login, Some(TunnelLogin::Connecting), "stale generation");
    p.observe_log(2, SUCCESS);
    assert_eq!(p.login, Some(TunnelLogin::LoggedIn));

    assert!(p.retire().is_none());
    assert_eq!(p.login, None, "a stop forgets the sign-in");
    p.observe_log(2, REFUSED);
    assert_eq!(
        p.login, None,
        "the stopped frpc's last lines change nothing"
    );

    p.login = Some(TunnelLogin::LoggedIn);
    assert!(p.reconcile_terminated(3));
    assert_eq!(p.login, None);
}

#[test]
fn reconcile_terminated_clears_state_only_for_the_current_generation() {
    let mut p = FrpcProcess::new();
    p.generation = 5;
    p.visitor_name = Some("v".to_string());
    p.connected_since = Some("2026-01-01T00:00:00Z".to_string());

    // A stale Terminated (older generation, from a restarted-away process) must NOT wipe the
    // current state (4.29).
    p.reconcile_terminated(3);
    assert!(
        p.visitor_name.is_some(),
        "stale generation must not reconcile"
    );
    assert!(p.connected_since.is_some());

    // The current generation's Terminated clears it, so a later restart isn't blocked with
    // "frpc laeuft bereits".
    p.reconcile_terminated(5);
    assert!(p.visitor_name.is_none());
    assert!(p.connected_since.is_none());
}

#[test]
fn stale_terminated_is_not_announced_while_a_newer_frpc_runs() {
    // stop→start: the killed process was generation 1, generation 2 runs now.
    let mut p = FrpcProcess::new();
    p.generation = 2;
    p.visitor_name = Some("v".to_string());
    p.connected_since = Some("2026-01-01T00:00:00Z".to_string());

    // The old process's late Terminated must not reach the UI, which would show the running
    // tunnel as disconnected; the state stays.
    assert!(
        !p.reconcile_terminated(1),
        "stale generation must not be announced"
    );
    assert!(p.visitor_name.is_some());
    assert!(p.connected_since.is_some());

    // The running process's own Terminated is announced.
    assert!(
        p.reconcile_terminated(2),
        "current generation must be announced"
    );
}

#[test]
fn stop_makes_a_late_terminated_stale() {
    // Generation 1 runs; the user stops it.
    let mut p = FrpcProcess::new();
    p.generation = 1;
    p.visitor_name = Some("v".to_string());
    p.connected_since = Some("2026-01-01T00:00:00Z".to_string());

    assert!(p.retire().is_none(), "no child in a unit test");
    assert!(p.visitor_name.is_none());
    assert!(p.connected_since.is_none());

    // The stopped process's Terminated arrives after the stop: it must not reach the UI,
    // which would turn the idle indicator into "disconnected" (R-0389).
    assert!(
        !p.reconcile_terminated(1),
        "a stopped process's Terminated must be stale"
    );
}

#[test]
fn stale_error_is_not_announced_while_a_newer_frpc_runs() {
    // stop→start: the killed process was generation 1, generation 2 runs now.
    let mut p = FrpcProcess::new();
    p.generation = 2;
    p.visitor_name = Some("v".to_string());
    p.connected_since = Some("2026-01-01T00:00:00Z".to_string());

    // The old process's late Error must not reach the UI, which would show the running
    // tunnel as disconnected (R-0390); the check leaves the state alone.
    assert!(!p.is_current(1), "stale generation must not be announced");
    assert!(p.visitor_name.is_some());
    assert!(p.connected_since.is_some());

    // The running process's own Error is announced.
    assert!(p.is_current(2), "current generation must be announced");

    // After a stop no process is current: even the last one's Error is stale.
    p.retire();
    assert!(!p.is_current(2), "a stopped process's Error must be stale");
}

/// What the server's generate_visitor_toml sends: dotted auth keys, the TLS table, two
/// visitors.
const SERVER_TOML: &str = r#"serverAddr = "frps.example.net"
serverPort = 7000
user = "ops-admin"

auth.method = "token"
auth.token = "sekret"

[transport.tls]
enable = true
trustedCaFile = "{{IDENTITY_DIR}}/ca.crt"
certFile = "{{IDENTITY_DIR}}/cert.pem"
keyFile = "{{IDENTITY_DIR}}/key.pem"

[[visitors]]
name = "db-visitor"
type = "stcp"
serverName = "db"
serverUser = "srv-a"
secretKey = "s3cr3t"
bindAddr = "127.0.0.1"
bindPort = 6000

[[visitors]]
name = "web-visitor"
type = "stcp"
serverName = "web"
serverUser = "srv-b"
secretKey = "w3b"
bindAddr = "127.0.0.1"
bindPort = 6001
"#;

fn parse(toml: &str) -> toml::Value {
    toml::from_str(toml).unwrap()
}

/// The `[transport.tls]` block of the server's `_tls_client_block`, as it stands in
/// SERVER_TOML.
const TLS_BLOCK: &str = "\n[transport.tls]\n\
     enable = true\n\
     trustedCaFile = \"{{IDENTITY_DIR}}/ca.crt\"\n\
     certFile = \"{{IDENTITY_DIR}}/cert.pem\"\n\
     keyFile = \"{{IDENTITY_DIR}}/key.pem\"\n";

/// SERVER_TOML with the first `from` replaced; a fixture without `from` fails the test
/// instead of silently comparing two equal configs.
fn server_toml_with(from: &str, to: &str) -> String {
    assert!(SERVER_TOML.contains(from), "fixture lacks {from:?}");
    SERVER_TOML.replacen(from, to, 1)
}

/// [`server_toml_with`], parsed.
fn changed(from: &str, to: &str) -> toml::Value {
    parse(&server_toml_with(from, to))
}

fn bundle(toml: &str, frps_tls_name: Option<&str>) -> VisitorBundle {
    VisitorBundle {
        toml: toml.to_string(),
        frps_tls_name: frps_tls_name.map(str::to_string),
    }
}

/// `transport.tls.serverName` of a parsed config.
fn tls_server_name(config: &toml::Value) -> Option<&str> {
    config["transport"]["tls"].get("serverName")?.as_str()
}

#[test]
fn visitor_bundle_reads_the_frps_name_and_does_without_it() {
    let named: VisitorBundle =
        serde_json::from_str(r#"{"toml":"x","pki":{},"frps_tls_name":"frps.adminhelper.invalid"}"#)
            .unwrap();
    assert_eq!(named.frps_tls_name.as_deref(), Some(FRPS_TLS_NAME));
    let older: VisitorBundle = serde_json::from_str(r#"{"toml":"x","pki":{}}"#).unwrap();
    assert_eq!(older.frps_tls_name, None);
}

#[test]
fn a_named_bundle_has_frpc_check_the_frps_name() {
    // R-1121: the name reaches the config frpc runs, the identity paths filled in beside it.
    let named = named_server_toml(&bundle(SERVER_TOML, Some(FRPS_TLS_NAME))).unwrap();
    assert_eq!(tls_server_name(&parse(&named)), Some(FRPS_TLS_NAME));
    let config = frpc_config(&named, "/data/identity", &head(7400, "c0ffee")).unwrap();
    let config = parse(&config);
    assert_eq!(tls_server_name(&config), Some(FRPS_TLS_NAME));
    assert_eq!(
        config["transport"]["tls"]["certFile"].as_str(),
        Some("/data/identity/cert.pem")
    );
    // The name is part of what frp reads only at start: a frpc without it restarts.
    assert_eq!(
        plan_refresh(Some(&parse(SERVER_TOML)), &parse(&named)),
        RefreshPlan::Restart
    );
}

#[test]
fn a_bundle_without_the_name_runs_as_before() {
    // An older server sends no name: the TOML stays as it is and frpc checks no name.
    let named = named_server_toml(&bundle(SERVER_TOML, None)).unwrap();
    assert_eq!(named, SERVER_TOML);
    let config = frpc_config(&named, "/data/identity", &head(7400, "c0ffee")).unwrap();
    assert_eq!(tls_server_name(&parse(&config)), None);
}

#[test]
fn a_bundle_naming_another_frps_is_refused() {
    for name in ["frps.example.net", "", "FRPS.ADMINHELPER.INVALID"] {
        assert!(
            named_server_toml(&bundle(SERVER_TOML, Some(name))).is_err(),
            "accepted: {name:?}"
        );
    }
    // Nor does a name the desktop did not set get through further down.
    let other = SERVER_TOML.replace(
        "enable = true\n",
        "enable = true\nserverName = \"frps.example.net\"\n",
    );
    assert_ne!(other, SERVER_TOML);
    assert!(frpc_config(&other, "/data/identity", &head(7400, "c0ffee")).is_err());
    assert!(with_local_head(&other, 7400, "c0ffee").is_err());
}

#[test]
fn the_server_text_still_sets_no_server_name() {
    // The allow-list keeps refusing serverName in the server's own TOML, the desktop's name
    // included, with the field and without it.
    for value in [FRPS_TLS_NAME, "frps"] {
        let text = SERVER_TOML.replace(
            "enable = true\n",
            &format!("enable = true\nserverName = \"{value}\"\n"),
        );
        assert_ne!(text, SERVER_TOML);
        for field in [Some(FRPS_TLS_NAME), None] {
            assert!(
                named_server_toml(&bundle(&text, field)).is_err(),
                "accepted: {value:?} with {field:?}"
            );
        }
    }
}

#[test]
fn refresh_starts_when_no_frpc_runs() {
    assert_eq!(plan_refresh(None, &parse(SERVER_TOML)), RefreshPlan::Start);
}

#[test]
fn refresh_reloads_when_only_visitors_change() {
    let running = parse(SERVER_TOML);
    let added = format!(
        "{SERVER_TOML}\n[[visitors]]\nname = \"ssh-visitor\"\ntype = \"stcp\"\n\
         serverName = \"ssh\"\nsecretKey = \"k\"\nbindAddr = \"127.0.0.1\"\nbindPort = 6002\n"
    );
    let second = SERVER_TOML
        .find("[[visitors]]\nname = \"web-visitor\"")
        .unwrap();
    for (case, next) in [
        ("visitor added", parse(&added)),
        ("visitor gone", parse(&SERVER_TOML[..second])),
        (
            "secret changed",
            changed("secretKey = \"s3cr3t\"", "secretKey = \"n3w\""),
        ),
        (
            "port changed",
            changed("bindPort = 6000", "bindPort = 6100"),
        ),
        (
            "server user changed",
            changed("serverUser = \"srv-a\"", "serverUser = \"srv-c\""),
        ),
    ] {
        assert_eq!(
            plan_refresh(Some(&running), &next),
            RefreshPlan::Reload,
            "{case}"
        );
    }
}

#[test]
fn refresh_restarts_when_the_common_part_changes() {
    let running = parse(SERVER_TOML);
    let token_and_visitor = SERVER_TOML
        .replacen("auth.token = \"sekret\"", "auth.token = \"rotated\"", 1)
        .replacen("bindPort = 6000", "bindPort = 6100", 1);
    for (case, next) in [
        (
            "token rotated",
            changed("auth.token = \"sekret\"", "auth.token = \"rotated\""),
        ),
        (
            "serverAddr",
            changed(
                "serverAddr = \"frps.example.net\"",
                "serverAddr = \"frps2.example.net\"",
            ),
        ),
        (
            "serverPort",
            changed("serverPort = 7000", "serverPort = 7001"),
        ),
        (
            "user",
            changed("user = \"ops-admin\"", "user = \"other-admin\""),
        ),
        ("transport", changed("enable = true", "enable = false")),
        // A restart applies the visitors too; a reload would miss the token.
        ("token and a visitor", parse(&token_and_visitor)),
    ] {
        assert_eq!(
            plan_refresh(Some(&running), &next),
            RefreshPlan::Restart,
            "{case}"
        );
    }
}

#[test]
fn refresh_leaves_the_same_config_unchanged_however_it_is_formatted() {
    let running = parse(SERVER_TOML);
    assert_eq!(
        plan_refresh(Some(&running), &parse(SERVER_TOML)),
        RefreshPlan::Unchanged
    );

    // The same values: tables instead of dotted keys and the other way round, an inline
    // array, other key order and spacing, a comment.
    let reformatted = r#"# reformatted
user="ops-admin"
serverPort=7000
serverAddr="frps.example.net"
transport.tls.keyFile = "{{IDENTITY_DIR}}/key.pem"
transport.tls.certFile = "{{IDENTITY_DIR}}/cert.pem"
transport.tls.trustedCaFile = "{{IDENTITY_DIR}}/ca.crt"
transport.tls.enable = true
visitors = [
  { bindPort = 6000, bindAddr = "127.0.0.1", secretKey = "s3cr3t", serverUser = "srv-a", serverName = "db", type = "stcp", name = "db-visitor" },
  { name = "web-visitor", type = "stcp", serverName = "web", serverUser = "srv-b", secretKey = "w3b", bindAddr = "127.0.0.1", bindPort = 6001 },
]

[auth]
token = "sekret"
method = "token"
"#;
    assert_eq!(
        plan_refresh(Some(&running), &parse(reformatted)),
        RefreshPlan::Unchanged
    );
}

#[test]
fn refresh_head_puts_login_retry_and_the_admin_password_in_the_root() {
    let config = parse(&with_local_head(SERVER_TOML, 7400, "c0ffee").unwrap());

    assert_eq!(
        config.get("loginFailExit"),
        Some(&toml::Value::Boolean(false))
    );
    let web = config.get("webServer").expect("webServer in the root");
    assert_eq!(web.get("addr").and_then(|v| v.as_str()), Some("127.0.0.1"));
    assert_eq!(web.get("port").and_then(|v| v.as_integer()), Some(7400));
    assert_eq!(
        web.get("user").and_then(|v| v.as_str()),
        Some("adminhelper")
    );
    // Without a password frp serves the admin API, frps token and secretKeys included,
    // to every local process.
    assert_eq!(web.get("password").and_then(|v| v.as_str()), Some("c0ffee"));

    // Apart from the head, the server TOML arrives as sent: nothing slid into a table.
    let mut rest = config.as_table().unwrap().clone();
    rest.remove("loginFailExit");
    rest.remove("webServer");
    assert_eq!(toml::Value::Table(rest), parse(SERVER_TOML));
}

#[test]
fn refresh_head_keeps_rejecting_a_server_that_sends_its_own() {
    for evil in [
        format!("loginFailExit = true\n{SERVER_TOML}"),
        format!("webServer.port = 7500\n{SERVER_TOML}"),
        format!("{SERVER_TOML}\n[webServer]\naddr = \"0.0.0.0\"\npassword = \"\"\n"),
    ] {
        assert!(
            with_local_head(&evil, 7400, "c0ffee").is_err(),
            "accepted: {evil}"
        );
    }
}

#[test]
fn refresh_404_means_no_tunnels() {
    assert!(!carries_bundle(reqwest::StatusCode::NOT_FOUND).unwrap());
    assert!(carries_bundle(reqwest::StatusCode::OK).unwrap());
}

#[test]
fn refresh_403_means_no_tunnels() {
    assert!(!carries_bundle(reqwest::StatusCode::FORBIDDEN).unwrap());
}

#[test]
fn refresh_500_and_every_other_failure_is_an_error() {
    for code in [500, 502, 503, 401] {
        let status = reqwest::StatusCode::from_u16(code).unwrap();
        assert!(carries_bundle(status).is_err(), "{status}");
    }
}

/// An HTTP/1.1 reply with `status` and `body` that closes the connection.
fn reply(status: &str, body: &str) -> String {
    format!(
        "HTTP/1.1 {status}\r\ncontent-length: {}\r\nconnection: close\r\n\r\n{body}",
        body.len()
    )
}

/// Answer one HTTP request on a fresh loopback port with `reply`; the task yields the
/// request head as received.
async fn serve_one(reply: String) -> (u16, tokio::task::JoinHandle<String>) {
    use tokio::io::{AsyncReadExt, AsyncWriteExt};

    let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
    let port = listener.local_addr().unwrap().port();
    let task = tokio::spawn(async move {
        let (mut tcp, _) = listener.accept().await.unwrap();
        let mut head = Vec::new();
        let mut buf = [0u8; 1024];
        while !head.windows(4).any(|w| w == b"\r\n\r\n") {
            let n = tcp.read(&mut buf).await.unwrap();
            if n == 0 {
                break;
            }
            head.extend_from_slice(&buf[..n]);
        }
        tcp.write_all(reply.as_bytes()).await.unwrap();
        let _ = tcp.shutdown().await;
        String::from_utf8_lossy(&head).into_owned()
    });
    (port, task)
}

fn head(port: u16, password: &str) -> LocalHead {
    LocalHead {
        port,
        password: zeroize::Zeroizing::new(password.to_string()),
    }
}

/// Records what a reconciliation writes and spawns.
struct FakeSidecar {
    /// Every write: the server TOML and the head it went behind.
    writes: RefCell<Vec<(String, LocalHead)>>,
    spawns: Cell<u32>,
    /// Dirs of its own that nobody makes: the fake writes nothing to disk.
    run_dir: PathBuf,
    data_dir: PathBuf,
}

impl Default for FakeSidecar {
    fn default() -> Self {
        static NEXT: AtomicU32 = AtomicU32::new(0);
        let n = NEXT.fetch_add(1, Ordering::Relaxed);
        Self {
            writes: RefCell::default(),
            spawns: Cell::default(),
            run_dir: scratch_dir(&format!("run-{n}")),
            data_dir: scratch_dir(&format!("data-{n}")),
        }
    }
}

impl Sidecar for FakeSidecar {
    fn run_dir(&self) -> &Path {
        &self.run_dir
    }

    fn data_dir(&self) -> &Path {
        &self.data_dir
    }

    fn write(&self, server_toml: &str, head: &LocalHead) -> Result<(), AppError> {
        self.writes
            .borrow_mut()
            .push((server_toml.to_string(), head.clone()));
        Ok(())
    }

    fn spawn(
        &self,
        _state: &FrpcState,
        process: &mut FrpcProcess,
        applied: Applied,
    ) -> Result<(), AppError> {
        // What start_frpc does to the state, without a process.
        process.generation += 1;
        process.connected_since = Some(format!("spawn {}", process.generation));
        process.applied = Some(applied);
        self.spawns.set(self.spawns.get() + 1);
        Ok(())
    }
}

/// The workspace of the tests' reconciliations, so the owner of their visitors' ports.
const OWNER: &str = "test";

/// The process of the enrolled workspace [`OWNER`] on a fresh app data dir with the port map
/// in it, removed again on drop.
struct TempPorts {
    dir: std::path::PathBuf,
    registry: PortRegistry,
    ctx: AppContext,
}

impl TempPorts {
    fn new() -> Self {
        static NEXT: AtomicU32 = AtomicU32::new(0);
        let dir = scratch_dir(&format!("ports-{}", NEXT.fetch_add(1, Ordering::Relaxed)));
        let registry = PortRegistry::new(&dir);
        let ctx = enrolled(&dir, crate::workspace::Workspace::for_test(OWNER)).0;
        Self { dir, registry, ctx }
    }
}

impl Drop for TempPorts {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.dir);
    }
}

/// A port someone else listens on while the listener lives.
fn taken_port() -> (TcpListener, u16) {
    let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
    let port = listener.local_addr().unwrap().port();
    (listener, port)
}

/// `server`, SERVER_TOML or a variant, with db-visitor at `db` and web-visitor at `web`
/// instead of 6000 and 6001.
fn at_ports(server: &str, [db, web]: [u16; 2]) -> String {
    for port in ["bindPort = 6000\n", "bindPort = 6001\n"] {
        assert!(server.contains(port), "fixture lacks {port:?}");
    }
    server
        .replacen("bindPort = 6000\n", &format!("bindPort = {db}\n"), 1)
        .replacen("bindPort = 6001\n", &format!("bindPort = {web}\n"), 1)
}

/// What frpc gets for `server`, SERVER_TOML or a variant, with its visitors at `locals`: the
/// text the serializer writes.
fn written_at(server: &str, locals: [u16; 2]) -> String {
    toml::to_string(&parse(&at_ports(server, locals))).unwrap()
}

fn binding(name: &str, server_port: u16, local_port: u16) -> VisitorBinding {
    VisitorBinding {
        name: name.to_string(),
        server_port,
        local_port,
    }
}

/// The bindings of SERVER_TOML's visitors at `locals`.
fn bindings_at([db, web]: [u16; 2]) -> Vec<VisitorBinding> {
    vec![
        binding("db-visitor", 6000, db),
        binding("web-visitor", 6001, web),
    ]
}

const SERVER_URL: &str = "https://ah.example.net";

fn signed_in(server_url: &str, username: &str) -> SignedIn {
    SignedIn {
        server_url: server_url.to_string(),
        username: username.to_string(),
        allow_self_signed: false,
    }
}

/// The sign-in the bundles of the tests are fetched for, unless one says otherwise.
fn ops_admin() -> SignedIn {
    signed_in(SERVER_URL, "ops-admin")
}

/// A frpc of the tests that runs: the state, the port map that gave its visitors their local
/// ports, and the listeners it holds on them, as a real frpc would.
struct Running {
    state: FrpcState,
    ports: TempPorts,
    /// The local ports of db-visitor and web-visitor, never their server ports.
    locals: [u16; 2],
    _listeners: [TcpListener; 2],
}

/// A state whose frpc, generation 1, applied `server`, SERVER_TOML or a variant, behind `head`,
/// with its visitors at local ports of their own, for [`ops_admin`].
fn running(server: &str, head: LocalHead) -> Running {
    let listeners = [taken_port(), taken_port()];
    let locals = [listeners[0].1, listeners[1].1];
    let ports = TempPorts::new();
    ports.registry.seed(
        OWNER,
        &[
            ("db-visitor", 6000, locals[0]),
            ("web-visitor", 6001, locals[1]),
        ],
    );
    let mut process = FrpcProcess::new();
    process.generation = 1;
    process.connected_since = Some("spawn 1".to_string());
    process.applied = Some(Applied {
        server: parse(&at_ports(server, locals)),
        bindings: bindings_at(locals),
        head,
        who: ops_admin(),
    });
    Running {
        state: Arc::new(Mutex::new(process)),
        ports,
        locals,
        _listeners: listeners.map(|(listener, _)| listener),
    }
}

fn idle() -> FrpcState {
    Arc::new(Mutex::new(FrpcProcess::new()))
}

fn lock(state: &FrpcState) -> MutexGuard<'_, FrpcProcess> {
    state.lock().unwrap()
}

/// SERVER_TOML with one visitor's secret changed: a reload. A moved server port is none: the
/// visitor keeps its local port.
fn changed_visitor() -> String {
    server_toml_with("secretKey = \"s3cr3t\"", "secretKey = \"n3w\"")
}

#[tokio::test]
async fn refresh_reload_asks_the_admin_api_with_basic_auth() {
    let (port, request) = serve_one(reply("200 OK", "")).await;

    request_reload(&head(port, "c0ffee")).await.unwrap();

    let request = request.await.unwrap();
    assert!(
        request.starts_with("GET /api/reload HTTP/1.1\r\n"),
        "{request}"
    );
    let authorization = request.lines().find_map(|line| {
        let (name, value) = line.split_once(':')?;
        name.eq_ignore_ascii_case("authorization")
            .then_some(value.trim())
    });
    // base64("adminhelper:c0ffee")
    assert_eq!(authorization, Some("Basic YWRtaW5oZWxwZXI6YzBmZmVl"));
}

#[tokio::test]
async fn refresh_reload_fails_on_an_error_reply_and_without_frpc() {
    for status in ["500 Internal Server Error", "401 Unauthorized"] {
        let (port, _request) = serve_one(reply(status, "")).await;
        assert!(
            request_reload(&head(port, "c0ffee")).await.is_err(),
            "{status}"
        );
    }
    let (_reserved, port) = crate::test_tls::refused_port();
    assert!(request_reload(&head(port, "c0ffee")).await.is_err());
}

#[tokio::test]
async fn refresh_reloads_behind_the_running_head_and_keeps_the_process() {
    let (port, request) = serve_one(reply("200 OK", "")).await;
    let running = running(SERVER_TOML, head(port, "c0ffee"));
    let state = &running.state;
    let sidecar = FakeSidecar::default();
    let next = changed_visitor();

    let outcome = reconcile(
        &running.ports.ctx,
        state,
        &sidecar,
        Some(&next),
        ops_admin(),
        1,
    )
    .await
    .unwrap();

    assert_eq!(outcome, RefreshOutcome::Reloaded);
    assert!(request.await.unwrap().starts_with("GET /api/reload "));
    let writes = sidecar.writes.borrow();
    assert_eq!(writes.len(), 1);
    // frpc reads the server TOML with the visitors at their local ports.
    assert_eq!(writes[0].0, written_at(&next, running.locals));
    assert_eq!(
        (writes[0].1.port, writes[0].1.password.as_str()),
        (port, "c0ffee")
    );
    assert_eq!(sidecar.spawns.get(), 0);
    let process = lock(state);
    assert_eq!(process.generation, 1);
    assert_eq!(process.connected_since.as_deref(), Some("spawn 1"));
    let applied = process.applied.as_ref().unwrap();
    assert_eq!(applied.server, parse(&at_ports(&next, running.locals)));
    assert_eq!(applied.bindings, bindings_at(running.locals));
}

#[tokio::test]
async fn refresh_reload_failure_restarts_with_a_new_head() {
    // Nothing answers on the admin API port the running frpc was given.
    let (_reserved, port) = crate::test_tls::refused_port();
    let running = running(SERVER_TOML, head(port, "c0ffee"));
    let state = &running.state;
    let sidecar = FakeSidecar::default();
    let next = changed_visitor();

    let outcome = reconcile(
        &running.ports.ctx,
        state,
        &sidecar,
        Some(&next),
        ops_admin(),
        1,
    )
    .await
    .unwrap();

    assert_eq!(outcome, RefreshOutcome::Restarted);
    let writes = sidecar.writes.borrow();
    assert_eq!(writes.len(), 2, "the reload's write, then the restart's");
    let (old, new) = (&writes[0].1, &writes[1].1);
    assert_eq!((old.port, old.password.as_str()), (port, "c0ffee"));
    assert_ne!(new.port, port, "a restart takes a new port");
    assert_ne!(new.password, old.password, "a restart takes a new password");
    assert_eq!(writes[1].0, written_at(&next, running.locals));
    assert_eq!(sidecar.spawns.get(), 1);
    let process = lock(state);
    assert_eq!(process.generation, 3, "retired to 2, spawned as 3");
    let applied = process.applied.as_ref().unwrap();
    assert_eq!(applied.server, parse(&at_ports(&next, running.locals)));
    assert_eq!(applied.bindings, bindings_at(running.locals));
}

#[tokio::test]
async fn refresh_starts_and_restarts_behind_a_new_head_each() {
    let state = idle();
    let ports = TempPorts::new();
    // The port map of an earlier run; nothing listens on its ports now.
    let locals = {
        let free = [taken_port(), taken_port()];
        [free[0].1, free[1].1]
    };
    ports.registry.seed(
        OWNER,
        &[
            ("db-visitor", 6000, locals[0]),
            ("web-visitor", 6001, locals[1]),
        ],
    );
    let sidecar = FakeSidecar::default();

    let outcome = reconcile(
        &ports.ctx,
        &state,
        &sidecar,
        Some(SERVER_TOML),
        ops_admin(),
        0,
    )
    .await
    .unwrap();
    assert_eq!(outcome, RefreshOutcome::Started);

    let rotated = SERVER_TOML.replacen("auth.token = \"sekret\"", "auth.token = \"rotated\"", 1);
    let since = lock(&state).generation;
    let outcome = reconcile(
        &ports.ctx,
        &state,
        &sidecar,
        Some(&rotated),
        ops_admin(),
        since,
    )
    .await
    .unwrap();
    assert_eq!(outcome, RefreshOutcome::Restarted);

    assert_eq!(sidecar.spawns.get(), 2);
    let writes = sidecar.writes.borrow();
    assert_eq!(writes.len(), 2);
    assert_ne!(writes[0].1.password, writes[1].1.password);
    assert_eq!(writes[0].0, written_at(SERVER_TOML, locals));
    assert_eq!(writes[1].0, written_at(&rotated, locals));
    assert_eq!(
        lock(&state).applied.as_ref().unwrap().server,
        parse(&at_ports(&rotated, locals))
    );
}

#[tokio::test]
async fn refresh_leaves_an_unchanged_config_alone() {
    // The running frpc holds its visitors' ports: they must not read as taken.
    let running = running(SERVER_TOML, head(1, "c0ffee"));
    let state = &running.state;
    let sidecar = FakeSidecar::default();

    let outcome = reconcile(
        &running.ports.ctx,
        state,
        &sidecar,
        Some(SERVER_TOML),
        ops_admin(),
        1,
    )
    .await
    .unwrap();

    assert_eq!(outcome, RefreshOutcome::Unchanged);
    assert!(sidecar.writes.borrow().is_empty());
    assert_eq!(sidecar.spawns.get(), 0);
    assert_eq!(lock(state).generation, 1);
    assert_eq!(tunnel_status(state).bindings, bindings_at(running.locals));
}

#[tokio::test]
async fn refresh_gives_frpc_a_fallback_port_for_a_taken_server_port_and_keeps_it() {
    let state = idle();
    let ports = TempPorts::new();
    let sidecar = FakeSidecar::default();
    // Someone else listens on both server ports.
    let (db_holder, db) = taken_port();
    let (web_holder, web) = taken_port();
    let server = at_ports(SERVER_TOML, [db, web]);

    let outcome = reconcile(&ports.ctx, &state, &sidecar, Some(&server), ops_admin(), 0)
        .await
        .unwrap();

    assert_eq!(outcome, RefreshOutcome::Started);
    let bindings = tunnel_status(&state).bindings;
    assert_eq!(bindings.len(), 2, "{bindings:?}");
    let locals = [bindings[0].local_port, bindings[1].local_port];
    for local in locals {
        assert!(FALLBACK_PORTS.contains(&local), "{bindings:?}");
    }
    assert_ne!(locals[0], locals[1]);
    assert_eq!(
        bindings,
        [
            binding("db-visitor", db, locals[0]),
            binding("web-visitor", web, locals[1]),
        ]
    );
    assert_eq!(
        sidecar.writes.borrow()[0].0,
        written_at(SERVER_TOML, locals)
    );

    // The server ports are free again; the visitors keep their ports all the same, so the
    // same server TOML changes nothing.
    drop((db_holder, web_holder));
    let since = lock(&state).generation;
    let outcome = reconcile(
        &ports.ctx,
        &state,
        &sidecar,
        Some(&server),
        ops_admin(),
        since,
    )
    .await
    .unwrap();

    assert_eq!(outcome, RefreshOutcome::Unchanged);
    assert_eq!(sidecar.writes.borrow().len(), 1);
    assert_eq!(sidecar.spawns.get(), 1);
    assert_eq!(tunnel_status(&state).bindings, bindings);
}

#[tokio::test]
async fn refresh_moves_an_own_port_someone_took_while_no_frpc_ran() {
    // An earlier run gave db-visitor its server port; then someone else took it.
    let (_holder, port) = taken_port();
    let second = SERVER_TOML
        .find("[[visitors]]\nname = \"web-visitor\"")
        .unwrap();
    let server =
        SERVER_TOML[..second].replacen("bindPort = 6000\n", &format!("bindPort = {port}\n"), 1);
    let ports = TempPorts::new();
    ports.registry.seed(OWNER, &[("db-visitor", port, port)]);
    let state = idle();
    let sidecar = FakeSidecar::default();

    let outcome = reconcile(&ports.ctx, &state, &sidecar, Some(&server), ops_admin(), 0)
        .await
        .unwrap();

    assert_eq!(outcome, RefreshOutcome::Started);
    let bindings = tunnel_status(&state).bindings;
    assert_eq!(bindings.len(), 1, "{bindings:?}");
    let local = bindings[0].local_port;
    assert_ne!(local, port);
    assert!(FALLBACK_PORTS.contains(&local), "{bindings:?}");
    let written = parse(&sidecar.writes.borrow()[0].0);
    assert_eq!(
        written["visitors"][0]["bindPort"].as_integer(),
        Some(i64::from(local))
    );
}

#[tokio::test]
async fn refresh_takes_the_port_registry_owner_from_the_workspace() {
    // Two workspaces with the same visitors on one port map, as two processes run them.
    let ports = TempPorts::new();
    let server_ports = {
        let free = [taken_port(), taken_port()];
        [free[0].1, free[1].1]
    };
    let server = at_ports(SERVER_TOML, server_ports);
    let mut locals = Vec::new();
    for id in ["w-0000000a", "w-0000000b"] {
        let ctx = AppContext::of(&ports.dir, id);
        let state = idle();
        let sidecar = FakeSidecar::default();

        let outcome = reconcile(&ctx, &state, &sidecar, Some(&server), ops_admin(), 0)
            .await
            .unwrap();

        assert_eq!(outcome, RefreshOutcome::Started, "{id}");
        let bindings = tunnel_status(&state).bindings;
        locals.push([bindings[0].local_port, bindings[1].local_port]);
    }

    assert_eq!(locals[0], server_ports);
    for local in locals[1] {
        assert!(FALLBACK_PORTS.contains(&local), "{locals:?}");
    }
    let others = ports.registry.local_ports_of_others("w-0000000b");
    let mut others = others.unwrap().unwrap();
    others.sort_unstable();
    let mut first = locals[0];
    first.sort_unstable();
    assert_eq!(others, first);
}

#[tokio::test]
async fn refresh_without_a_workspace_starts_nothing_and_leaves_the_port_registry_alone() {
    // The launcher has no workspace, so nothing owns the visitors' ports.
    let dir = scratch_dir("no-workspace");
    let registry = PortRegistry::new(&dir);
    let state = idle();
    let sidecar = FakeSidecar::default();

    let launcher = AppContext::for_test(&dir, None);
    let result = reconcile(
        &launcher,
        &state,
        &sidecar,
        Some(SERVER_TOML),
        ops_admin(),
        0,
    )
    .await;

    let no_workspace = launcher.workspace().unwrap_err().to_string();
    assert_eq!(result.unwrap_err().to_string(), no_workspace);
    assert!(sidecar.writes.borrow().is_empty());
    assert_eq!(sidecar.spawns.get(), 0);
    assert!(lock(&state).applied.is_none());
    // No entry, for no owner.
    assert_eq!(registry.local_ports_of_others("").unwrap(), Some(vec![]));
    let _ = std::fs::remove_dir_all(&dir);
}

#[tokio::test]
async fn refresh_keeps_the_local_port_when_the_server_port_moves() {
    let running = running(SERVER_TOML, head(1, "c0ffee"));
    let state = &running.state;
    let sidecar = FakeSidecar::default();
    let moved = server_toml_with("bindPort = 6000", "bindPort = 6100");

    let outcome = reconcile(
        &running.ports.ctx,
        state,
        &sidecar,
        Some(&moved),
        ops_admin(),
        1,
    )
    .await
    .unwrap();

    // frpc's config stays as it is; only the binding learns the new server port.
    assert_eq!(outcome, RefreshOutcome::Unchanged);
    assert!(sidecar.writes.borrow().is_empty());
    assert_eq!(sidecar.spawns.get(), 0);
    let [db, web] = running.locals;
    assert_eq!(
        tunnel_status(state).bindings,
        [
            binding("db-visitor", 6100, db),
            binding("web-visitor", 6001, web)
        ]
    );
}

#[tokio::test]
async fn refresh_rejects_two_visitors_with_one_name() {
    // The name is the visitor's key in the port map.
    let twins = server_toml_with("name = \"web-visitor\"", "name = \"db-visitor\"");
    parse(&twins);
    let message = validate_visitor_toml(&twins).unwrap_err().to_string();
    assert!(!message.contains("db-visitor"), "{message}");
    assert!(frpc_config(&twins, "/data/app/identity", &head(7400, "c0ffee")).is_err());

    let running = running(SERVER_TOML, head(1, "c0ffee"));
    let state = &running.state;
    let sidecar = FakeSidecar::default();
    assert!(reconcile(
        &running.ports.ctx,
        state,
        &sidecar,
        Some(&twins),
        ops_admin(),
        1
    )
    .await
    .is_err());
    assert!(sidecar.writes.borrow().is_empty());
    let process = lock(state);
    assert_eq!(
        process.applied.as_ref().unwrap().server,
        parse(&at_ports(SERVER_TOML, running.locals))
    );
}

#[tokio::test]
async fn refresh_rejects_two_visitors_with_one_server_port() {
    // A target on loopback at that port would name two visitors at once.
    let twins = server_toml_with("bindPort = 6001", "bindPort = 6000");
    parse(&twins);
    let message = validate_visitor_toml(&twins).unwrap_err().to_string();
    assert!(!message.contains("6000"), "{message}");
    assert!(frpc_config(&twins, "/data/app/identity", &head(7400, "c0ffee")).is_err());

    let running = running(SERVER_TOML, head(1, "c0ffee"));
    let state = &running.state;
    let sidecar = FakeSidecar::default();
    assert!(reconcile(
        &running.ports.ctx,
        state,
        &sidecar,
        Some(&twins),
        ops_admin(),
        1
    )
    .await
    .is_err());
    assert!(sidecar.writes.borrow().is_empty());
    let process = lock(state);
    assert_eq!(
        process.applied.as_ref().unwrap().server,
        parse(&at_ports(SERVER_TOML, running.locals))
    );
    assert_eq!(process.bindings(), bindings_at(running.locals));
}

#[test]
fn refresh_writes_a_windows_identity_path_through_the_serializer() {
    // `\U` and `\A` are an invalid and a reserved escape in a basic string; the `'` rules out
    // a literal string. On Windows the backslashes separate directories, elsewhere they are
    // part of a name: the identity path holds them either way.
    let root = scratch_dir("windows-path");
    let data_dir = root.join(r"x\Users\O'Brien Test\AppData\Roaming\com.admincave.adminhelper");
    let (ctx, _) = enrolled(&root, migrated());

    write_visitor_config(
        &ctx,
        &data_dir,
        &written_at(SERVER_TOML, [23000, 23001]),
        &head(7400, "c0ffee"),
    )
    .unwrap();

    let written = std::fs::read_to_string(data_dir.join(VISITOR_CONFIG)).unwrap();
    let written = parse(&written);
    let identity_dir = data_dir.join("identity").to_string_lossy().into_owned();
    assert!(
        identity_dir.contains(r"\Users\O'Brien Test\AppData"),
        "{identity_dir}"
    );
    let expected = ["cert.pem", "key.pem", "ca.crt"].map(|file| format!("{identity_dir}/{file}"));
    assert_eq!(
        tls_paths(&written),
        expected.each_ref().map(|path| Some(path.as_str()))
    );
    assert_eq!(written["visitors"][1]["bindPort"].as_integer(), Some(23001));
    std::fs::remove_dir_all(&root).unwrap();
}

#[tokio::test]
async fn refresh_without_tunnels_stops_and_makes_the_old_process_stale() {
    let running = running(SERVER_TOML, head(1, "c0ffee"));
    let state = &running.state;
    let sidecar = FakeSidecar::default();

    let outcome = reconcile(&running.ports.ctx, state, &sidecar, None, ops_admin(), 1)
        .await
        .unwrap();

    assert_eq!(outcome, RefreshOutcome::Stopped);
    assert!(sidecar.writes.borrow().is_empty());
    assert_eq!(sidecar.spawns.get(), 0);
    let mut process = lock(state);
    assert!(process.applied.is_none());
    assert!(
        !process.reconcile_terminated(1),
        "the stopped frpc's Terminated must be stale"
    );
}

#[tokio::test]
async fn refresh_rejected_toml_leaves_the_running_frpc_alone() {
    let running = running(SERVER_TOML, head(1, "c0ffee"));
    let state = &running.state;
    let sidecar = FakeSidecar::default();
    let rejected = format!("{SERVER_TOML}\n[[proxies]]\nname = \"x\"\ntype = \"tcp\"\n");

    assert!(reconcile(
        &running.ports.ctx,
        state,
        &sidecar,
        Some(&rejected),
        ops_admin(),
        1
    )
    .await
    .is_err());

    assert!(sidecar.writes.borrow().is_empty());
    assert_eq!(sidecar.spawns.get(), 0);
    let process = lock(state);
    assert_eq!(process.generation, 1);
    assert_eq!(
        process.applied.as_ref().unwrap().server,
        parse(&at_ports(SERVER_TOML, running.locals))
    );
}

#[tokio::test]
async fn refresh_starts_nothing_after_a_stop_during_the_fetch() {
    let state = idle();
    let since = lock(&state).generation;
    // The user stops the tunnel while the bundle is on its way.
    lock(&state).retire();
    let ports = TempPorts::new();
    let sidecar = FakeSidecar::default();

    let outcome = reconcile(
        &ports.ctx,
        &state,
        &sidecar,
        Some(SERVER_TOML),
        ops_admin(),
        since,
    )
    .await
    .unwrap();

    assert_eq!(outcome, RefreshOutcome::Stopped);
    assert_eq!(sidecar.spawns.get(), 0);
    assert!(lock(&state).applied.is_none());
}

/// Stops the tunnel on its first write: the user's stop while a reload runs.
struct StopOnWrite {
    state: FrpcState,
    inner: FakeSidecar,
}

impl Sidecar for StopOnWrite {
    fn run_dir(&self) -> &Path {
        self.inner.run_dir()
    }

    fn data_dir(&self) -> &Path {
        self.inner.data_dir()
    }

    fn write(&self, server_toml: &str, head: &LocalHead) -> Result<(), AppError> {
        if self.inner.writes.borrow().is_empty() {
            lock(&self.state).retire();
        }
        self.inner.write(server_toml, head)
    }

    fn spawn(
        &self,
        state: &FrpcState,
        process: &mut FrpcProcess,
        applied: Applied,
    ) -> Result<(), AppError> {
        self.inner.spawn(state, process, applied)
    }
}

#[tokio::test]
async fn refresh_a_stop_during_the_reload_wins() {
    // The stopped frpc no longer answers the reload: the failed reload must not restart it.
    let (_reserved, gone) = crate::test_tls::refused_port();
    // The reload got through just before the stop: it must not count as reloaded.
    let (answered, _request) = serve_one(reply("200 OK", "")).await;
    for port in [gone, answered] {
        let running = running(SERVER_TOML, head(port, "c0ffee"));
        let state = &running.state;
        let sidecar = StopOnWrite {
            state: state.clone(),
            inner: FakeSidecar::default(),
        };

        let outcome = reconcile(
            &running.ports.ctx,
            state,
            &sidecar,
            Some(&changed_visitor()),
            ops_admin(),
            1,
        )
        .await
        .unwrap();

        assert_eq!(outcome, RefreshOutcome::Stopped, "admin API port {port}");
        assert_eq!(sidecar.inner.spawns.get(), 0);
        assert!(lock(state).applied.is_none());
    }
}

/// A migrated workspace: its keys carry no prefix.
fn migrated() -> crate::workspace::Workspace {
    crate::workspace::Workspace {
        legacy_keys: true,
        ..crate::workspace::Workspace::for_test("standard")
    }
}

/// The process of `workspace` on the app data dir `base` with a device identity, and its
/// keyring.
fn enrolled(base: &Path, workspace: crate::workspace::Workspace) -> (AppContext, MemoryKeyring) {
    let keyring = MemoryKeyring::default();
    let prefix = workspace.keyring_prefix();
    for (key, value) in [
        ("enroll|key", "the key"),
        ("enroll|cert", "the cert"),
        ("enroll|ca", "the ca"),
    ] {
        keyring.set(&format!("{prefix}{key}"), value).unwrap();
    }
    let ctx = AppContext::with_secrets(base, Some(workspace), keyring.clone());
    (ctx, keyring)
}

/// The names in `dir`, sorted; none in a dir that is not there.
fn names_in(dir: &Path) -> Vec<String> {
    let entries = match std::fs::read_dir(dir) {
        Ok(entries) => entries,
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => return Vec::new(),
        Err(e) => panic!("{}: {e}", dir.display()),
    };
    let mut names: Vec<String> = entries
        .map(|entry| entry.unwrap().file_name().to_string_lossy().into_owned())
        .collect();
    names.sort();
    names
}

/// Writes what frpc reads into `run/` of the workspace of `ctx` as the real sidecar
/// does ([`write_visitor_config`]) and spawns as [`FakeSidecar`] does. With `stop` it stops
/// the tunnel as its first write begins, with `fail_spawn` no frpc starts.
struct DiskSidecar {
    ctx: AppContext,
    inner: FakeSidecar,
    stop: Option<FrpcState>,
    fail_spawn: bool,
    /// What lay in the run dir as each write began.
    found: RefCell<Vec<Vec<String>>>,
}

impl DiskSidecar {
    fn new(ctx: &AppContext) -> Self {
        Self {
            ctx: ctx.clone(),
            inner: FakeSidecar {
                run_dir: runtime_dir(ctx).unwrap(),
                data_dir: ctx.base().to_path_buf(),
                ..FakeSidecar::default()
            },
            stop: None,
            fail_spawn: false,
            found: RefCell::default(),
        }
    }
}

impl Sidecar for DiskSidecar {
    fn run_dir(&self) -> &Path {
        self.inner.run_dir()
    }

    fn data_dir(&self) -> &Path {
        self.inner.data_dir()
    }

    fn write(&self, server_toml: &str, head: &LocalHead) -> Result<(), AppError> {
        let first = self.inner.writes.borrow().is_empty();
        if let Some(state) = self.stop.as_ref().filter(|_| first) {
            lock(state).retire();
        }
        self.found.borrow_mut().push(names_in(self.run_dir()));
        write_visitor_config(&self.ctx, self.run_dir(), server_toml, head)?;
        self.inner.write(server_toml, head)
    }

    fn spawn(
        &self,
        state: &FrpcState,
        process: &mut FrpcProcess,
        applied: Applied,
    ) -> Result<(), AppError> {
        if self.fail_spawn {
            return Err(AppError::Connection("frpc did not start".to_string()));
        }
        self.inner.spawn(state, process, applied)
    }
}

#[test]
fn runtime_files_lie_in_the_run_dir_of_the_workspace() {
    let base = scratch_dir("run-of-the-workspace");
    // The launcher has no workspace, so no run dir and no tunnel.
    let launcher = AppContext::for_test(&base, None);
    let no_workspace = launcher.workspace().unwrap_err().to_string();
    assert_eq!(
        runtime_dir(&launcher).unwrap_err().to_string(),
        no_workspace
    );

    let (ctx, _) = enrolled(&base, crate::workspace::Workspace::for_test("w-0000000c"));
    let run = runtime_dir(&ctx).unwrap();
    assert_eq!(run, base.join("workspaces").join("w-0000000c").join("run"));

    write_visitor_config(
        &ctx,
        &run,
        &written_at(SERVER_TOML, [23000, 23001]),
        &head(7400, "c0ffee"),
    )
    .unwrap();

    assert_eq!(names_in(&run), ["identity", VISITOR_CONFIG]);
    let key = std::fs::read_to_string(run.join("identity").join("key.pem")).unwrap();
    assert_eq!(key, "the key");
    // Nothing of the tunnel lies in the app data dir itself.
    assert_eq!(names_in(&base), ["workspaces"]);
    let written = parse(&std::fs::read_to_string(run.join(VISITOR_CONFIG)).unwrap());
    let identity_dir = run.join("identity").to_string_lossy().into_owned();
    let expected = ["cert.pem", "key.pem", "ca.crt"].map(|file| format!("{identity_dir}/{file}"));
    assert_eq!(
        tls_paths(&written),
        expected.each_ref().map(|path| Some(path.as_str()))
    );
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        let mode = std::fs::metadata(&run).unwrap().permissions().mode() & 0o777;
        assert_eq!(mode, 0o700, "{}", run.display());
    }
    std::fs::remove_dir_all(&base).unwrap();
}

#[tokio::test]
async fn a_stop_empties_the_run_dir() {
    // The stop button, a sign-in change and the end of the app stop through stop_frpc; a
    // bundle without tunnels stops through the reconciliation.
    for case in ["stop", "no tunnels"] {
        let ports = TempPorts::new();
        let state = idle();
        let sidecar = DiskSidecar::new(&ports.ctx);
        let started = reconcile(
            &ports.ctx,
            &state,
            &sidecar,
            Some(SERVER_TOML),
            ops_admin(),
            0,
        )
        .await
        .unwrap();
        assert_eq!(started, RefreshOutcome::Started, "{case}");
        let run = sidecar.run_dir();
        assert_eq!(names_in(run), ["identity", VISITOR_CONFIG], "{case}");

        if case == "stop" {
            stop_frpc(&state).unwrap();
        } else {
            let since = lock(&state).generation;
            let outcome = reconcile(&ports.ctx, &state, &sidecar, None, ops_admin(), since)
                .await
                .unwrap();
            assert_eq!(outcome, RefreshOutcome::Stopped, "{case}");
        }

        assert!(lock(&state).applied.is_none(), "{case}");
        assert!(run.is_dir(), "{case}");
        assert!(names_in(run).is_empty(), "{case}: {:?}", names_in(run));
    }
}

#[tokio::test]
async fn a_reconciliation_that_leaves_no_frpc_running_leaves_no_runtime_files() {
    for case in ["a stop during the start", "a failed spawn"] {
        let ports = TempPorts::new();
        let state = idle();
        let mut sidecar = DiskSidecar::new(&ports.ctx);
        if case == "a stop during the start" {
            sidecar.stop = Some(state.clone());
        } else {
            sidecar.fail_spawn = true;
        }

        let outcome = reconcile(
            &ports.ctx,
            &state,
            &sidecar,
            Some(SERVER_TOML),
            ops_admin(),
            0,
        )
        .await;

        if case == "a stop during the start" {
            assert_eq!(outcome.unwrap(), RefreshOutcome::Stopped, "{case}");
        } else {
            assert!(outcome.is_err(), "{case}");
        }
        assert_eq!(sidecar.inner.writes.borrow().len(), 1, "{case}");
        assert!(lock(&state).applied.is_none(), "{case}");
        let left = names_in(sidecar.run_dir());
        assert!(left.is_empty(), "{case}: {left:?}");
    }
}

#[tokio::test]
async fn leftovers_of_a_run_that_ended_without_a_stop_are_gone_before_the_first_write() {
    let ports = TempPorts::new();
    let state = idle();
    let sidecar = DiskSidecar::new(&ports.ctx);
    let run = sidecar.run_dir();
    // What a process that crashed while its frpc ran leaves behind.
    std::fs::create_dir_all(run.join("identity")).unwrap();
    std::fs::write(run.join(VISITOR_CONFIG), "the old config").unwrap();
    std::fs::write(run.join("identity").join("key.pem"), "the old key").unwrap();
    std::fs::write(run.join("visitor.toml.old"), "an old copy").unwrap();

    let outcome = reconcile(
        &ports.ctx,
        &state,
        &sidecar,
        Some(SERVER_TOML),
        ops_admin(),
        0,
    )
    .await
    .unwrap();

    assert_eq!(outcome, RefreshOutcome::Started);
    assert_eq!(*sidecar.found.borrow(), [Vec::<String>::new()]);
    assert_eq!(names_in(run), ["identity", VISITOR_CONFIG]);
    let config = std::fs::read_to_string(run.join(VISITOR_CONFIG)).unwrap();
    assert_ne!(config, "the old config");

    // Only the first reconciliation of a process clears: from then on what lies there is of
    // its own frpc.
    std::fs::write(run.join("kept"), "").unwrap();
    let since = lock(&state).generation;
    let outcome = reconcile(
        &ports.ctx,
        &state,
        &sidecar,
        Some(SERVER_TOML),
        ops_admin(),
        since,
    )
    .await
    .unwrap();

    assert_eq!(outcome, RefreshOutcome::Unchanged);
    assert_eq!(names_in(run), ["identity", "kept", VISITOR_CONFIG]);
}

/// Writes into the run dir of `sidecar` what a process killed while its frpc ran leaves
/// there: that frpc's config, behind the head at `port` with the password c0ffee, as `edit`
/// changes it.
fn left_behind(sidecar: &DiskSidecar, port: u16, edit: fn(&mut toml::Table)) {
    let mut config = parse(&with_local_head(SERVER_TOML, port, "c0ffee").unwrap());
    edit(config.as_table_mut().unwrap());
    std::fs::create_dir_all(sidecar.run_dir()).unwrap();
    let text = toml::to_string(&config).unwrap();
    std::fs::write(sidecar.run_dir().join(VISITOR_CONFIG), text).unwrap();
}

/// The `webServer` table of a frpc config.
fn web_server(config: &mut toml::Table) -> &mut toml::Table {
    config
        .get_mut("webServer")
        .and_then(toml::Value::as_table_mut)
        .unwrap()
}

/// The value of the Authorization header in the request head `request`.
fn authorization(request: &str) -> Option<&str> {
    request.lines().find_map(|line| {
        let (name, value) = line.split_once(':')?;
        name.eq_ignore_ascii_case("authorization")
            .then_some(value.trim())
    })
}

/// How long a test waits for a stop that must not come. The reconciliation awaits the reply
/// to a stop, so one it sent has reached its fake by the time it returns.
const NO_STOP_WITHIN: Duration = Duration::from_secs(1);

#[tokio::test]
async fn the_first_reconciliation_stops_the_frpc_an_aborted_run_left_behind() {
    let ports = TempPorts::new();
    let state = idle();
    let sidecar = DiskSidecar::new(&ports.ctx);
    let (port, request) = serve_one(reply("200 OK", "")).await;
    left_behind(&sidecar, port, |_| {});

    let outcome = reconcile(
        &ports.ctx,
        &state,
        &sidecar,
        Some(SERVER_TOML),
        ops_admin(),
        0,
    )
    .await
    .unwrap();

    let request = tokio::time::timeout(Duration::from_secs(30), request)
        .await
        .expect("no stop reached the frpc left behind")
        .unwrap();
    assert!(
        request.starts_with("POST /api/stop HTTP/1.1\r\n"),
        "{request}"
    );
    // base64("adminhelper:c0ffee")
    assert_eq!(
        authorization(&request),
        Some("Basic YWRtaW5oZWxwZXI6YzBmZmVl")
    );
    assert_eq!(outcome, RefreshOutcome::Started);
    // The old config went before the first write; what lies there is the new one.
    let run = sidecar.run_dir();
    assert_eq!(*sidecar.found.borrow(), [Vec::<String>::new()]);
    assert_eq!(names_in(run), ["identity", VISITOR_CONFIG]);
    let written = parse(&std::fs::read_to_string(run.join(VISITOR_CONFIG)).unwrap());
    let new_head = sidecar.inner.writes.borrow()[0].1.clone();
    assert_eq!(
        written["webServer"]["password"].as_str(),
        Some(new_head.password.as_str())
    );

    // Only the first reconciliation of a process stops: from then on the frpc behind the
    // head in the run dir is its own.
    let (port, request) = serve_one(reply("200 OK", "")).await;
    left_behind(&sidecar, port, |_| {});
    let since = lock(&state).generation;
    let outcome = reconcile(
        &ports.ctx,
        &state,
        &sidecar,
        Some(SERVER_TOML),
        ops_admin(),
        since,
    )
    .await
    .unwrap();

    assert_eq!(outcome, RefreshOutcome::Unchanged);
    assert!(
        tokio::time::timeout(NO_STOP_WITHIN, request).await.is_err(),
        "a later reconciliation stopped a frpc"
    );
}

#[tokio::test]
async fn the_first_reconciliation_stops_nothing_behind_a_head_that_is_not_the_desktops() {
    type Edit = fn(&mut toml::Table);
    let cases: [(&str, Edit); 3] = [
        ("webServer.addr 0.0.0.0", |config| {
            web_server(config).insert("addr".to_string(), "0.0.0.0".into());
        }),
        ("a password that is not hex", |config| {
            web_server(config).insert("password".to_string(), "not hex".into());
        }),
        ("no webServer", |config| {
            config.remove("webServer");
        }),
    ];
    for (case, edit) in cases {
        let ports = TempPorts::new();
        let sidecar = DiskSidecar::new(&ports.ctx);
        let (port, request) = serve_one(reply("200 OK", "")).await;
        left_behind(&sidecar, port, edit);

        let outcome = reconcile(
            &ports.ctx,
            &idle(),
            &sidecar,
            Some(SERVER_TOML),
            ops_admin(),
            0,
        )
        .await
        .unwrap();

        assert_eq!(outcome, RefreshOutcome::Started, "{case}");
        assert_eq!(*sidecar.found.borrow(), [Vec::<String>::new()], "{case}");
        assert!(
            tokio::time::timeout(NO_STOP_WITHIN, request).await.is_err(),
            "{case}: a stop went out"
        );
    }
}

#[cfg(unix)]
#[test]
fn no_head_is_read_from_a_run_dir_that_is_a_symlink() {
    let ports = TempPorts::new();
    let sidecar = DiskSidecar::new(&ports.ctx);
    left_behind(&sidecar, 4000, |_| {});
    assert!(super::process::head_left_behind(sidecar.run_dir()).is_some());

    let link = ports.dir.join("linked-run");
    std::os::unix::fs::symlink(sidecar.run_dir(), &link).unwrap();
    assert!(super::process::head_left_behind(&link).is_none());
}

#[tokio::test]
async fn the_first_reconciliation_starts_when_the_frpc_left_behind_is_gone_or_refuses() {
    for case in ["no listener", "401"] {
        let ports = TempPorts::new();
        let sidecar = DiskSidecar::new(&ports.ctx);
        let (_reserved, port, served) = if case == "no listener" {
            let (reserved, port) = crate::test_tls::refused_port();
            (Some(reserved), port, None)
        } else {
            let (port, served) = serve_one(reply("401 Unauthorized", "")).await;
            (None, port, Some(served))
        };
        left_behind(&sidecar, port, |_| {});

        let outcome = reconcile(
            &ports.ctx,
            &idle(),
            &sidecar,
            Some(SERVER_TOML),
            ops_admin(),
            0,
        )
        .await
        .unwrap();

        assert_eq!(outcome, RefreshOutcome::Started, "{case}");
        assert_eq!(*sidecar.found.borrow(), [Vec::<String>::new()], "{case}");
        assert_eq!(
            names_in(sidecar.run_dir()),
            ["identity", VISITOR_CONFIG],
            "{case}"
        );
        // The stop went out and was answered; a failure inside the server task shows here.
        if let Some(served) = served {
            tokio::time::timeout(Duration::from_secs(30), served)
                .await
                .expect("the 401 server task did not end")
                .unwrap();
        }
    }
}

#[tokio::test]
async fn stop_left_behind_returns_only_once_the_admin_port_is_closed() {
    use tokio::io::{AsyncReadExt, AsyncWriteExt};

    let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
    let port = listener.local_addr().unwrap().port();
    let (close, closing) = tokio::sync::oneshot::channel::<()>();
    let (probed_tx, probed) = tokio::sync::oneshot::channel::<()>();
    // Answers the stop, then keeps its port open like an frpc still shutting down, until the
    // test says it is gone; the listener drops with the task and frees the port.
    let server = tokio::spawn(async move {
        let (mut tcp, _) = listener.accept().await.unwrap();
        let mut head = Vec::new();
        let mut buf = [0u8; 1024];
        while !head.windows(4).any(|w| w == b"\r\n\r\n") {
            let n = tcp.read(&mut buf).await.unwrap();
            if n == 0 {
                break;
            }
            head.extend_from_slice(&buf[..n]);
        }
        tcp.write_all(reply("200 OK", "").as_bytes()).await.unwrap();
        let _ = tcp.shutdown().await;
        tokio::select! {
            _ = async {
                let mut probed_tx = Some(probed_tx);
                loop {
                    let _ = listener.accept().await;
                    if let Some(probed_tx) = probed_tx.take() {
                        let _ = probed_tx.send(());
                    }
                }
            } => {}
            _ = closing => {}
        }
    });

    let left = head(port, "c0ffee");
    let stopping = tokio::spawn(async move { stop_left_behind(&left).await });
    // The wait for the port to close has begun: it asked the port again.
    tokio::time::timeout(Duration::from_secs(30), probed)
        .await
        .expect("the port was not asked after the stop")
        .unwrap();
    tokio::time::sleep(Duration::from_millis(500)).await;
    assert!(
        !stopping.is_finished(),
        "returned while the admin port still answered"
    );
    close.send(()).unwrap();
    tokio::time::timeout(Duration::from_secs(30), stopping)
        .await
        .expect("did not return after the admin port closed")
        .unwrap();
    server.await.unwrap();
}

#[tokio::test]
async fn the_cleanup_at_start_stops_the_frpc_left_behind_and_empties_the_run_dir_without_a_session()
{
    let ports = TempPorts::new();
    let state = idle();
    let sidecar = DiskSidecar::new(&ports.ctx);
    let run = sidecar.run_dir();
    let (port, request) = serve_one(reply("200 OK", "")).await;
    left_behind(&sidecar, port, |_| {});
    std::fs::create_dir_all(run.join("identity")).unwrap();
    std::fs::write(run.join("identity").join("key.pem"), "the old key").unwrap();

    // No session and no fetch: the cleanup needs neither.
    clean_left_behind(&state, run, sidecar.data_dir())
        .await
        .unwrap();

    let request = tokio::time::timeout(Duration::from_secs(30), request)
        .await
        .expect("no stop reached the frpc left behind")
        .unwrap();
    assert!(
        request.starts_with("POST /api/stop HTTP/1.1\r\n"),
        "{request}"
    );
    assert!(names_in(run).is_empty(), "{:?}", names_in(run));

    // Once per process: the first reconciliation after it neither stops nor empties.
    let (port, request) = serve_one(reply("200 OK", "")).await;
    left_behind(&sidecar, port, |_| {});
    std::fs::write(run.join("kept"), "").unwrap();
    clean_left_behind(&state, run, sidecar.data_dir())
        .await
        .unwrap();
    let outcome = reconcile(
        &ports.ctx,
        &state,
        &sidecar,
        Some(SERVER_TOML),
        ops_admin(),
        0,
    )
    .await
    .unwrap();
    assert_eq!(outcome, RefreshOutcome::Started);
    assert!(
        tokio::time::timeout(NO_STOP_WITHIN, request).await.is_err(),
        "a later cleanup stopped a frpc"
    );
    assert_eq!(
        *sidecar.found.borrow(),
        [vec!["kept".to_string(), VISITOR_CONFIG.to_string()]]
    );
}

#[tokio::test]
async fn the_run_dir_in_the_roaming_app_data_dir_goes_once_the_run_dir_is_local() {
    let ports = TempPorts::new();
    let roaming = &ports.dir;
    let sidecar = DiskSidecar::new(&ports.ctx);
    let old = runtime_dir(&ports.ctx).unwrap();
    assert_eq!(old, sidecar.run_dir());
    let (port, mut request) = serve_one(reply("200 OK", "")).await;
    left_behind(&sidecar, port, |_| {});
    std::fs::create_dir_all(old.join("identity")).unwrap();

    // Where both are the same (Linux, macOS) it stays: it is the one in use, and its frpc too.
    super::files::remove_roaming_run_dir(&ports.ctx, &old).await;
    assert!(old.join(VISITOR_CONFIG).exists());
    assert!(
        tokio::time::timeout(NO_STOP_WITHIN, &mut request)
            .await
            .is_err(),
        "the frpc of the run dir in use was stopped"
    );

    // As on Windows: the local app data dir is another one.
    let ctx = AppContext::new(
        Some(crate::workspace::Held::without_lock(
            crate::workspace::Workspace::for_test(OWNER),
        )),
        roaming.clone(),
        roaming.join("local"),
        Arc::new(MemoryKeyring::default()),
    );
    let local = runtime_dir(&ctx).unwrap();
    super::files::remove_roaming_run_dir(&ctx, &local).await;
    // Its frpc is stopped before the config that leads to it goes.
    let request = tokio::time::timeout(Duration::from_secs(30), request)
        .await
        .expect("no stop reached the frpc in the roaming run dir")
        .unwrap();
    assert!(
        request.starts_with("POST /api/stop HTTP/1.1\r\n"),
        "{request}"
    );
    assert!(!old.exists());
    // Gone already is fine.
    super::files::remove_roaming_run_dir(&ctx, &local).await;
}

#[tokio::test]
async fn the_first_reconciliation_removes_the_runtime_files_of_versions_before_workspaces() {
    for case in ["removable", "visitor.toml that cannot go"] {
        let ports = TempPorts::new();
        let base = &ports.dir;
        let sidecar = DiskSidecar::new(&ports.ctx);
        // What a version before workspaces left in the app data dir.
        let identity = base.join("identity");
        std::fs::create_dir_all(&identity).unwrap();
        for file in ["key.pem", "cert.pem", "ca.crt"] {
            std::fs::write(identity.join(file), "of an earlier version").unwrap();
        }
        if case == "removable" {
            std::fs::write(base.join(VISITOR_CONFIG), "of an earlier version").unwrap();
        } else {
            // No file to remove under that name: the removal fails on every platform.
            std::fs::create_dir_all(base.join(VISITOR_CONFIG).join("inside")).unwrap();
        }

        let outcome = reconcile(
            &ports.ctx,
            &idle(),
            &sidecar,
            Some(SERVER_TOML),
            ops_admin(),
            0,
        )
        .await
        .unwrap();

        // The tunnel starts either way, from its own run dir.
        assert_eq!(outcome, RefreshOutcome::Started, "{case}");
        assert_eq!(
            names_in(sidecar.run_dir()),
            ["identity", VISITOR_CONFIG],
            "{case}"
        );
        let left = names_in(base);
        assert!(
            !left.iter().any(|name| name == "identity"),
            "{case}: {left:?}"
        );
        assert_eq!(
            left.iter().any(|name| name == VISITOR_CONFIG),
            case != "removable",
            "{case}: {left:?}"
        );
        assert!(left.iter().any(|name| name == "workspaces"), "{case}");
    }
}

#[cfg(unix)]
#[tokio::test]
async fn a_run_dir_that_is_a_symlink_is_never_emptied() {
    let ports = TempPorts::new();
    let sidecar = DiskSidecar::new(&ports.ctx);
    let run = sidecar.run_dir();
    let elsewhere = ports.dir.join("elsewhere");
    std::fs::create_dir_all(&elsewhere).unwrap();
    std::fs::write(elsewhere.join("precious"), "").unwrap();
    std::fs::create_dir_all(run.parent().unwrap()).unwrap();
    std::os::unix::fs::symlink(&elsewhere, run).unwrap();

    let error = super::files::empty_run_dir(run).unwrap_err().to_string();
    assert!(error.contains(&run.display().to_string()), "{error}");
    // The first reconciliation does not start on it, and a stop leaves it be.
    let state = idle();
    assert!(reconcile(
        &ports.ctx,
        &state,
        &sidecar,
        Some(SERVER_TOML),
        ops_admin(),
        0
    )
    .await
    .is_err());
    assert!(sidecar.inner.writes.borrow().is_empty());
    lock(&state).run_dir = Some(run.to_path_buf());
    assert!(stop_frpc(&state).is_err());

    assert_eq!(names_in(&elsewhere), ["precious"]);
}

/// Sign-ins other than [`ops_admin`]: the case, the server URL and the user.
const OTHER_SIGN_INS: [(&str, &str, &str); 2] = [
    ("another user", SERVER_URL, "someone-else"),
    ("another server", "https://other.example.net", "ops-admin"),
];

#[test]
fn bindings_for_only_the_sign_in_frpc_runs_for() {
    let running = running(SERVER_TOML, head(1, "c0ffee"));
    let state = &running.state;

    assert_eq!(
        bindings_for(state, &ops_admin()),
        bindings_at(running.locals)
    );
    // The certificate choice is no part of who is signed in where.
    let self_signed = SignedIn {
        allow_self_signed: true,
        ..ops_admin()
    };
    assert_eq!(
        bindings_for(state, &self_signed),
        bindings_at(running.locals)
    );
    for (case, server_url, username) in OTHER_SIGN_INS {
        let other = signed_in(server_url, username);
        assert!(bindings_for(state, &other).is_empty(), "{case}");
    }
    // The status shows the running frpc all the same.
    assert_eq!(tunnel_status(state).bindings, bindings_at(running.locals));

    assert!(bindings_for(&idle(), &ops_admin()).is_empty());
    lock(state).retire();
    assert!(bindings_for(state, &ops_admin()).is_empty());
}

#[tokio::test]
async fn refresh_restarts_for_a_bundle_of_another_sign_in() {
    for (case, server_url, username) in OTHER_SIGN_INS {
        // For the sign-in frpc runs for, the first reloads and the second changes nothing.
        for next in [changed_visitor(), SERVER_TOML.to_string()] {
            // A reload would get through: only the other sign-in makes it a restart.
            let (port, _request) = serve_one(reply("200 OK", "")).await;
            let running = running(SERVER_TOML, head(port, "c0ffee"));
            let state = &running.state;
            let sidecar = FakeSidecar::default();

            let outcome = reconcile(
                &running.ports.ctx,
                state,
                &sidecar,
                Some(&next),
                signed_in(server_url, username),
                1,
            )
            .await
            .unwrap();

            assert_eq!(outcome, RefreshOutcome::Restarted, "{case}");
            let writes = sidecar.writes.borrow();
            assert_eq!(writes.len(), 1, "{case}: the restart's write, no reload's");
            assert_ne!(
                writes[0].1.password.as_str(),
                "c0ffee",
                "{case}: a new head"
            );
            assert_eq!(writes[0].0, written_at(&next, running.locals), "{case}");
            assert_eq!(sidecar.spawns.get(), 1, "{case}");
            assert_eq!(
                lock(state).generation,
                3,
                "{case}: retired to 2, spawned as 3"
            );
            assert!(bindings_for(state, &ops_admin()).is_empty(), "{case}");
            assert_eq!(
                bindings_for(state, &signed_in(server_url, username)),
                bindings_at(running.locals),
                "{case}"
            );
        }
    }
}

#[test]
fn refresh_status_lists_the_applied_visitors() {
    assert_eq!(
        visitor_names(&parse(SERVER_TOML)),
        ["db-visitor", "web-visitor"]
    );
    assert!(visitor_names(&parse("serverAddr = \"f\"\n")).is_empty());

    let running = running(SERVER_TOML, head(1, "c0ffee"));
    let status = tunnel_status(&running.state);
    assert_eq!(status.visitors, ["db-visitor", "web-visitor"]);
    assert_eq!(status.bindings, bindings_at(running.locals));
    let idle = idle();
    assert!(tunnel_status(&idle).visitors.is_empty());
    assert!(tunnel_status(&idle).bindings.is_empty());
}

#[test]
fn refresh_head_takes_only_a_hex_password() {
    for password in [
        "",
        "not hex",
        "c0ffeeg",
        "c0ffee\"\nwebServer.addr = \"0.0.0.0",
    ] {
        assert!(
            with_local_head(SERVER_TOML, 7400, password).is_err(),
            "accepted: {password:?}"
        );
    }
    assert!(with_local_head(SERVER_TOML, 7400, "C0FFEE").is_ok());
}

#[test]
fn refresh_fresh_heads_are_hex_and_never_repeat() {
    let (a, b) = (LocalHead::fresh().unwrap(), LocalHead::fresh().unwrap());
    for fresh in [&a, &b] {
        assert_eq!(fresh.password.len(), 64, "32 random bytes, hex");
        assert!(fresh.password.bytes().all(|c| c.is_ascii_hexdigit()));
        assert_ne!(fresh.port, 0);
        assert!(with_local_head(SERVER_TOML, fresh.port, &fresh.password).is_ok());
    }
    assert_ne!(a.password, b.password);
}

#[test]
fn refresh_config_fills_in_the_identity_dir_behind_the_head() {
    let config = frpc_config(SERVER_TOML, "/data/app/identity", &head(7400, "c0ffee"));
    let config = parse(&config.unwrap());

    assert_eq!(
        config.get("loginFailExit"),
        Some(&toml::Value::Boolean(false))
    );
    assert_eq!(config["webServer"]["port"].as_integer(), Some(7400));
    assert_eq!(config["webServer"]["password"].as_str(), Some("c0ffee"));
    assert_eq!(
        config["transport"]["tls"]["certFile"].as_str(),
        Some("/data/app/identity/cert.pem")
    );
}

#[test]
fn refresh_config_checks_the_toml_again_after_the_identity_dir() {
    for identity_dir in [
        "/x/\"\n[[proxies]]\nname = \"p\"\ntype = \"tcp\"\n#",
        "/x/\"\n[webServer]\naddr = \"0.0.0.0\"\n#",
    ] {
        assert!(
            frpc_config(SERVER_TOML, identity_dir, &head(7400, "c0ffee")).is_err(),
            "accepted: {identity_dir:?}"
        );
    }
}

#[test]
fn visitor_config_holds_no_template_delimiter() {
    let identity_dir = "/data/app/identity";
    for (case, server, identity_dir) in [
        (
            "serverAddr",
            server_toml_with("frps.example.net", "frps{{.example.net"),
            identity_dir,
        ),
        (
            "user",
            server_toml_with("\"ops-admin\"", "\"ops{{admin\""),
            identity_dir,
        ),
        (
            "auth.token",
            server_toml_with("\"sekret\"", "\"se{{kret\""),
            identity_dir,
        ),
        (
            "a TLS path",
            server_toml_with("{{IDENTITY_DIR}}/ca.crt", "{{IDENTITY_DIR}}/{{ca.crt"),
            identity_dir,
        ),
        (
            "a placeholder other than the identity dir",
            server_toml_with("{{IDENTITY_DIR}}/ca.crt", "{{IDENTITY}}/ca.crt"),
            identity_dir,
        ),
        (
            "a visitor name",
            server_toml_with("\"db-visitor\"", "\"db{{-visitor\""),
            identity_dir,
        ),
        (
            "a visitor secretKey",
            server_toml_with("\"s3cr3t\"", "\"s3{{cr3t\""),
            identity_dir,
        ),
        (
            "a comment",
            "# a {{ b\n".to_string() + SERVER_TOML,
            identity_dir,
        ),
        (
            "the identity dir",
            SERVER_TOML.to_string(),
            "/data/{{app/identity",
        ),
        (
            "an escape that spells it in a value",
            server_toml_with("\"ops-admin\"", "\"ops\\u007B\\u007Badmin\""),
            identity_dir,
        ),
    ] {
        // The allow-list itself admits it: only the delimiter may refuse it.
        assert!(validate_visitor_toml(&server).is_ok(), "allow-list: {case}");
        assert!(
            frpc_config(&server, identity_dir, &head(7400, "c0ffee")).is_err(),
            "accepted a template delimiter in {case}"
        );
    }
}

/// Whether every non-empty line of `text` is a table header or a key with its value, complete
/// on its own: no string spans lines, and no line stems from anything but the table — a
/// comment parses to nothing.
fn every_line_is_complete(text: &str) -> bool {
    text.lines().all(|line| {
        line.is_empty() || toml::from_str::<toml::Table>(line).is_ok_and(|table| !table.is_empty())
    })
}

#[test]
fn visitor_config_is_the_checked_table_with_every_string_on_one_line() {
    let identity_dir = "/data/app/identity";
    // The generator's values in other forms TOML allows for them: strings over several lines
    // without a line break in the value, an escape, a comment.
    let mut other_forms = SERVER_TOML.to_string();
    for (from, to) in [
        ("user = \"ops-admin\"", "user = \"\"\"\nops-admin\"\"\""),
        ("auth.token = \"sekret\"", "auth.token = '''sekret'''"),
        (
            "secretKey = \"s3cr3t\"",
            "secretKey = \"\"\"s3\\\n    cr3t\"\"\"",
        ),
        ("\"frps.example.net\"", "\"frps\\u002Eexample.net\""),
    ] {
        assert!(other_forms.contains(from), "fixture lacks {from:?}");
        other_forms = other_forms.replacen(from, to, 1);
    }
    other_forms.insert_str(0, "# a comment\n");
    let no_visitors = &SERVER_TOML[..SERVER_TOML.find("\n[[visitors]]").unwrap()];
    let without_tls = server_toml_with(TLS_BLOCK, "");
    let without_server_user = server_toml_with("serverUser = \"srv-a\"\n", "");

    let mut web_server = toml::Table::new();
    web_server.insert("addr".to_string(), "127.0.0.1".into());
    web_server.insert("port".to_string(), toml::Value::Integer(7400));
    web_server.insert("user".to_string(), "adminhelper".into());
    web_server.insert("password".to_string(), "c0ffee".into());

    for (case, form, values) in [
        ("TLS block and two visitors", SERVER_TOML, SERVER_TOML),
        (
            "without the TLS block",
            without_tls.as_str(),
            without_tls.as_str(),
        ),
        (
            "a visitor without serverUser",
            without_server_user.as_str(),
            without_server_user.as_str(),
        ),
        ("no visitors", no_visitors, no_visitors),
        (
            "other forms of the same values",
            other_forms.as_str(),
            SERVER_TOML,
        ),
    ] {
        let config = frpc_config(form, identity_dir, &head(7400, "c0ffee"))
            .unwrap_or_else(|e| panic!("{case}: {e:?}"));

        assert!(
            every_line_is_complete(&config),
            "{case}: a line is not complete on its own:\n{config}"
        );
        let mut root = parse(&config).as_table().unwrap().clone();
        assert_eq!(
            root.remove("loginFailExit"),
            Some(toml::Value::Boolean(false)),
            "{case}"
        );
        assert_eq!(
            root.remove("webServer"),
            Some(toml::Value::Table(web_server.clone())),
            "{case}"
        );
        assert_eq!(
            toml::Value::Table(root),
            {
                let mut values = parse(values);
                rewrite_identity_paths(&mut values, identity_dir);
                values
            },
            "{case}"
        );
    }
}

#[test]
fn visitor_config_refuses_a_value_with_a_line_break() {
    // toml writes a string with a line break over several lines; in the text frpc reads every
    // string stands on one line, so such a value is refused.
    let mut table = toml::Table::new();
    table.insert("user".to_string(), "ops\nadmin".into());
    assert!(toml::to_string(&table).unwrap().contains("\"\"\"\n"));

    for (case, server) in [
        (
            "a string over several lines",
            server_toml_with("\"ops-admin\"", "\"\"\"ops\nadmin\"\"\""),
        ),
        (
            "an escaped line break",
            server_toml_with("\"s3cr3t\"", "\"s3\\ncr3t\""),
        ),
        (
            "a literal string over several lines",
            server_toml_with("\"sekret\"", "'''sek\nret'''"),
        ),
        (
            "a string in an array",
            server_toml_with("serverName = \"db\"", "serverName = [\"d\\nb\"]"),
        ),
        (
            "a string in a table",
            server_toml_with(
                "serverAddr = \"frps.example.net\"",
                "serverAddr = { host = \"frps\\nexample.net\" }",
            ),
        ),
    ] {
        // The allow-list itself admits it: only the line break may refuse it.
        assert!(validate_visitor_toml(&server).is_ok(), "allow-list: {case}");
        assert!(
            frpc_config(&server, "/data/app/identity", &head(7400, "c0ffee")).is_err(),
            "accepted a line break in {case}"
        );
    }
}

#[tokio::test]
async fn refresh_bundle_reply_404_is_no_tunnels_200_the_toml() {
    let client = crate::http_client::with_timeouts(reqwest::Client::builder())
        .no_proxy()
        .build()
        .unwrap();
    let get = |port: u16| client.get(format!("http://127.0.0.1:{port}/")).send();

    let (port, _request) = serve_one(reply("404 Not Found", "")).await;
    let none = bundle_from(get(port).await.unwrap()).await.unwrap();
    assert!(none.bundle.is_none());
    assert_eq!(none.refused, None);

    let body = r#"{"toml":"serverAddr = \"f\""}"#;
    let (port, _request) = serve_one(reply("200 OK", body)).await;
    let bundle = bundle_from(get(port).await.unwrap()).await.unwrap();
    assert_eq!(bundle.refused, None);
    assert_eq!(bundle.bundle.expect("a bundle").toml, "serverAddr = \"f\"");

    let (port, _request) = serve_one(reply("500 Internal Server Error", "")).await;
    assert!(bundle_from(get(port).await.unwrap()).await.is_err());
}

#[tokio::test]
async fn refresh_bundle_over_the_bound_is_refused_without_quoting_it() {
    let client = crate::http_client::with_timeouts(reqwest::Client::builder())
        .no_proxy()
        .build()
        .unwrap();
    let get = |port: u16| client.get(format!("http://127.0.0.1:{port}/")).send();

    // A bundle one byte over the bound.
    let oversized = format!("{{\"toml\":\"{}\"}}", "x".repeat(16 * 1024 * 1024 - 10));
    assert_eq!(oversized.len(), 16 * 1024 * 1024 + 1);

    // Declared by its length: refused before the body is read.
    let (port, _request) = serve_one(reply("200 OK", &oversized)).await;
    let refused = bundle_from(get(port).await.unwrap())
        .await
        .err()
        .expect("refused");
    assert!(
        refused.to_string().contains("larger than 16 MiB"),
        "{refused}"
    );
    assert!(!refused.to_string().contains("xxxx"), "{refused}");

    // Without a declared length (read until the connection closes): refused while reading.
    let unbounded = format!("HTTP/1.1 200 OK\r\nconnection: close\r\n\r\n{oversized}");
    let (port, _request) = serve_one(unbounded).await;
    let refused = bundle_from(get(port).await.unwrap())
        .await
        .err()
        .expect("refused");
    assert!(
        refused.to_string().contains("larger than 16 MiB"),
        "{refused}"
    );
    assert!(!refused.to_string().contains("xxxx"), "{refused}");

    // An answer that is no bundle: the error quotes none of it either.
    let (port, _request) = serve_one(reply("200 OK", r#"{"toml":["sekret"]}"#)).await;
    let refused = bundle_from(get(port).await.unwrap())
        .await
        .err()
        .expect("refused");
    assert!(!refused.to_string().contains("sekret"), "{refused}");
}

#[tokio::test]
async fn refresh_bundle_reply_403_is_no_tunnels_and_names_the_refusal() {
    let client = crate::http_client::with_timeouts(reqwest::Client::builder())
        .no_proxy()
        .build()
        .unwrap();
    let (port, _request) = serve_one(reply("403 Forbidden", "")).await;
    let response = client
        .get(format!("http://127.0.0.1:{port}/"))
        .send()
        .await
        .unwrap();
    let refused = bundle_from(response).await.unwrap();
    assert!(refused.bundle.is_none());
    assert_eq!(refused.refused, Some(403));
}

#[tokio::test]
async fn refresh_bundle_of_a_session_gone_meanwhile_is_refused() {
    use tokio::io::{AsyncReadExt, AsyncWriteExt};

    // Who signs in while the bundle is on its way; `None` signs out.
    for next in [Some("ops-admin"), Some("someone-else"), None] {
        let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
        let server = format!("http://127.0.0.1:{}", listener.local_addr().unwrap().port());
        let session = SessionState::default();
        session
            .set(
                server.clone(),
                "access".to_string(),
                "refresh".to_string(),
                "ops-admin".to_string(),
                false,
            )
            .await;

        let serve = async {
            let (mut tcp, _) = listener.accept().await.unwrap();
            let mut head = Vec::new();
            let mut buf = [0u8; 1024];
            while !head.windows(4).any(|w| w == b"\r\n\r\n") {
                let n = tcp.read(&mut buf).await.unwrap();
                if n == 0 {
                    break;
                }
                head.extend_from_slice(&buf[..n]);
            }
            match next {
                Some(user) => {
                    session
                        .set(
                            server.clone(),
                            "next".to_string(),
                            "next-refresh".to_string(),
                            user.to_string(),
                            false,
                        )
                        .await
                }
                None => drop(session.take().await),
            }
            let body = r#"{"toml":"serverAddr = \"f\""}"#;
            tcp.write_all(reply("200 OK", body).as_bytes())
                .await
                .unwrap();
            let _ = tcp.shutdown().await;
        };
        let ctx = AppContext::blank();
        let (fetched, ()) = tokio::join!(fetch_visitor_bundle(&ctx, &session), serve);

        match next {
            // The same user signed in again: the tunnels are still theirs.
            Some("ops-admin") => {
                let (reply, who) = fetched.expect("the bundle");
                assert_eq!(reply.bundle.expect("a bundle").toml, "serverAddr = \"f\"");
                assert_eq!(
                    (who.server_url.as_str(), who.username.as_str()),
                    (server.as_str(), "ops-admin")
                );
            }
            _ => assert!(fetched.is_err(), "{next:?}"),
        }
    }
}

#[cfg(windows)]
#[test]
fn closing_the_job_ends_the_process_in_it_and_no_other() {
    use std::process::{Command, Stdio};
    use std::time::Instant;

    let ping = || {
        Command::new("ping")
            .args(["-n", "30", "127.0.0.1"])
            .stdout(Stdio::null())
            .spawn()
            .expect("ping starts")
    };
    let job = super::process::kill_on_close_job().expect("job object");
    // Both start after the job exists: one that inherited its handle would keep it open.
    let mut assigned = ping();
    let mut other = ping();
    super::process::assign_to_job(&job, assigned.id()).expect("assigned to the job");
    drop(job);

    let deadline = Instant::now() + Duration::from_secs(30);
    let ended = loop {
        if assigned.try_wait().expect("try_wait").is_some() {
            break true;
        }
        if Instant::now() >= deadline {
            break false;
        }
        std::thread::sleep(Duration::from_millis(50));
    };
    // Counter-check: closing the job ends nothing outside it.
    let other_runs = other.try_wait().expect("try_wait").is_none();
    for child in [&mut assigned, &mut other] {
        let _ = child.kill();
        let _ = child.wait();
    }
    assert!(
        ended,
        "the process in the job still ran 5 s after the job closed"
    );
    assert!(other_runs, "a process outside the job ended with it");
}
