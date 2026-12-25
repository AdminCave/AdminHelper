// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//! Redacted desktop diagnostics report for bug reports: version, OS, workspace id and
//! the tail of this process's rotating log file, with secret-looking tokens masked, the home
//! directory and IP addresses replaced, and host names replaced where the log names them
//! (`TERMSRV/` entries, frpc's own lines). Written owner-only next to the log file; the path is
//! returned to the UI for the user to attach to an issue.

use chrono::Utc;
use regex::Regex;
use std::io::Write;
use std::net::{Ipv4Addr, Ipv6Addr};
use std::path::{Path, PathBuf};
use std::sync::LazyLock;
use tauri::{AppHandle, Manager};

use crate::error::AppError;
use crate::workspace::{self, Mode, Workspace};

const LOG_TAIL_LINES: usize = 400;

/// Build a redacted report, write it into the app log dir and return its path.
pub fn generate(app: &AppHandle) -> Result<String, AppError> {
    let log_dir = app
        .path()
        .app_log_dir()
        .map_err(|e| AppError::Connection(format!("Log-Verzeichnis: {e}")))?;
    // No workspace is no error here: the launcher has none, and a report must come out anyway.
    let workspace = workspace::current().ok();
    let redacted = report(
        &log_dir,
        &app.package_info().version.to_string(),
        workspace.as_ref(),
        app.path().home_dir().ok().as_deref(),
    );
    let out = report_path(
        &log_dir,
        workspace.as_ref(),
        &Utc::now().format("%Y%m%dT%H%M%SZ").to_string(),
    );
    write_report(&out, &redacted)?;
    Ok(out.display().to_string())
}

/// Writes `content` to `path` for its owner only: on Unix 0600 from the first byte, a report of the
/// same second it replaces included.
fn write_report(path: &Path, content: &str) -> Result<(), AppError> {
    let mut options = std::fs::OpenOptions::new();
    options.write(true).create(true).truncate(true);
    #[cfg(unix)]
    std::os::unix::fs::OpenOptionsExt::mode(&mut options, 0o600);
    let mut file = options.open(path)?;
    // The mode above applies to a new file only.
    #[cfg(unix)]
    file.set_permissions(std::os::unix::fs::PermissionsExt::from_mode(0o600))?;
    #[cfg(not(unix))]
    crate::storage::harden_permissions(path);
    file.write_all(content.as_bytes())?;
    Ok(())
}

/// The redacted report of the process serving `workspace` (none: the launcher), with the tail of
/// that process's own log in `log_dir`; `home` becomes `~`.
fn report(
    log_dir: &Path,
    version: &str,
    workspace: Option<&Workspace>,
    home: Option<&Path>,
) -> String {
    let log_path = log_path(log_dir, workspace);

    let mut report = String::new();
    report.push_str("AdminHelper desktop diagnostics\n");
    report.push_str("======================================================================\n\n");
    report.push_str(&format!("version : {version}\n"));
    report.push_str(&format!(
        "os/arch : {}/{}\n",
        std::env::consts::OS,
        std::env::consts::ARCH
    ));
    // The id, never the name: the report goes into public issues, and a name may be a customer's.
    report.push_str(&format!(
        "workspace: {}\n",
        workspace.map_or_else(|| "none (launcher)".to_string(), |ws| ws.id.to_string())
    ));
    report.push_str(&format!("log file: {}\n\n", log_path.display()));

    report.push_str(&format!("## Log (last {LOG_TAIL_LINES} lines)\n"));
    match std::fs::read_to_string(&log_path) {
        Ok(content) => report.push_str(&tail(&content, LOG_TAIL_LINES)),
        Err(e) => report.push_str(&format!("(log not available: {e})\n")),
    }

    anonymize(&redact(&report), home)
}

/// The name of the log of the process serving `workspace`: every process writes a log of its
/// own, under the name its start gives the log plugin ([`Mode::log_name`]); the launcher's
/// without one.
fn log_name(workspace: Option<&Workspace>) -> String {
    workspace.map_or_else(|| Mode::Launcher.log_name(), Workspace::log_name)
}

