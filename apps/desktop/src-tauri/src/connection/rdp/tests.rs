// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

use super::file::*;
use super::unix::*;
use super::*;
use std::path::Path;
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::Arc;
use std::time::{Duration, Instant};

// R-2049: the file was UTF-8 without a mark, which mstsc reads in the ANSI code page.
#[test]
fn the_rdp_file_is_utf16le_with_a_byte_order_mark() {
    let bytes = rdp_file_bytes("username:s:J\u{fc}rgen\r\ndomain:s:M\u{fc}nchen");
    assert_eq!(&bytes[..2], &[0xFF, 0xFE]);
    let units: Vec<u16> = bytes[2..]
        .as_chunks::<2>()
        .0
        .iter()
        .map(|pair| u16::from_le_bytes(*pair))
        .collect();
    assert_eq!(
        String::from_utf16(&units).unwrap(),
        "username:s:J\u{fc}rgen\r\ndomain:s:M\u{fc}nchen"
    );
}

// R-2049: the name came from the clock alone and `fs::write` wrote through whatever lay there.
#[test]
fn each_rdp_file_gets_a_new_random_name() {
    let dir = crate::ansible::create_private_dir(&std::env::temp_dir(), "ah-rdp-create-").unwrap();
    let _guard = RemoveDir(dir.clone());
    let first = create_rdp_file(&dir, b"one").unwrap();
    let second = create_rdp_file(&dir, b"two").unwrap();
    assert_ne!(first, second);
    for path in [&first, &second] {
        let name = path.file_name().unwrap().to_string_lossy().into_owned();
        let suffix = name
            .strip_prefix("adminhelper-")
            .and_then(|rest| rest.strip_suffix(".rdp"))
            .unwrap();
        assert_eq!(suffix.len(), 32, "{name}");
        assert!(suffix.chars().all(|c| c.is_ascii_hexdigit()), "{name}");
    }
    assert_eq!(std::fs::read(&first).unwrap(), b"one");
    assert_eq!(std::fs::read(&second).unwrap(), b"two");
}

#[test]
fn feed_password_stdin_writes_and_returns_ok() {
    // `cat` echoes the piped stdin: the password and a newline arrive, and the helper
    // returns Ok. Whether it zeroes its own copy is not observable from here.
    let mut child = Command::new("cat")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .spawn()
        .expect("cat available");
    assert!(feed_password_stdin(&mut child, "s3cret-passphrase").is_ok());
    // stdin was consumed by the helper, so cat sees EOF and exits.
    let output = child.wait_with_output().expect("cat exits");
    assert_eq!(output.stdout, b"s3cret-passphrase\n");
}

// R-2175: after a failed write the child was killed but never waited for, a zombie.
#[cfg(target_os = "linux")]
#[test]
fn feed_password_stdin_reaps_the_child_after_a_failed_write() {
    use std::io::BufRead as _;
    // The child closes its stdin and says so; the write after that hits a closed pipe.
    let mut child = Command::new("sh")
        .arg("-c")
        .arg("exec 0<&-; echo ready; exec sleep 30")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .spawn()
        .expect("sh available");
    let mut ready = String::new();
    std::io::BufReader::new(child.stdout.take().unwrap())
        .read_line(&mut ready)
        .unwrap();
    assert_eq!(ready, "ready\n");
    let proc_entry = format!("/proc/{}", child.id());
    assert!(feed_password_stdin(&mut child, "s3cret-passphrase").is_err());
    // A killed child that nobody waited for keeps its /proc entry as a zombie.
    assert!(
        !std::path::Path::new(&proc_entry).exists(),
        "the child must be reaped, not left as a zombie"
    );
}

/// Runs `script` as a stand-in for xfreerdp through `wait_interactive`; a
/// hang fails the test after `limit` instead of blocking the suite.
fn wait_interactive_on(script: &str, limit: Duration) -> Option<String> {
    let child = Command::new("sh")
        .arg("-c")
        .arg(script)
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .expect("sh available");
    let (done, result) = std::sync::mpsc::channel();
    std::thread::spawn(move || {
        let _ = done.send(wait_interactive(child));
    });
    result
        .recv_timeout(limit)
        .expect("wait_interactive returns in time")
}

