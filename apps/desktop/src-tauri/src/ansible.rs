// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

use std::io::Write;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{SystemTime, UNIX_EPOCH};

use serde_json::{Map, Value};

use crate::context::AppContext;
use crate::error::AppError;
use crate::models::{Connection, ConnectionKind, SshAuthMethod};
use crate::pty::Spawn;
use crate::session::SessionState;
use crate::terminal::{open_linux_terminal, open_windows_terminal, shell_escape, which};

/// A server of a run: its hostname (its name in the inventory), its tags (its groups) and the SSH
/// connection that reaches it, as the UI resolved it for Verbinden (R-1202). Without one, Ansible
/// goes to the hostname.
#[derive(Debug, serde::Deserialize)]
pub struct AnsibleTarget {
    pub hostname: String,
    pub groups: Vec<String>,
    #[serde(default)]
    pub connection: Option<Connection>,
}

/// Fails unless every target is fit for the inventory: hostname and group names as
/// [`generate_inventory`] needs them, a connection as `terminal_open_ssh` takes it (checked
/// values, an SSH connection with a host).
pub fn check_targets(targets: &[AnsibleTarget]) -> Result<(), AppError> {
    // Host + group names arrive as attacker-controllable Tauri-command params. Validate them like
    // the ssh/rdp spawn paths do: a newline or [/] once injected inventory lines or group headers
    // into the INI (4.91), and the names stay plain in the JSON too.
    for target in targets {
        crate::validation::validate_host(&target.hostname)?;
        for tag in &target.groups {
            crate::validation::validate_no_control_chars(tag, "Gruppe")?;
            if tag.contains(['[', ']']) {
                return Err(AppError::Validation("Ungueltiger Gruppenname".to_string()));
            }
            // The group name ends up in the inventory, which Ansible renders as Jinja here.
            if tag.contains(['{', '}']) {
                return Err(AppError::Validation(
                    "A group name of an Ansible target must not contain { or }".to_string(),
                ));
            }
        }
        if let Some(connection) = target.connection.as_ref() {
            crate::validation::validate_connection_input(connection)?;
            if connection.kind != ConnectionKind::Ssh {
                return Err(AppError::Validation(
                    "Ansible reaches a server over an SSH connection only".to_string(),
                ));
            }
            crate::validation::required(&connection.host, "Host")?;
            // Ansible renders every inventory variable as a Jinja template on this machine, so a
            // `{{ lookup('pipe', …) }}` in the user or key path would run here; Verbinden passes
            // both as plain argv. Host and jump host already exclude braces by their patterns.
            for value in [&connection.username, &connection.key_path] {
                if value.as_deref().is_some_and(|v| v.contains(['{', '}'])) {
                    return Err(AppError::Validation(
                        "User and key path of an Ansible target must not contain { or }"
                            .to_string(),
                    ));
                }
            }
        }
    }
    Ok(())
}

/// A playbook as a run takes it from the server: its file name and its content.
pub struct Playbook {
    pub filename: String,
    pub content: String,
}

/// Of the answer to `GET /api/ansible/playbooks/{id}`, what a run needs.
#[derive(serde::Deserialize)]
struct PlaybookMeta {
    filename: String,
}

/// The answer to `GET /api/ansible/playbooks/{id}/content`.
#[derive(serde::Deserialize)]
struct PlaybookText {
    content: String,
}

/// Fails unless `id` has the form the server gives a playbook, a UUID (8-4-4-4-12 hex digits,
/// either case). The id goes into the path of a request to the server.
pub fn check_playbook_id(id: &str) -> Result<(), AppError> {
    let groups: Vec<&str> = id.split('-').collect();
    let hex = groups
        .iter()
        .all(|group| group.bytes().all(|b| b.is_ascii_hexdigit()));
    if hex && groups.iter().map(|group| group.len()).eq([8, 4, 4, 4, 12]) {
        return Ok(());
    }
    Err(AppError::Validation("invalid playbook id".to_string()))
}

/// The playbook `id` (checked by [`check_playbook_id`]) from the signed-in server: its file name
/// (`GET /api/ansible/playbooks/{id}`) and its content (`…/{id}/content`), both through the
/// session ([`crate::auth::authenticated_get`]).
pub async fn fetch_playbook(
    ctx: &AppContext,
    session: &SessionState,
    id: &str,
) -> Result<Playbook, AppError> {
    let path = format!("/api/ansible/playbooks/{id}");
    let meta: PlaybookMeta = fetch_json(ctx, session, &path).await?;
    let text: PlaybookText = fetch_json(ctx, session, &format!("{path}/content")).await?;
    Ok(Playbook {
        filename: meta.filename,
        content: text.content,
    })
}

/// The most of an answer [`fetch_json`] reads. The gateway takes uploads up to 10 MiB, so a
/// playbook as a JSON string stays below it.
const MAX_RESPONSE_BYTES: usize = 16 * 1024 * 1024;

/// The answer to an authenticated GET of `path` as `T`. A status other than 2xx, an answer over
/// [`MAX_RESPONSE_BYTES`] or past the body deadline ([`crate::http_client::read_bounded`]) and
/// one that is no `T` are errors that never quote the answer.
async fn fetch_json<T: serde::de::DeserializeOwned>(
    ctx: &AppContext,
    session: &SessionState,
    path: &str,
) -> Result<T, AppError> {
    let (response, _) = crate::auth::authenticated_get(ctx, session, path).await?;
    let status = response.status();
    if !status.is_success() {
        return Err(AppError::Validation(format!(
            "the playbook could not be loaded ({status})"
        )));
    }
    let body = crate::http_client::read_bounded(response, MAX_RESPONSE_BYTES, "playbook").await?;
    serde_json::from_slice(&body).map_err(|_| {
        AppError::Validation("the playbook could not be loaded (unexpected answer)".to_string())
    })
}

/// A run of `playbook` on `targets`: creates a directory of its own in the temp dir
/// ([`create_run_dir`]), writes the inventory and the playbook into it, then hands both paths to
/// `launch` ([`launch_ansible`] in the app). If a step fails, the whole directory goes, a
/// half-written file with it, also when `launch` rejected the paths: it is this run's own. After
/// a launch that succeeded, it is left to the run.
pub fn run<T>(
    targets: &[AnsibleTarget],
    playbook: &Playbook,
    launch: impl FnOnce(&str, &str) -> Result<T, AppError>,
) -> Result<T, AppError> {
    run_in(&std::env::temp_dir(), targets, playbook, launch)
}

/// [`run`] with its directory in `base` instead of the temp dir.
fn run_in<T>(
    base: &Path,
    targets: &[AnsibleTarget],
    playbook: &Playbook,
    launch: impl FnOnce(&str, &str) -> Result<T, AppError>,
) -> Result<T, AppError> {
    let dir = create_run_dir(base)?;
    let launched = generate_inventory(&dir, targets)
        .and_then(|inventory| {
            let playbook_path = write_playbook_temp(&dir, &playbook.filename, &playbook.content)?;
            Ok((inventory, playbook_path))
        })
        .and_then(|(inventory, playbook_path)| launch(&inventory, &playbook_path));
    if launched.is_err() {
        let _ = std::fs::remove_dir_all(&dir);
    }
    launched
}

/// The name of every run directory starts with this ([`create_run_dir`]).
const RUN_DIR_PREFIX: &str = "adminhelper_ansible_";

/// Creates the directory of one run in `base`: `adminhelper_ansible_<pid>_<n>_<nanos>`, on Unix
/// mode 0700. Ansible reads `group_vars/`, `host_vars/` and plugins next to the inventory and
/// the playbook, so the directory is created afresh (`create`, never an existing one) and holds
/// only what the run writes.
fn create_run_dir(base: &Path) -> std::io::Result<PathBuf> {
    create_private_dir(base, RUN_DIR_PREFIX)
}

/// Removes the run directories in the temp dir `base` that a process of this app left behind
/// and that no run will remove any more: named with [`RUN_DIR_PREFIX`], the pid of a process
/// that is gone and a time at least [`RUN_DIR_MIN_AGE`] ago, and, on Unix, ours and without group
/// or other bits, as [`create_run_dir`] makes them. A run on Linux removes its directory when
/// ansible-playbook ends; this takes the ones of a terminal that was killed and the Windows runs,
/// whose terminal reports no end. Best-effort: a directory that does not go stays.
pub fn sweep_left_behind_run_dirs(base: &Path) {
    let Ok(entries) = std::fs::read_dir(base) else {
        return;
    };
    let now = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|since| since.as_nanos())
        .unwrap_or_default();
    for entry in entries.flatten() {
        let name = entry.file_name();
        let Some((pid, made)) = name.to_str().and_then(run_dir_stamp) else {
            continue;
        };
        if now.saturating_sub(made) < RUN_DIR_MIN_AGE.as_nanos()
            || pid == std::process::id()
            || process_alive(pid)
        {
            continue;
        }
        // symlink_metadata: a link with our name is not our directory, and remove_dir_all would
        // not follow it anyway.
        let Ok(meta) = entry.path().symlink_metadata() else {
            continue;
        };
        if meta.is_dir() && made_by_us(&meta) {
            let _ = std::fs::remove_dir_all(entry.path());
        }
    }
}

/// How old a run directory of an ended process must be before the sweep takes it. The app
/// that started a run in an external terminal may end while the run goes on, its directory (on
/// Linux with the socket of the run's ssh-agent) still in use; a day outlasts any playbook run
/// from here.
const RUN_DIR_MIN_AGE: std::time::Duration = std::time::Duration::from_secs(24 * 60 * 60);

/// The pid and the time (nanoseconds since the epoch) in the name of a run directory,
/// `adminhelper_ansible_<pid>_<n>_<nanos>`.
fn run_dir_stamp(name: &str) -> Option<(u32, u128)> {
    let mut parts = name.strip_prefix(RUN_DIR_PREFIX)?.split('_');
    let pid = parts.next()?.parse().ok()?;
    let made = parts.nth(1)?.parse().ok()?;
    Some((pid, made))
}

#[cfg(unix)]
fn made_by_us(meta: &std::fs::Metadata) -> bool {
    use std::os::unix::fs::{MetadataExt, PermissionsExt};
    // SAFETY: getuid has no preconditions and cannot fail.
    meta.uid() == unsafe { libc::getuid() } && meta.permissions().mode() & 0o077 == 0
}

#[cfg(not(unix))]
fn made_by_us(_meta: &std::fs::Metadata) -> bool {
    // The temp dir on Windows is the user's own.
    true
}

/// Whether a process with `pid` runs. One we may not signal runs, too.
#[cfg(unix)]
fn process_alive(pid: u32) -> bool {
    let Ok(pid) = libc::pid_t::try_from(pid) else {
        return false;
    };
    // SAFETY: signal 0 only checks that the process exists and may be signalled.
    let sent = unsafe { libc::kill(pid, 0) };
    sent == 0 || std::io::Error::last_os_error().raw_os_error() == Some(libc::EPERM)
}

/// Whether a process with `pid` runs. One that cannot be opened for lack of rights runs, too.
#[cfg(windows)]
fn process_alive(pid: u32) -> bool {
    use windows::Win32::Foundation::{CloseHandle, ERROR_ACCESS_DENIED, STILL_ACTIVE};
    use windows::Win32::System::Threading::{
        GetExitCodeProcess, OpenProcess, PROCESS_QUERY_LIMITED_INFORMATION,
    };
    // SAFETY: OpenProcess takes no pointers; the handle it returns is closed below.
    let process = match unsafe { OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, false, pid) } {
        Ok(process) => process,
        Err(e) => return e.code() == ERROR_ACCESS_DENIED.to_hresult(),
    };
    let mut code = 0u32;
    // SAFETY: the handle is open, and `code` outlives the call.
    let queried = unsafe { GetExitCodeProcess(process, &mut code) };
    // SAFETY: the handle is open and owned here alone.
    let _ = unsafe { CloseHandle(process) };
    queried.is_err() || code == STILL_ACTIVE.0 as u32
}

/// Creates `<prefix><pid>_<n>_<nanos>` in `base`, on Unix mode 0700, always afresh: a name that
/// exists already (a pid of an earlier process, a planted entry) gets a new one, up to 16
/// tries. The run directory of Ansible and the ControlMaster directory of the embedded
/// terminal (R-1072).
pub(crate) fn create_private_dir(base: &Path, prefix: &str) -> std::io::Result<PathBuf> {
    static RUN_SEQ: AtomicU64 = AtomicU64::new(0);
    #[cfg(unix)]
    let mut builder = std::fs::DirBuilder::new();
    #[cfg(not(unix))]
    let builder = std::fs::DirBuilder::new();
    #[cfg(unix)]
    {
        use std::os::unix::fs::DirBuilderExt;
        builder.mode(0o700);
    }
    let mut tries = 1;
    loop {
        let nanos = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map(|since| since.as_nanos())
            .unwrap_or_default();
        let dir = base.join(format!(
            "{prefix}{}_{}_{nanos}",
            std::process::id(),
            RUN_SEQ.fetch_add(1, Ordering::Relaxed)
        ));
        match builder.create(&dir) {
            Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists && tries < 16 => tries += 1,
            created => return created.map(|()| dir),
        }
    }
}

/// Creates a fresh file in a run directory ([`create_run_dir`]). On Unix it is created 0600, and
/// everywhere `create_new` (O_EXCL) refuses to follow a symlink at the path. A file already at
/// the path is cleared first (3.55).
fn create_temp_file(path: &Path) -> std::io::Result<std::fs::File> {
    let _ = std::fs::remove_file(path);
    let mut opts = std::fs::OpenOptions::new();
    opts.write(true).create_new(true);
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        opts.mode(0o600);
    }
    opts.open(path)
}

/// The name of the inventory file in a run directory. JSON, read by the `yaml` inventory plugin
/// Ansible enables by default: values such as `ansible_ssh_common_args` keep their quotes there,
/// which INI has no clean escape for.
const INVENTORY_FILE: &str = "inventory.json";

/// Writes the Ansible inventory of `servers` (checked by [`check_targets`]) to
/// `dir/inventory.json` and returns the path: every host under `all` by its hostname, with the
/// variables of [`host_vars`], and a group per tag.
pub fn generate_inventory(dir: &Path, servers: &[AnsibleTarget]) -> Result<String, AppError> {
    generate_inventory_with(dir, servers, &ssh_config_jump)
}

/// [`generate_inventory`] with `lookup` in place of `ssh -G` ([`jump_chain`]).
fn generate_inventory_with(
    dir: &Path,
    servers: &[AnsibleTarget],
    lookup: &JumpLookup,
) -> Result<String, AppError> {
    check_targets(servers)?;
    let ask_pass = asks_password(servers);
    let mut hosts = Map::new();
    let mut groups: std::collections::BTreeMap<&str, Map<String, Value>> =
        std::collections::BTreeMap::new();
    for server in servers {
        let alias = server.hostname.trim();
        let jump = if ask_pass {
            jump_chain(server, lookup).map_err(|reason| {
                AppError::Validation(format!(
                    "Cannot work out the jump hosts of {alias}: {reason}"
                ))
            })?
        } else {
            None
        };
        let vars = Value::Object(host_vars(
            server.connection.as_ref(),
            ask_pass,
            jump.as_deref(),
        ));
        if hosts.get(alias).is_some_and(|known| *known != vars) {
            return Err(AppError::Validation(format!(
                "two servers named {alias} are reached in different ways"
            )));
        }
        hosts.insert(alias.to_string(), vars);
        // `all` holds every host already; as a child of itself Ansible rejects it as a loop.
        for tag in server.groups.iter().filter(|tag| tag.as_str() != "all") {
            groups
                .entry(tag)
                .or_default()
                .insert(alias.to_string(), Value::Object(Map::new()));
        }
    }
    let children: Map<String, Value> = groups
        .into_iter()
        .map(|(tag, members)| (tag.to_string(), serde_json::json!({ "hosts": members })))
        .collect();
    let inventory = serde_json::json!({ "all": { "hosts": hosts, "children": children } });

    let path = dir.join(INVENTORY_FILE);
    let mut file = create_temp_file(&path)?;
    file.write_all(&serde_json::to_vec_pretty(&inventory)?)?;

    Ok(path.to_string_lossy().to_string())
}

