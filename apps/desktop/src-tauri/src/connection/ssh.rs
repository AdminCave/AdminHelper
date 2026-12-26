// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

use std::path::{Path, PathBuf};
use std::sync::LazyLock;

use regex::Regex;

use crate::error::AppError;
use crate::models::{Connection, SshAuthMethod, SshForwardKind, SshOptions};
use crate::terminal::{open_linux_terminal, open_windows_terminal, shell_escape};
use crate::validation::required;

fn build_ssh_command(args: &[String]) -> String {
    let mut parts = vec!["ssh".to_string()];
    for arg in args {
        parts.push(shell_escape(arg));
    }
    parts.join(" ")
}

// Build the ssh argument vector. Extracted from open_ssh so the arg logic (port only when != 22,
// the `--` separator right before the target, the -i key path, the user@host assembly) is unit-
// tested without touching the terminal I/O (6.32). The embedded terminal starts ssh with the
// same argv (R-1069), on Unix behind the switches of its ControlMaster (`control_args`, R-1072).
pub(crate) fn build_ssh_args(connection: &Connection) -> Result<Vec<String>, AppError> {
    let (mut args, target) = base_args(connection, true)?;
    args.push("--".to_string());
    args.push(target);
    Ok(args)
}

/// The argv of the `ssh` that carries the SFTP channel of a terminal session (R-1072): the
/// switches of the connection without its forwards and agent forwarding (a second ssh would
/// bind the forwards again), never a prompt (`BatchMode`), over the ControlMaster socket of the
/// session when it has one, then the `sftp` subsystem. The `-o` switches below clear what
/// `~/.ssh/config` sets for the host as well, as sftp(1) does: the first value ssh reads wins.
pub(crate) fn build_sftp_args(
    connection: &Connection,
    control_path: Option<&Path>,
) -> Result<Vec<String>, AppError> {
    let (mut args, target) = base_args(connection, false)?;
    for option in [
        "BatchMode=yes",
        "ClearAllForwardings=yes",
        "ForwardAgent=no",
        "ForwardX11=no",
        "PermitLocalCommand=no",
    ] {
        args.push("-o".to_string());
        args.push(option.to_string());
    }
    if let Some(path) = control_path {
        args.extend(control_args(path, false));
    }
    args.extend(["-s", "--"].map(String::from));
    args.push(target);
    args.push("sftp".to_string());
    Ok(args)
}

/// The remote action of [`build_credential_args`] before its ref (R-1225): the agent reads the
/// credential from the pseudo terminal, without echo, and keeps it in its root-only file.
const CREDENTIAL_SET: [&str; 5] = ["sudo", "adminhelper-agent", "monitor", "credential", "set"];

/// The refs the agent takes (`credentials.ValidRef` in apps/agent): its pattern and length.
const CREDENTIAL_REF_PATTERN: &str =
    r"^[A-Za-z0-9][A-Za-z0-9_.:@-]*(/[A-Za-z0-9][A-Za-z0-9_.:@-]*)*$";
const CREDENTIAL_REF_MAX: usize = 255;

static CREDENTIAL_REF_RE: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(CREDENTIAL_REF_PATTERN).expect("credential ref pattern"));

/// The argv of the `ssh` that stores the monitoring credential `credential_ref` on the host of
/// `connection` (R-1225): the switches of the connection without its forwards and agent
/// forwarding (the action needs neither, and a terminal of the same connection may hold the
/// forwards), a pseudo terminal for the password of sudo and the prompt of the agent, then the
/// fixed remote action. ssh joins the words after the target into one line for the login shell
/// of the host, so the ref passes only as the agent's pattern allows it: no blank, no shell
/// character, no leading `-`.
pub(crate) fn build_credential_args(
    connection: &Connection,
    credential_ref: &str,
) -> Result<Vec<String>, AppError> {
    if credential_ref.len() > CREDENTIAL_REF_MAX || !CREDENTIAL_REF_RE.is_match(credential_ref) {
        return Err(AppError::Validation(format!(
            "invalid credential ref: segments of letters, digits and _ . : @ - separated by /, \
             each starting with a letter or digit, at most {CREDENTIAL_REF_MAX} characters"
        )));
    }
    let (mut args, target) = base_args(connection, false)?;
    args.extend(["-t", "--"].map(String::from));
    args.push(target);
    args.extend(CREDENTIAL_SET.map(String::from));
    args.push(credential_ref.to_string());
    Ok(args)
}

/// The units [`build_journal_args`] takes: the unit class of the agent's command allowlist
/// (`argClasses["unit"]` in apps/agent), whole, and at most systemd's 255 characters
/// (systemd.unit(5)). Its `\` is systemd's escape, as in `dev-disk-by\x2duuid.device`.
const JOURNAL_UNIT_CLASS: &str = r"[A-Za-z0-9:_.@\\][A-Za-z0-9:_.@\\-]*";
const JOURNAL_UNIT_MAX: usize = 255;

static JOURNAL_UNIT_RE: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(&format!("^(?:{JOURNAL_UNIT_CLASS})$")).expect("journal unit pattern")
});

/// The Windows service names "Mehr Log" takes: the agent's class for a watched service
/// (`reWinServiceName`), but none that begins with `-`, and at most the SCM's 256 characters. No
/// character of it ends a PowerShell string in single quotes or starts a wildcard of
/// `Get-Service -Name`.
const WINDOWS_SERVICE_CLASS: &str = r"[A-Za-z0-9._$][A-Za-z0-9._$-]*";
const WINDOWS_SERVICE_MAX: usize = 256;

