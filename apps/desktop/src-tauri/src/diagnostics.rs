// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//! Redacted desktop diagnostics report for bug reports: version, OS, workspace id and
//! the tail of this process's rotating log file, with secret-looking tokens masked, the home
//! directory and IP addresses replaced, and host names replaced: those the workspace knows (its
//! server, its connections, its tunnel) wherever they stand, any other where the log is known to
//! name one (`TERMSRV/` entries, frpc's own lines). Written owner-only next to the log file; the
//! path is returned to the UI for the user to attach to an issue.

use chrono::Utc;
use regex::Regex;
use std::collections::BTreeSet;
use std::net::{IpAddr, Ipv4Addr, Ipv6Addr};
use std::path::{Path, PathBuf};
use std::sync::LazyLock;
use tauri::{AppHandle, Manager};
use url::Url;

use crate::error::AppError;
use crate::models::Connection;
use crate::storage;
use crate::workspace::{self, Meta, Mode, Workspace};

const LOG_TAIL_LINES: usize = 400;

/// Build a redacted report, write it into the app log dir and return its path.
pub fn generate(app: &AppHandle) -> Result<String, AppError> {
    let log_dir = app
        .path()
        .app_log_dir()
        .map_err(|e| AppError::Connection(format!("Log-Verzeichnis: {e}")))?;
    // No workspace is no error here: the launcher has none, and a report must come out anyway.
    let workspace = workspace::current().ok();
    let hosts = match &workspace {
        Some(ws) => {
            let base = storage::app_data_dir(app)?;
            let run_dir = app
                .path()
                .app_local_data_dir()
                .map(|local| ws.run_dir(&local))
                .ok();
            known_hosts(ws, &base, run_dir.as_deref())
        }
        None => KnownHosts::default(),
    };
    let redacted = report(
        &log_dir,
        &app.package_info().version.to_string(),
        workspace.as_ref(),
        app.path().home_dir().ok().as_deref(),
        &hosts,
    );
    narrow_old_reports(&log_dir);
    let out = report_path(
        &log_dir,
        workspace.as_ref(),
        &Utc::now().format("%Y%m%dT%H%M%SZ").to_string(),
    );
    write_report(&out, &redacted)?;
    Ok(out.display().to_string())
}

/// Writes `content` to `path` for its owner only, in a new file that then takes the name: a
/// report of the same second it replaces may be open elsewhere, and that handle keeps the old one.
fn write_report(path: &Path, content: &str) -> Result<(), AppError> {
    let mut tmp = path.as_os_str().to_owned();
    tmp.push(format!(".{}.tmp", std::process::id()));
    let tmp = PathBuf::from(tmp);
    let replaced = storage::fill_private(&tmp, content.as_bytes()).and_then(|()| {
        #[cfg(not(unix))]
        storage::harden_permissions(&tmp);
        std::fs::rename(&tmp, path)
    });
    if replaced.is_err() {
        let _ = std::fs::remove_file(&tmp);
    }
    Ok(replaced?)
}

/// Gives the reports in `log_dir` to their owner only: older versions wrote them readable for
/// every user. Unix only, as the log dir of Windows is the user's own.
#[cfg(unix)]
fn narrow_old_reports(log_dir: &Path) {
    use std::os::unix::fs::PermissionsExt;
    let Ok(entries) = std::fs::read_dir(log_dir) else {
        return;
    };
    for entry in entries.flatten() {
        let name = entry.file_name();
        let name = name.to_string_lossy();
        let is_report = name.starts_with(&log_name(None))
            && name.contains("-diagnostics-")
            && name.ends_with(".txt");
        // `file_type` does not follow a link, `set_permissions` would.
        if !is_report || !entry.file_type().is_ok_and(|kind| kind.is_file()) {
            continue;
        }
        let owner_only = std::fs::Permissions::from_mode(0o600);
        if let Err(e) = std::fs::set_permissions(entry.path(), owner_only) {
            log::warn!("an older diagnostics report keeps its permissions: {e}");
        }
    }
}