/// The variables that send Ansible where `connection` goes, as Verbinden opens it: address,
/// port other than 22, user and key if set, and the other switches of the connection quoted for
/// the `shlex` split Ansible applies to `ansible_ssh_common_args`. None without a connection,
/// unless the run has `--ask-pass` (`ask_pass`, [`asks_password`]). `jump` is the chain of
/// [`jump_chain`] in such a run.
fn host_vars(
    connection: Option<&Connection>,
    ask_pass: bool,
    jump: Option<&str>,
) -> Map<String, Value> {
    let mut vars = Map::new();
    // With `--ask-pass` Ansible hands the one password to every host and sets no switch against
    // it, so a host that does not log in with a password must not be offered it.
    let password_off = ask_pass && !connection.is_some_and(logs_in_with_password);
    let mut switches = match connection {
        Some(connection) => connection_vars(connection, &mut vars),
        None => Vec::new(),
    };
    if let Some(hops) = jump {
        // ssh builds a ProxyJump leg without the -o switches given here, so in a run that hands
        // out a password every leg gets its own ProxyCommand that refuses one.
        let hops: Vec<&str> = hops.split(',').collect();
        let command = format!("ProxyCommand={}", proxy_command(&hops));
        match switches
            .iter_mut()
            .find(|switch| switch.starts_with("ProxyJump="))
        {
            Some(switch) => *switch = command,
            None => {
                switches.insert(0, command);
                switches.insert(0, "-o".to_string());
            }
        }
    }
    let mut quoted: Vec<String> = switches.iter().map(|switch| shell_escape(switch)).collect();
    if password_off {
        quoted.push(password_off_args());
    }
    if !quoted.is_empty() {
        vars.insert("ansible_ssh_common_args".into(), quoted.join(" ").into());
    }
    vars
}

/// Address, port, user and key of `connection` into `vars`; returns its other ssh switches.
fn connection_vars(connection: &Connection, vars: &mut Map<String, Value>) -> Vec<String> {
    // ssh takes an IPv6 address bare; the brackets only keep it apart from a port elsewhere.
    let host = crate::connection::bare_host(connection.host.as_deref().unwrap_or_default());
    vars.insert("ansible_host".into(), host.into());
    // Like Verbinden's `-p`: port 22 stays unset, so a port from ~/.ssh/config still applies.
    if let Some(port) = connection.port.filter(|port| *port != 22) {
        vars.insert("ansible_port".into(), port.into());
    }
    let set = |value: &Option<String>| {
        value
            .as_deref()
            .map(str::trim)
            .filter(|value| !value.is_empty())
            .map(Value::from)
    };
    if let Some(user) = set(&connection.username) {
        vars.insert("ansible_user".into(), user);
    }
    if let Some(key) = set(&connection.key_path) {
        vars.insert("ansible_ssh_private_key_file".into(), key);
    }
    crate::connection::ssh::option_switches(connection)
}

/// What `ssh -G` with these arguments says: the `proxyjump` of the host, None without one.
type JumpLookup = dyn Fn(&[String]) -> Result<Option<String>, String>;

/// The longest jump chain a connection may name (`JUMP_RE`).
const MAX_JUMP_HOPS: usize = 8;

/// The jump hosts ssh would go over to `target` in a run with `--ask-pass`, first hop first, or
/// None for a direct connection. The connection's own jump host wins, else the ssh config's
/// (`lookup`); ssh reads its config for the first leg of a chain only (every later leg gets the
/// one before as its ProxyCommand), so a ProxyJump of the first hop goes in front, until none is
/// left. Fails when `lookup` does, past [`MAX_JUMP_HOPS`] hops, or when `JUMP_RE` rejects the
/// chain.
fn jump_chain(target: &AnsibleTarget, lookup: &JumpLookup) -> Result<Option<String>, String> {
    let own = target
        .connection
        .as_ref()
        .and_then(|connection| connection.options.as_ref())
        .and_then(|options| options.ssh.as_ref())
        .and_then(|ssh| ssh.jump_host.as_deref());
    let mut hops: Vec<String> = match own {
        // `none` (any case, as ssh compares it) means no jump host, the config's included.
        Some(own) if own.eq_ignore_ascii_case("none") => return Ok(None),
        Some(own) => own.split(',').map(str::to_string).collect(),
        None => match lookup(&target_args(target))? {
            Some(found) => found.split(',').map(normalize_hop).collect(),
            None => return Ok(None),
        },
    };
    while let Some(earlier) = lookup(&hop_args(&hops[0]))? {
        let mut chain: Vec<String> = earlier.split(',').map(normalize_hop).collect();
        chain.append(&mut hops);
        hops = chain;
        if hops.len() > MAX_JUMP_HOPS {
            return Err(format!("more than {MAX_JUMP_HOPS} jump hosts"));
        }
    }
    let chain = hops.join(",");
    let checked = crate::models::SshOptions {
        jump_host: Some(chain.clone()),
        ..Default::default()
    };
    crate::validation::validate_ssh_options(&checked)
        .map_err(|_| format!("the jump hosts {chain} are not supported"))?;
    Ok(Some(chain))
}

/// The `ssh -G` arguments for `target` as Ansible reaches it ([`host_vars`]).
fn target_args(target: &AnsibleTarget) -> Vec<String> {
    let Some(connection) = target.connection.as_ref() else {
        return vec![target.hostname.trim().to_string()];
    };
    let mut args = Vec::new();
    if let Some(user) = connection
        .username
        .as_deref()
        .map(str::trim)
        .filter(|user| !user.is_empty())
    {
        args.extend(["-l".to_string(), user.to_string()]);
    }
    if let Some(port) = connection.port.filter(|port| *port != 22) {
        args.extend(["-p".to_string(), port.to_string()]);
    }
    let host = crate::connection::bare_host(connection.host.as_deref().unwrap_or_default());
    args.push(host.to_string());
    args
}

/// The `ssh -G` arguments for a hop of a ProxyJump list.
fn hop_args(hop: &str) -> Vec<String> {
    let (user, host, port) = split_hop(hop);
    let mut args = Vec::new();
    if let Some(user) = user {
        args.extend(["-l".to_string(), user.to_string()]);
    }
    if let Some(port) = port {
        args.extend(["-p".to_string(), port.to_string()]);
    }
    args.push(host.to_string());
    args
}

/// A hop as `ssh -G` prints it, in the form `JUMP_RE` takes: ssh puts a name or IPv4 address
/// before a port in brackets, which only an IPv6 address keeps.
fn normalize_hop(hop: &str) -> String {
    let (user, rest) = match hop.split_once('@') {
        Some((user, rest)) => (Some(user), rest),
        None => (None, hop),
    };
    let rest = match rest
        .strip_prefix('[')
        .and_then(|inner| inner.split_once(']'))
    {
        Some((host, after)) if !host.contains(':') => format!("{host}{after}"),
        _ => rest.to_string(),
    };
    match user {
        Some(user) => format!("{user}@{rest}"),
        None => rest,
    }
}

/// The argument list of `ssh -G` for `args`, whose last one is the host: after `--` it cannot
/// read as a switch (R-2047).
fn ssh_g_args(args: &[String]) -> Option<Vec<&str>> {
    let (host, switches) = args.split_last()?;
    let mut argv = vec!["-G"];
    argv.extend(switches.iter().map(String::as_str));
    argv.extend(["--", host.as_str()]);
    Some(argv)
}

/// [`JumpLookup`] with the real `ssh -G`, which reads the user's and the system's ssh config.
fn ssh_config_jump(args: &[String]) -> Result<Option<String>, String> {
    // The host is the last argument; after `--` it cannot read as a switch (R-2047).
    let argv = ssh_g_args(args).ok_or_else(|| "ssh -G without a host".to_string())?;
    let ssh = which("ssh").ok_or_else(|| "ssh -G did not start: ssh not found".to_string())?;
    let mut command = std::process::Command::new(ssh);
    command
        .args(argv)
        .stdin(std::process::Stdio::null())
        .stderr(std::process::Stdio::null());
    #[cfg(windows)]
    {
        // CREATE_NO_WINDOW: no console flashes up for the lookup.
        std::os::windows::process::CommandExt::creation_flags(&mut command, 0x0800_0000);
    }
    let out = command
        .output()
        .map_err(|err| format!("ssh -G did not start: {err}"))?;
    if !out.status.success() {
        return Err(format!("ssh -G failed ({})", out.status));
    }
    Ok(String::from_utf8_lossy(&out.stdout)
        .lines()
        .find_map(|line| line.strip_prefix("proxyjump "))
        .map(|hops| hops.trim().to_string()))
}

/// The ProxyCommand that reaches `%h:%p` over `hops` (a ProxyJump list checked by `JUMP_RE`,
/// first hop first), as ssh builds it for ProxyJump, but refusing a password on every leg. A leg
/// before the last becomes the ProxyCommand of the next one; its `%` is doubled, so the ssh that
/// runs it expands the tokens, not the ssh around it.
fn proxy_command(hops: &[&str]) -> String {
    let Some((last, earlier)) = hops.split_last() else {
        return String::new();
    };
    let (user, host, port) = split_hop(last);
    let mut command = format!("ssh {}", password_off_args());
    if !earlier.is_empty() {
        let inner = proxy_command(earlier).replace('%', "%%");
        command.push_str(" -o ");
        command.push_str(&shell_escape(&format!("ProxyCommand={inner}")));
    }
    if let Some(user) = user {
        command.push_str(" -l ");
        command.push_str(&shell_escape(user));
    }
    if let Some(port) = port {
        command.push_str(" -p ");
        command.push_str(&shell_escape(port));
    }
    command.push_str(" -W '[%h]:%p' ");
    command.push_str(&shell_escape(host));
    command
}

/// User, host (an IPv6 address without its brackets) and port of a ProxyJump hop.
fn split_hop(hop: &str) -> (Option<&str>, &str, Option<&str>) {
    let (user, rest) = match hop.split_once('@') {
        Some((user, rest)) => (Some(user), rest),
        None => (None, hop),
    };
    let (host, port) = match rest.strip_prefix('[') {
        Some(bracketed) => match bracketed.split_once(']') {
            Some((host, after)) => (host, after.strip_prefix(':')),
            None => (rest, None),
        },
        None => match rest.split_once(':') {
            Some((host, port)) => (host, Some(port)),
            None => (rest, None),
        },
    };
    (user, host, port)
}

/// The ssh switches that refuse a password and keyboard-interactive login.
fn password_off_args() -> String {
    "-o PasswordAuthentication=no -o KbdInteractiveAuthentication=no".to_string()
}

fn logs_in_with_password(connection: &Connection) -> bool {
    connection
        .options
        .as_ref()
        .and_then(|options| options.ssh.as_ref())
        .is_some_and(|ssh| ssh.auth_method == Some(SshAuthMethod::Password))
}

/// Writes the playbook content to `dir/playbook_<name>` and returns the path. The prefix keeps
/// any name apart from `inventory.json`. Of `filename` only ASCII letters, digits, `.`, `_` and
/// `-` stay, every other character becomes `_`: on Windows the path goes as an argument to
/// Windows Terminal, which reads `;` as the end of a subcommand, and to `cmd`.
pub fn write_playbook_temp(dir: &Path, filename: &str, content: &str) -> Result<String, AppError> {
    let safe_name = filename
        .chars()
        .map(|c| {
            if c.is_ascii_alphanumeric() || matches!(c, '.' | '_' | '-') {
                c
            } else {
                '_'
            }
        })
        .collect::<String>()
        .replace("..", "_");
    let path = dir.join(format!("playbook_{safe_name}"));
    let mut file = create_temp_file(&path)?;
    file.write_all(content.as_bytes())?;

    Ok(path.to_string_lossy().to_string())
}

/// The run directory of `path` if `path` is one of our own ansible files: after resolving
/// symlinks and `..`, it lies in a directory directly inside the system temp dir whose name
/// starts with `adminhelper_ansible_` and that, on Unix, has no group or other bits (as
/// [`create_run_dir`] makes it; one of another user with 0700 does not resolve). So
/// `ansible-playbook` only gets such files, and a failed start (`launch_ansible_with`) only
/// deletes such a directory. It does not check what a playbook says: `write_playbook_temp`
/// writes the content as [`fetch_playbook`] loaded it from the signed-in server.
fn confined_run_dir(path: &str) -> Option<PathBuf> {
    let canon = std::fs::canonicalize(path).ok()?;
    let temp = std::fs::canonicalize(std::env::temp_dir()).ok()?;
    let dir = canon.parent()?;
    if dir.parent() != Some(temp.as_path()) {
        return None;
    }
    let named = dir
        .file_name()
        .and_then(|name| name.to_str())
        .is_some_and(|name| name.starts_with(RUN_DIR_PREFIX));
    if !named {
        return None;
    }
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        let mode = std::fs::metadata(dir).ok()?.permissions().mode();
        if mode & 0o077 != 0 {
            return None;
        }
    }
    Some(dir.to_path_buf())
}

/// The switches of a run besides its files: `check` for a dry run (`--check`), `ask_pass` when
/// a target logs in with a password (`--ask-pass`, [`asks_password`]), `ask_become_pass` and
/// `ask_vault_pass` when the user wants Ansible to ask for the become or the vault password in the
/// terminal of the run (`--ask-become-pass`, `--ask-vault-pass`; R-2178).
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct RunSwitches {
    pub check: bool,
    pub ask_pass: bool,
    pub ask_become_pass: bool,
    pub ask_vault_pass: bool,
}

/// Whether one of `targets` logs in with a password. Ansible then asks for it once in the
/// terminal of the run, as Verbinden does for its session; it serves every target of the run.
pub fn asks_password(targets: &[AnsibleTarget]) -> bool {
    targets.iter().any(|target| {
        target
            .connection
            .as_ref()
            .is_some_and(logs_in_with_password)
    })
}

/// The keys a run loads into an agent of its own (R-1928), so ssh asks for a passphrase once per
/// run instead of once per host: the key files of its connections, and the default keys of ssh
/// (`defaults`) when a target logs in by key without naming one.
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct RunAgent {
    pub keys: Vec<String>,
    pub defaults: bool,
}

/// The agent of a run (R-1928), unless every target logs in with a password. Not on Windows:
/// there the OpenSSH agent is a service of the whole system, and a run keeps the user's
/// (Kevin 2026-12-02).
pub fn run_agent(targets: &[AnsibleTarget]) -> Option<RunAgent> {
    if cfg!(windows) {
        return None;
    }
    let mut agent = RunAgent::default();
    for target in targets {
        match &target.connection {
            Some(connection) if logs_in_with_password(connection) => {}
            Some(connection) => match connection
                .key_path
                .as_deref()
                .map(str::trim)
                .filter(|key| !key.is_empty())
            {
                Some(key) if !agent.keys.iter().any(|known| known == key) => {
                    agent.keys.push(key.to_string());
                }
                Some(_) => {}
                None => agent.defaults = true,
            },
            None => agent.defaults = true,
        }
    }
    (agent.defaults || !agent.keys.is_empty()).then_some(agent)
}