static WINDOWS_SERVICE_RE: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(&format!("^(?:{WINDOWS_SERVICE_CLASS})$")).expect("windows service pattern")
});

/// The rc.d script names "Mehr Log" takes on FreeBSD: the agent's `rcscript` class, whole.
const RC_SCRIPT_CLASS: &str = r"[A-Za-z0-9_][A-Za-z0-9._-]*";
const RC_SCRIPT_MAX: usize = 255;

static RC_SCRIPT_RE: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(&format!("^(?:{RC_SCRIPT_CLASS})$")).expect("rc script pattern"));

/// The platform of the host whose service log "Mehr Log" shows (R-1391): it picks the remote
/// action and the class of the service name.
#[derive(Debug, Clone, Copy, PartialEq, Eq, serde::Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum JournalPlatform {
    Linux,
    Windows,
    Freebsd,
}

/// The PowerShell script of the Windows log: the events of the service in the System and
/// Application logs of the last 24 hours, newest 200, oldest first, one line each. An event
/// belongs to the service whose name is its source, or, from the Service Control Manager, whose
/// service or display name is its first value (param1, as the agent reads it). `__UNIT__` takes
/// the service name.
const WINDOWS_LOG_SCRIPT: &str = "$n = '__UNIT__'\n\
$d = (Get-Service -Name $n -ErrorAction SilentlyContinue).DisplayName\n\
Get-WinEvent -FilterHashtable @{ LogName = 'System', 'Application'; StartTime = (Get-Date).AddDays(-1) } -ErrorAction SilentlyContinue |\n\
  Where-Object { $_.ProviderName -eq $n -or ($_.ProviderName -eq 'Service Control Manager' -and $_.Properties.Count -gt 0 -and ($_.Properties[0].Value -eq $n -or ($d -and $_.Properties[0].Value -eq $d))) } |\n\
  Sort-Object TimeCreated -Descending | Select-Object -First 200 | Sort-Object TimeCreated |\n\
  ForEach-Object { '{0:s} {1} {2} {3}: {4}' -f $_.TimeCreated, $_.LevelDisplayName, $_.ProviderName, $_.Id, ($_.Message -replace '\\s+', ' ') }\n";

/// Base64 (RFC 4648, with padding), for `powershell -EncodedCommand`.
fn base64(bytes: &[u8]) -> String {
    const ALPHABET: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let mut out = String::with_capacity(bytes.len().div_ceil(3) * 4);
    for chunk in bytes.chunks(3) {
        let n = chunk
            .iter()
            .enumerate()
            .fold(0u32, |n, (i, b)| n | (u32::from(*b) << (16 - 8 * i)));
        for i in 0..4 {
            if i <= chunk.len() {
                out.push(char::from(ALPHABET[((n >> (18 - 6 * i)) & 63) as usize]));
            } else {
                out.push('=');
            }
        }
    }
    out
}

/// The script of [`WINDOWS_LOG_SCRIPT`] for `service`, as `-EncodedCommand` takes it: Base64 of
/// its UTF-16LE code units.
fn windows_log_command(service: &str) -> String {
    let script = WINDOWS_LOG_SCRIPT.replace("__UNIT__", service);
    let utf16: Vec<u8> = script.encode_utf16().flat_map(u16::to_le_bytes).collect();
    base64(&utf16)
}

/// The argv of the `ssh` that shows the last 200 log lines of the service `unit` on the host of
/// `connection` with the rights of the admin's login (R-1226, R-1391): the switches of the
/// connection without its forwards and agent forwarding, a pseudo terminal (journalctl colours by
/// priority on one), then the fixed remote action of the platform:
/// - Linux: the journal of the unit.
/// - Windows: the event log (System and Application) through PowerShell. The script travels as
///   Base64, which neither cmd nor PowerShell, the possible login shells, reads as anything but
///   one word.
/// - FreeBSD: the syslog lines that name the service, matched as a fixed string.
///
/// The login shell of the host reads the words after the target as one line, so the name passes
/// only in the class of its platform and in single quotes, which no character of a class ends.
pub(crate) fn build_journal_args(
    connection: &Connection,
    unit: &str,
    platform: JournalPlatform,
) -> Result<Vec<String>, AppError> {
    // No unit name ends in `\`, and fish, a possible login shell, reads `\'` inside single
    // quotes as an escaped quote: the closing quote would not close.
    let valid = match platform {
        JournalPlatform::Linux => {
            unit.len() <= JOURNAL_UNIT_MAX
                && JOURNAL_UNIT_RE.is_match(unit)
                && !unit.ends_with('\\')
        }
        JournalPlatform::Windows => {
            unit.len() <= WINDOWS_SERVICE_MAX && WINDOWS_SERVICE_RE.is_match(unit)
        }
        JournalPlatform::Freebsd => unit.len() <= RC_SCRIPT_MAX && RC_SCRIPT_RE.is_match(unit),
    };
    if !valid {
        return Err(AppError::Validation(match platform {
            JournalPlatform::Linux => format!(
                "invalid unit name: letters, digits and _ . : @ \\ -, not starting with - nor \
                 ending with \\, at most {JOURNAL_UNIT_MAX} characters"
            ),
            JournalPlatform::Windows => format!(
                "invalid service name: letters, digits and _ . $ -, not starting with -, at most \
                 {WINDOWS_SERVICE_MAX} characters"
            ),
            JournalPlatform::Freebsd => format!(
                "invalid service name: letters, digits and _ . -, not starting with - nor ., at \
                 most {RC_SCRIPT_MAX} characters"
            ),
        }));
    }
    let (mut args, target) = base_args(connection, false)?;
    args.extend(["-t", "--"].map(String::from));
    args.push(target);
    match platform {
        JournalPlatform::Linux => {
            args.extend(["journalctl", "--no-pager"].map(String::from));
            args.push(format!("--unit='{unit}'"));
            args.push("--lines=200".to_string());
        }
        JournalPlatform::Windows => {
            args.extend(
                [
                    "powershell",
                    "-NoProfile",
                    "-NonInteractive",
                    "-EncodedCommand",
                ]
                .map(String::from),
            );
            args.push(windows_log_command(unit));
        }
        JournalPlatform::Freebsd => {
            // OPNsense writes no /var/log/messages: its syslog-ng puts the lines no service file
            // takes into /var/log/system/system_YYYYMMDD.log (R-1630). Under sh, because the login
            // shell may be csh, where 2>/dev/null and a glob without a match both fail.
            args.extend(["sh", "-c"].map(String::from));
            args.push(format!(
                "'grep -h -F -e \"{unit}\" /var/log/messages /var/log/system/system_*.log \
                 2>/dev/null | tail -n 200'"
            ));
        }
    }
    Ok(args)
}