// Both pipes fill at once and the marker comes last: a reader that took one pipe after
// the other would leave the stub blocked on the second and never return.
#[test]
fn wait_interactive_drains_both_pipes_of_a_loud_session() {
    let script = "line='[INFO][com.freerdp.gdi] - frame update'; \
                  yes \"$line\" | head -c 2097152 & \
                  yes \"$line\" | head -c 2097152 >&2 & \
                  wait; \
                  echo '[INFO][com.freerdp.client.x11] - Connected to 192.0.2.10:3389'";
    assert_eq!(wait_interactive_on(script, Duration::from_secs(30)), None);
}

#[test]
fn wait_interactive_reports_the_error_line_of_a_failed_run() {
    let script = "echo '[ERROR][com.freerdp.core] - freerdp_set_last_error_ex \
                  ERRCONNECT_LOGON_FAILURE [0x00020014]' >&2; exit 1";
    assert_eq!(
        wait_interactive_on(script, Duration::from_secs(30)).as_deref(),
        Some("RDP Anmeldung fehlgeschlagen. Bitte Benutzer, Passwort und Domaene pruefen.")
    );
}

#[test]
fn an_interactive_start_names_an_empty_domain_for_a_user_without_one() {
    let started = |args: &[&str]| -> Vec<String> {
        let args: Vec<String> = args.iter().map(|arg| arg.to_string()).collect();
        interactive_command(Path::new("xfreerdp"), &args)
            .get_args()
            .map(|arg| arg.to_string_lossy().into_owned())
            .collect()
    };
    assert_eq!(started(&["/v:h", "/u:user"]), ["/v:h", "/u:user", "/d:"]);
    for complete in [
        &["/v:h", "/u:user", "/d:dom"][..],
        &["/v:h", "/u:dom\\user"],
        &["/v:h"],
    ] {
        assert_eq!(started(complete), complete);
    }
}

// The test runs itself again with a stdin that stays open, as in a terminal: under a test
// runner stdin is often empty already, which would prove nothing.
#[test]
fn an_interactive_start_does_not_wait_for_an_answer_on_stdin() {
    const INNER: &str = "AH_TEST_OPEN_STDIN";
    if std::env::var_os(INNER).is_some() {
        let script = "read -r answer || echo 'Certificate for 192.0.2.10:3389 has changed'";
        let args = ["-c".to_string(), script.to_string()];
        let child = interactive_command(Path::new("/bin/sh"), &args)
            .spawn()
            .unwrap();
        let (done, result) = std::sync::mpsc::channel();
        std::thread::spawn(move || {
            let _ = done.send(wait_interactive(child));
        });
        let message = result
            .recv_timeout(Duration::from_secs(30))
            .expect("xfreerdp waits for an answer on stdin");
        assert!(message.unwrap().contains("192.0.2.10:3389"));
        return;
    }
    let mut inner = Command::new(std::env::current_exe().unwrap())
        .args(["--exact", "--nocapture"])
        .arg(std::thread::current().name().unwrap())
        .env(INNER, "1")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();
    // Held until the end; `wait_with_output` would close it first.
    let _open = inner.stdin.take();
    let output = inner.wait_with_output().unwrap();
    let said = String::from_utf8_lossy(&output.stdout);
    assert!(output.status.success(), "{said}");
    assert!(said.contains("1 passed"), "{said}");
}

/// A connect timeout no test waits for: only the end decides.
const NO_TIMEOUT: Duration = Duration::from_secs(3600);