/// A key path as a shell word: `~/` stays the home directory, as ssh reads it.
fn key_word(key: &str) -> String {
    match key.strip_prefix("~/") {
        Some(rest) => format!("\"$HOME\"/{}", shell_escape(rest)),
        None => shell_escape(key),
    }
}

/// The longest socket path ssh-agent can bind (`sun_path` holds 108 bytes on Linux).
const MAX_AGENT_SOCKET: usize = 100;

/// The argv after `ssh_agent` that runs `command` under an agent of its own (R-1928): ssh-agent,
/// its socket in `run_dir` (mode 0700), runs `sh`, which loads the keys once and then becomes
/// `command` (`exec`). So the pid a terminal signals stays the one of ansible-playbook, and the
/// agent ends by itself once that is gone. `--` keeps a key path from being read as an option of
/// ssh-add. Where no key got loaded (a passphrase left unanswered, keys only in the agent of the
/// session), the run goes back to the agent it inherited, which the caller passes as
/// `AH_OUTER_SOCK`. `None` when the socket path is too long to bind: the run goes as before.
fn under_agent(run_dir: &str, agent: &RunAgent, command: Vec<String>) -> Option<Vec<String>> {
    let socket = Path::new(run_dir).join("agent.sock");
    let socket = socket.to_str()?;
    if socket.len() > MAX_AGENT_SOCKET {
        return None;
    }
    let mut script = String::new();
    if !agent.keys.is_empty() {
        let keys: Vec<String> = agent.keys.iter().map(|key| key_word(key)).collect();
        script.push_str(&format!("ssh-add -- {}; ", keys.join(" ")));
    }
    if agent.defaults {
        script.push_str("ssh-add; ");
    }
    script.push_str(
        "ssh-add -l >/dev/null 2>&1 || if [ -n \"${AH_OUTER_SOCK-}\" ]; \
         then SSH_AUTH_SOCK=\"$AH_OUTER_SOCK\"; else unset SSH_AUTH_SOCK; fi; exec \"$@\"",
    );
    let head = ["-a", socket, "sh", "-c", &script, "sh"];
    Some(
        head.iter()
            .map(|word| word.to_string())
            .chain(command)
            .collect(),
    )
}

/// The arguments of `ansible-playbook` for a run: the switches come after the files, so the files
/// keep their places for both ways of starting it, and `--check` comes last.
pub fn playbook_args(
    inventory_path: &str,
    playbook_path: &str,
    switches: RunSwitches,
) -> Vec<String> {
    let mut args = vec![
        "-i".to_string(),
        inventory_path.to_string(),
        playbook_path.to_string(),
    ];
    if switches.ask_pass {
        args.push("--ask-pass".to_string());
    }
    if switches.ask_become_pass {
        args.push("--ask-become-pass".to_string());
    }
    if switches.ask_vault_pass {
        args.push("--ask-vault-pass".to_string());
    }
    if switches.check {
        args.push("--check".to_string());
    }
    args
}

/// Starts ansible-playbook in a native terminal with `switches`.
pub fn launch_ansible(
    inventory_path: &str,
    playbook_path: &str,
    switches: RunSwitches,
    agent: Option<RunAgent>,
) -> Result<(), AppError> {
    launch_ansible_with(inventory_path, playbook_path, |inventory, playbook| {
        start_in_terminal(inventory, playbook, switches, agent.as_ref())
    })
}

/// Starts ansible-playbook through `open` (a session of the embedded terminal) and returns what
/// `open` returns. The session removes the run directory once ansible-playbook has ended
/// (`Spawn::cleanup`); a start that fails removes it here, as [`launch_ansible`] does.
pub fn launch_ansible_in_pty<T>(
    inventory_path: &str,
    playbook_path: &str,
    switches: RunSwitches,
    agent: Option<RunAgent>,
    open: impl FnOnce(Spawn) -> Result<T, AppError>,
) -> Result<T, AppError> {
    launch_ansible_with(inventory_path, playbook_path, |inventory, playbook| {
        let program = which("ansible-playbook").ok_or_else(not_installed)?;
        open(pty_spawn(
            program,
            inventory,
            playbook,
            switches,
            agent.as_ref(),
        ))
    })
}

/// The session of a run in the embedded terminal: `program` on the two files, the run
/// directory (the one the inventory lies in) to remove at the end. With an `agent` and an
/// ssh-agent, ssh-agent starts the run under an agent of its own ([`under_agent`], R-1928);
/// the session's program then becomes ansible-playbook all the same, so closing the tab ends it.
fn pty_spawn(
    program: PathBuf,
    inventory_path: &str,
    playbook_path: &str,
    switches: RunSwitches,
    agent: Option<&RunAgent>,
) -> Spawn {
    let ssh_agent = agent.and_then(|_| which("ssh-agent"));
    pty_spawn_with(
        program,
        inventory_path,
        playbook_path,
        switches,
        agent,
        ssh_agent,
    )
}

/// [`pty_spawn`] with the ssh-agent found on PATH, `None` without one.
fn pty_spawn_with(
    program: PathBuf,
    inventory_path: &str,
    playbook_path: &str,
    switches: RunSwitches,
    agent: Option<&RunAgent>,
    ssh_agent: Option<PathBuf>,
) -> Spawn {
    let args = playbook_args(inventory_path, playbook_path, switches);
    let mut env = vec![("TERM".to_string(), "xterm-256color".to_string())];
    let run_dir = Path::new(inventory_path).parent().and_then(Path::to_str);
    let command = || std::iter::once(program.to_string_lossy().into_owned()).chain(args.clone());
    let started = match (agent, ssh_agent, run_dir) {
        (Some(agent), Some(ssh_agent), Some(dir)) => {
            under_agent(dir, agent, command().collect()).map(|args| (ssh_agent, args))
        }
        _ => None,
    };
    let (program, args) = match started {
        Some(started) => {
            let outer = std::env::var("SSH_AUTH_SOCK").unwrap_or_default();
            env.push(("AH_OUTER_SOCK".to_string(), outer));
            started
        }
        None => (program, args),
    };
    Spawn {
        program,
        args,
        env,
        cwd: None,
        cleanup: Path::new(inventory_path).parent().map(Path::to_path_buf),
        broadcast: false,
        control_path: None,
        sftp: None,
    }
}

fn not_installed() -> AppError {
    AppError::Connection(
        "ansible-playbook wurde nicht gefunden. Bitte Ansible installieren.".to_string(),
    )
}

/// `launch_ansible` with the start passed in. Both files must lie in the same run directory
/// ([`confined_run_dir`]). A start that fails takes that directory with it, as no run will; a
/// path that fails the check is never removed, it may not be ours.
fn launch_ansible_with<T>(
    inventory_path: &str,
    playbook_path: &str,
    start: impl FnOnce(&str, &str) -> Result<T, AppError>,
) -> Result<T, AppError> {
    let run_dir = confined_run_dir(inventory_path);
    let Some(run_dir) = run_dir.filter(|dir| confined_run_dir(playbook_path).as_ref() == Some(dir))
    else {
        return Err(AppError::Validation(
            "Ansible-Pfad ausserhalb des erlaubten Temp-Verzeichnisses".to_string(),
        ));
    };
    // On Unix the start gets the files under the checked directory, not the paths as given: the
    // script that ends the run removes the directory they name. Windows keeps the given paths:
    // `canonicalize` there adds a `\\?\` prefix, and no script of ours removes by them.
    #[cfg(unix)]
    let in_run_dir = |path: &str| {
        Path::new(path)
            .file_name()
            .map(|name| run_dir.join(name).to_string_lossy().into_owned())
            .unwrap_or_default()
    };
    #[cfg(not(unix))]
    let in_run_dir = |path: &str| path.to_string();
    let started = start(&in_run_dir(inventory_path), &in_run_dir(playbook_path));
    if started.is_err() {
        let _ = std::fs::remove_dir_all(&run_dir);
    }
    started
}

fn start_in_terminal(
    inventory_path: &str,
    playbook_path: &str,
    switches: RunSwitches,
    agent: Option<&RunAgent>,
) -> Result<(), AppError> {
    if which("ansible-playbook").is_none() {
        return Err(not_installed());
    }

    if cfg!(target_os = "windows") {
        open_windows_terminal(
            "ansible-playbook",
            &playbook_args(inventory_path, playbook_path, switches),
        )
    } else {
        let bash_args = vec![
            "-c".to_string(),
            linux_run_script(inventory_path, playbook_path, switches, agent),
        ];
        open_linux_terminal("bash", &bash_args)
    }
}

/// The `bash -c` script of a Linux run. It removes the run directory (the one the inventory lies
/// in, [`run`]) with both files once ansible-playbook ends, whatever its exit code. On SIGHUP
/// (terminal closed mid-run) or SIGTERM bash would die at once and run the EXIT trap while
/// ansible-playbook may still be running; trapping both to `exit` defers that, as bash runs such
/// a trap only after the foreground ansible-playbook has ended. INT stays untrapped: bash runs an
/// INT trap even when ansible-playbook caught Ctrl-C itself, so `exit` there would close the
/// terminal over its output, and on SIGINT bash waits for ansible-playbook anyway and, if that
/// died of it, runs the EXIT trap (the Ctrl-C test pins both). With an `agent` and an ssh-agent,
/// ansible-playbook runs under an agent of its own ([`under_agent`], R-1928).
fn linux_run_script(
    inventory_path: &str,
    playbook_path: &str,
    switches: RunSwitches,
    agent: Option<&RunAgent>,
) -> String {
    let dir = Path::new(inventory_path)
        .parent()
        .and_then(Path::to_str)
        .unwrap_or_default();
    let run_dir = shell_escape(dir);
    let words = |words: &[String]| -> String {
        words
            .iter()
            .map(|word| shell_escape(word))
            .collect::<Vec<_>>()
            .join(" ")
    };
    let command: Vec<String> = std::iter::once("ansible-playbook".to_string())
        .chain(playbook_args(inventory_path, playbook_path, switches))
        .collect();
    let plain = words(&command);
    let run = match agent.and_then(|agent| under_agent(dir, agent, command)) {
        Some(args) => format!(
            "if command -v ssh-agent >/dev/null 2>&1; then \
             AH_OUTER_SOCK=\"${{SSH_AUTH_SOCK-}}\" ssh-agent {}; else {plain}; fi",
            words(&args)
        ),
        None => plain,
    };
    format!(
        "ah_cleanup() {{ rm -rf -- {run_dir}; }}; \
         trap ah_cleanup EXIT; trap exit HUP TERM; \
         {run}; ah_cleanup; \
         echo ''; echo 'Ansible beendet. Druecke Enter zum Schliessen.'; read"
    )
}

#[cfg(test)]
mod tests {
    use super::{
        asks_password, check_targets, confined_run_dir, create_run_dir, create_temp_file,
        fetch_playbook, generate_inventory_with, launch_ansible_in_pty, launch_ansible_with,
        playbook_args, proxy_command, pty_spawn_with, run, run_agent, run_in, ssh_g_args,
        sweep_left_behind_run_dirs, write_playbook_temp, AnsibleTarget, JumpLookup, Playbook,
        RunAgent, RunSwitches,
    };
    #[cfg(unix)]
    use super::{jump_chain, normalize_hop, pty_spawn, ssh_config_jump};
    use crate::context::AppContext;
    use crate::error::AppError;
    use crate::models::{Connection, ConnectionKind};
    use crate::session::SessionState;
    use crate::terminal::shell_escape;
    use std::fs;
    use std::path::{Path, PathBuf};
    use std::sync::atomic::{AtomicU64, Ordering};
    use std::sync::{Arc, Mutex};

    fn one_target() -> Vec<AnsibleTarget> {
        vec![AnsibleTarget {
            hostname: "web01".to_string(),
            groups: vec!["web".to_string()],
            connection: None,
        }]
    }

    const PLAYBOOK_ID: &str = "0b6f2c1e-8a4d-4c3b-9e7f-1a2b3c4d5e6f";

    /// How [`serve_framed`] frames the body of a reply.
    #[derive(Clone, Copy)]
    enum Framing {
        /// `content-length` with the length of the body.
        Sized,
        /// No `content-length`: the body ends where the connection does.
        Unsized,
        /// `content-length: <n>` and no body: the connection stays open until the client closes
        /// it, so a client that reads the body waits.
        Claims(usize),
    }