/// The switches of `connection` for a program that sets host, port, user and key itself
/// (Ansible, R-1202): its options without forwards and agent forwarding, each as `-o key=value`.
/// Ansible hands these to ssh, sftp and scp alike, and `-o ProxyJump=` reads the same in all three.
pub(crate) fn option_switches(connection: &Connection) -> Vec<String> {
    let mut args = Vec::new();
    if let Some(ssh) = connection.options.as_ref().and_then(|o| o.ssh.as_ref()) {
        push_option_args(&mut args, ssh, false);
    }
    let mut switches = Vec::with_capacity(args.len());
    let mut args = args.into_iter();
    while let Some(arg) = args.next() {
        match (arg.as_str(), args.next()) {
            ("-J", Some(jump)) => switches.extend(["-o".to_string(), format!("ProxyJump={jump}")]),
            (_, value) => switches.extend(std::iter::once(arg).chain(value)),
        }
    }
    switches
}

/// The socket in a ControlMaster directory ([`control_dir_base`]).
pub(crate) const CONTROL_SOCKET: &str = "c";

/// The name of every ControlMaster directory starts with this.
pub(crate) const CONTROL_DIR_PREFIX: &str = "ah-ssh-";

/// The longest socket path handed to ssh: it binds `<path>.<16 characters>` first and renames
/// it then (OpenSSH mux.c), and `sun_path` holds 104 bytes on macOS, 108 on Linux.
const CONTROL_PATH_MAX: usize = 80;

/// Where the ControlMaster directory of a session goes: `temp` while the socket path in it stays
/// short and plain, else `/tmp`. ssh splits an `-o` value at blanks and expands `%` in it.
pub(crate) fn control_dir_base(temp: &Path) -> PathBuf {
    // The longest name `create_private_dir` gives: pid, counter, nanoseconds.
    let longest = temp
        .join(format!(
            "{CONTROL_DIR_PREFIX}{}_{}_{}",
            u32::MAX,
            u64::MAX,
            u64::MAX
        ))
        .join(CONTROL_SOCKET);
    let plain = temp.to_str().is_some_and(|text| {
        text.bytes()
            .all(|b| b.is_ascii_alphanumeric() || b"/._-".contains(&b))
    });
    if plain && longest.as_os_str().len() <= CONTROL_PATH_MAX {
        temp.to_path_buf()
    } else {
        PathBuf::from("/tmp")
    }
}

/// The switches of an ssh that holds its connection for others at `path` (`master`), ending
/// with it, or of one that goes over that connection.
pub(crate) fn control_args(path: &Path, master: bool) -> Vec<String> {
    let mut args = vec![
        "-o".to_string(),
        format!("ControlMaster={}", yes_no(master)),
        "-o".to_string(),
        format!("ControlPath={}", path.display()),
    ];
    if master {
        args.extend(["-o", "ControlPersist=no"].map(String::from));
    }
    args
}

/// The ControlMaster socket an argv of [`control_args`] (not `master`) goes over, if any.
pub(crate) fn control_socket_of(args: &[String]) -> Option<PathBuf> {
    args.windows(4).find_map(|w| {
        (w[0] == "-o" && w[1] == "ControlMaster=no" && w[2] == "-o")
            .then(|| w[3].strip_prefix("ControlPath="))
            .flatten()
            .map(PathBuf::from)
    })
}