#[cfg(not(unix))]
fn narrow_old_reports(_log_dir: &Path) {}

/// The longest host name in bytes (a DNS name has 253, one written in Unicode may take more).
const MAX_NAME: usize = 512;
/// Keeps a pattern of names of that length within the size limit of a regex.
const NAMES_PER_PATTERN: usize = 50;

/// The host names a workspace knows, and whether one of its files did not load in full.
#[derive(Default)]
struct KnownHosts {
    names: BTreeSet<String>,
    incomplete: bool,
}

impl KnownHosts {
    /// Takes the host out of `text`: a URL, or `[user@]host[:port]`. An address is none to know,
    /// `anonymize` finds each by its form, and `localhost` names nothing. The host of a URL is
    /// taken as it is written and as the parser spells it (an international name in punycode).
    fn add(&mut self, text: &str) {
        let text = text.trim();
        let rest = text.split_once("://").map_or(text, |(_, rest)| rest);
        let authority = rest.split(['/', '?', '#']).next().unwrap_or(rest);
        let host = authority.rsplit('@').next().unwrap_or(authority);
        let written = match host.rsplit_once(':') {
            // The last group of an IPv6 address is no port.
            _ if is_address(host) => host,
            Some((name, port)) if port.chars().all(|c| c.is_ascii_digit()) => name,
            _ => host,
        };
        let parsed = Url::parse(text).ok();
        for name in [
            Some(written),
            parsed.as_ref().and_then(|url| url.host_str()),
        ] {
            let name = name
                .unwrap_or_default()
                .trim_end_matches('.')
                .to_lowercase();
            if name.is_empty() || name == "localhost" || is_address(&name) {
                continue;
            }
            if name.len() > MAX_NAME {
                self.incomplete = true;
                continue;
            }
            self.names.insert(name);
        }
    }

    fn add_connection(&mut self, connection: &Connection) {
        for text in [&connection.host, &connection.url].into_iter().flatten() {
            self.add(text);
        }
        let Some(options) = connection.options.as_ref() else {
            return;
        };
        if let Some(gateway) = options.rdp.as_ref().and_then(|rdp| rdp.gateway.as_ref()) {
            self.add(gateway);
        }
        let Some(ssh) = options.ssh.as_ref() else {
            return;
        };
        for hop in ssh.jump_host.iter().flat_map(|jump| jump.split(',')) {
            self.add(hop);
        }
        for target in ssh.forwards.iter().filter_map(|f| f.target.as_ref()) {
            self.add(target);
        }
    }

    /// `text` with `<host>` for each name of several labels, or for each of a single one.
    fn replace(&self, text: String, single: bool) -> String {
        let patterns = self.patterns(single);
        patterns.iter().fold(text, |text, pattern| {
            pattern.replace_all(&text, "<host>").into_owned()
        })
    }

    /// The patterns of these names, the longest first, so a name does not end inside a longer one;
    /// the labels behind a short name go with it, as they name its domain. In parts, as a pattern
    /// has a size limit.
    fn patterns(&self, single: bool) -> Vec<Regex> {
        let of_kind = |name: &&String| name.contains('.') != single;
        let mut names: Vec<&String> = self.names.iter().filter(of_kind).collect();
        names.sort_by_key(|name| std::cmp::Reverse(name.len()));
        names
            .chunks(NAMES_PER_PATTERN)
            .map(|part| {
                let part: Vec<String> = part.iter().map(|name| regex::escape(name)).collect();
                Regex::new(&format!(
                    r"(?i)\b{{start-half}}(?:{})(?:\.[a-z0-9-]+)*\b{{end-half}}",
                    part.join("|")
                ))
                .expect("escaped names within the limits are a valid pattern")
            })
            .collect()
    }
}

/// Whether `host` is an IP address, an IPv6 one with or without brackets and zone.
fn is_address(host: &str) -> bool {
    let host = host.trim_matches(['[', ']']);
    host.split('%')
        .next()
        .is_some_and(|addr| addr.parse::<IpAddr>().is_ok())
}