    /// [`serve_framed`] with every body [`Framing::Sized`].
    async fn serve(replies: Vec<(&'static str, String)>) -> (String, Arc<Mutex<Vec<String>>>) {
        let replies = replies
            .into_iter()
            .map(|(status, body)| (status, body, Framing::Sized))
            .collect();
        serve_framed(replies).await
    }

    /// Serve HTTP on a fresh loopback port, one request per connection: the n-th request gets
    /// the n-th of `replies` (status line, body and its framing), a request after them its
    /// connection closed unanswered. The request line of every request lands in the log.
    async fn serve_framed(
        replies: Vec<(&'static str, String, Framing)>,
    ) -> (String, Arc<Mutex<Vec<String>>>) {
        use tokio::io::{AsyncReadExt, AsyncWriteExt};

        let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
        let url = format!("http://127.0.0.1:{}", listener.local_addr().unwrap().port());
        let log = Arc::new(Mutex::new(Vec::new()));
        let seen = Arc::clone(&log);
        tokio::spawn(async move {
            let mut replies = replies.into_iter();
            loop {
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
                let head = String::from_utf8_lossy(&head);
                seen.lock()
                    .unwrap()
                    .push(head.lines().next().unwrap_or_default().to_string());
                if let Some((status, body, framing)) = replies.next() {
                    let length = match framing {
                        Framing::Sized => format!("content-length: {}\r\n", body.len()),
                        Framing::Unsized => String::new(),
                        Framing::Claims(claimed) => format!("content-length: {claimed}\r\n"),
                    };
                    let reply =
                        format!("HTTP/1.1 {status}\r\n{length}connection: close\r\n\r\n{body}");
                    tcp.write_all(reply.as_bytes()).await.unwrap();
                    if let Framing::Claims(_) = framing {
                        // Returns once the client closes the connection (0 bytes) or sends.
                        let _ = tcp.read(&mut buf).await;
                    }
                }
                let _ = tcp.shutdown().await;
            }
        });
        (url, log)
    }

    /// A session of `ops-admin` on `server`.
    async fn signed_in(server: String) -> SessionState {
        let session = SessionState::default();
        session
            .set(
                server,
                "access".to_string(),
                "refresh".to_string(),
                "ops-admin".to_string(),
                false,
            )
            .await;
        session
    }

    /// The metadata of the playbook [`PLAYBOOK_ID`] as the server lists it.
    fn listed_playbook() -> String {
        serde_json::json!({
            "id": PLAYBOOK_ID,
            "name": "Deploy",
            "filename": "deploy.yml",
            "description": "",
            "tags": [],
            "createdAt": "2026-10-22T10:00:00Z",
            "updatedAt": "2026-10-22T10:00:00Z",
        })
        .to_string()
    }

    /// Removes the directory (with everything in it) or the file `.0` when dropped, also after a
    /// panic.
    struct Removed(PathBuf);

    impl Drop for Removed {
        fn drop(&mut self) {
            // Only an entry of a run or of a test: a run that wrote into the temp dir itself must
            // not make its guard take the temp dir.
            let ours = self
                .0
                .file_name()
                .and_then(|name| name.to_str())
                .is_some_and(|name| {
                    name.starts_with("adminhelper_ansible_") || name.starts_with("ah-ansible-")
                });
            if ours {
                let _ = fs::remove_dir_all(&self.0).or_else(|_| fs::remove_file(&self.0));
            }
        }
    }

    /// A run directory in the temp dir ([`create_run_dir`]).
    fn run_dir() -> Removed {
        Removed(create_run_dir(&std::env::temp_dir()).unwrap())
    }

    /// An empty directory `ah-ansible-<case>-<pid>-<n>` in the temp dir, new for every call.
    fn scratch(case: &str) -> Removed {
        static SEQ: AtomicU64 = AtomicU64::new(0);
        let dir = std::env::temp_dir().join(format!(
            "ah-ansible-{case}-{}-{}",
            std::process::id(),
            SEQ.fetch_add(1, Ordering::Relaxed)
        ));
        fs::create_dir(&dir).unwrap();
        Removed(dir)
    }

    /// The playbook `filename` with one play.
    fn site(filename: &str) -> Playbook {
        Playbook {
            filename: filename.to_string(),
            content: "- hosts: all\n".to_string(),
        }
    }

    #[test]
    fn run_writes_both_files_into_a_directory_of_its_own() {
        let mut seen = None;
        let result = run(
            &one_target(),
            &site("own_dir.yml"),
            |inventory, playbook| {
                seen = Some((PathBuf::from(inventory), PathBuf::from(playbook)));
                Ok(())
            },
        );
        let (inventory, playbook) = seen.expect("the run never launched");
        let dir = inventory.parent().unwrap().to_path_buf();
        let _gone = Removed(dir.clone());

        assert!(result.is_ok(), "{result:?}");
        assert_eq!(playbook.parent(), Some(dir.as_path()), "{playbook:?}");
        let temp = std::env::temp_dir();
        assert_ne!(
            dir, temp,
            "in the temp dir itself: {inventory:?}, {playbook:?}"
        );
        assert_eq!(dir.parent(), Some(temp.as_path()), "{dir:?}");
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            let mode = fs::metadata(&dir).unwrap().permissions().mode();
            assert_eq!(mode & 0o777, 0o700, "{dir:?}");
        }
    }

    #[test]
    fn run_removes_its_directory_when_the_playbook_cannot_be_written() {
        let base = scratch("unwritable");
        let mut launched = false;

        // No file system takes a name of 300 bytes (ENAMETOOLONG).
        let result = run_in(&base.0, &one_target(), &site(&"a".repeat(300)), |_, _| {
            launched = true;
            Ok(())
        });
        let left: Vec<PathBuf> = fs::read_dir(&base.0)
            .unwrap()
            .flatten()
            .map(|entry| entry.path())
            .collect();

        assert!(result.is_err(), "{result:?}");
        assert!(!launched, "launched without a playbook");
        assert_eq!(left, Vec::<PathBuf>::new(), "the run directory was left");
    }

    #[test]
    fn run_removes_its_directory_when_the_launch_fails() {
        let mut seen = None;
        let result: Result<(), _> =
            run(&one_target(), &site("launch_fails.yml"), |inventory, _| {
                seen = Some(PathBuf::from(inventory));
                Err(AppError::Connection("no terminal found".to_string()))
            });
        let dir = seen
            .expect("the run never launched")
            .parent()
            .unwrap()
            .to_path_buf();
        let _gone = Removed(dir.clone());

        assert!(matches!(result, Err(AppError::Connection(_))), "{result:?}");
        assert!(!dir.exists(), "{dir:?} left after a failed launch");
    }

    #[test]
    fn check_playbook_id_takes_only_a_uuid() {
        for id in [PLAYBOOK_ID, "0B6F2C1E-8A4D-4C3B-9E7F-1A2B3C4D5E6F"] {
            assert!(super::check_playbook_id(id).is_ok(), "{id}");
        }
        for id in [
            "",
            "pb1",
            "0b6f2c1e8a4d4c3b9e7f1a2b3c4d5e6f",
            "0b6f2c1e-8a4d-4c3b-9e7f-1a2b3c4d5e6",
            "0b6f2c1e-8a4d-4c3b-9e7f-1a2b3c4d5e6g",
            "0b6f2c1e-8a4d-4c3b-9e7f-1a2b3c4d5e6f-",
            "0b6f2c1e-8a4d-4c3b-9e7f-1a2b3c4d5e6f/content",
            "../0b6f2c1e-8a4d-4c3b-9e7f-1a2b3c4d5e6f",
            " 0b6f2c1e-8a4d-4c3b-9e7f-1a2b3c4d5e6f",
            "0b6f2c1e-8a4d-4c3b-9e7f-1a2b3c4d5e6f?x=1",
            "+b6f2c1e-8a4d-4c3b-9e7f-1a2b3c4d5e6f",
        ] {
            assert!(
                matches!(super::check_playbook_id(id), Err(AppError::Validation(_))),
                "{id:?}"
            );
        }
    }

    #[tokio::test]
    async fn fetch_playbook_loads_name_and_content_from_the_signed_in_server() {
        let (server, log) = serve(vec![
            ("200 OK", listed_playbook()),
            (
                "200 OK",
                serde_json::json!({ "content": "- hosts: all\n  tasks: []\n" }).to_string(),
            ),
        ])
        .await;
        let session = signed_in(server).await;

        let playbook = fetch_playbook(&AppContext::blank(), &session, PLAYBOOK_ID)
            .await
            .unwrap();

        assert_eq!(playbook.filename, "deploy.yml");
        assert_eq!(playbook.content, "- hosts: all\n  tasks: []\n");
        assert_eq!(
            *log.lock().unwrap(),
            [
                format!("GET /api/ansible/playbooks/{PLAYBOOK_ID} HTTP/1.1"),
                format!("GET /api/ansible/playbooks/{PLAYBOOK_ID}/content HTTP/1.1"),
            ]
        );
    }

    #[tokio::test]
    async fn fetch_playbook_fails_on_a_refused_answer_and_names_only_the_status() {
        let body = r#"{"detail":"Playbook nicht gefunden"}"#.to_string();
        for (case, replies, requests) in [
            ("metadata", vec![("404 Not Found", body.clone())], 1),
            (
                "content",
                vec![
                    ("200 OK", listed_playbook()),
                    ("404 Not Found", body.clone()),
                ],
                2,
            ),
        ] {
            let (server, log) = serve(replies).await;
            let session = signed_in(server).await;

            let message = fetch_playbook(&AppContext::blank(), &session, PLAYBOOK_ID)
                .await
                .err()
                .map(|e| e.to_string())
                .unwrap_or_default();

            assert!(message.contains("404 Not Found"), "{case}: {message}");
            assert!(!message.contains("nicht gefunden"), "{case}: {message}");
            assert_eq!(log.lock().unwrap().len(), requests, "{case}");
        }
    }

    #[tokio::test]
    async fn fetch_playbook_fails_on_an_answer_that_is_no_playbook_and_never_quotes_it() {
        // A JSON string where an object belongs: serde names such a value in its message.
        let quoted = r#""ah-answer-text""#;
        for (case, body) in [("{}", "{}"), ("html", "<html>"), ("string", quoted)] {
            for (part, replies, requests) in [
                ("metadata", vec![("200 OK", body.to_string())], 1),
                (
                    "content",
                    vec![("200 OK", listed_playbook()), ("200 OK", body.to_string())],
                    2,
                ),
            ] {
                let (server, log) = serve(replies).await;
                let session = signed_in(server).await;

                let message = fetch_playbook(&AppContext::blank(), &session, PLAYBOOK_ID)
                    .await
                    .err()
                    .map(|e| e.to_string())
                    .unwrap_or_else(|| panic!("{part} {case}: no error"));

                assert!(
                    message.contains("the playbook could not be loaded"),
                    "{part} {case}: {message}"
                );
                assert!(
                    !message.contains("ah-answer-text"),
                    "{part} {case}: {message}"
                );
                assert_eq!(log.lock().unwrap().len(), requests, "{part} {case}");
            }
        }
    }

    /// The answer to the content request, exactly `bytes` long.
    fn content_of_size(bytes: usize) -> String {
        let frame = r#"{"content":""}"#.len();
        format!(r#"{{"content":"{}"}}"#, "a".repeat(bytes - frame))
    }

    #[tokio::test]
    async fn fetch_playbook_reads_at_most_16_mib_of_an_answer() {
        const LIMIT: usize = 16 * 1024 * 1024;

        // Exactly the limit, without a length: read to its end.
        let (server, _) = serve_framed(vec![
            ("200 OK", listed_playbook(), Framing::Sized),
            ("200 OK", content_of_size(LIMIT), Framing::Unsized),
        ])
        .await;
        let session = signed_in(server).await;
        let playbook = fetch_playbook(&AppContext::blank(), &session, PLAYBOOK_ID)
            .await
            .unwrap();
        assert_eq!(playbook.content.len(), LIMIT - r#"{"content":""}"#.len());

        // One byte more, without a length: refused.
        let (server, _) = serve_framed(vec![
            ("200 OK", listed_playbook(), Framing::Sized),
            ("200 OK", content_of_size(LIMIT + 1), Framing::Unsized),
        ])
        .await;
        let session = signed_in(server).await;
        let message = fetch_playbook(&AppContext::blank(), &session, PLAYBOOK_ID)
            .await
            .err()
            .map(|e| e.to_string())
            .unwrap_or_default();
        assert!(message.contains("larger than 16 MiB"), "{message}");

        // A length over the limit: refused before the body. The server sends none and keeps the
        // connection open, so a client that read it would wait.
        let (server, _) = serve_framed(vec![
            ("200 OK", listed_playbook(), Framing::Sized),
            ("200 OK", String::new(), Framing::Claims(LIMIT + 1)),
        ])
        .await;
        let session = signed_in(server).await;
        let fetched = tokio::time::timeout(
            std::time::Duration::from_secs(30),
            fetch_playbook(&AppContext::blank(), &session, PLAYBOOK_ID),
        )
        .await
        .expect("the client waited for a body over the limit");
        let message = fetched.err().map(|e| e.to_string()).unwrap_or_default();
        assert!(message.contains("larger than 16 MiB"), "{message}");
    }

    /// A directory holding a stub `ansible-playbook`: it runs `before`, records its arguments in
    /// `args` (only if both files exist while it runs), then runs `then`. A test acts once `args`
    /// is there, so what must hold by then (a trap) goes in `before`.
    #[cfg(unix)]
    fn stub_ansible_playbook(case: &str, before: &str, then: &str) -> Removed {
        use crate::terminal::shell_escape;
        let dir = scratch(&format!("stub-{case}"));
        let args = shell_escape(dir.0.join("args").to_str().unwrap());
        let partial = shell_escape(dir.0.join("args.partial").to_str().unwrap());
        crate::test_script::write_script(
            &dir.0.join("ansible-playbook"),
            &format!(
                "#!/bin/sh\n{before}\n[ -f \"$2\" ] && [ -f \"$3\" ] && printf '%s\\n' \"$*\" \
                 > {partial} && mv {partial} {args}\n{then}\n"
            ),
        );
        dir
    }

    /// `bash -c` with the script of a Linux run, the stub first on PATH (only in the child's
    /// environment) and stdin at EOF, so the closing `read` returns at once.
    #[cfg(unix)]
    fn run_script_command(
        stub_dir: &Path,
        inventory: &str,
        playbook: &str,
        switches: RunSwitches,
    ) -> std::process::Command {
        run_script_command_with(stub_dir, inventory, playbook, switches, None)
    }

    /// [`run_script_command`] for a run with `agent` (R-1928).
    #[cfg(unix)]
    fn run_script_command_with(
        stub_dir: &Path,
        inventory: &str,
        playbook: &str,
        switches: RunSwitches,
        agent: Option<&RunAgent>,
    ) -> std::process::Command {
        use std::process::Stdio;
        let mut dirs = vec![stub_dir.to_path_buf()];
        dirs.extend(std::env::split_paths(
            &std::env::var_os("PATH").unwrap_or_default(),
        ));
        let mut command = std::process::Command::new("bash");
        command
            .arg("-c")
            .arg(super::linux_run_script(
                inventory, playbook, switches, agent,
            ))
            .env("PATH", std::env::join_paths(dirs).unwrap())
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null());
        command
    }

    #[cfg(unix)]
    #[test]
    fn linux_run_script_removes_both_files_when_ansible_playbook_ends() {
        let plain = RunSwitches::default();
        let check = RunSwitches {
            check: true,
            ..plain
        };
        let ask_pass = RunSwitches {
            ask_pass: true,
            ..plain
        };
        let both = RunSwitches {
            check: true,
            ask_pass: true,
            ..plain
        };
        let all = RunSwitches {
            check: true,
            ask_pass: true,
            ask_become_pass: true,
            ask_vault_pass: true,
        };
        for (code, switches) in [
            (0, plain),
            (2, plain),
            (0, check),
            (0, ask_pass),
            (0, both),
            (0, all),
        ] {
            let stub = stub_ansible_playbook(&format!("exit{code}"), "", &format!("exit {code}"));
            let dir = run_dir();
            let inventory = generate_inventory(&dir.0, &one_target()).unwrap();
            let playbook = write_playbook_temp(&dir.0, "it's a run.yml", "- hosts: all\n").unwrap();

            let status = run_script_command(&stub.0, &inventory, &playbook, switches)
                .status()
                .unwrap();
            let args = fs::read_to_string(stub.0.join("args")).unwrap_or_default();
            let left = (
                Path::new(&inventory).exists(),
                Path::new(&playbook).exists(),
                dir.0.exists(),
            );

            assert_eq!(
                args,
                format!(
                    "-i {inventory} {playbook}{}{}{}{}\n",
                    if switches.ask_pass { " --ask-pass" } else { "" },
                    if switches.ask_become_pass {
                        " --ask-become-pass"
                    } else {
                        ""
                    },
                    if switches.ask_vault_pass {
                        " --ask-vault-pass"
                    } else {
                        ""
                    },
                    if switches.check { " --check" } else { "" }
                ),
                "the stub did not run on both files (exit {code}, bash {status})"
            );
            assert_eq!(
                left,
                (false, false, false),
                "files or their directory left after exit {code}"
            );
        }
    }

    #[cfg(unix)]
    struct MidRun {
        started: bool,
        ended: bool,
        left: (bool, bool),
        stdout: String,
    }

    /// Runs the script in a process group of its own with a stub that runs `before` and `then`
    /// (see [`stub_ansible_playbook`]), and once the stub runs on both files sends `signal` to
    /// the whole group, as the terminal does to bash and the run alike on close or Ctrl-C.
    #[cfg(unix)]
    fn signal_mid_run(case: &str, before: &str, then: &str, signal: &str) -> MidRun {
        use std::io::Read;
        use std::os::unix::process::CommandExt;
        use std::time::{Duration, Instant};
        let stub = stub_ansible_playbook(case, before, then);
        let dir = run_dir();
        let inventory = generate_inventory(&dir.0, &one_target()).unwrap();
        let playbook =
            write_playbook_temp(&dir.0, &format!("{case}.yml"), "- hosts: all\n").unwrap();

        let mut child = run_script_command(&stub.0, &inventory, &playbook, RunSwitches::default())
            .stdout(std::process::Stdio::piped())
            .process_group(0)
            .spawn()
            .unwrap();
        let group = format!("-{}", child.id());
        let marker = stub.0.join("args");
        let deadline = Instant::now() + Duration::from_secs(30);
        while !marker.exists() && Instant::now() < deadline {
            std::thread::sleep(Duration::from_millis(20));
        }
        let started = marker.exists();
        let _ = std::process::Command::new("kill")
            .args([signal, "--", &group])
            .status();
        let deadline = Instant::now() + Duration::from_secs(30);
        let mut ended = None;
        while ended.is_none() && Instant::now() < deadline {
            ended = child.try_wait().unwrap();
            std::thread::sleep(Duration::from_millis(20));
        }
        if ended.is_none() {
            let _ = std::process::Command::new("kill")
                .args(["-KILL", "--", &group])
                .status();
        }
        // After a try_wait that already had the status, wait returns it again at once.
        let _ = child.wait();
        let mut stdout = String::new();
        let _ = child.stdout.take().unwrap().read_to_string(&mut stdout);
        let left = (
            Path::new(&inventory).exists(),
            Path::new(&playbook).exists(),
        );
        MidRun {
            started,
            ended: ended.is_some(),
            left,
            stdout,
        }
    }

    #[cfg(unix)]
    #[test]
    fn linux_run_script_removes_both_files_when_the_terminal_hangs_up_mid_run() {
        let run = signal_mid_run("hangup", "", "exec sleep 30", "-HUP");
        assert!(run.started, "the stub never ran on both files");
        assert!(run.ended, "bash did not end after SIGHUP");
        assert_eq!(run.left, (false, false), "files left after SIGHUP");
    }

    #[cfg(unix)]
    #[test]
    fn linux_run_script_keeps_both_files_until_the_run_ends_after_hup_or_term() {
        // Without `trap exit HUP TERM` bash would run its EXIT trap at once and remove the
        // files under a run still reading them; the test above stays green either way, since
        // it only looks once everything has ended. Here the stub outlives the signal by a
        // moment and checks that both files are still there. No `exec`: its trap must stay.
        for (case, signal) in [("hangup-keeps", "-HUP"), ("term-keeps", "-TERM")] {
            let run = signal_mid_run(
                case,
                r#"trap 'sleep 0.3; if [ -f "$2" ] && [ -f "$3" ]; then echo AH_KEPT_BOTH; fi; exit 0' HUP TERM"#,
                "while :; do sleep 0.1; done",
                signal,
            );
            assert!(run.started, "{case}: the stub never ran on both files");
            assert!(run.ended, "{case}: bash did not end after {signal}");
            assert_eq!(run.left, (false, false), "{case}: files left after the run");
            assert!(
                run.stdout.contains("AH_KEPT_BOTH"),
                "{case}: the files went before the run ended: {:?}",
                run.stdout
            );
        }
    }

    #[cfg(unix)]
    #[test]
    fn linux_run_script_removes_both_files_after_ctrl_c_mid_run() {
        // ansible-playbook catches Ctrl-C and exits 99: the run still goes on to the prompt.
        let caught = signal_mid_run(
            "interrupt-caught",
            "trap 'exit 99' INT",
            "while :; do sleep 1; done",
            "-INT",
        );
        assert!(caught.started, "the stub never ran on both files");
        assert!(caught.ended, "bash did not end after SIGINT");
        assert_eq!(caught.left, (false, false), "files left after SIGINT");
        assert!(
            caught.stdout.contains("Ansible beendet."),
            "Ctrl-C mid-run closed before the prompt: {:?}",
            caught.stdout
        );

        // A run killed by it: bash dies of SIGINT too, and its EXIT trap takes the files.
        let killed = signal_mid_run("interrupt-killed", "", "exec sleep 30", "-INT");
        assert!(killed.started, "the stub never ran on both files");
        assert!(killed.ended, "bash did not end after SIGINT");
        assert_eq!(killed.left, (false, false), "files left after SIGINT");
    }

    #[test]
    fn playbook_args_add_each_switch_only_when_set_and_check_last() {
        // Every combination of the four switches: each flag only when its switch is set, in a
        // fixed order with --check last.
        for bits in 0..16u8 {
            let switches = RunSwitches {
                check: bits & 1 != 0,
                ask_pass: bits & 2 != 0,
                ask_become_pass: bits & 4 != 0,
                ask_vault_pass: bits & 8 != 0,
            };
            let mut want = vec!["-i", "/r/inv", "/r/pb.yml"];
            for (set, flag) in [
                (switches.ask_pass, "--ask-pass"),
                (switches.ask_become_pass, "--ask-become-pass"),
                (switches.ask_vault_pass, "--ask-vault-pass"),
                (switches.check, "--check"),
            ] {
                if set {
                    want.push(flag);
                }
            }
            assert_eq!(
                playbook_args("/r/inv", "/r/pb.yml", switches),
                want,
                "{switches:?}"
            );
        }
        assert_eq!(
            playbook_args(
                "/r/inv",
                "/r/pb.yml",
                RunSwitches {
                    ask_become_pass: true,
                    ask_vault_pass: true,
                    ..RunSwitches::default()
                }
            ),
            [
                "-i",
                "/r/inv",
                "/r/pb.yml",
                "--ask-become-pass",
                "--ask-vault-pass"
            ]
        );
    }

    #[test]
    fn a_pty_run_removes_its_directory_when_the_session_does_not_start() {
        let dir = run_dir();
        let inventory = generate_inventory(&dir.0, &one_target()).unwrap();
        let playbook = write_playbook_temp(&dir.0, "no_session.yml", "- hosts: all\n").unwrap();

        // Without ansible-playbook on PATH it fails before `open`; both must leave nothing.
        let result: Result<u64, AppError> =
            launch_ansible_in_pty(&inventory, &playbook, RunSwitches::default(), None, |_| {
                Err(AppError::Connection(
                    "the session did not start".to_string(),
                ))
            });

        assert!(matches!(result, Err(AppError::Connection(_))), "{result:?}");
        assert!(!dir.0.exists(), "{:?} left after a failed start", dir.0);
    }

    #[cfg(unix)]
    #[test]
    fn a_pty_run_gets_its_switches_and_removes_its_directory_once_it_ends() {
        use crate::pty::{Output, PtyRegistry};
        use std::sync::mpsc;
        use std::time::Duration;

        let stub = stub_ansible_playbook("pty", "", "exit 0");
        let dir = run_dir();
        let inventory = generate_inventory(&dir.0, &one_target()).unwrap();
        let playbook = write_playbook_temp(&dir.0, "in_the_tab.yml", "- hosts: all\n").unwrap();
        let registry = PtyRegistry::default();
        let (tx, rx) = mpsc::channel();

        let mut seen = None;
        launch_ansible_with(&inventory, &playbook, |inv, pb| {
            seen = Some(format!("-i {inv} {pb} --ask-pass --check\n"));
            let switches = RunSwitches {
                check: true,
                ask_pass: true,
                ..RunSwitches::default()
            };
            let spawn = pty_spawn(stub.0.join("ansible-playbook"), inv, pb, switches, None);
            assert!(!spawn.broadcast, "a run takes no broadcast");
            registry.open(spawn, 80, 24, "main", move |out| tx.send(out).is_ok())
        })
        .unwrap();
        let code = loop {
            match rx
                .recv_timeout(Duration::from_secs(30))
                .expect("the run ends in time")
            {
                Output::Exit(code) => break code,
                Output::Data(_) | Output::Replayed => {}
            }
        };

        assert_eq!(code, Some(0));
        let args = fs::read_to_string(stub.0.join("args")).unwrap_or_default();
        assert_eq!(
            Some(args),
            seen,
            "the stub did not run on both files with --ask-pass --check"
        );
        assert!(!dir.0.exists(), "{:?} left after the run ended", dir.0);
    }

    #[test]
    fn launch_ansible_removes_both_files_when_the_start_fails() {
        let dir = run_dir();
        let inventory = generate_inventory(&dir.0, &one_target()).unwrap();
        let playbook = write_playbook_temp(&dir.0, "failed_start.yml", "- hosts: all\n").unwrap();

        #[cfg(unix)]
        let canonical = |path: &str| {
            fs::canonicalize(path)
                .unwrap()
                .to_string_lossy()
                .into_owned()
        };
        #[cfg(unix)]
        let expected = (canonical(&inventory), canonical(&playbook));
        #[cfg(not(unix))]
        let expected = (inventory.clone(), playbook.clone());
        let mut seen = None;
        let result: Result<(), _> = launch_ansible_with(&inventory, &playbook, |inv, pb| {
            seen = Some((inv.to_string(), pb.to_string()));
            Err(AppError::Connection("Kein Terminal gefunden".to_string()))
        });

        assert!(matches!(result, Err(AppError::Connection(_))), "{result:?}");
        assert_eq!(seen, Some((expected.0, expected.1)));
        assert!(!dir.0.exists(), "{:?} left after a failed start", dir.0);
    }

    #[cfg(unix)]
    #[test]
    fn launch_ansible_hands_the_start_the_files_under_the_checked_directory() {
        // The run script removes the directory its files lie in: that must be the one
        // `confined_run_dir` checked, not the spelling the caller used.
        let dir = run_dir();
        let inventory = generate_inventory(&dir.0, &one_target()).unwrap();
        let playbook = write_playbook_temp(&dir.0, "linked.yml", "- hosts: all\n").unwrap();
        let link = scratch("link");
        let linked = link.0.join("run");
        std::os::unix::fs::symlink(&dir.0, &linked).unwrap();
        let through = |path: &str| linked.join(Path::new(path).file_name().unwrap());

        let mut seen = None;
        launch_ansible_with(
            through(&inventory).to_str().unwrap(),
            through(&playbook).to_str().unwrap(),
            |inv, pb| {
                seen = Some((inv.to_string(), pb.to_string()));
                Ok(())
            },
        )
        .unwrap();

        let (inv, pb) = seen.unwrap();
        let expected = fs::canonicalize(&dir.0).unwrap();
        assert_eq!(Path::new(&inv).parent(), Some(expected.as_path()));
        assert_eq!(Path::new(&pb).parent(), Some(expected.as_path()));
    }

    #[test]
    fn launch_ansible_leaves_the_files_to_the_run_when_the_start_succeeds() {
        // The terminal starts asynchronously and reads both files later: removing them on a
        // successful start would break every run.
        let dir = run_dir();
        let inventory = generate_inventory(&dir.0, &one_target()).unwrap();
        let playbook = write_playbook_temp(&dir.0, "started.yml", "- hosts: all\n").unwrap();

        let result = launch_ansible_with(&inventory, &playbook, |_, _| Ok(()));
        let left = (
            Path::new(&inventory).exists(),
            Path::new(&playbook).exists(),
        );

        assert!(result.is_ok(), "{result:?}");
        assert_eq!(left, (true, true), "files gone after a successful start");
    }

    #[test]
    fn launch_ansible_never_removes_a_path_that_fails_the_check() {
        let foreign = Removed(std::env::temp_dir().join(format!(
            "ah-ansible-foreign-playbook-{}.yml",
            std::process::id()
        )));
        fs::write(&foreign.0, b"- hosts: all\n").unwrap();
        let dir = run_dir();
        let inventory = generate_inventory(&dir.0, &one_target()).unwrap();

        let mut started = false;
        let result: Result<(), _> =
            launch_ansible_with(&inventory, foreign.0.to_str().unwrap(), |_, _| {
                started = true;
                Err(AppError::Connection("Kein Terminal gefunden".to_string()))
            });
        let left = (Path::new(&inventory).exists(), foreign.0.exists());

        assert!(matches!(result, Err(AppError::Validation(_))), "{result:?}");
        assert!(!started, "started despite a rejected path");
        assert_eq!(
            left,
            (true, true),
            "a file was removed after a rejected path"
        );
    }

    #[test]
    fn launch_ansible_takes_both_files_only_from_one_run_directory() {
        let (first, second) = (run_dir(), run_dir());
        let inventory = generate_inventory(&first.0, &one_target()).unwrap();
        let playbook = write_playbook_temp(&second.0, "two_dirs.yml", "- hosts: all\n").unwrap();

        let mut started = false;
        let result: Result<(), _> = launch_ansible_with(&inventory, &playbook, |_, _| {
            started = true;
            Err(AppError::Connection("Kein Terminal gefunden".to_string()))
        });
        let left = (
            Path::new(&inventory).exists(),
            Path::new(&playbook).exists(),
        );

        assert!(matches!(result, Err(AppError::Validation(_))), "{result:?}");
        assert!(!started, "started on the files of two run directories");
        assert_eq!(
            left,
            (true, true),
            "a file was removed after a rejected pair"
        );
    }

    #[test]
    fn generate_inventory_rejects_host_and_group_injection() {
        // 4.91: a hostname with a newline or a group name with [/] must be rejected; both stay
        // refused for the JSON inventory as they were for the INI one.
        let dir = run_dir();
        let bad_host = vec![AnsibleTarget {
            hostname: "host\nevil ansible_connection=local".to_string(),
            groups: vec![],
            connection: None,
        }];
        assert!(generate_inventory(&dir.0, &bad_host).is_err());

        let bad_group = vec![AnsibleTarget {
            hostname: "host".to_string(),
            groups: vec!["[evil]".to_string()],
            connection: None,
        }];
        assert!(generate_inventory(&dir.0, &bad_group).is_err());

        // A group name lands in the inventory, which Ansible renders as a Jinja template here.
        for name in ["{{ evil }}", "a{b", "a}b"] {
            let templated_group = vec![AnsibleTarget {
                hostname: "host".to_string(),
                groups: vec![name.to_string()],
                connection: None,
            }];
            assert!(
                generate_inventory(&dir.0, &templated_group).is_err(),
                "{name}"
            );
        }

        // A clean target still passes.
        let ok = vec![AnsibleTarget {
            hostname: "web01.example.com".to_string(),
            groups: vec!["web".to_string()],
            connection: None,
        }];
        assert!(generate_inventory(&dir.0, &ok).is_ok());
    }

    #[test]
    fn generate_inventory_builds_group_sections() {
        let targets = vec![
            AnsibleTarget {
                hostname: "web01".to_string(),
                groups: vec!["web".to_string()],
                connection: None,
            },
            AnsibleTarget {
                hostname: "db01".to_string(),
                groups: vec!["db".to_string()],
                connection: None,
            },
        ];
        let dir = run_dir();
        let path = generate_inventory(&dir.0, &targets).unwrap();
        assert_eq!(Path::new(&path), dir.0.join("inventory.json"));
        let inventory: serde_json::Value =
            serde_json::from_str(&fs::read_to_string(&path).unwrap()).unwrap();
        assert_eq!(
            inventory,
            serde_json::json!({ "all": {
                "hosts": { "web01": {}, "db01": {} },
                "children": {
                    "db": { "hosts": { "db01": {} } },
                    "web": { "hosts": { "web01": {} } }
                }
            } })
        );
    }

    /// An SSH connection to `host` at `port` with the options `ssh` (JSON as the UI sends it).
    /// The inventory as if no ssh config named a jump host, so no test depends on the box's.
    fn generate_inventory(dir: &Path, servers: &[AnsibleTarget]) -> Result<String, AppError> {
        generate_inventory_with(dir, servers, &|_: &[String]| Ok(None))
    }

    fn ssh_connection(host: &str, port: Option<u16>, ssh: serde_json::Value) -> Connection {
        serde_json::from_value(serde_json::json!({
            "id": "c1", "name": "web01 ssh", "kind": "ssh", "host": host, "port": port,
            "username": "ops", "domain": null, "keyPath": "/home/me/.ssh/id ed25519",
            "url": null, "notes": null, "lastUsed": null, "options": { "ssh": ssh }
        }))
        .unwrap()
    }

    fn reached(hostname: &str, groups: &[&str], connection: Connection) -> AnsibleTarget {
        AnsibleTarget {
            hostname: hostname.to_string(),
            groups: groups.iter().map(|g| g.to_string()).collect(),
            connection: Some(connection),
        }
    }

    #[test]
    fn asks_password_only_when_a_target_logs_in_with_a_password() {
        let by = |auth: &str| {
            reached(
                "web01",
                &[],
                ssh_connection("192.0.2.5", None, serde_json::json!({ "authMethod": auth })),
            )
        };
        let no_method = || {
            reached(
                "db01",
                &[],
                ssh_connection("192.0.2.6", None, serde_json::json!({})),
            )
        };
        let hostname_only = || AnsibleTarget {
            hostname: "app01".to_string(),
            groups: vec![],
            connection: None,
        };

        assert!(!asks_password(&[]));
        assert!(!asks_password(&[
            by("key"),
            by("agent"),
            no_method(),
            hostname_only()
        ]));
        assert!(asks_password(&[by("password")]));
        assert!(asks_password(&[
            hostname_only(),
            by("key"),
            no_method(),
            by("password")
        ]));
    }

    #[test]
    fn generate_inventory_sends_ansible_where_the_connection_goes() {
        let targets = vec![
            reached(
                "web01.example",
                &["web", "all"],
                ssh_connection(
                    "127.0.0.1",
                    Some(23001),
                    serde_json::json!({ "jumpHost": "jump@192.0.2.10", "authMethod": "key" }),
                ),
            ),
            reached(
                "v6",
                &[],
                ssh_connection("[2001:db8::5]", None, serde_json::json!({})),
            ),
        ];
        let dir = run_dir();
        let path = generate_inventory(&dir.0, &targets).unwrap();
        let inventory: serde_json::Value =
            serde_json::from_str(&fs::read_to_string(&path).unwrap()).unwrap();
        assert_eq!(
            inventory,
            serde_json::json!({ "all": {
                "hosts": {
                    "web01.example": {
                        "ansible_host": "127.0.0.1",
                        "ansible_port": 23001,
                        "ansible_user": "ops",
                        "ansible_ssh_private_key_file": "/home/me/.ssh/id ed25519",
                        "ansible_ssh_common_args": "'-o' 'ProxyJump=jump@192.0.2.10' '-o' \
                            'PreferredAuthentications=publickey' '-o' 'IdentitiesOnly=yes'"
                    },
                    "v6": {
                        "ansible_host": "2001:db8::5",
                        "ansible_user": "ops",
                        "ansible_ssh_private_key_file": "/home/me/.ssh/id ed25519"
                    }
                },
                "children": { "web": { "hosts": { "web01.example": {} } } }
            } }),
            "the tag all is no child group of all"
        );
    }

    #[test]
    fn with_ask_pass_only_password_targets_are_offered_the_password() {
        let off = "-o PasswordAuthentication=no -o KbdInteractiveAuthentication=no";
        let targets = vec![
            reached(
                "pw",
                &[],
                ssh_connection(
                    "192.0.2.5",
                    None,
                    serde_json::json!({ "authMethod": "password" }),
                ),
            ),
            reached(
                "key",
                &[],
                ssh_connection(
                    "192.0.2.6",
                    None,
                    serde_json::json!({ "authMethod": "key" }),
                ),
            ),
            reached(
                "unset",
                &[],
                ssh_connection("192.0.2.7", None, serde_json::json!({})),
            ),
            AnsibleTarget {
                hostname: "bare".to_string(),
                groups: vec![],
                connection: None,
            },
        ];
        let common_args = |targets: &[AnsibleTarget]| {
            let dir = run_dir();
            let path = generate_inventory(&dir.0, targets).unwrap();
            let inventory: serde_json::Value =
                serde_json::from_str(&fs::read_to_string(&path).unwrap()).unwrap();
            ["pw", "key", "unset", "bare"]
                .iter()
                .filter_map(|host| {
                    inventory["all"]["hosts"]
                        .get(*host)
                        .map(|vars| (*host, vars.clone()))
                })
                .map(|(host, vars)| {
                    (
                        host,
                        vars["ansible_ssh_common_args"].as_str().map(str::to_string),
                    )
                })
                .collect::<Vec<_>>()
        };

        let with_password = common_args(&targets);
        assert_eq!(
            with_password,
            [
                (
                    "pw",
                    Some(
                        "'-o' 'PreferredAuthentications=password,keyboard-interactive'".to_string()
                    )
                ),
                (
                    "key",
                    Some(format!(
                        "'-o' 'PreferredAuthentications=publickey' '-o' 'IdentitiesOnly=yes' {off}"
                    ))
                ),
                ("unset", Some(off.to_string())),
                ("bare", Some(off.to_string())),
            ]
        );

        let without_password = common_args(&targets[1..]);
        assert_eq!(
            without_password,
            [
                (
                    "key",
                    Some(
                        "'-o' 'PreferredAuthentications=publickey' '-o' 'IdentitiesOnly=yes'"
                            .to_string()
                    )
                ),
                ("unset", None),
                ("bare", None),
            ],
            "without --ask-pass the inventory stays as it was"
        );
    }

    /// The words a POSIX shell makes of `command`, as ssh runs a ProxyCommand (`sh -c "exec …"`)
    /// and as Ansible's `shlex` splits `ansible_ssh_common_args`.
    #[cfg(unix)]
    fn shell_words(command: &str) -> Vec<String> {
        let out = std::process::Command::new("sh")
            .args(["-c", &format!("printf '%s\\0' {command}")])
            .output()
            .unwrap();
        assert!(out.status.success(), "sh rejected {command}");
        String::from_utf8(out.stdout)
            .unwrap()
            .split_terminator('\0')
            .map(str::to_string)
            .collect()
    }

    #[cfg(unix)]
    #[test]
    fn proxy_command_refuses_a_password_on_every_leg_of_a_chain() {
        let off = [
            "-o",
            "PasswordAuthentication=no",
            "-o",
            "KbdInteractiveAuthentication=no",
        ];
        // Each leg as ssh's own ProxyJump builds it: the last hop is reached over the ones
        // before it, whose command comes with every % doubled.
        let mut command = proxy_command(&["ops@bastion:2222", "h2", "[2001:db8::1]:2200"]);
        let mut legs = Vec::new();
        loop {
            let words = shell_words(&command);
            assert_eq!(words[0], "ssh");
            assert_eq!(words[1..5], off, "leg {command}");
            let inner = match &words[5..] {
                [o, proxy, ..] if o == "-o" => proxy.strip_prefix("ProxyCommand="),
                _ => None,
            };
            let rest = if inner.is_some() { 7 } else { 5 };
            legs.push(words[rest..].join(" "));
            match inner {
                Some(inner) => {
                    assert!(!inner.replace("%%", "").contains('%'), "{inner}");
                    command = inner.replace("%%", "%");
                }
                None => break,
            }
        }
        assert_eq!(
            legs,
            [
                "-p 2200 -W [%h]:%p 2001:db8::1",
                "-W [%h]:%p h2",
                "-l ops -p 2222 -W [%h]:%p bastion",
            ]
        );
    }

    #[cfg(unix)]
    #[test]
    fn with_ask_pass_the_jump_host_becomes_a_proxy_command_ssh_takes() {
        let targets = vec![
            reached(
                "pw",
                &[],
                ssh_connection(
                    "192.0.2.5",
                    None,
                    serde_json::json!({ "authMethod": "password" }),
                ),
            ),
            reached(
                "jumped",
                &[],
                ssh_connection(
                    "192.0.2.6",
                    Some(2201),
                    serde_json::json!({ "jumpHost": "jump@192.0.2.10,198.51.100.4:2222" }),
                ),
            ),
        ];
        let common_args = |targets: &[AnsibleTarget]| {
            let dir = run_dir();
            let path = generate_inventory(&dir.0, targets).unwrap();
            let inventory: serde_json::Value =
                serde_json::from_str(&fs::read_to_string(&path).unwrap()).unwrap();
            inventory["all"]["hosts"]["jumped"]["ansible_ssh_common_args"]
                .as_str()
                .unwrap()
                .to_string()
        };
        // What the real ssh makes of the switches: its ProxyCommand, and no ProxyJump left.
        let resolved = |args: &str| {
            let out = std::process::Command::new("sh")
                .args([
                    "-c",
                    &format!("exec ssh -G -F /dev/null {args} -p 2201 192.0.2.6"),
                ])
                .output()
                .unwrap();
            assert!(out.status.success(), "ssh -G rejected {args}");
            String::from_utf8(out.stdout)
                .unwrap()
                .lines()
                .filter(|line| line.starts_with("proxycommand ") || line.starts_with("proxyjump "))
                .map(str::to_string)
                .collect::<Vec<_>>()
        };

        let with_password = common_args(&targets);
        assert!(!with_password.contains("ProxyJump"), "{with_password}");
        assert_eq!(
            resolved(&with_password),
            [format!(
                "proxycommand {}",
                proxy_command(&["jump@192.0.2.10", "198.51.100.4:2222"])
            )]
        );

        let without_password = common_args(&targets[1..]);
        assert_eq!(
            resolved(&without_password),
            // ssh -G writes a hop with a port in brackets.
            ["proxyjump jump@192.0.2.10,[198.51.100.4]:2222"],
            "without --ask-pass the jump host stays a ProxyJump"
        );
    }

    #[test]
    fn with_ask_pass_a_jump_host_of_none_stays_none() {
        for none in ["none", "NONE"] {
            let targets = vec![
                reached(
                    "pw",
                    &[],
                    ssh_connection(
                        "192.0.2.5",
                        None,
                        serde_json::json!({ "authMethod": "password" }),
                    ),
                ),
                reached(
                    "direct",
                    &[],
                    ssh_connection("192.0.2.6", None, serde_json::json!({ "jumpHost": none })),
                ),
            ];
            let dir = run_dir();
            let path = generate_inventory(&dir.0, &targets).unwrap();
            let inventory: serde_json::Value =
                serde_json::from_str(&fs::read_to_string(&path).unwrap()).unwrap();
            let args = inventory["all"]["hosts"]["direct"]["ansible_ssh_common_args"]
                .as_str()
                .unwrap();
            assert!(args.contains(&format!("'ProxyJump={none}'")), "{args}");
            assert!(!args.contains("ProxyCommand"), "{args}");
        }
    }

    #[test]
    fn ssh_g_gets_the_host_after_the_end_of_switches() {
        // R-2047: asserted on the argument list, because what ssh answers to a host that looks
        // like a switch differs between OpenSSH versions.
        let args = ["-J", "192.0.2.1", "-V"].map(String::from);
        assert_eq!(
            ssh_g_args(&args),
            Some(vec!["-G", "-J", "192.0.2.1", "--", "-V"])
        );
        assert_eq!(ssh_g_args(&[]), None);
    }

    #[cfg(unix)]
    #[test]
    fn ssh_g_reads_the_host_as_a_host() {
        // R-2047: after `--` a last argument that looks like a switch does not count as one.
        // ssh reads switches behind a host too, so without the `--` this jump host would show.
        // Whether ssh takes the argument or refuses it depends on its version.
        let last = ssh_config_jump(&[
            "192.0.2.5".to_string(),
            "-oProxyJump=198.51.100.7".to_string(),
        ]);
        let jump = last.map(|jump| jump.as_deref().map(normalize_hop));
        assert_ne!(jump, Ok(Some("198.51.100.7".to_string())));
        // A switch in front of the host still counts.
        let switch = ssh_config_jump(&[
            "-oProxyJump=198.51.100.9".to_string(),
            "192.0.2.5".to_string(),
        ]);
        assert_eq!(
            switch.map(|jump| jump.as_deref().map(normalize_hop)),
            Ok(Some("198.51.100.9".to_string()))
        );
    }

    /// A lookup that answers from `config` (`ssh -G` arguments joined by blanks → its proxyjump)
    /// and fails the test on any other question.
    fn config_lookup(config: &'static [(&'static str, Option<&'static str>)]) -> Box<JumpLookup> {
        Box::new(move |args: &[String]| {
            let asked = args.join(" ");
            let (_, jump) = config
                .iter()
                .find(|(known, _)| *known == asked)
                .unwrap_or_else(|| panic!("unexpected ssh -G {asked}"));
            Ok(jump.map(str::to_string))
        })
    }

    fn password_target() -> AnsibleTarget {
        reached(
            "pw",
            &[],
            ssh_connection(
                "192.0.2.5",
                None,
                serde_json::json!({ "authMethod": "password" }),
            ),
        )
    }

    fn common_args_with(targets: &[AnsibleTarget], lookup: &JumpLookup, host: &str) -> String {
        let dir = run_dir();
        let path = generate_inventory_with(&dir.0, targets, lookup).unwrap();
        let inventory: serde_json::Value =
            serde_json::from_str(&fs::read_to_string(&path).unwrap()).unwrap();
        inventory["all"]["hosts"][host]["ansible_ssh_common_args"]
            .as_str()
            .unwrap_or_default()
            .to_string()
    }

    #[test]
    fn with_ask_pass_a_jump_host_from_the_ssh_config_becomes_a_proxy_command() {
        let lookup = config_lookup(&[
            ("-l ops 192.0.2.5", None),
            (
                "-l ops -p 2201 192.0.2.6",
                Some("jump@192.0.2.10,[198.51.100.4]:2222"),
            ),
            ("-l jump 192.0.2.10", None),
        ]);
        let targets = vec![
            password_target(),
            reached(
                "configured",
                &[],
                ssh_connection("192.0.2.6", Some(2201), serde_json::json!({})),
            ),
        ];
        let args = common_args_with(&targets, &lookup, "configured");
        assert!(
            args.starts_with(&format!(
                "'-o' {}",
                shell_escape(&format!(
                    "ProxyCommand={}",
                    proxy_command(&["jump@192.0.2.10", "198.51.100.4:2222"])
                ))
            )),
            "{args}"
        );
        assert!(!args.contains("ProxyJump"), "{args}");
    }

    #[test]
    fn with_ask_pass_a_jump_host_of_the_first_hop_goes_in_front() {
        // The connection's own jump host and the ssh config's: either way the config's ProxyJump
        // of the first hop leads, until a hop has none.
        let lookup = config_lookup(&[
            ("-l ops 192.0.2.5", None),
            ("-l ops 192.0.2.6", Some("bastion")),
            ("bastion", Some("ops@hop0:2200")),
            ("-l ops -p 2200 hop0", None),
        ]);
        let from_config = reached(
            "configured",
            &[],
            ssh_connection("192.0.2.6", None, serde_json::json!({})),
        );
        let own = reached(
            "own",
            &[],
            ssh_connection(
                "192.0.2.7",
                None,
                serde_json::json!({ "jumpHost": "bastion" }),
            ),
        );
        let expected = format!(
            "'-o' {}",
            shell_escape(&format!(
                "ProxyCommand={}",
                proxy_command(&["ops@hop0:2200", "bastion"])
            ))
        );
        for (target, host) in [(from_config, "configured"), (own, "own")] {
            let args = common_args_with(&[password_target(), target], &lookup, host);
            assert!(args.starts_with(&expected), "{host}: {args}");
        }
    }

    #[test]
    fn without_a_jump_host_or_with_none_nothing_changes() {
        let lookup = config_lookup(&[("-l ops 192.0.2.5", None), ("-l ops 192.0.2.6", None)]);
        let direct = reached(
            "direct",
            &[],
            ssh_connection("192.0.2.6", None, serde_json::json!({})),
        );
        // `none` asks ssh nothing: on the command line it turns the config's jump host off too.
        let none = reached(
            "none",
            &[],
            ssh_connection("192.0.2.7", None, serde_json::json!({ "jumpHost": "None" })),
        );
        let targets = [password_target(), direct, none];
        let direct_args = common_args_with(&targets, &lookup, "direct");
        assert!(!direct_args.contains("Proxy"), "{direct_args}");
        let none_args = common_args_with(&targets, &lookup, "none");
        assert!(none_args.contains("'ProxyJump=None'"), "{none_args}");
        assert!(!none_args.contains("ProxyCommand"), "{none_args}");

        // Without --ask-pass ssh -G is not asked at all.
        let jumped = reached(
            "jumped",
            &[],
            ssh_connection(
                "192.0.2.8",
                None,
                serde_json::json!({ "jumpHost": "bastion" }),
            ),
        );
        let args = common_args_with(&[jumped], &config_lookup(&[]), "jumped");
        assert!(args.contains("'ProxyJump=bastion'"), "{args}");
    }

    #[test]
    fn a_jump_chain_ssh_cannot_be_trusted_with_stops_the_run() {
        let target = |host: &str| {
            reached(
                "configured",
                &[],
                ssh_connection(host, None, serde_json::json!({})),
            )
        };
        let failing: Box<JumpLookup> = Box::new(|args: &[String]| {
            if args.join(" ") == "-l ops 192.0.2.5" {
                Ok(None)
            } else {
                Err("ssh -G failed (exit status: 255)".to_string())
            }
        });
        let looping = config_lookup(&[
            ("-l ops 192.0.2.5", None),
            ("-l ops 192.0.2.6", Some("a")),
            ("a", Some("b")),
            ("b", Some("a")),
        ]);
        let early_v6 = config_lookup(&[
            ("-l ops 192.0.2.5", None),
            ("-l ops 192.0.2.6", Some("[2001:db8::1]:22,bastion")),
            ("-p 22 2001:db8::1", None),
        ]);
        let odd = config_lookup(&[
            ("-l ops 192.0.2.5", None),
            ("-l ops 192.0.2.6", Some("evil;id")),
            ("evil;id", None),
        ]);
        for (lookup, why) in [
            (&failing, "ssh -G failed"),
            (&looping, "more than 8 jump hosts"),
            (&early_v6, "are not supported"),
            (&odd, "are not supported"),
        ] {
            let dir = run_dir();
            let err = generate_inventory_with(
                &dir.0,
                &[password_target(), target("192.0.2.6")],
                lookup.as_ref(),
            )
            .unwrap_err();
            let AppError::Validation(message) = err else {
                panic!("{why}: not a validation error")
            };
            assert!(
                message.starts_with("Cannot work out the jump hosts of configured: ")
                    && message.contains(why),
                "{message}"
            );
        }
    }

    #[cfg(unix)]
    #[test]
    fn the_real_ssh_g_hands_over_the_jump_hosts_of_its_config() {
        let dir = run_dir();
        let config = dir.0.join("ssh_config");
        fs::write(
            &config,
            "Host 192.0.2.6\n  ProxyJump bastion,jump@198.51.100.4:2222\n\
             Host bastion\n  ProxyJump ops@hop0:2200\n",
        )
        .unwrap();
        let config = config.to_string_lossy().to_string();
        let lookup = move |args: &[String]| {
            let mut with_config = vec!["-F".to_string(), config.clone()];
            with_config.extend_from_slice(args);
            ssh_config_jump(&with_config)
        };
        let target = reached(
            "configured",
            &[],
            ssh_connection("192.0.2.6", None, serde_json::json!({})),
        );
        assert_eq!(
            jump_chain(&target, &lookup).unwrap().as_deref(),
            Some("ops@hop0:2200,bastion,jump@198.51.100.4:2222")
        );
        let direct = reached(
            "direct",
            &[],
            ssh_connection("192.0.2.9", None, serde_json::json!({})),
        );
        assert_eq!(jump_chain(&direct, &lookup).unwrap(), None);
    }

    #[test]
    fn generate_inventory_rejects_what_verbinden_would_not_open() {
        let dir = run_dir();
        let mut rdp = ssh_connection("192.0.2.7", None, serde_json::json!({}));
        rdp.kind = ConnectionKind::Rdp;
        let mut no_host = ssh_connection("192.0.2.7", None, serde_json::json!({}));
        no_host.host = Some("  ".to_string());
        let mut bad_user = ssh_connection("192.0.2.7", None, serde_json::json!({}));
        bad_user.username = Some("ops\nevil".to_string());
        let bad_option = ssh_connection(
            "192.0.2.7",
            None,
            serde_json::json!({ "jumpHost": "-oProxyCommand=evil" }),
        );
        let mut jinja_user = ssh_connection("192.0.2.7", None, serde_json::json!({}));
        jinja_user.username = Some("{{ lookup('pipe','id') }}".to_string());
        let mut jinja_key = ssh_connection("192.0.2.7", None, serde_json::json!({}));
        jinja_key.key_path = Some("/k/{% if 1 %}x{% endif %}".to_string());
        let mut brace_key = ssh_connection("192.0.2.7", None, serde_json::json!({}));
        brace_key.key_path = Some("/k/}".to_string());
        // The inventory takes the brackets off (R-2047).
        let bracketed = ssh_connection("[-oProxyCommand=evil]", None, serde_json::json!({}));
        for connection in [
            rdp, no_host, bad_user, bad_option, jinja_user, jinja_key, brace_key, bracketed,
        ] {
            let targets = vec![reached("web01", &[], connection)];
            assert!(
                check_targets(&targets).is_err(),
                "{:?}",
                targets[0].connection
            );
            assert!(generate_inventory(&dir.0, &targets).is_err());
        }
        assert!(
            fs::read_dir(&dir.0).unwrap().next().is_none(),
            "nothing was written"
        );
    }

    #[test]
    fn generate_inventory_rejects_one_name_reached_two_ways() {
        let dir = run_dir();
        let one = ssh_connection("192.0.2.7", None, serde_json::json!({}));
        let other = ssh_connection("192.0.2.8", None, serde_json::json!({}));
        let same = vec![
            reached("web01", &["a"], one.clone()),
            reached("web01", &["b"], one.clone()),
        ];
        assert!(generate_inventory(&dir.0, &same).is_ok());
        let fresh = run_dir();
        let split = vec![reached("web01", &[], one), reached("web01", &[], other)];
        assert!(generate_inventory(&fresh.0, &split).is_err());
    }

    #[test]
    fn write_playbook_temp_sanitizes_traversal() {
        // Path separators and .. in the filename must be neutralized so the written playbook stays
        // in its run directory (an unconfined path is RCE via ansible-playbook).
        let dir = run_dir();
        let path = write_playbook_temp(&dir.0, "../../etc/passwd", "- hosts: all\n").unwrap();
        assert_eq!(
            Path::new(&path).parent(),
            Some(dir.0.as_path()),
            "traversal filename escaped its directory: {path}"
        );
        assert!(
            confined_run_dir(&path).is_some(),
            "traversal filename escaped temp: {path}"
        );
        assert!(!path.contains(".."), "'..' not sanitized: {path}");
    }

    #[test]
    fn write_playbook_temp_keeps_only_letters_digits_dot_underscore_and_dash() {
        // On Windows the path goes as an argument to Windows Terminal, which reads `;` as the end
        // of a subcommand, and to `cmd`.
        let dir = run_dir();
        for (name, written) in [
            ("a;b&c%d^e|f.yml", "playbook_a_b_c_d_e_f.yml"),
            ("x y.yml", "playbook_x_y.yml"),
            ("ü.yml", "playbook__.yml"),
            ("Deploy-web_v1.2.yml", "playbook_Deploy-web_v1.2.yml"),
        ] {
            let path = write_playbook_temp(&dir.0, name, "- hosts: all\n").unwrap();
            assert_eq!(Path::new(&path), dir.0.join(written), "{name:?}");
        }
    }

    #[test]
    fn two_runs_of_one_playbook_get_a_directory_each() {
        // Two workspace processes (or two runs in one) write the same playbook name: the second
        // write must not replace the file a terminal of the first is about to run.
        let (first_dir, second_dir) = (run_dir(), run_dir());
        let first =
            write_playbook_temp(&first_dir.0, "per_process_site.yml", "- hosts: first\n").unwrap();
        let second =
            write_playbook_temp(&second_dir.0, "per_process_site.yml", "- hosts: second\n")
                .unwrap();

        assert_ne!(first_dir.0, second_dir.0, "two runs, one directory");
        let name = first_dir.0.file_name().unwrap().to_string_lossy();
        assert!(
            name.starts_with(&format!("adminhelper_ansible_{}_", std::process::id())),
            "no pid in {name}"
        );
        assert_eq!(fs::read_to_string(&first).unwrap(), "- hosts: first\n");
        assert_eq!(fs::read_to_string(&second).unwrap(), "- hosts: second\n");
        assert!(
            first.ends_with("playbook_per_process_site.yml"),
            "the name stays last: {first}"
        );
    }

    #[test]
    fn confines_ansible_paths_to_files_of_a_run_directory() {
        let dir = run_dir();
        let pid = std::process::id();

        // A file of a run directory: accepted, with that directory.
        let ours = dir.0.join("site.yml");
        fs::write(&ours, b"- hosts: all\n").unwrap();
        assert_eq!(
            confined_run_dir(ours.to_str().unwrap()),
            Some(fs::canonicalize(&dir.0).unwrap())
        );

        // A file with our prefix directly in the temp dir: rejected, also when reached through a
        // run directory.
        let loose =
            Removed(std::env::temp_dir().join(format!("adminhelper_ansible_loose_{pid}.yml")));
        fs::write(&loose.0, b"- hosts: all\n").unwrap();
        assert_eq!(confined_run_dir(loose.0.to_str().unwrap()), None);
        let escape = dir
            .0
            .join(format!("../adminhelper_ansible_loose_{pid}.yml"));
        assert_eq!(confined_run_dir(escape.to_str().unwrap()), None);

        // A file in a directory without our prefix, or one level down in a run directory:
        // rejected.
        let foreign = scratch("foreign-dir");
        let foreign_file = foreign.0.join("site.yml");
        fs::write(&foreign_file, b"- hosts: all\n").unwrap();
        assert_eq!(confined_run_dir(foreign_file.to_str().unwrap()), None);
        let nested = dir.0.join("group_vars");
        fs::create_dir(&nested).unwrap();
        fs::write(nested.join("all.yml"), b"x: 1\n").unwrap();
        assert_eq!(
            confined_run_dir(nested.join("all.yml").to_str().unwrap()),
            None
        );

        // A non-existent path: rejected (cannot be canonicalized).
        assert_eq!(
            confined_run_dir(dir.0.join("does_not_exist.yml").to_str().unwrap()),
            None
        );

        // A run directory that others may read: rejected.
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            let open = run_dir();
            let file = open.0.join("site.yml");
            fs::write(&file, b"- hosts: all\n").unwrap();
            fs::set_permissions(&open.0, fs::Permissions::from_mode(0o755)).unwrap();
            assert_eq!(confined_run_dir(file.to_str().unwrap()), None);
        }
    }

    #[test]
    fn create_temp_file_is_exclusive_and_hardened() {
        let dir = run_dir();
        let path = dir.0.join("create_test");

        let f = create_temp_file(&path).unwrap();
        drop(f);
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            let mode = fs::metadata(&path).unwrap().permissions().mode();
            assert_eq!(mode & 0o777, 0o600, "ansible temp file must be 0600");
        }
        // A second call over a file already there still succeeds (remove-first).
        assert!(create_temp_file(&path).is_ok());
    }