/// The switches of `connection` and its target; forwards and agent forwarding only for the
/// `terminal`.
fn base_args(connection: &Connection, terminal: bool) -> Result<(Vec<String>, String), AppError> {
    // Host, user and key_path are validated at the boundary — open_connection,
    // terminal_open_ssh, terminal_open_ssh_credential and terminal_open_ssh_journal run
    // validate_connection_input before this, and they are the only callers. Only the empty-host
    // guard stays: the boundary allows an empty host, we don't (2.80).
    let host = required(&connection.host, "Host")?;
    // ssh takes an IPv6 literal bare; `[…]` would be a host name to it (R-2051).
    let host = super::bare_host(&host).to_string();
    let port = connection.port.unwrap_or(22);
    let mut args: Vec<String> = Vec::new();
    if port != 22 {
        args.push("-p".to_string());
        args.push(port.to_string());
    }
    if let Some(key_path) = connection.key_path.as_ref() {
        let trimmed = key_path.trim();
        if !trimmed.is_empty() {
            args.push("-i".to_string());
            args.push(trimmed.to_string());
        }
    }
    if let Some(ssh) = connection.options.as_ref().and_then(|o| o.ssh.as_ref()) {
        push_option_args(&mut args, ssh, terminal);
    }
    let target = if let Some(username) = connection.username.as_ref() {
        let u = username.trim();
        if !u.is_empty() {
            format!("{u}@{host}")
        } else {
            host.to_string()
        }
    } else {
        host.to_string()
    };
    Ok((args, target))
}

fn yes_no(value: bool) -> &'static str {
    if value {
        "yes"
    } else {
        "no"
    }
}

// The per-connection options (R-1066), already checked by validate_ssh_options. Switches as in
// ssh(1) and ssh_config(5); booleans go through -o so that an explicit "off" overrides a
// ~/.ssh/config that turns them on.
fn push_option_args(args: &mut Vec<String>, ssh: &SshOptions, terminal: bool) {
    if let Some(ref jump) = ssh.jump_host {
        args.push("-J".to_string());
        args.push(jump.clone());
    }
    let forwards = if terminal {
        ssh.forwards.as_slice()
    } else {
        &[]
    };
    for forward in forwards {
        let (flag, spec) = match (forward.kind, forward.target.as_deref()) {
            (SshForwardKind::L, Some(target)) => ("-L", format!("{}:{target}", forward.listen)),
            (SshForwardKind::R, Some(target)) => ("-R", format!("{}:{target}", forward.listen)),
            (SshForwardKind::D, _) => ("-D", forward.listen.clone()),
            // L/R without a target never pass validation; skip rather than build half a switch.
            _ => continue,
        };
        args.push(flag.to_string());
        args.push(spec);
    }
    let mut option = |key: &str, value: &str| {
        args.push("-o".to_string());
        args.push(format!("{key}={value}"));
    };
    if let Some(agent) = ssh.agent_forwarding.filter(|_| terminal) {
        option("ForwardAgent", yes_no(agent));
    }
    if let Some(compression) = ssh.compression {
        option("Compression", yes_no(compression));
    }
    if let Some(keepalive) = ssh.keepalive {
        option("ServerAliveInterval", &keepalive.to_string());
    }
    match ssh.auth_method {
        Some(SshAuthMethod::Key) => {
            option("PreferredAuthentications", "publickey");
            option("IdentitiesOnly", "yes");
        }
        Some(SshAuthMethod::Agent) => option("PreferredAuthentications", "publickey"),
        Some(SshAuthMethod::Password) => {
            option("PreferredAuthentications", "password,keyboard-interactive")
        }
        None => {}
    }
}