/// The log file of the process serving `workspace`.
fn log_path(log_dir: &Path, workspace: Option<&Workspace>) -> PathBuf {
    log_dir.join(format!("{}.log", log_name(workspace)))
}

/// Where the report of the process serving `workspace` goes, written at `stamp`: named after its
/// log, so two processes that report in the same second do not overwrite each other.
fn report_path(log_dir: &Path, workspace: Option<&Workspace>, stamp: &str) -> PathBuf {
    log_dir.join(format!("{}-diagnostics-{stamp}.txt", log_name(workspace)))
}

fn tail(content: &str, n: usize) -> String {
    let lines: Vec<&str> = content.lines().collect();
    let start = lines.len().saturating_sub(n);
    let mut s = lines[start..].join("\n");
    s.push('\n');
    s
}

/// Max length of a raw server error body surfaced in a user-facing error/log.
/// A misbehaving (or hostile) server must not be able to flood the UI or the log
/// with an arbitrarily long body.
const MAX_BODY_CHARS: usize = 500;

/// Sanitize a raw server error body before it lands in a user-facing error or the
/// log: truncate to `MAX_BODY_CHARS` and mask secret-looking tokens with the same
/// `redact()` the diagnostics report uses. Token-bearing endpoints can echo the
/// Bearer/JWT back in their error body, so an unfiltered body is a leak vector.
pub fn redact_body(s: &str) -> String {
    let truncated: String = if s.chars().count() > MAX_BODY_CHARS {
        let head: String = s.chars().take(MAX_BODY_CHARS).collect();
        format!("{head}… (gekürzt)")
    } else {
        s.to_string()
    };
    redact(&truncated)
}

/// Mask generic secret token shapes (JWT, Bearer, ah_ API keys) plus opaque
/// token/secret/refresh key-values. The last one catches the frp auth token and
/// refresh tokens that match none of the three fixed shapes but appear in the frpc
/// stdout/stderr tail appended to a diagnostics report (3.57).
// Compile the redaction patterns once (LazyLock) instead of on every redact_body call — that runs
// on every HTTP error path (api_proxy, login, enrollment, renew), and Regex::new (parser + NFA
// build) is the regex crate's standard don't-do-this-in-a-loop cost (5.9).
static JWT_RE: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r"eyJ[A-Za-z0-9_-]{6,}\.[A-Za-z0-9_-]{6,}\.[A-Za-z0-9_-]*").unwrap()
});
static BEARER_RE: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"(?i)bearer [A-Za-z0-9._-]{8,}").unwrap());
static APIKEY_RE: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"ah_[A-Za-z0-9_-]{8,}").unwrap());
// key = <high-entropy value>: token/secret/refresh (any quote/=/:/space separator) followed by a
// >=12-char opaque value.
static TOKENKV_RE: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r#"(?i)(token|secret|refresh)["'=: ]+[A-Za-z0-9._-]{12,}"#).unwrap()
});

fn redact(s: &str) -> String {
    let s = JWT_RE.replace_all(s, "<redacted-jwt>");
    let s = BEARER_RE.replace_all(&s, "Bearer <redacted>");
    let s = APIKEY_RE.replace_all(&s, "ah_<redacted>");
    let s = TOKENKV_RE.replace_all(&s, "$1=<redacted>");
    s.into_owned()
}

static TERMSRV_RE: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r#"(?i)TERMSRV/[^\s'"]+"#).unwrap());
// A dotted name whose last label starts with a letter; source and config file names in frpc's
// own lines (`service.go`, `frpc.toml`) look the same and stay (`KEPT_SUFFIXES`).
static HOSTNAME_RE: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r"(?i)\b[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)*\.[a-z][a-z0-9-]*\b")
        .unwrap()
});
const KEPT_SUFFIXES: &[&str] = &[".go", ".toml", ".ini", ".log", ".json", ".exe"];
static IPV4_RE: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"\b\d{1,3}(?:\.\d{1,3}){3}\b").unwrap());
// Every run of characters an IPv6 address (with zone and embedded IPv4) is made of; a run is
// replaced only when it parses, so `adminhelper::frpc` and `19:45:57` stay.
static IPV6_RUN_RE: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"[0-9A-Za-z_:.%]+").unwrap());