    #[cfg(unix)]
    #[test]
    fn create_temp_file_does_not_write_through_a_pre_planted_symlink() {
        let dir = run_dir();
        let victim = dir.0.join("victim");
        let link = dir.0.join("symlink");
        fs::write(&victim, b"important").unwrap();
        std::os::unix::fs::symlink(&victim, &link).unwrap();

        let f = create_temp_file(&link).unwrap();
        drop(f);
        // The symlink was unlinked (remove-first) and a fresh regular file created —
        // the victim it pointed at is untouched, not truncated through the link.
        assert_eq!(
            fs::read(&victim).unwrap(),
            b"important",
            "victim must be untouched"
        );
        assert!(
            !fs::symlink_metadata(&link)
                .unwrap()
                .file_type()
                .is_symlink(),
            "link must now be a fresh regular file, not a symlink"
        );
    }

    // ── R-1928: an agent of its own per run ──

    fn key_target(key: Option<&str>) -> AnsibleTarget {
        let mut connection = ssh_connection("192.0.2.7", None, serde_json::json!({}));
        connection.key_path = key.map(str::to_string);
        reached("k", &[], connection)
    }

    #[test]
    fn run_agent_loads_the_keys_of_the_run_once_and_skips_password_only_runs() {
        if cfg!(windows) {
            assert_eq!(run_agent(&[key_target(Some("/k/a"))]), None);
            return;
        }
        assert_eq!(run_agent(&[password_target()]), None);
        assert_eq!(run_agent(&[]), None);
        assert_eq!(
            run_agent(&[
                key_target(Some("/k/a")),
                key_target(Some(" /k/a ")),
                key_target(Some("~/.ssh/b")),
                password_target(),
            ]),
            Some(RunAgent {
                keys: vec!["/k/a".to_string(), "~/.ssh/b".to_string()],
                defaults: false,
            })
        );
        // A key login without a key file, or a target without a connection: ssh's own keys.
        for target in [
            key_target(None),
            key_target(Some("  ")),
            one_target().remove(0),
        ] {
            assert_eq!(
                run_agent(&[target, key_target(Some("/k/a"))]),
                Some(RunAgent {
                    keys: vec!["/k/a".to_string()],
                    defaults: true,
                })
            );
        }
    }