/// The hosts of `ws` in the app data dir `base`: its server or sync source, those of its
/// connections, and the frp server its tunnel in `run_dir` runs to.
fn known_hosts(ws: &Workspace, base: &Path, run_dir: Option<&Path>) -> KnownHosts {
    let mut hosts = KnownHosts::default();
    match Meta::load(&ws.data_dir(base)) {
        Ok(meta) => meta.url.iter().for_each(|url| hosts.add(url)),
        Err(_) => hosts.incomplete = true,
    }
    match storage::load_connections_counted(base) {
        Ok((connections, unreadable)) => {
            connections.iter().for_each(|c| hosts.add_connection(c));
            hosts.incomplete |= unreadable > 0;
        }
        Err(_) => hosts.incomplete = true,
    }
    // There only while the tunnel runs; without it frpc's own lines still lose their names.
    let server = run_dir
        .and_then(|dir| std::fs::read_to_string(dir.join(crate::frpc::VISITOR_CONFIG)).ok())
        .and_then(|config| config.parse::<toml::Table>().ok())
        .and_then(|config| Some(config.get("serverAddr")?.as_str()?.to_string()));
    if let Some(server) = server {
        hosts.add(&server);
    }
    hosts
}

/// The redacted report of the process serving `workspace` (none: the launcher), with the tail of
/// that process's own log in `log_dir`; `home` becomes `~`, each of `hosts` `<host>`.
fn report(
    log_dir: &Path,
    version: &str,
    workspace: Option<&Workspace>,
    home: Option<&Path>,
    hosts: &KnownHosts,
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
    if hosts.incomplete {
        report.push_str(
            "note: a file of the workspace did not load in full; its host names may still stand below\n\n",
        );
    }

    report.push_str(&format!("## Log (last {LOG_TAIL_LINES} lines)\n"));
    match std::fs::read_to_string(&log_path) {
        Ok(content) => report.push_str(&tail(&content, LOG_TAIL_LINES)),
        Err(e) => report.push_str(&format!("(log not available: {e})\n")),
    }

    anonymize(&redact(&report), home, hosts)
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
/// The identifier of the app, part of its paths under `~`; it looks like a host name.
const APP_ID: &str = "com.admincave.adminhelper";
const KEPT_SUFFIXES: &[&str] = &[".go", ".toml", ".ini", ".log", ".json", ".exe"];
static IPV4_RE: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"\b\d{1,3}(?:\.\d{1,3}){3}\b").unwrap());
// Every run of characters an IPv6 address (with zone and embedded IPv4) is made of; a run is
// replaced only when it parses, so `adminhelper::frpc` and `19:45:57` stay.
static IPV6_RUN_RE: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"[0-9A-Za-z_:.%]+").unwrap());