/// Replaces what names the user's machine and targets in a report for public issues: the home
/// directory by `~`, the host of a `TERMSRV/` entry, host names in frpc's own lines (the names of
/// the gateway and the tunnel), and every IPv4 and IPv6 address. The rest of a line stays.
fn anonymize(s: &str, home: Option<&Path>) -> String {
    let mut s = s.to_string();
    if let Some(home) = home.map(|h| h.display().to_string()) {
        // A root or empty home would turn every separator into `~`.
        if home.trim_matches(['/', '\\']).len() > 1 {
            // Only at a path boundary: home /home/al must not turn /home/alice into ~ice.
            let at_boundary = Regex::new(&format!(
                r#"(?m){}([/\\\s"':;,)\]]|\.(?:\s|$)|$)"#,
                regex::escape(&home)
            ))
            .expect("escaped home is a valid pattern");
            s = at_boundary.replace_all(&s, "~$1").into_owned();
        }
    }
    let s = TERMSRV_RE.replace_all(&s, "TERMSRV/<host>");
    let s: String = s
        .split_inclusive('\n')
        .map(|line| {
            if line.contains("[frpc") {
                HOSTNAME_RE
                    .replace_all(line, |c: &regex::Captures| {
                        let name = &c[0];
                        let lower = name.to_ascii_lowercase();
                        if KEPT_SUFFIXES.iter().any(|kept| lower.ends_with(kept)) {
                            name.to_string()
                        } else {
                            "<host>".to_string()
                        }
                    })
                    .into_owned()
            } else {
                line.to_string()
            }
        })
        .collect();
    let s = IPV6_RUN_RE.replace_all(&s, |c: &regex::Captures| {
        let run = &c[0];
        let is_addr = |t: &str| {
            let addr = t.split('%').next().unwrap_or(t);
            addr.matches(':').count() >= 2 && addr.parse::<Ipv6Addr>().is_ok()
        };
        let trimmed = run.trim_end_matches(['.', ',']);
        // `<addr>: <error>` glues a colon to the run; `fe80::` itself ends in one.
        let trimmed = if is_addr(trimmed) {
            trimmed
        } else {
            trimmed.strip_suffix(':').unwrap_or(trimmed)
        };
        if is_addr(trimmed) {
            format!("<ipv6>{}", &run[trimmed.len()..])
        } else {
            run.to_string()
        }
    });
    let s = IPV4_RE.replace_all(&s, |c: &regex::Captures| {
        if c[0].parse::<Ipv4Addr>().is_ok() {
            "<ipv4>".to_string()
        } else {
            c[0].to_string()
        }
    });
    s.into_owned()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn redacts_tokens_but_keeps_plain_text() {
        let input =
            "hi Authorization: Bearer abcdef123456 key ah_aBcDeFgH1234 jwt eyJhbGciOiJI.eyJzdWIiOiJ.sig";
        let out = redact(input);
        assert!(!out.contains("abcdef123456"), "bearer token leaked: {out}");
        assert!(!out.contains("ah_aBcDeFgH1234"), "api key leaked: {out}");
        assert!(out.contains("hi"));
        assert!(out.contains("Bearer <redacted>"));
        assert!(out.contains("ah_<redacted>"));
        assert!(out.contains("<redacted-jwt>"));
    }

    #[test]
    fn redacts_opaque_token_key_values() {
        // 3.57: an frp auth token / refresh token matches none of the fixed shapes,
        // but appears as token/secret/refresh=<value> in the frpc log tail.
        let out = redact("auth.token = \"9f3ab12cd45ef678\"\nrefresh: abcdef1234567890");
        assert!(!out.contains("9f3ab12cd45ef678"), "frp token leaked: {out}");
        assert!(
            !out.contains("abcdef1234567890"),
            "refresh token leaked: {out}"
        );
        assert!(out.contains("token=<redacted>"));
        assert!(out.contains("refresh=<redacted>"));
    }

    /// A directory of its own for one test case under the system temp dir, gone with the guard.
    struct Scratch(PathBuf);

    impl Scratch {
        fn new(case: &str) -> Self {
            let dir =
                std::env::temp_dir().join(format!("ah-diagnostics-{case}-{}", std::process::id()));
            let _ = std::fs::remove_dir_all(&dir);
            std::fs::create_dir_all(&dir).unwrap();
            Self(dir)
        }
    }

    impl Drop for Scratch {
        fn drop(&mut self) {
            let _ = std::fs::remove_dir_all(&self.0);
        }
    }

    fn kunde_a() -> Workspace {
        Workspace {
            id: crate::workspace::WorkspaceId::parse("kunde-a").unwrap(),
            name: "Kunde A".to_string(),
            legacy_keys: false,
        }
    }

    #[test]
    fn per_process_log_path_follows_the_log_name_of_the_process() {
        let dir = Path::new("logs");
        let ws = kunde_a();
        // The names the start gives the log plugin (`Mode::log_name`), plus its `.log`.
        let workspace_log = format!("{}.log", Mode::Workspace(ws.id.clone()).log_name());
        let launcher_log = format!("{}.log", Mode::Launcher.log_name());
        assert_eq!(log_path(dir, Some(&ws)), dir.join(&workspace_log));
        assert_eq!(workspace_log, "adminhelper-kunde-a.log");
        assert_eq!(log_path(dir, None), dir.join(&launcher_log));
        assert_eq!(launcher_log, "adminhelper.log", "the log before workspaces");
    }

    #[test]
    fn per_process_report_file_is_named_after_the_log_of_the_process() {
        let dir = Path::new("logs");
        let stamp = "20261020T081500Z";
        assert_eq!(
            report_path(dir, Some(&kunde_a()), stamp),
            dir.join("adminhelper-kunde-a-diagnostics-20261020T081500Z.txt")
        );
        assert_eq!(
            report_path(dir, None, stamp),
            dir.join("adminhelper-diagnostics-20261020T081500Z.txt"),
            "the name before workspaces"
        );
    }

    #[test]
    fn per_process_report_reads_its_own_log_and_names_the_workspace_id() {
        let scratch = Scratch::new("own-log");
        std::fs::write(scratch.0.join("adminhelper.log"), "launcher line\n").unwrap();
        std::fs::write(
            scratch.0.join("adminhelper-kunde-a.log"),
            "workspace line\n",
        )
        .unwrap();

        let ws = kunde_a();
        let ours = report(&scratch.0, "1.2.3", Some(&ws), None);
        assert!(ours.contains("workspace line"), "{ours}");
        assert!(!ours.contains("launcher line"), "{ours}");
        assert!(ours.contains("workspace: kunde-a\n"), "{ours}");
        assert!(!ours.contains("Kunde A"), "the name stays out: {ours}");

        let launcher = report(&scratch.0, "1.2.3", None, None);
        assert!(launcher.contains("launcher line"), "{launcher}");
        assert!(!launcher.contains("workspace line"), "{launcher}");
        assert!(
            launcher.contains("workspace: none (launcher)\n"),
            "{launcher}"
        );
    }

    #[test]
    fn the_report_names_no_home_host_or_address_and_keeps_its_error_lines() {
        let scratch = Scratch::new("anonymize");
        let home = scratch.0.join("home").join("alice");
        let log_dir = home
            .join(".local")
            .join("share")
            .join("adminhelper")
            .join("logs");
        std::fs::create_dir_all(&log_dir).unwrap();
        let log = [
            format!("[WARN][adminhelper::frpc] no frpc config left behind in {}", log_dir.display()),
            "[INFO][adminhelper::keyring_store] stored TERMSRV/rdp01.customer.example".to_string(),
            "[WARN][adminhelper::frpc] [frpc stderr] 2026-12-09 19:45:57.123 [E] \
             [client/service.go:295] connect to server error: dial tcp: lookup frp.customer.example: \
             no such host"
                .to_string(),
            "[WARN][adminhelper::frpc] [frpc stderr] login to server failed: gw.lan refused".to_string(),
            "[ERROR][com.freerdp.core] - connect to 192.0.2.10:3389 failed, \
             freerdp_set_last_error_ex ERRCONNECT_CONNECT_FAILED [0x00020006]"
                .to_string(),
            "[INFO][adminhelper::rdp] trying [2001:db8::17]:3389 and fe80::1%eth0, then ::ffff:198.51.100.7."
                .to_string(),
            "[WARN][adminhelper::rdp] connect to 2001:db8::42: Connection refused".to_string(),
        ]
        .join("\n");
        std::fs::write(log_dir.join("adminhelper.log"), log).unwrap();

        let out = report(&log_dir, "0.48.3", None, Some(&home));
        for leak in [
            home.display().to_string(),
            "alice".to_string(),
            "rdp01".to_string(),
            "customer.example".to_string(),
            "gw.lan".to_string(),
            "192.0.2.10".to_string(),
            "2001:db8::17".to_string(),
            "fe80::1".to_string(),
            "2001:db8::42".to_string(),
            "198.51.100.7".to_string(),
        ] {
            assert!(!out.contains(&leak), "{leak} leaked: {out}");
        }
        // The report keeps the separators of the platform: `~\.local\…` under Windows.
        let native = |p: &str| p.replace('/', std::path::MAIN_SEPARATOR_STR);
        for kept in [
            native("log file: ~/.local/share/adminhelper/logs/adminhelper.log"),
            native("no frpc config left behind in ~/.local/share/adminhelper/logs"),
            "TERMSRV/<host>".to_string(),
            "lookup <host>: no such host".to_string(),
            "[client/service.go:295]".to_string(),
            "19:45:57.123".to_string(),
            "connect to <ipv4>:3389 failed".to_string(),
            "ERRCONNECT_CONNECT_FAILED [0x00020006]".to_string(),
            "[adminhelper::rdp] trying [<ipv6>]:3389 and <ipv6>, then <ipv6>.".to_string(),
            "version : 0.48.3".to_string(),
            "connect to <ipv6>: Connection refused".to_string(),
        ] {
            assert!(out.contains(&kept), "{kept} missing: {out}");
        }
        // Only the home directory itself, not a sibling that starts with its name.
        assert_eq!(
            anonymize(
                "/home/al/x /home/alice/y /home/al",
                Some(Path::new("/home/al"))
            ),
            "~/x /home/alice/y ~"
        );
        // A full stop ends the path too, a dot inside a longer name does not.
        assert_eq!(
            anonymize(
                "in /home/al. not /home/al.old\n/home/al.",
                Some(Path::new("/home/al"))
            ),
            "in ~. not /home/al.old\n~."
        );
    }

    #[cfg(unix)]
    #[test]
    fn the_report_file_is_for_its_owner_only() {
        use std::os::unix::fs::PermissionsExt;
        let scratch = Scratch::new("mode");
        let path = scratch.0.join("report.txt");
        // A report of the same second replaces one with wider rights, and narrows them.
        std::fs::write(&path, "old").unwrap();
        std::fs::set_permissions(&path, std::fs::Permissions::from_mode(0o644)).unwrap();
        write_report(&path, "new").unwrap();
        let mode = std::fs::metadata(&path).unwrap().permissions().mode() & 0o777;
        assert_eq!(mode, 0o600);
        assert_eq!(std::fs::read_to_string(&path).unwrap(), "new");
    }

    #[test]
    fn tail_keeps_last_lines() {
        assert_eq!(tail("a\nb\nc\nd\n", 2), "c\nd\n");
        assert_eq!(tail("x\n", 5), "x\n");
    }

    #[test]
    fn redact_body_truncates_over_the_char_cap() {
        // 6.106: a body over MAX_BODY_CHARS is cut to the cap plus a marker; under it, unchanged.
        // This is the anti-flooding defence against a malicious/broken server flooding the UI/log.
        let long = "a".repeat(MAX_BODY_CHARS + 100);
        let out = redact_body(&long);
        assert!(
            out.contains("… (gekürzt)"),
            "over-cap body must be truncated: {out}"
        );
        assert!(out.starts_with(&"a".repeat(MAX_BODY_CHARS)));
        assert_eq!(redact_body("short body"), "short body");
    }

    #[test]
    fn redact_body_truncation_is_char_safe_on_multibyte() {
        // 6.106: the cut counts chars(), not bytes — a multibyte char at the boundary must not panic.
        let multibyte = "🔒".repeat(MAX_BODY_CHARS + 10);
        let out = redact_body(&multibyte);
        assert!(out.contains("… (gekürzt)"));
    }
}