    /// A key without a passphrase in a new scratch directory, and its fingerprint.
    #[cfg(unix)]
    fn test_key() -> (Removed, String, String) {
        let dir = scratch("key");
        let key = dir.0.join("id_test");
        let made = std::process::Command::new("ssh-keygen")
            .args(["-q", "-t", "ed25519", "-N", "", "-C", "ah-test", "-f"])
            .arg(&key)
            .status()
            .expect("ssh-keygen runs");
        assert!(made.success());
        let listed = std::process::Command::new("ssh-keygen")
            .arg("-lf")
            .arg(key.with_extension("pub"))
            .output()
            .unwrap();
        let fingerprint = String::from_utf8_lossy(&listed.stdout)
            .split_whitespace()
            .nth(1)
            .unwrap()
            .to_string();
        let key = key.to_str().unwrap().to_string();
        (dir, key, fingerprint)
    }

    /// What the stub `ansible-playbook` records of the agent it runs under: socket, pid and the
    /// keys `ssh-add -l` lists, each in a file of `dir`.
    #[cfg(unix)]
    fn agent_recorder(dir: &Path) -> String {
        let at = |name: &str| shell_escape(dir.join(name).to_str().unwrap());
        format!(
            "printf '%s\\n' \"${{SSH_AUTH_SOCK-}}\" > {sock}; \
             printf '%s\\n' \"${{SSH_AGENT_PID-}}\" > {pid}; ssh-add -l > {keys} 2>&1",
            sock = at("sock"),
            pid = at("pid"),
            keys = at("keys"),
        )
    }