/// Runs `script` as a stand-in for a password-fed xfreerdp through the monitors of
/// [`spawn_rdp_with_password`], with `timeout` as its connect timeout, and returns what
/// they reported once the end is decided and, with `wait_for_timeout`, the timeout too.
/// Joined, not slept: the threads end on their own (`sh` exits, the timeout passes).
#[cfg(unix)]
fn reports_of(script: &str, timeout: Duration, wait_for_timeout: bool) -> Vec<RdpReport> {
    let mut child = Command::new("sh")
        .arg("-c")
        .arg(script)
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .expect("sh available");
    let reports = Arc::new(std::sync::Mutex::new(Vec::new()));
    let sink = reports.clone();
    let watch = RdpWatch {
        emitted: Arc::new(AtomicBool::new(false)),
        connected: Arc::new(AtomicBool::new(false)),
        connected_at_ms: Arc::new(AtomicU64::new(0)),
        started_at: Instant::now(),
        connect_timeout: timeout,
        report: Arc::new(move |r| sink.lock().unwrap().push(r)),
    };
    let readers = vec![
        spawn_output_monitor(child.stdout.take().unwrap(), watch.clone()),
        spawn_output_monitor(child.stderr.take().unwrap(), watch.clone()),
    ];
    let (timer, end) = monitor_rdp_exit(child, readers, watch);
    end.join().unwrap();
    if wait_for_timeout {
        timer.join().unwrap();
    }
    let reports = reports.lock().unwrap().clone();
    reports
}

fn errors(reports: &[RdpReport]) -> Vec<&RdpReport> {
    reports
        .iter()
        .filter(|r| matches!(r, RdpReport::Error(_)))
        .collect()
}

// R-1707: an xfreerdp that ends before the timeout without an error line got the
// connect failure from the end and the login failure from the timeout. Which of the two
// comes first depends on how fast `sh` ends; either way there is one error.
#[test]
fn an_attempt_that_ends_unconnected_reports_one_error_also_past_its_timeout() {
    let reports = reports_of("exit 1", Duration::from_millis(300), true);
    assert_eq!(errors(&reports).len(), 1, "{reports:?}");
    assert!(reports.contains(&RdpReport::Exit), "{reports:?}");
}

#[test]
fn an_attempt_that_ends_unconnected_is_a_failed_connect() {
    let reports = reports_of("exit 1", NO_TIMEOUT, false);
    assert_eq!(
        reports,
        vec![
            RdpReport::Exit,
            RdpReport::Error(RDP_CONNECT_FAILED.to_string())
        ]
    );
}

#[test]
fn an_error_line_is_the_one_error_of_its_attempt() {
    let script = "echo '[ERROR][com.freerdp.core] - freerdp_set_last_error_ex \\
                  ERRCONNECT_LOGON_FAILURE [0x00020014]' >&2; exit 1";
    let reports = reports_of(script, NO_TIMEOUT, false);
    assert_eq!(
        reports,
        vec![
            RdpReport::Error(RDP_LOGIN_FAILED.to_string()),
            RdpReport::Exit
        ],
        "the line read before the end decides"
    );
}

#[test]
fn an_attempt_past_its_timeout_reports_the_failed_login_once() {
    // The timeout passes long before `sh` ends.
    let reports = reports_of("sleep 2", Duration::from_millis(100), true);
    assert_eq!(
        reports,
        vec![
            RdpReport::Error(RDP_LOGIN_FAILED.to_string()),
            RdpReport::Exit
        ]
    );
}

// R-1970: a failure line after the connect reported an error for a running session.
#[cfg(unix)]
#[test]
fn the_output_after_the_connect_reports_no_error() {
    let reports = Arc::new(std::sync::Mutex::new(Vec::new()));
    let sink = reports.clone();
    let watch = RdpWatch {
        emitted: Arc::new(AtomicBool::new(false)),
        connected: Arc::new(AtomicBool::new(false)),
        connected_at_ms: Arc::new(AtomicU64::new(0)),
        started_at: Instant::now(),
        connect_timeout: NO_TIMEOUT,
        report: Arc::new(move |r| sink.lock().unwrap().push(r)),
    };
    let output = b"[INFO][com.freerdp.client.x11] - Connected to 192.0.2.10:3389\n\
        [ERROR][com.freerdp.core] - [freerdp_set_last_error_ex]: \
        ERRCONNECT_CONNECT_FAILED [0x00020006]\n"
        .to_vec();
    spawn_output_monitor(std::io::Cursor::new(output), watch.clone())
        .join()
        .unwrap();
    assert!(watch.connected.load(Ordering::SeqCst));
    assert!(
        reports.lock().unwrap().is_empty(),
        "{:?}",
        reports.lock().unwrap()
    );
}