/// Replaces what names the user's machine and targets in a report for public issues: the home
/// directory by `~`, every one of `hosts`, the host of a `TERMSRV/` entry, host names in frpc's own
/// lines (the names of the gateway and the tunnel), and every IPv4 and IPv6 address. The rest of a
/// line stays.
fn anonymize(s: &str, home: Option<&Path>, hosts: &KnownHosts) -> String {
    let mut s = s.to_string();
    if let Some(home) = home.map(|h| h.display().to_string()) {
        // A root or empty home would turn every separator into `~`.
        if home.trim_matches(['/', '\\']).len() > 1 {
            // Only where no name goes on: home /home/al must not turn /home/alice into ~ice. A dot
            // belongs to a longer name only if a letter, digit, `_` or `.` follows it, hyphens only if
            // a letter, digit, `_`, `.` or `-` does, and dots behind hyphens count like a lone dot.
            let at_boundary = Regex::new(&format!(
                r"(?m){}([^\w.-]|\.+(?:[^\w.]|$)|-+(?:[^\w.-]|\.+(?:[^\w.]|$)|$)|$)",
                regex::escape(&home)
            ))
            .expect("escaped home is a valid pattern");
            s = at_boundary.replace_all(&s, "~$1").into_owned();
        }
    }
    // Before the rest, which would take a name with an address or an underscore in it apart.
    let s = hosts.replace(s, false);
    let s = TERMSRV_RE.replace_all(&s, "TERMSRV/<host>");
    let s: String = s
        .split_inclusive('\n')
        .map(|line| {
            if line.contains("[frpc") {
                HOSTNAME_RE
                    .replace_all(line, |c: &regex::Captures| {
                        let name = &c[0];
                        let lower = name.to_ascii_lowercase();
                        if lower == APP_ID || KEPT_SUFFIXES.iter().any(|kept| lower.ends_with(kept))
                        {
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
    // Last: a host may be called like a part of an address or like the marks looked for above.
    hosts.replace(s.into_owned(), true)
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
        let ours = report(&scratch.0, "1.2.3", Some(&ws), None, &KnownHosts::default());
        assert!(ours.contains("workspace line"), "{ours}");
        assert!(!ours.contains("launcher line"), "{ours}");
        assert!(ours.contains("workspace: kunde-a\n"), "{ours}");
        assert!(!ours.contains("Kunde A"), "the name stays out: {ours}");

        let launcher = report(&scratch.0, "1.2.3", None, None, &KnownHosts::default());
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

        let out = report(
            &log_dir,
            "0.48.3",
            None,
            Some(&home),
            &KnownHosts::default(),
        );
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
                Some(Path::new("/home/al")),
                &KnownHosts::default()
            ),
            "~/x /home/alice/y ~"
        );
        // At the end of a sentence, but not in a longer name.
        assert_eq!(
            anonymize(
                "left /home/al. Kept /home/al.old, wrote /home/al.",
                Some(Path::new("/home/al")),
                &KnownHosts::default()
            ),
            "left ~. Kept /home/al.old, wrote ~."
        );
        // The dot may be followed by more punctuation.
        assert_eq!(
            anonymize(
                "(in /home/al.) said \"/home/al.\" then /home/al... kept /home/al..old",
                Some(Path::new("/home/al")),
                &KnownHosts::default()
            ),
            "(in ~.) said \"~.\" then ~... kept /home/al..old"
        );
        // Whatever does not continue a name ends the path.
        assert_eq!(
            anonymize(
                "<file:///home/al> ${/home/al} `/home/al` /home/al! /home/al? /home/al.- \
                 kept /home/al-2 /home/al_b /home/al2",
                Some(Path::new("/home/al")),
                &KnownHosts::default()
            ),
            "<file://~> ${~} `~` ~! ~? ~.- kept /home/al-2 /home/al_b /home/al2"
        );
        // Hyphens that no name follows end the path too.
        assert_eq!(
            anonymize(
                "/home/al->x /home/al- /home/al--) kept /home/al-2 /home/al--x /home/al-.d /home/al-",
                Some(Path::new("/home/al")),
                &KnownHosts::default()
            ),
            "~->x ~- ~--) kept /home/al-2 /home/al--x /home/al-.d ~-"
        );
        // So do hyphens before the period that ends a sentence.
        assert_eq!(
            anonymize(
                "gone /home/al-. and /home/al--... (/home/al-.) kept /home/al-..d /home/al-.d /home/al-.",
                Some(Path::new("/home/al")),
                &KnownHosts::default()
            ),
            "gone ~-. and ~--... (~-.) kept /home/al-..d /home/al-.d ~-."
        );
    }

    #[test]
    fn a_known_host_is_replaced_wherever_it_stands() {
        let mut hosts = KnownHosts::default();
        for text in [
            "https://admin@helper.customer.example:8443/path",
            "rdp01",
            "root@jump.customer.example:2222",
            "db:5432",
            "192.0.2.7",
            "[2001:db8::7]:22",
            "root@2001:db8::17",
            "fe80::1%eth0",
            "::1",
            "https://b\u{fc}cher.example/a@b",
            "https://bad host/x",
            "localhost",
            "",
        ] {
            hosts.add(text);
        }
        assert_eq!(
            hosts.names.iter().map(String::as_str).collect::<Vec<_>>(),
            [
                "bad host",
                "b\u{fc}cher.example",
                "db",
                "helper.customer.example",
                "jump.customer.example",
                "rdp01",
                "xn--bcher-kva.example"
            ]
        );

        assert_eq!(
            anonymize(
                "[WARN][adminhelper::tofu] the TOFU pin of Helper.customer.example:8443 stays\n\
                 RDP01 resolved to no address, redirect to rdp01.customer.example:3389\n\
                 xrdp01 and rdp012 on localhost, db.\n\
                 connect to 2001:db8::17: refused, fe80::a1b2:c3ff:fed4:e5f6 and 2001:db::1",
                None,
                &hosts
            ),
            "[WARN][adminhelper::tofu] the TOFU pin of <host>:8443 stays\n\
             <host> resolved to no address, redirect to <host>:3389\n\
             xrdp01 and rdp012 on localhost, <host>.\n\
             connect to <ipv6>: refused, <ipv6> and <ipv6>"
        );
    }

    #[test]
    fn a_host_named_like_a_mark_hides_no_other_name() {
        let mut hosts = KnownHosts::default();
        hosts.add("frpc");
        hosts.add("termsrv");
        hosts.add("192.0.2.7.customer.example");
        hosts.add("web_01.customer.example");
        let out = anonymize(
            "[frpc] login to gw.customer.example, web_01.customer.example\nTERMSRV/web01 192.0.2.7.customer.example",
            None,
            &hosts,
        );
        assert!(!out.contains("customer") && !out.contains("web"), "{out}");
    }

    // The number comes first: names that differ only at the end fold into one prefix, and the
    // pattern would stay small enough with far more of them than NAMES_PER_PATTERN.
    #[test]
    fn many_long_names_are_all_replaced() {
        let mut hosts = KnownHosts::default();
        for i in 0..250 {
            hosts.add(&format!("{i}{}", "k".repeat(500)));
        }
        let text = format!("0{0} 249{0}", "k".repeat(500));
        assert_eq!(anonymize(&text, None, &hosts), "<host> <host>");
        assert!(!hosts.incomplete);

        hosts.add(&"k".repeat(MAX_NAME + 1));
        assert!(hosts.incomplete);
    }

    #[test]
    fn the_hosts_of_a_workspace_come_from_its_server_connections_and_tunnel() {
        let scratch = Scratch::new("hosts");
        let ws = kunde_a();
        let _entered = workspace::enter(ws.clone());
        let dir = ws.data_dir(&scratch.0);
        let run_dir = ws.run_dir(&scratch.0);
        std::fs::create_dir_all(&run_dir).unwrap();
        std::fs::write(
            dir.join("workspace.json"),
            serde_json::json!({
                "kind": "server", "name": "Kunde A", "color": "#64748b",
                "url": "https://helper.customer.example", "intervalMinutes": 15,
                "allowSelfSignedCerts": false, "lastUsername": null, "legacyKeys": false,
            })
            .to_string(),
        )
        .unwrap();
        let connection = |id: &str, more: serde_json::Value| {
            let mut value = serde_json::json!({
                "id": id, "name": id, "kind": "ssh", "host": null, "port": null,
                "username": null, "domain": null, "keyPath": null, "url": null, "notes": null,
                "lastUsed": null,
            });
            value
                .as_object_mut()
                .unwrap()
                .extend(more.as_object().unwrap().clone());
            value
        };
        let connections = serde_json::json!([
            connection(
                "a",
                serde_json::json!({
                    "host": "web01",
                    "options": {"ssh": {
                        "jumpHost": "ops@jump1:22,jump2",
                        "forwards": [{"type": "L", "listen": "8080", "target": "db01:5432"}],
                    }},
                })
            ),
            connection(
                "b",
                serde_json::json!({"kind": "web", "url": "https://wiki.customer.example/x"})
            ),
            connection(
                "c",
                serde_json::json!({
                    "kind": "rdp", "host": "192.0.2.7",
                    "options": {"rdp": {"gateway": "rdgw01:443"}},
                })
            ),
        ]);
        std::fs::write(dir.join("connections.json"), connections.to_string()).unwrap();
        std::fs::write(
            run_dir.join("visitor.toml"),
            "serverAddr = \"frps01\"\nserverPort = 7000\n",
        )
        .unwrap();

        let hosts = known_hosts(&ws, &scratch.0, Some(&run_dir));

        assert!(!hosts.incomplete);
        assert_eq!(
            hosts.names.iter().map(String::as_str).collect::<Vec<_>>(),
            [
                "db01",
                "frps01",
                "helper.customer.example",
                "jump1",
                "jump2",
                "rdgw01",
                "web01",
                "wiki.customer.example"
            ]
        );

        // A file or an entry that does not load does not stop the report, but it says so.
        std::fs::write(dir.join("connections.json"), r#"[{"kind": "newer"}]"#).unwrap();
        assert!(known_hosts(&ws, &scratch.0, None).incomplete);
        std::fs::write(dir.join("connections.json"), "{").unwrap();
        let hosts = known_hosts(&ws, &scratch.0, None);
        assert!(hosts.incomplete);
        let out = report(&scratch.0, "1.2.3", Some(&ws), None, &hosts);
        assert!(
            out.contains("note: a file of the workspace did not load in full"),
            "{out}"
        );
    }

    #[test]
    fn the_app_id_in_a_path_is_no_host() {
        let config = include_str!("../tauri.conf.json");
        assert!(config.contains(&format!("\"identifier\": \"{APP_ID}\"")));
        let line = format!("[frpc stderr] open ~/.local/share/{APP_ID}/run: gw.lan refused");
        assert_eq!(
            anonymize(&line, None, &KnownHosts::default()),
            format!("[frpc stderr] open ~/.local/share/{APP_ID}/run: <host> refused")
        );
    }

    #[cfg(unix)]
    #[test]
    fn older_reports_are_narrowed_to_their_owner() {
        use std::os::unix::fs::PermissionsExt;
        let scratch = Scratch::new("narrow");
        let mode = |name: &str| {
            let meta = std::fs::metadata(scratch.0.join(name)).unwrap();
            meta.permissions().mode() & 0o777
        };
        let ours = [
            "adminhelper-diagnostics-20261020T081500Z.txt",
            "adminhelper-kunde-a-diagnostics-20261020T081500Z.txt",
        ];
        for name in ours.iter().chain(&["adminhelper.log", "other.txt"]) {
            let path = scratch.0.join(name);
            std::fs::write(&path, "x").unwrap();
            std::fs::set_permissions(&path, std::fs::Permissions::from_mode(0o644)).unwrap();
        }
        let link = scratch.0.join("adminhelper-diagnostics-link.txt");
        std::os::unix::fs::symlink(scratch.0.join("other.txt"), link).unwrap();

        narrow_old_reports(&scratch.0);

        assert_eq!(ours.map(mode), [0o600, 0o600]);
        assert_eq!(mode("adminhelper.log"), 0o644);
        assert_eq!(mode("other.txt"), 0o644, "a link is not followed");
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
        let mut open_before = std::fs::File::open(&path).unwrap();
        write_report(&path, "new").unwrap();
        let mode = std::fs::metadata(&path).unwrap().permissions().mode() & 0o777;
        assert_eq!(mode, 0o600);
        assert_eq!(std::fs::read_to_string(&path).unwrap(), "new");
        // Who had the old one open reads the old one.
        let mut seen = String::new();
        std::io::Read::read_to_string(&mut open_before, &mut seen).unwrap();
        assert_eq!(seen, "old");
        assert_eq!(std::fs::read_dir(&scratch.0).unwrap().count(), 1);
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