    #[cfg(unix)]
    fn alive(pid: &str) -> bool {
        std::process::Command::new("kill")
            .args(["-0", pid])
            .stderr(std::process::Stdio::null())
            .status()
            .unwrap()
            .success()
    }

    /// The agent recorded in `stub`: it served the run from a socket in `run_dir` with `fingerprint`
    /// loaded, and is gone with the run.
    #[cfg(unix)]
    fn assert_run_agent(stub: &Path, run_dir: &Path, fingerprint: &str) {
        let read = |name: &str| fs::read_to_string(stub.join(name)).unwrap_or_default();
        let sock = read("sock");
        assert_eq!(
            sock.trim(),
            run_dir.join("agent.sock").to_str().unwrap(),
            "the run's agent listens in its run directory"
        );
        assert!(read("keys").contains(fingerprint), "keys: {}", read("keys"));
        let pid = read("pid");
        let pid = pid.trim();
        assert!(!pid.is_empty(), "no agent pid");
        // The agent ends with the run; give the kill its moment, at most 30 s.
        let deadline = std::time::Instant::now() + std::time::Duration::from_secs(30);
        while alive(pid) && std::time::Instant::now() < deadline {
            std::thread::sleep(std::time::Duration::from_millis(50));
        }
        assert!(!alive(pid), "agent {pid} outlived the run");
        assert!(!run_dir.exists(), "{run_dir:?} left after the run");
    }