pub fn open_ssh(connection: &Connection) -> Result<(), AppError> {
    let args = build_ssh_args(connection)?;

    if cfg!(target_os = "windows") {
        open_windows_terminal("ssh", &args)
    } else {
        // Wrap SSH in bash so the terminal stays open on connection failure
        let ssh_cmd = build_ssh_command(&args);
        let bash_args = vec![
            "-c".to_string(),
            format!("{ssh_cmd}; echo ''; echo 'Verbindung beendet. Druecke Enter zum Schliessen.'; read"),
        ];
        open_linux_terminal("bash", &bash_args)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::models::ConnectionKind;

    fn conn(
        host: Option<&str>,
        port: Option<u16>,
        username: Option<&str>,
        key_path: Option<&str>,
    ) -> Connection {
        Connection {
            id: "id".into(),
            name: "n".into(),
            kind: ConnectionKind::Ssh,
            host: host.map(String::from),
            port,
            username: username.map(String::from),
            domain: None,
            key_path: key_path.map(String::from),
            url: None,
            notes: None,
            tags: vec![],
            trust_cert: false,
            last_used: None,
            server_id: None,
            options: None,
        }
    }

    #[test]
    fn args_omit_port_for_default_22_and_place_separator_before_target() {
        let args = build_ssh_args(&conn(Some("h"), Some(22), Some("u"), None)).unwrap();
        assert_eq!(args, vec!["--", "u@h"]); // no -p, target after the -- separator
    }

    #[test]
    fn args_include_port_when_non_default() {
        let args = build_ssh_args(&conn(Some("h"), Some(2222), Some("u"), None)).unwrap();
        assert_eq!(args, vec!["-p", "2222", "--", "u@h"]);
    }

    #[test]
    fn args_include_key_path_with_i_flag() {
        let args =
            build_ssh_args(&conn(Some("h"), None, Some("u"), Some("/k/id_ed25519"))).unwrap();
        assert_eq!(args, vec!["-i", "/k/id_ed25519", "--", "u@h"]);
    }

    #[test]
    fn args_take_the_host_trimmed_and_an_ipv6_literal_bare() {
        for host in [" h ", "[2001:db8::1]", " 2001:db8::1 "] {
            let args = build_ssh_args(&conn(Some(host), None, Some("u"), None)).unwrap();
            let bare = host.trim().trim_start_matches('[').trim_end_matches(']');
            assert_eq!(
                args,
                vec!["--".to_string(), format!("u@{bare}")],
                "{host:?}"
            );
        }
    }

    #[test]
    fn args_drop_empty_username_and_key_path() {
        let args = build_ssh_args(&conn(Some("h"), None, Some("  "), Some("  "))).unwrap();
        assert_eq!(args, vec!["--", "h"]); // no user@, no -i
    }

    #[test]
    fn args_reject_missing_or_empty_host() {
        assert!(build_ssh_args(&conn(None, None, Some("u"), None)).is_err());
        assert!(build_ssh_args(&conn(Some(""), None, Some("u"), None)).is_err());
    }

    fn with_ssh_options(json: serde_json::Value) -> Connection {
        let mut c = conn(Some("h"), None, Some("u"), None);
        c.options = Some(serde_json::from_value(serde_json::json!({ "ssh": json })).unwrap());
        c
    }

    #[test]
    fn option_switches_carry_the_options_as_o_pairs_without_forwards() {
        let c = with_ssh_options(serde_json::json!({
            "jumpHost": "ops@bastion:2222",
            "forwards": [{"type": "D", "listen": "1080"}],
            "agentForwarding": true,
            "compression": true,
            "authMethod": "key"
        }));
        assert_eq!(
            option_switches(&c),
            [
                "-o",
                "ProxyJump=ops@bastion:2222",
                "-o",
                "Compression=yes",
                "-o",
                "PreferredAuthentications=publickey",
                "-o",
                "IdentitiesOnly=yes",
            ]
        );
        assert!(option_switches(&conn(Some("h"), Some(2222), Some("u"), Some("/k"))).is_empty());
    }

    #[test]
    fn args_carry_every_ssh_option_before_the_separator() {
        let c = with_ssh_options(serde_json::json!({
            "jumpHost": "ops@bastion:2222,[2001:db8::1]",
            "forwards": [
                {"type": "L", "listen": "8080", "target": "intranet:80"},
                {"type": "R", "listen": "127.0.0.1:9000", "target": "[::1]:9000"},
                {"type": "D", "listen": "*:1080"}
            ],
            "agentForwarding": true,
            "compression": false,
            "keepalive": 30,
            "authMethod": "key"
        }));

        let args = build_ssh_args(&c).unwrap();

        assert_eq!(
            args,
            vec![
                "-J",
                "ops@bastion:2222,[2001:db8::1]",
                "-L",
                "8080:intranet:80",
                "-R",
                "127.0.0.1:9000:[::1]:9000",
                "-D",
                "*:1080",
                "-o",
                "ForwardAgent=yes",
                "-o",
                "Compression=no",
                "-o",
                "ServerAliveInterval=30",
                "-o",
                "PreferredAuthentications=publickey",
                "-o",
                "IdentitiesOnly=yes",
                "--",
                "u@h",
            ]
        );
    }

    #[test]
    fn args_map_each_auth_method() {
        let cases = [
            ("agent", vec!["-o", "PreferredAuthentications=publickey"]),
            (
                "password",
                vec![
                    "-o",
                    "PreferredAuthentications=password,keyboard-interactive",
                ],
            ),
        ];
        for (method, expected) in cases {
            let args = build_ssh_args(&with_ssh_options(
                serde_json::json!({ "authMethod": method }),
            ))
            .unwrap();
            assert_eq!(args[..args.len() - 2], expected[..], "{method}");
        }
    }

    #[test]
    fn args_leave_unset_options_to_the_global_default() {
        let args = build_ssh_args(&with_ssh_options(serde_json::json!({}))).unwrap();
        assert_eq!(args, vec!["--", "u@h"]);
        // An explicit "off" is passed on, so it beats a ~/.ssh/config that turns it on.
        let args = build_ssh_args(&with_ssh_options(
            serde_json::json!({"agentForwarding": false, "compression": true}),
        ))
        .unwrap();
        assert_eq!(
            args,
            vec![
                "-o",
                "ForwardAgent=no",
                "-o",
                "Compression=yes",
                "--",
                "u@h"
            ]
        );
    }

    #[test]
    fn command_prefixes_ssh_and_shell_escapes_each_arg() {
        // build_ssh_command single-quotes every arg (shell_escape); the injection-safety of that
        // escaping is covered in terminal.rs. The `--` separator + quoting keep the target inert.
        let cmd = build_ssh_command(&["-p".into(), "2222".into(), "--".into(), "u@h".into()]);
        assert_eq!(cmd, "ssh '-p' '2222' '--' 'u@h'");
    }

    #[test]
    fn sftp_args_leave_forwards_and_the_agent_out_and_never_prompt() {
        let c = with_ssh_options(serde_json::json!({
            "jumpHost": "ops@bastion:2222",
            "forwards": [
                {"type": "L", "listen": "8080", "target": "intranet:80"},
                {"type": "D", "listen": "*:1080"}
            ],
            "agentForwarding": true,
            "compression": false,
            "authMethod": "key"
        }));

        assert_eq!(
            build_sftp_args(&c, None).unwrap(),
            vec![
                "-J",
                "ops@bastion:2222",
                "-o",
                "Compression=no",
                "-o",
                "PreferredAuthentications=publickey",
                "-o",
                "IdentitiesOnly=yes",
                "-o",
                "BatchMode=yes",
                "-o",
                "ClearAllForwardings=yes",
                "-o",
                "ForwardAgent=no",
                "-o",
                "ForwardX11=no",
                "-o",
                "PermitLocalCommand=no",
                "-s",
                "--",
                "u@h",
                "sftp",
            ]
        );
        let terminal = build_ssh_args(&c).unwrap();
        assert!(
            terminal.contains(&"-L".to_string())
                && terminal.contains(&"ForwardAgent=yes".to_string())
        );
    }

    #[test]
    fn credential_args_run_the_fixed_action_on_a_pseudo_terminal_without_forwards() {
        let c = with_ssh_options(serde_json::json!({
            "jumpHost": "ops@bastion:2222",
            "forwards": [{"type": "L", "listen": "8080", "target": "intranet:80"}],
            "agentForwarding": true,
            "compression": false,
            "authMethod": "key"
        }));
        assert_eq!(
            build_credential_args(&c, "mysql/root").unwrap(),
            [
                "-J",
                "ops@bastion:2222",
                "-o",
                "Compression=no",
                "-o",
                "PreferredAuthentications=publickey",
                "-o",
                "IdentitiesOnly=yes",
                "-t",
                "--",
                "u@h",
                "sudo",
                "adminhelper-agent",
                "monitor",
                "credential",
                "set",
                "mysql/root",
            ]
        );
        let plain = conn(Some("h"), Some(2222), Some("u"), Some("/k/id"));
        assert_eq!(
            build_credential_args(&plain, "db").unwrap(),
            [
                "-p",
                "2222",
                "-i",
                "/k/id",
                "-t",
                "--",
                "u@h",
                "sudo",
                "adminhelper-agent",
                "monitor",
                "credential",
                "set",
                "db",
            ]
        );
    }

    /// ssh hands the words after the target to the login shell of the host as one line: a ref
    /// the agent would not take could be read there as more than the ref.
    #[test]
    fn credential_args_take_the_refs_of_the_agent_only() {
        let c = conn(Some("h"), None, Some("u"), None);
        let longest = "a".repeat(255);
        for good in [
            "db",
            "0",
            "mysql/root",
            "a/b/c",
            "A1_b.c:d@e-f",
            "unifi/admin@site:1",
            longest.as_str(),
        ] {
            let args = build_credential_args(&c, good).unwrap();
            assert_eq!(args.last().map(String::as_str), Some(good), "{good}");
        }
        let too_long = "a".repeat(256);
        for bad in [
            "",
            " ",
            "db root",
            "db;id",
            "db&&id",
            "db|id",
            "$(id)",
            "db$(id)",
            "db`id`",
            "db'x",
            "db\"x",
            "db>x",
            "db*",
            "db\\x",
            "-db",
            "-oProxyCommand=x",
            "db\n",
            "db\nid",
            "db\t",
            "/db",
            "db/",
            "db//x",
            "db/-x",
            "_db",
            "dä",
            too_long.as_str(),
        ] {
            assert!(
                matches!(build_credential_args(&c, bad), Err(AppError::Validation(_))),
                "{bad:?}"
            );
        }
    }

    /// The same pattern and length as the agent, which checks the ref again before it prompts.
    #[test]
    fn the_credential_ref_pattern_is_the_agents() {
        let store = include_str!("../../../../agent/internal/credentials/store.go");
        assert!(
            store.contains(&format!("regexp.MustCompile(`{CREDENTIAL_REF_PATTERN}`)")),
            "the agent's ref pattern changed"
        );
        let max = store.lines().find_map(|line| {
            let (name, value) = line.split_once('=')?;
            (name.trim() == "maxRefBytes").then(|| value.trim().to_string())
        });
        assert_eq!(max, Some(CREDENTIAL_REF_MAX.to_string()));
    }

    #[test]
    fn journal_args_run_the_fixed_action_on_a_pseudo_terminal_without_forwards() {
        let c = with_ssh_options(serde_json::json!({
            "jumpHost": "ops@bastion:2222",
            "forwards": [{"type": "L", "listen": "8080", "target": "intranet:80"}],
            "agentForwarding": true,
            "compression": false,
            "authMethod": "key"
        }));
        assert_eq!(
            build_journal_args(&c, "nginx.service", JournalPlatform::Linux).unwrap(),
            [
                "-J",
                "ops@bastion:2222",
                "-o",
                "Compression=no",
                "-o",
                "PreferredAuthentications=publickey",
                "-o",
                "IdentitiesOnly=yes",
                "-t",
                "--",
                "u@h",
                "journalctl",
                "--no-pager",
                "--unit='nginx.service'",
                "--lines=200",
            ]
        );
        let plain = conn(Some("h"), Some(2222), Some("u"), Some("/k/id"));
        assert_eq!(
            build_journal_args(&plain, "cron.service", JournalPlatform::Linux).unwrap(),
            [
                "-p",
                "2222",
                "-i",
                "/k/id",
                "-t",
                "--",
                "u@h",
                "journalctl",
                "--no-pager",
                "--unit='cron.service'",
                "--lines=200",
            ]
        );
    }

    /// ssh hands the words after the target to the login shell of the host as one line: a unit
    /// the agent would not report could be read there as more than the unit.
    #[test]
    fn journal_args_take_the_unit_names_of_the_agent_only() {
        let c = conn(Some("h"), None, Some("u"), None);
        let longest = "a".repeat(255);
        for good in [
            "nginx.service",
            "getty@tty1.service",
            r"systemd-fsck@dev-disk-by\x2duuid-1.service",
            "a:b_c.d",
            "0",
            longest.as_str(),
        ] {
            let args = build_journal_args(&c, good, JournalPlatform::Linux).unwrap();
            assert_eq!(args[args.len() - 2], format!("--unit='{good}'"), "{good}");
        }
        let too_long = "a".repeat(256);
        for bad in [
            "",
            " ",
            "a b",
            "a;id",
            "a&&id",
            "a|id",
            "$(id)",
            "a$(id)",
            "a`id`",
            "a'x",
            "a\"x",
            "a>x",
            "a*",
            "a?",
            "a[b]",
            "-x",
            "-oProxyCommand=x",
            "a\n",
            "a\nid",
            "a\t",
            "a/b",
            "ä",
            "\\",
            r"a\",
            r"a\\",
            too_long.as_str(),
        ] {
            assert!(
                matches!(
                    build_journal_args(&c, bad, JournalPlatform::Linux),
                    Err(AppError::Validation(_))
                ),
                "{bad:?}"
            );
        }
    }

    /// The same classes as the agent, whose inventory hands the names over: the allowlist's, and
    /// for a Windows service that of a watched service (`reWinServiceName`).
    #[test]
    fn the_journal_unit_class_is_the_agents() {
        let allowlist = include_str!("../../../../agent/internal/allowlist/allowlist.go");
        for (name, class) in [("unit", JOURNAL_UNIT_CLASS), ("rcscript", RC_SCRIPT_CLASS)] {
            assert!(
                allowlist.contains(&format!("\"{name}\": `{class}`,")),
                "the agent's {name} class changed"
            );
        }
        let services = include_str!("../../../../agent/internal/monitor/services_windows.go");
        assert!(
            services.contains("regexp.MustCompile(`^[A-Za-z0-9._$-]+$`)"),
            "the agent's service name class changed"
        );
        assert_eq!(
            WINDOWS_SERVICE_CLASS, r"[A-Za-z0-9._$][A-Za-z0-9._$-]*",
            "the class here is the agent's without a leading '-'"
        );
    }

    #[test]
    fn base64_follows_rfc_4648() {
        // The test vectors of RFC 4648, section 10.
        for (plain, encoded) in [
            ("", ""),
            ("f", "Zg=="),
            ("fo", "Zm8="),
            ("foo", "Zm9v"),
            ("foob", "Zm9vYg=="),
            ("fooba", "Zm9vYmE="),
            ("foobar", "Zm9vYmFy"),
        ] {
            assert_eq!(base64(plain.as_bytes()), encoded, "{plain:?}");
        }
        assert_eq!(base64(&[0xfb, 0xff, 0xbf]), "+/+/");
    }

    /// The script `-EncodedCommand` carries, decoded as PowerShell does: Base64, then UTF-16LE.
    fn decode_command(encoded: &str) -> String {
        const ALPHABET: &str = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
        let mut bits = 0u32;
        let mut held = 0;
        let mut bytes = Vec::new();
        for c in encoded.trim_end_matches('=').chars() {
            bits = (bits << 6) | ALPHABET.find(c).expect("base64 character") as u32;
            held += 6;
            if held >= 8 {
                held -= 8;
                bytes.push((bits >> held) as u8);
                bits &= (1 << held) - 1;
            }
        }
        let units: Vec<u16> = bytes
            .chunks(2)
            .map(|p| u16::from_le_bytes([p[0], p[1]]))
            .collect();
        String::from_utf16(&units).expect("UTF-16LE")
    }

    #[test]
    fn journal_args_on_windows_run_the_event_log_script_encoded() {
        let c = conn(Some("h"), Some(2222), Some("u"), None);
        let args = build_journal_args(&c, "MSSQL$SQLEXPRESS", JournalPlatform::Windows).unwrap();
        assert_eq!(
            args[..args.len() - 1],
            [
                "-p",
                "2222",
                "-t",
                "--",
                "u@h",
                "powershell",
                "-NoProfile",
                "-NonInteractive",
                "-EncodedCommand",
            ]
        );
        let encoded = args.last().unwrap();
        assert!(
            encoded
                .chars()
                .all(|c| c.is_ascii_alphanumeric() || "+/=".contains(c)),
            "{encoded}"
        );
        let script = decode_command(encoded);
        assert_eq!(
            script,
            WINDOWS_LOG_SCRIPT.replace("__UNIT__", "MSSQL$SQLEXPRESS")
        );
        assert!(script.starts_with("$n = 'MSSQL$SQLEXPRESS'\n"), "{script}");
        assert_eq!(script.matches("__UNIT__").count(), 0);
        assert_eq!(WINDOWS_LOG_SCRIPT.matches("__UNIT__").count(), 1);
        for part in [
            "LogName = 'System', 'Application'",
            "(Get-Date).AddDays(-1)",
            "'Service Control Manager'",
            // Two logs come without a documented order: newest 200 of both, then oldest first.
            "Sort-Object TimeCreated -Descending | Select-Object -First 200 | Sort-Object TimeCreated |",
        ] {
            assert!(script.contains(part), "{part}");
        }
    }

    #[test]
    fn journal_args_on_freebsd_grep_the_syslog() {
        let c = conn(Some("h"), None, Some("u"), None);
        assert_eq!(
            build_journal_args(&c, "sshd", JournalPlatform::Freebsd).unwrap(),
            [
                "-t",
                "--",
                "u@h",
                "sh",
                "-c",
                "'grep -h -F -e \"sshd\" /var/log/messages /var/log/system/system_*.log \
                 2>/dev/null | tail -n 200'",
            ]
        );
    }

    /// Each platform takes the names of its class only: a name of another class, or one that
    /// would end the single quotes, is refused.
    #[test]
    fn journal_args_take_the_service_names_of_the_platform_only() {
        let c = conn(Some("h"), None, Some("u"), None);
        let windows_longest = "a".repeat(256);
        for good in [
            "Spooler",
            "MSSQL$SQLEXPRESS",
            "wuauserv",
            "a.b_c-d",
            windows_longest.as_str(),
        ] {
            assert!(
                build_journal_args(&c, good, JournalPlatform::Windows).is_ok(),
                "{good}"
            );
        }
        for good in ["sshd", "nginx", "php_fpm", "a.b-c", "0"] {
            assert!(
                build_journal_args(&c, good, JournalPlatform::Freebsd).is_ok(),
                "{good}"
            );
        }
        let windows_too_long = "a".repeat(257);
        let rc_too_long = "a".repeat(256);
        let shared_bad = [
            "", " ", "a b", "a;id", "a&id", "a|id", "$(id)", "a`id`", "a'x", "a\"x", "a>x", "a*",
            "a?", "a[b]", "-x", "a\n", "a/b", "a\\b", "ä", "a%x%", "a^b", "a@b", "a:b",
        ];
        for bad in shared_bad
            .iter()
            .copied()
            .chain([windows_too_long.as_str()])
        {
            assert!(
                matches!(
                    build_journal_args(&c, bad, JournalPlatform::Windows),
                    Err(AppError::Validation(_))
                ),
                "windows {bad:?}"
            );
        }
        for bad in shared_bad
            .iter()
            .copied()
            .chain([".x", "a$b", rc_too_long.as_str()])
        {
            assert!(
                matches!(
                    build_journal_args(&c, bad, JournalPlatform::Freebsd),
                    Err(AppError::Validation(_))
                ),
                "freebsd {bad:?}"
            );
        }
    }

    #[test]
    fn journal_platform_reads_the_names_the_ui_sends() {
        for (name, platform) in [
            ("linux", JournalPlatform::Linux),
            ("windows", JournalPlatform::Windows),
            ("freebsd", JournalPlatform::Freebsd),
        ] {
            let read: JournalPlatform = serde_json::from_value(serde_json::json!(name)).unwrap();
            assert_eq!(read, platform);
        }
        assert!(serde_json::from_value::<JournalPlatform>(serde_json::json!("other")).is_err());
    }

    #[test]
    fn sftp_args_go_over_the_control_master_of_the_session() {
        let c = conn(Some("h"), Some(2222), Some("u"), Some("/k/id"));
        let path = Path::new("/tmp/ah-ssh-1_2_3").join(CONTROL_SOCKET);
        let control = format!("ControlPath={}", path.display());
        assert_eq!(
            build_sftp_args(&c, Some(&path)).unwrap(),
            [
                "-p",
                "2222",
                "-i",
                "/k/id",
                "-o",
                "BatchMode=yes",
                "-o",
                "ClearAllForwardings=yes",
                "-o",
                "ForwardAgent=no",
                "-o",
                "ForwardX11=no",
                "-o",
                "PermitLocalCommand=no",
                "-o",
                "ControlMaster=no",
                "-o",
                control.as_str(),
                "-s",
                "--",
                "u@h",
                "sftp",
            ]
        );
        assert_eq!(
            build_ssh_args(&c).unwrap(),
            ["-p", "2222", "-i", "/k/id", "--", "u@h"],
            "the terminal keeps its argv"
        );
    }

    #[test]
    fn the_control_master_holds_the_connection_and_ends_with_its_session() {
        let path = Path::new("/tmp/d").join(CONTROL_SOCKET);
        let control = format!("ControlPath={}", path.display());
        assert_eq!(
            control_args(&path, true),
            [
                "-o",
                "ControlMaster=yes",
                "-o",
                control.as_str(),
                "-o",
                "ControlPersist=no"
            ]
        );
        assert_eq!(
            control_args(&path, false),
            ["-o", "ControlMaster=no", "-o", control.as_str()]
        );
    }

    #[test]
    fn the_control_socket_is_read_back_from_the_sftp_argv() {
        let path = Path::new("/tmp/d").join(CONTROL_SOCKET);
        let c = conn(Some("h"), Some(22), Some("u"), None);
        let args = build_sftp_args(&c, Some(&path)).unwrap();
        assert_eq!(control_socket_of(&args), Some(path));
        assert_eq!(control_socket_of(&build_sftp_args(&c, None).unwrap()), None);
        assert_eq!(
            control_socket_of(&control_args(Path::new("/m"), true)),
            None
        );
    }

    #[test]
    fn the_control_directory_stays_in_a_short_plain_temp_dir() {
        for temp in ["/tmp", "/run/user/1000"] {
            assert_eq!(control_dir_base(Path::new(temp)), Path::new(temp));
        }
        let long = format!("/var/folders/{}/T", "x".repeat(40));
        for temp in [long.as_str(), "/home/a b/tmp", "/tmp/100%", "/tmp/\u{e4}"] {
            assert_eq!(
                control_dir_base(Path::new(temp)),
                Path::new("/tmp"),
                "{temp}"
            );
        }
    }
}