#[test]
fn an_end_soon_after_the_connect_is_one_refused_login() {
    let script = "echo '[INFO][com.freerdp.client.x11] - Connected to 192.0.2.10:3389'; exit 0";
    let reports = reports_of(script, NO_TIMEOUT, false);
    assert_eq!(
        reports,
        vec![
            RdpReport::Exit,
            RdpReport::Error(RDP_LOGIN_FAILED.to_string())
        ]
    );
    assert_eq!(exit_error(true, LOGIN_FAIL_THRESHOLD_MS), None);
    assert_eq!(
        exit_error(true, LOGIN_FAIL_THRESHOLD_MS - 1),
        Some(RDP_LOGIN_FAILED)
    );
    assert_eq!(exit_error(false, u64::MAX), Some(RDP_CONNECT_FAILED));
}

/// Removes its directory when dropped.
struct RemoveDir(std::path::PathBuf);

impl Drop for RemoveDir {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}

/// The stub and its directory, which goes with it, also after a red test.
pub(super) struct Stub(std::path::PathBuf);

impl std::ops::Deref for Stub {
    type Target = std::path::Path;
    fn deref(&self) -> &Self::Target {
        &self.0
    }
}

impl Drop for Stub {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(self.0.parent().unwrap());
    }
}

/// A stub `rdp_binary` in a directory of its own: `body` is its shell script.
pub(super) fn stub_rdp_binary(case: &str, body: &str) -> Stub {
    let dir = std::env::temp_dir().join(format!(
        "adminhelper-rdp-stub-{}-{case}",
        std::process::id()
    ));
    let _ = std::fs::remove_dir_all(&dir);
    std::fs::create_dir_all(&dir).unwrap();
    let path = dir.join("xfreerdp");
    crate::test_script::write_script(&path, &format!("#!/bin/sh\n{body}\n"));
    Stub(path)
}

#[test]
fn a_client_that_does_not_answer_is_ended_and_counts_as_unreadable() {
    // The second holds stdout open in a process of its own while the client has ended.
    for (case, hang) in [
        ("query-hangs", "exec sleep 60"),
        ("query-left-behind", "sleep 60 & exit 0"),
    ] {
        let body = format!("echo $$ > \"$(dirname \"$0\")/pid\"; {hang}");
        let stub = stub_rdp_binary(case, &body);
        // The limit under test: it has to run out, but not before the shell wrote its pid.
        let limit = Duration::from_secs(2);
        let start = std::time::Instant::now();
        let major = freerdp_major(&stub, limit);
        let config = freerdp_build_config(&stub, limit);
        assert!(start.elapsed() < Duration::from_secs(30), "{case}");
        assert_eq!(config, "", "{case}");
        assert!(major.is_err(), "{case}: {major:?}");
        assert!(freerdp3_syntax(major, false).unwrap(), "{case}");

        let dir = stub.parent().unwrap();
        let pid = std::fs::read_to_string(dir.join("pid")).unwrap();
        let alive = std::process::Command::new("kill")
            .args(["-0", pid.trim()])
            .status()
            .unwrap()
            .success();
        assert!(!alive, "{case}: {pid} still runs");
    }
}

#[test]
fn a_client_that_answers_is_read_to_the_end() {
    let stub = stub_rdp_binary(
        "query-answers",
        "case \"$1\" in --version) echo 'This is FreeRDP version 2.11.7 (2.11.7)';; \
         /buildconfig) echo 'Build configuration: WITH_GFX_H264=OFF';; esac; exit 1",
    );
    assert_eq!(freerdp_major(&stub, NO_TIMEOUT).unwrap(), 2);
    assert!(freerdp_build_config(&stub, NO_TIMEOUT).contains("WITH_GFX_H264=OFF"));
}