    #[cfg(unix)]
    #[test]
    fn linux_run_script_runs_ansible_under_an_agent_of_its_own_and_ends_it() {
        let (_key_dir, key, fingerprint) = test_key();
        let stub = scratch("agent-native");
        let recorder = agent_recorder(&stub.0);
        let stub = {
            let made = stub_ansible_playbook("agent-native-pb", &recorder, "exit 0");
            // The recorder writes into the first scratch dir; keep both alive.
            (stub, made)
        };
        let dir = run_dir();
        let inventory = generate_inventory(&dir.0, &one_target()).unwrap();
        let playbook = write_playbook_temp(&dir.0, "agent.yml", "- hosts: all\n").unwrap();
        let agent = RunAgent {
            keys: vec![key],
            defaults: false,
        };

        let status = run_script_command_with(
            &stub.1 .0,
            &inventory,
            &playbook,
            RunSwitches::default(),
            Some(&agent),
        )
        .env_remove("SSH_AUTH_SOCK")
        .status()
        .unwrap();

        // The closing `read` meets EOF, so bash ends 1 whatever the run did; the stub tells.
        let _ = status;
        assert!(
            stub.1 .0.join("args").exists(),
            "ansible-playbook did not run"
        );
        assert_run_agent(&stub.0 .0, &dir.0, &fingerprint);
    }

    #[cfg(unix)]
    #[test]
    fn linux_run_script_never_ends_the_agent_it_inherited() {
        // The run's agent is its own; SSH_AGENT_PID of the session (here a stand-in process)
        // stays alive.
        let (_key_dir, key, _) = test_key();
        let stub = stub_ansible_playbook("agent-inherited", "", "exit 0");
        let mut inherited = std::process::Command::new("sleep")
            .arg("60")
            .spawn()
            .unwrap();
        let dir = run_dir();
        let inventory = generate_inventory(&dir.0, &one_target()).unwrap();
        let playbook = write_playbook_temp(&dir.0, "inherited.yml", "- hosts: all\n").unwrap();
        let agent = RunAgent {
            keys: vec![key],
            defaults: false,
        };

        run_script_command_with(
            &stub.0,
            &inventory,
            &playbook,
            RunSwitches::default(),
            Some(&agent),
        )
        .env("SSH_AGENT_PID", inherited.id().to_string())
        .status()
        .unwrap();
        let still_running = inherited.try_wait().unwrap().is_none();
        let _ = inherited.kill();
        let _ = inherited.wait();

        assert!(stub.0.join("args").exists(), "ansible-playbook did not run");
        assert!(still_running, "the run ended the agent it inherited");
        assert!(!dir.0.exists(), "{:?} left after the run", dir.0);
    }

    #[cfg(unix)]
    #[test]
    fn a_run_without_a_loaded_key_goes_back_to_the_agent_it_inherited() {
        // ssh-add loads nothing (no such key file): the run keeps the session's agent, as before.
        let record = scratch("agent-fallback");
        let stub = stub_ansible_playbook("agent-fallback-pb", &agent_recorder(&record.0), "exit 0");
        let dir = run_dir();
        let inventory = generate_inventory(&dir.0, &one_target()).unwrap();
        let playbook = write_playbook_temp(&dir.0, "fallback.yml", "- hosts: all\n").unwrap();
        let missing = record.0.join("no-such-key");
        let agent = RunAgent {
            keys: vec![missing.to_str().unwrap().to_string()],
            defaults: false,
        };

        for outer in ["/run/user/0/outer-agent.sock", ""] {
            let _ = fs::remove_file(record.0.join("sock"));
            let mut command = run_script_command_with(
                &stub.0,
                &inventory,
                &playbook,
                RunSwitches::default(),
                Some(&agent),
            );
            if outer.is_empty() {
                command.env_remove("SSH_AUTH_SOCK");
            } else {
                command.env("SSH_AUTH_SOCK", outer);
            }
            // The first run removes the run directory; the second needs its files again.
            if !dir.0.exists() {
                fs::create_dir(&dir.0).unwrap();
                generate_inventory(&dir.0, &one_target()).unwrap();
                write_playbook_temp(&dir.0, "fallback.yml", "- hosts: all\n").unwrap();
            }
            command.status().unwrap();
            let sock = fs::read_to_string(record.0.join("sock")).unwrap_or_default();
            assert_eq!(sock.trim(), outer, "SSH_AUTH_SOCK of the run");
        }
    }

    #[cfg(unix)]
    #[test]
    fn under_agent_passes_keys_after_double_dash_and_skips_a_socket_too_long() {
        let agent = RunAgent {
            keys: vec!["-KS/lib.so".to_string(), "~/.ssh/id".to_string()],
            defaults: true,
        };
        let args =
            super::under_agent("/tmp/r", &agent, vec!["ansible-playbook".to_string()]).unwrap();
        assert_eq!(args[..5], ["-a", "/tmp/r/agent.sock", "sh", "-c", &args[4]]);
        assert!(
            args[4].starts_with("ssh-add -- '-KS/lib.so' \"$HOME\"/'.ssh/id'; ssh-add; "),
            "{}",
            args[4]
        );
        assert_eq!(args[5..], ["sh", "ansible-playbook"]);
        let long = format!("/tmp/{}", "d".repeat(100));
        assert_eq!(super::under_agent(&long, &agent, Vec::new()), None);
    }

    #[cfg(unix)]
    #[test]
    fn a_pty_run_runs_ansible_under_an_agent_of_its_own_and_ends_it() {
        use crate::pty::{Output, PtyRegistry};
        use std::sync::mpsc;
        use std::time::Duration;

        let (_key_dir, key, fingerprint) = test_key();
        let record = scratch("agent-pty");
        let stub = stub_ansible_playbook("agent-pty-pb", &agent_recorder(&record.0), "exit 0");
        let dir = run_dir();
        let inventory = generate_inventory(&dir.0, &one_target()).unwrap();
        let playbook = write_playbook_temp(&dir.0, "agent_tab.yml", "- hosts: all\n").unwrap();
        let registry = PtyRegistry::default();
        let (tx, rx) = mpsc::channel();
        let agent = RunAgent {
            keys: vec![key],
            defaults: false,
        };

        launch_ansible_with(&inventory, &playbook, |inv, pb| {
            let spawn = pty_spawn(
                stub.0.join("ansible-playbook"),
                inv,
                pb,
                RunSwitches::default(),
                Some(&agent),
            );
            registry.open(spawn, 80, 24, "main", move |out| tx.send(out).is_ok())
        })
        .unwrap();
        let code = loop {
            match rx
                .recv_timeout(Duration::from_secs(30))
                .expect("the run ends in time")
            {
                Output::Exit(code) => break code,
                Output::Data(_) | Output::Replayed => {}
            }
        };

        assert_eq!(code, Some(0));
        assert!(stub.0.join("args").exists(), "ansible-playbook did not run");
        assert_run_agent(&record.0, &dir.0, &fingerprint);
    }

    #[cfg(unix)]
    #[test]
    fn closing_the_tab_of_a_run_under_an_agent_ends_ansible_and_the_agent() {
        use crate::pty::{Output, PtyRegistry};
        use std::sync::mpsc;
        use std::time::{Duration, Instant};

        let (_key_dir, key, _) = test_key();
        let record = scratch("agent-close");
        let finished = shell_escape(record.0.join("finished").to_str().unwrap());
        let stub = stub_ansible_playbook(
            "agent-close-pb",
            &agent_recorder(&record.0),
            &format!("sleep 20; touch {finished}"),
        );
        let dir = run_dir();
        let inventory = generate_inventory(&dir.0, &one_target()).unwrap();
        let playbook = write_playbook_temp(&dir.0, "closed.yml", "- hosts: all\n").unwrap();
        let registry = PtyRegistry::default();
        let (tx, rx) = mpsc::channel();
        let agent = RunAgent {
            keys: vec![key],
            defaults: false,
        };

        let id = launch_ansible_with(&inventory, &playbook, |inv, pb| {
            let spawn = pty_spawn(
                stub.0.join("ansible-playbook"),
                inv,
                pb,
                RunSwitches::default(),
                Some(&agent),
            );
            registry.open(spawn, 80, 24, "main", move |out| tx.send(out).is_ok())
        })
        .unwrap();
        let deadline = Instant::now() + Duration::from_secs(30);
        while !stub.0.join("args").exists() && Instant::now() < deadline {
            std::thread::sleep(Duration::from_millis(50));
        }
        assert!(stub.0.join("args").exists(), "the run did not start");
        registry.close(id);
        loop {
            match rx
                .recv_timeout(Duration::from_secs(30))
                .expect("the closed run ends in time")
            {
                Output::Exit(_) => break,
                Output::Data(_) | Output::Replayed => {}
            }
        }

        assert!(
            !record.0.join("finished").exists(),
            "ansible-playbook ran on after its tab closed"
        );
        let pid = fs::read_to_string(record.0.join("pid")).unwrap_or_default();
        let pid = pid.trim();
        let deadline = Instant::now() + Duration::from_secs(30);
        while alive(pid) && Instant::now() < deadline {
            std::thread::sleep(Duration::from_millis(50));
        }
        assert!(
            !pid.is_empty() && !alive(pid),
            "agent {pid} outlived the closed run"
        );
    }

    #[cfg(unix)]
    #[test]
    fn a_linux_run_without_ssh_agent_runs_ansible_as_before() {
        // PATH holds the stub and what the script needs besides it, but no ssh-agent: the run
        // starts ansible-playbook directly, with the agent it inherited.
        use std::os::unix::fs::symlink;
        let (_key_dir, key, _) = test_key();
        let record = scratch("no-agent");
        let stub = stub_ansible_playbook("no-agent-pb", &agent_recorder(&record.0), "exit 0");
        let tools = scratch("no-agent-tools");
        for tool in ["rm", "mv"] {
            symlink(crate::terminal::which(tool).unwrap(), tools.0.join(tool)).unwrap();
        }
        let bash = crate::terminal::which("bash").unwrap();
        let dir = run_dir();
        let inventory = generate_inventory(&dir.0, &one_target()).unwrap();
        let playbook = write_playbook_temp(&dir.0, "no_agent.yml", "- hosts: all\n").unwrap();
        let agent = RunAgent {
            keys: vec![key],
            defaults: false,
        };

        let path = std::env::join_paths([&stub.0, &tools.0]).unwrap();
        let status = std::process::Command::new(bash)
            .arg("-c")
            .arg(super::linux_run_script(
                &inventory,
                &playbook,
                RunSwitches::default(),
                Some(&agent),
            ))
            .env("PATH", path)
            .env("SSH_AUTH_SOCK", "/run/user/0/outer-agent.sock")
            .stdin(std::process::Stdio::null())
            .stdout(std::process::Stdio::null())
            .stderr(std::process::Stdio::null())
            .status()
            .unwrap();
        let _ = status;

        assert!(stub.0.join("args").exists(), "ansible-playbook did not run");
        let sock = fs::read_to_string(record.0.join("sock")).unwrap();
        assert_eq!(sock.trim(), "/run/user/0/outer-agent.sock");
        assert!(!dir.0.exists(), "{:?} left after the run", dir.0);
    }

    #[test]
    fn a_pty_run_without_ssh_agent_starts_ansible_itself() {
        let agent = RunAgent {
            keys: vec!["/k/id".to_string()],
            defaults: false,
        };
        let program = PathBuf::from("/usr/bin/ansible-playbook");
        let spawn = pty_spawn_with(
            program.clone(),
            "/r/inventory.json",
            "/r/site.yml",
            RunSwitches::default(),
            Some(&agent),
            None,
        );
        assert_eq!(spawn.program, program);
        assert_eq!(
            spawn.args,
            playbook_args("/r/inventory.json", "/r/site.yml", RunSwitches::default())
        );
        assert!(spawn.env.iter().all(|(key, _)| key != "AH_OUTER_SOCK"));

        let with = pty_spawn_with(
            program,
            "/r/inventory.json",
            "/r/site.yml",
            RunSwitches::default(),
            Some(&agent),
            Some(PathBuf::from("/usr/bin/ssh-agent")),
        );
        assert_eq!(with.program, PathBuf::from("/usr/bin/ssh-agent"));
        assert!(with.env.iter().any(|(key, _)| key == "AH_OUTER_SOCK"));
    }

    /// The pid of a process that has ended.
    fn ended_pid() -> u32 {
        #[cfg(unix)]
        let mut child = std::process::Command::new("true").spawn().unwrap();
        #[cfg(windows)]
        let mut child = std::process::Command::new("cmd")
            .args(["/C", "exit"])
            .spawn()
            .unwrap();
        let pid = child.id();
        child.wait().unwrap();
        pid
    }

    #[test]
    fn the_sweep_removes_only_run_dirs_of_processes_that_are_gone() {
        let base = Removed(std::env::temp_dir().join(format!(
            "ah-ansible-sweep-{}-{}",
            std::process::id(),
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        )));
        fs::create_dir_all(&base.0).unwrap();
        let gone = ended_pid();
        let own = create_run_dir(&base.0).unwrap();
        fs::write(own.join("inventory.yml"), "of a running run").unwrap();
        let left = create_run_dir(&base.0).unwrap();
        let dead = base.0.join(format!("adminhelper_ansible_{gone}_0_1"));
        fs::rename(&left, &dead).unwrap();
        fs::write(dead.join("inventory.yml"), "of a run left behind").unwrap();
        // The run in an external terminal may outlive the app that started it.
        let young = create_run_dir(&base.0).unwrap();
        let recent = young.file_name().unwrap().to_str().unwrap().replacen(
            &format!("_{}_", std::process::id()),
            &format!("_{gone}_"),
            1,
        );
        let recent = base.0.join(recent);
        fs::rename(&young, &recent).unwrap();
        // Not a run directory, though the pid is gone.
        let other = base.0.join(format!("something_{gone}_0_1"));
        fs::create_dir(&other).unwrap();
        let file = base.0.join(format!("adminhelper_ansible_{gone}_0_2"));
        fs::write(&file, "").unwrap();
        #[cfg(unix)]
        let (open, link) = {
            use std::os::unix::fs::PermissionsExt;
            // Not as a run makes it: group and others may read.
            let open = base.0.join(format!("adminhelper_ansible_{gone}_0_3"));
            fs::create_dir(&open).unwrap();
            fs::set_permissions(&open, fs::Permissions::from_mode(0o755)).unwrap();
            let target = base.0.join("target");
            fs::create_dir(&target).unwrap();
            let link = base.0.join(format!("adminhelper_ansible_{gone}_0_4"));
            std::os::unix::fs::symlink(&target, &link).unwrap();
            (open, link)
        };
        // A process of another user that runs: pid 1 runs as long as the system does.
        #[cfg(unix)]
        let running = {
            let running = create_run_dir(&base.0).unwrap();
            let named = base.0.join("adminhelper_ansible_1_0_5");
            fs::rename(&running, &named).unwrap();
            named
        };

        sweep_left_behind_run_dirs(&base.0);

        assert!(!dead.exists(), "a run dir of an ended process stayed");
        assert!(
            recent.exists(),
            "a run dir of an ended process went within a day"
        );
        assert!(
            own.join("inventory.yml").exists(),
            "the run dir of this process went"
        );
        assert!(other.exists());
        assert!(file.exists());
        #[cfg(unix)]
        {
            assert!(open.exists(), "a run dir not made as runs make them went");
            assert!(
                link.symlink_metadata().is_ok(),
                "a link with the name of a run dir went"
            );
            assert!(base.0.join("target").exists());
            assert!(running.exists(), "the run dir of a running process went");
        }
    }
}