#[test]
fn a_question_to_the_client_never_outlasts_the_start() {
    let short = super::super::Deadline::new(Duration::from_secs(2));
    assert!(query_time(&short) <= Duration::from_secs(2));
    let long = super::super::Deadline::new(Duration::from_secs(600));
    assert_eq!(query_time(&long), QUERY_TIMEOUT);
}

#[test]
fn check_rdp_auth_gives_up_at_its_deadline_and_reaps_the_child() {
    let stub = stub_rdp_binary(
        "hangs",
        "echo $$ > \"$(dirname \"$0\")/pid\"; exec sleep 60",
    );
    let start = std::time::Instant::now();
    let result = check_rdp_auth(
        &stub,
        "192.0.2.10",
        3389,
        "u",
        "",
        false,
        "pw",
        // The stub has to run before the deadline, to write its pid: 300 ms were too
        // short on a loaded machine (R-2436).
        std::time::Duration::from_secs(3),
    );
    assert!(result.is_err(), "{result:?}");
    assert!(start.elapsed() < std::time::Duration::from_secs(30));
    let dir = stub.parent().unwrap();
    let pid = std::fs::read_to_string(dir.join("pid")).unwrap();
    let alive = std::process::Command::new("kill")
        .args(["-0", pid.trim()])
        .status()
        .unwrap()
        .success();
    assert!(!alive, "xfreerdp {pid} still runs after the deadline");
}

#[test]
fn check_rdp_auth_starts_no_xfreerdp_once_the_deadline_is_past() {
    let stub = stub_rdp_binary("past", "touch \"$(dirname \"$0\")/ran\"; exit 0");
    let result = check_rdp_auth(
        &stub,
        "192.0.2.10",
        3389,
        "u",
        "",
        false,
        "pw",
        std::time::Duration::ZERO,
    );
    assert!(
        matches!(&result, Err(AppError::Connection(m)) if m == super::super::TIMEOUT_MESSAGE),
        "{result:?}"
    );
    let dir = stub.parent().unwrap();
    assert!(!dir.join("ran").exists(), "xfreerdp ran after the deadline");
}

#[test]
fn check_rdp_auth_passes_an_xfreerdp_that_ends_in_time() {
    let stub = stub_rdp_binary("ends", "cat > /dev/null; exit 0");
    let result = check_rdp_auth(
        &stub,
        "192.0.2.10",
        3389,
        "u",
        "",
        false,
        "pw",
        std::time::Duration::from_secs(30),
    );
    assert!(result.is_ok(), "{result:?}");
}

#[test]
fn check_rdp_auth_pins_too_and_names_a_changed_certificate() {
    // Writes its arguments, then fails as FreeRDP 2 and 3 do on a changed host key.
    let stub = stub_rdp_binary(
        "tofu",
        "cat > /dev/null; printf '%s\\n' \"$@\" > \"$(dirname \"$0\")/args\"; \
         echo '[ERROR][com.freerdp.crypto] - The host key for 192.0.2.10:3389 has changed' >&2; \
         echo '[ERROR][com.freerdp.core] - freerdp_set_last_error_ex \
         ERRCONNECT_TLS_CONNECT_FAILED [0x00020008]' >&2; exit 1",
    );
    let result = check_rdp_auth(
        &stub,
        "192.0.2.10",
        3389,
        "u",
        "",
        true,
        "pw",
        std::time::Duration::from_secs(30),
    );
    let err = result.unwrap_err().to_string();
    assert!(err.contains("different certificate"), "{err}");
    let dir = stub.parent().unwrap();
    let args = std::fs::read_to_string(dir.join("args")).unwrap();
    assert!(args.lines().any(|a| a == "/cert:tofu"), "{args}");
    assert!(!args.contains("/cert:ignore"), "{args}");
}
