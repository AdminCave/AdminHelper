// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use serde::Deserialize;
use tauri::Emitter;
use tauri_plugin_shell::ShellExt;
use zeroize::{Zeroize, Zeroizing};

/// Writes data only the user of this process can read: 0600 on Unix, a protected DACL with
/// the user alone on Windows; a file there from before gets the same. A symbolic link at
/// `path` is an error, the file it points to stays as it is.
fn write_secret(path: &Path, content: &[u8]) -> std::io::Result<()> {
    #[cfg(unix)]
    {
        use std::io::Write;
        use std::os::unix::fs::{OpenOptionsExt, PermissionsExt};
        let mut f = std::fs::OpenOptions::new()
            .write(true)
            .create(true)
            .truncate(true)
            .mode(0o600)
            .custom_flags(libc::O_NOFOLLOW)
            .open(path)?;
        // The mode of open applies to a new file only.
        f.set_permissions(std::fs::Permissions::from_mode(0o600))?;
        f.write_all(content)
    }
    #[cfg(windows)]
    {
        use std::io::Write;
        if std::fs::symlink_metadata(path).is_ok_and(|meta| meta.file_type().is_symlink()) {
            return Err(std::io::Error::new(
                std::io::ErrorKind::InvalidInput,
                format!("{} is a symbolic link", path.display()),
            ));
        }
        // Empty and the user's alone before the secret goes in.
        std::fs::File::create(path)?;
        only_for_current_user(path)?;
        std::fs::OpenOptions::new()
            .write(true)
            .open(path)?
            .write_all(content)
    }
}

/// The `TOKEN_USER` of this process, in a buffer aligned for it.
#[cfg(windows)]
fn current_user() -> std::io::Result<Vec<u64>> {
    use windows::Win32::Foundation::{CloseHandle, HANDLE};
    use windows::Win32::Security::{GetTokenInformation, TokenUser, TOKEN_QUERY};
    use windows::Win32::System::Threading::{GetCurrentProcess, OpenProcessToken};

    // SAFETY: the token handle is closed before return; the buffer has the length the first
    // call asked for.
    unsafe {
        let mut token = HANDLE::default();
        OpenProcessToken(GetCurrentProcess(), TOKEN_QUERY, &mut token)?;
        let mut len = 0u32;
        // Fails with ERROR_INSUFFICIENT_BUFFER by design and reports the size.
        let _ = GetTokenInformation(token, TokenUser, None, 0, &mut len);
        let mut buffer = vec![0u64; (len as usize).div_ceil(8)];
        let read = GetTokenInformation(
            token,
            TokenUser,
            Some(buffer.as_mut_ptr().cast()),
            len,
            &mut len,
        );
        let _ = CloseHandle(token);
        read?;
        Ok(buffer)
    }
}

/// Gives `path` a protected DACL (nothing inherited) with one entry: full access for the user
/// of this process.
#[cfg(windows)]
fn only_for_current_user(path: &Path) -> std::io::Result<()> {
    use std::os::windows::ffi::OsStrExt;
    use windows::core::{PCWSTR, PWSTR};
    use windows::Win32::Foundation::{LocalFree, HLOCAL};
    use windows::Win32::Security::Authorization::{
        SetEntriesInAclW, SetNamedSecurityInfoW, EXPLICIT_ACCESS_W, SET_ACCESS, SE_FILE_OBJECT,
        TRUSTEE_IS_SID, TRUSTEE_IS_USER, TRUSTEE_W,
    };
    use windows::Win32::Security::{
        ACL, DACL_SECURITY_INFORMATION, NO_INHERITANCE, PROTECTED_DACL_SECURITY_INFORMATION,
        TOKEN_USER,
    };
    use windows::Win32::Storage::FileSystem::FILE_ALL_ACCESS;

    let user = current_user()?;
    let wide: Vec<u16> = path.as_os_str().encode_wide().chain([0]).collect();
    // SAFETY: `user` holds a TOKEN_USER and outlives the SID pointer; the ACL from
    // SetEntriesInAclW is freed with LocalFree, as its documentation asks.
    unsafe {
        let sid = (*user.as_ptr().cast::<TOKEN_USER>()).User.Sid;
        let entry = EXPLICIT_ACCESS_W {
            grfAccessPermissions: FILE_ALL_ACCESS.0,
            grfAccessMode: SET_ACCESS,
            grfInheritance: NO_INHERITANCE,
            Trustee: TRUSTEE_W {
                TrusteeForm: TRUSTEE_IS_SID,
                TrusteeType: TRUSTEE_IS_USER,
                ptstrName: PWSTR(sid.0.cast()),
                ..Default::default()
            },
        };
        let mut acl: *mut ACL = std::ptr::null_mut();
        SetEntriesInAclW(Some(&[entry]), None, &mut acl).ok()?;
        let set = SetNamedSecurityInfoW(
            PCWSTR(wide.as_ptr()),
            SE_FILE_OBJECT,
            DACL_SECURITY_INFORMATION | PROTECTED_DACL_SECURITY_INFORMATION,
            None,
            None,
            Some(acl),
            None,
        );
        let _ = LocalFree(Some(HLOCAL(acl.cast())));
        set.ok()?;
    }
    Ok(())
}

use crate::auth;
use crate::context::AppContext;
use crate::error::AppError;
use crate::models::{RefreshOutcome, TunnelLogin, TunnelRefresh, TunnelStatus, VisitorBinding};
use crate::port_registry::PortRegistry;
use crate::session::{SessionState, SignedIn};

pub type FrpcState = Arc<Mutex<FrpcProcess>>;

pub fn new_frpc_state() -> FrpcState {
    Arc::new(Mutex::new(FrpcProcess::new()))
}

/// Serializes the reconciliations: two at once would both compare against the same running
/// config and both start or reload.
#[derive(Default)]
pub struct RefreshLock(tauri::async_runtime::Mutex<()>);

pub struct FrpcProcess {
    child: Option<tauri_plugin_shell::process::CommandChild>,
    visitor_name: Option<String>,
    connected_since: Option<String>,
    // Bumped on every spawn and every stop so a log task's Terminated handler only reconciles
    // state if it is still the current process (4.29, R-0389).
    generation: u64,
    /// What the running frpc applied; `None` while none runs.
    applied: Option<Applied>,
    /// The sign-in of the running frpc at frps, from its log; `None` while none runs.
    login: Option<TunnelLogin>,
    /// Where the runtime files of the tunnel lie (`run/` of the workspace), from the first
    /// reconciliation of this process on; `None` before it, while nothing of ours lies there.
    run_dir: Option<PathBuf>,
}

/// The config a running frpc applied: the server TOML with its visitors at their local ports,
/// parsed for the next comparison, where each visitor listens, the local head it runs with —
/// a reload keeps the head, frp reads `webServer` only at start — and the sign-in its bundle was
/// fetched for. A bundle of another sign-in never joins it by a reload (see [`reconcile`]).
struct Applied {
    server: toml::Value,
    bindings: Vec<VisitorBinding>,
    head: LocalHead,
    who: SignedIn,
}

/// A server TOML the allow-list admitted, its visitors rewritten to their local ports (see
/// [`remap_visitors`]), and where each went.
struct Remapped {
    server: toml::Value,
    bindings: Vec<VisitorBinding>,
}

/// The desktop's own part of frpc's config: the loopback port of frpc's admin API and its
/// password.
#[derive(Clone)]
struct LocalHead {
    port: u16,
    password: Zeroizing<String>,
}

impl LocalHead {
    /// A head for a new frpc: a free loopback port and a new password. Every start takes a new
    /// one, a restart after a failed reload included; no head outlives its process.
    fn fresh() -> Result<Self, AppError> {
        // frpc binds the port itself a moment later; if it is taken by then, frpc ends and the
        // next start picks another.
        let port = std::net::TcpListener::bind((std::net::Ipv4Addr::LOCALHOST, 0))?
            .local_addr()?
            .port();
        let mut secret = [0u8; 32];
        crate::tofu::ring_provider()
            .secure_random
            .fill(&mut secret)
            .map_err(|_| {
                AppError::Connection("no randomness for the frpc admin API password".to_string())
            })?;
        // In place: a string per byte would leave the password in the freed heap.
        let mut password = Zeroizing::new(String::with_capacity(2 * secret.len()));
        for byte in &secret {
            for nibble in [*byte >> 4, *byte & 0x0f] {
                password.push(char::from(b"0123456789abcdef"[usize::from(nibble)]));
            }
        }
        secret.zeroize();
        Ok(Self { port, password })
    }
}

impl FrpcProcess {
    pub fn new() -> Self {
        Self {
            child: None,
            visitor_name: None,
            connected_since: None,
            generation: 0,
            applied: None,
            login: None,
            run_dir: None,
        }
    }

    /// Reconcile after a Terminated event: clear child/visitor so a later restart isn't blocked by a
    /// stale child ("frpc laeuft bereits") — but only if the event belongs to the CURRENT generation,
    /// so a late Terminated from a restarted-away process doesn't wipe the new child (4.29). A pure
    /// state transition, extracted so it is testable without a real sidecar (6.107).
    ///
    /// Returns whether the event belongs to the current generation, i.e. whether the UI should
    /// hear of it: a stale one would show the running tunnel as disconnected (R-0247).
    fn reconcile_terminated(&mut self, event_generation: u64) -> bool {
        if !self.is_current(event_generation) {
            return false;
        }
        self.child = None;
        self.visitor_name = None;
        self.connected_since = None;
        self.applied = None;
        self.login = None;
        true
    }

    /// Take a log line of the process spawned as `event_generation` into the sign-in state;
    /// a line of a stopped or restarted-away process changes nothing.
    fn observe_log(&mut self, event_generation: u64, line: &str) {
        if !self.is_current(event_generation) {
            return;
        }
        if let Some(login) = self.login {
            self.login = Some(login_after(login, line));
        }
    }

    /// Whether an event from the process spawned as `event_generation` belongs to the running
    /// process. Every event the UI hears of passes this check: a stale `frpc-error` from a
    /// stopped or restarted-away process would show the idle or running tunnel as disconnected
    /// (R-0390), just like a stale Terminated.
    fn is_current(&self, event_generation: u64) -> bool {
        self.generation == event_generation
    }

    /// Retire the current process for a stop: clear the state and bump the generation, so the
    /// stopped process's late Terminated counts as stale and does not reach the UI — it would
    /// turn the idle indicator into "disconnected" (R-0389). Returns the child for the caller to
    /// kill.
    fn retire(&mut self) -> Option<tauri_plugin_shell::process::CommandChild> {
        self.generation += 1;
        self.visitor_name = None;
        self.connected_since = None;
        self.applied = None;
        self.login = None;
        self.child.take()
    }

    /// Names of the visitors the running frpc applied.
    fn visitors(&self) -> Vec<String> {
        self.applied
            .as_ref()
            .map(|applied| visitor_names(&applied.server))
            .unwrap_or_default()
    }

    /// Where the visitors of the running frpc listen.
    fn bindings(&self) -> Vec<VisitorBinding> {
        self.applied
            .as_ref()
            .map(|applied| applied.bindings.clone())
            .unwrap_or_default()
    }
}

/// The `name` of every visitor in a server TOML.
fn visitor_names(config: &toml::Value) -> Vec<String> {
    config
        .get("visitors")
        .and_then(|visitors| visitors.as_array())
        .into_iter()
        .flatten()
        .filter_map(|visitor| visitor.get("name")?.as_str().map(str::to_string))
        .collect()
}

/// A visitor's name and the port the server TOML asked for. The allow-list admits a visitor only
/// with a name and a bindPort from 1 to 65535.
fn visitor_port(visitor: &toml::Table) -> Option<(String, u16)> {
    let name = visitor.get("name")?.as_str()?.to_string();
    let server_port = u16::try_from(visitor.get("bindPort")?.as_integer()?).ok()?;
    Some((name, server_port))
}

/// The name and server port of every visitor [`remap_visitors`] rewrites, in its order.
fn visitor_ports(config: &toml::Value) -> Vec<(String, u16)> {
    config
        .get("visitors")
        .and_then(toml::Value::as_array)
        .into_iter()
        .flatten()
        .filter_map(toml::Value::as_table)
        .filter_map(visitor_port)
        .collect()
}

/// Rewrite every visitor of `config`, a server TOML [`validate_visitor_toml`] admitted, to listen
/// on `127.0.0.1` at the local port `ports` gives for its name and server port. Every other key
/// stays as the server sent it. Returns where each visitor went.
fn remap_visitors(
    config: &mut toml::Value,
    ports: &dyn Fn(&str, u16) -> u16,
) -> Vec<VisitorBinding> {
    let Some(visitors) = config
        .get_mut("visitors")
        .and_then(toml::Value::as_array_mut)
    else {
        return Vec::new();
    };
    visitors
        .iter_mut()
        .filter_map(toml::Value::as_table_mut)
        .filter_map(|visitor| {
            let (name, server_port) = visitor_port(visitor)?;
            let local_port = ports(&name, server_port);
            visitor.insert("bindAddr".to_string(), "127.0.0.1".into());
            visitor.insert("bindPort".to_string(), i64::from(local_port).into());
            Some(VisitorBinding {
                name,
                server_port,
                local_port,
            })
        })
        .collect()
}

#[derive(Deserialize)]
struct VisitorBundle {
    toml: String,
    // The server no longer ships PKI material (F2/F3: D6 — the server holds no
    // signing capability). The visitor presents the desktop's own enrolled
    // identity instead; any `pki` field the server still sends is ignored.
    /// The name only the frps leaf carries, see [`named_server_toml`]. A server before R-1121
    /// sends none.
    #[serde(default)]
    frps_tls_name: Option<String>,
}

/// The DNS name only the frps leaf carries (R-1112). Counterparts: `FRPS_TLS_NAME` in
/// apps/ca-issuer/app/config.py and apps/server/app/modules/frp/generate_router.py,
/// `frpsTLSName` in apps/agent/internal/frpc/rewrite.go.
const FRPS_TLS_NAME: &str = "frps.adminhelper.invalid";

/// The server TOML of `bundle` as the desktop runs it (R-1121): checked against the allow-list,
/// which keeps refusing a `serverName` in `transport.tls`, and then, if the bundle names the frps
/// leaf, with that name as `transport.tls.serverName`, so frpc takes only a frps certificate that
/// carries it. The one name allowed is [`FRPS_TLS_NAME`]; any other refuses the bundle. A bundle
/// without the name, from an older server, stays as it is, so an update cuts no tunnel off.
fn named_server_toml(bundle: &VisitorBundle) -> Result<String, AppError> {
    let mut server = validate_visitor_toml(&bundle.toml)?;
    let Some(name) = bundle.frps_tls_name.as_deref() else {
        return Ok(bundle.toml.clone());
    };
    if name != FRPS_TLS_NAME {
        return Err(AppError::Validation(
            "visitor bundle: unexpected frps_tls_name".to_string(),
        ));
    }
    // Without a TLS table frpc checks no certificate, and a name would change nothing.
    if let Some(tls) = server
        .get_mut("transport")
        .and_then(|transport| transport.get_mut("tls"))
        .and_then(toml::Value::as_table_mut)
    {
        tls.insert("serverName".to_string(), name.into());
    }
    toml::to_string(&server)
        .map_err(|e| AppError::Validation(format!("visitor.toml does not serialize: {e}")))
}

/// A visitor-bundle reply: the bundle, `None` for no tunnels (see [`carries_bundle`]), and
/// the HTTP code if the server refused the access (403).
struct BundleReply {
    bundle: Option<VisitorBundle>,
    refused: Option<u16>,
}

/// Fetch the visitor bundle from the server. TOML only — the server no longer
/// ships PKI (D6); the identity comes from enrollment. Comes with the sign-in it was fetched
/// for; a bundle that arrives after that user signed out, or after someone else signed in, is
/// refused, so frpc never takes over the tunnels of a session that is gone.
async fn fetch_visitor_bundle(
    ctx: &AppContext,
    session: &SessionState,
) -> Result<(BundleReply, SignedIn), AppError> {
    let path = "/api/frp/generate/visitor-bundle";
    let (response, who) = auth::authenticated_get(ctx, session, path).await?;
    let bundle = bundle_from(response).await?;
    session.ensure_signed_in(&who).await?;
    Ok((bundle, who))
}

/// The most a visitor bundle may hold, as for the connection list (sync.rs).
const MAX_BUNDLE_BYTES: usize = 16 * 1024 * 1024;

/// What a visitor-bundle reply carries (see [`carries_bundle`]). The bundle is read within
/// [`MAX_BUNDLE_BYTES`] and the body deadline ([`crate::http_client::read_bounded`]); no error
/// quotes the answer.
async fn bundle_from(response: reqwest::Response) -> Result<BundleReply, AppError> {
    let status = response.status();
    if !carries_bundle(status)? {
        let refused = (status == reqwest::StatusCode::FORBIDDEN).then_some(status.as_u16());
        return Ok(BundleReply {
            bundle: None,
            refused,
        });
    }

    let body = crate::http_client::read_bounded(response, MAX_BUNDLE_BYTES, "tunnel list").await?;
    let bundle: VisitorBundle = serde_json::from_slice(&body).map_err(|_| {
        AppError::Validation("the tunnel list could not be loaded (unexpected answer)".to_string())
    })?;
    Ok(BundleReply {
        bundle: Some(bundle),
        refused: None,
    })
}

/// Whether a visitor-bundle reply with this status carries a bundle. 404 is no error but "no
/// tunnels": the server answers it both without an FRP config and when the user sees no usable
/// STCP tunnel (generate_router.py). 403 is "no tunnels" too: the server refuses the device or
/// the user access, say after a revocation, so the tunnels go. Every other non-2xx — a 401 the
/// refresh could not cure included — is an error.
fn carries_bundle(status: reqwest::StatusCode) -> Result<bool, AppError> {
    if status == reqwest::StatusCode::NOT_FOUND || status == reqwest::StatusCode::FORBIDDEN {
        return Ok(false);
    }
    if !status.is_success() {
        return Err(AppError::Validation(
            "Visitor-Bundle konnte nicht geladen werden".to_string(),
        ));
    }
    Ok(true)
}

/// The placeholder the server's visitor generator emits in place of the identity
/// dir; `frpc_config` swaps it for the absolute on-disk path. Must stay
/// in lockstep with `_VISITOR_IDENTITY_DIR` in the server's config_generator.py —
/// an explicit token instead of a fragile `"identity/` substring rewrite.
const IDENTITY_DIR_PLACEHOLDER: &str = "{{IDENTITY_DIR}}";

/// What a tunnel start says without an enrolled identity. The login does not enroll
/// (ADR 0003): the device needs a one-time token from an admin first.
const NO_IDENTITY_HINT: &str = "No mTLS certificate on this device — enroll it with a one-time \
     enrollment token from your administrator first, then start the tunnel.";

/// Replace the server's `{{IDENTITY_DIR}}` placeholder in the three file paths of
/// `transport.tls` of a parsed visitor TOML with the absolute identity dir the desktop exported
/// its mTLS material into. Every other value stays as it is, a placeholder in it included.
///
/// In the value, not the text: the serializer then writes the dir as a valid TOML string, the
/// backslashes of a Windows path (`\U` of `C:\Users`, `\A` of `\AppData`) and a `'` of a Windows
/// user name included.
fn rewrite_identity_paths(config: &mut toml::Value, abs_identity_dir: &str) {
    let Some(tls) = config
        .get_mut("transport")
        .and_then(|transport| transport.get_mut("tls"))
        .and_then(toml::Value::as_table_mut)
    else {
        return;
    };
    for key in ["trustedCaFile", "certFile", "keyFile"] {
        if let Some(toml::Value::String(path)) = tls.get_mut(key) {
            *path = path.replace(IDENTITY_DIR_PLACEHOLDER, abs_identity_dir);
        }
    }
}

/// Export the enrolled identity (key 0600 + cert + CA) into `identity_dir` so the
/// frpc sidecar can read it as files. The visitor presents the desktop's own
/// access cert (F2); the server no longer mints one.
fn export_identity(ctx: &AppContext, identity_dir: &Path) -> Result<(), AppError> {
    let (key_pem, cert_pem, ca_pem) = crate::enrollment::load_identity(ctx)?
        .ok_or_else(|| AppError::Validation(NO_IDENTITY_HINT.to_string()))?;
    std::fs::create_dir_all(identity_dir)?;
    write_secret(&identity_dir.join("key.pem"), key_pem.as_bytes())?;
    std::fs::write(identity_dir.join("cert.pem"), cert_pem.as_bytes())?;
    std::fs::write(identity_dir.join("ca.crt"), ca_pem.as_bytes())?;
    Ok(())
}

/// Allow-list the server-supplied visitor TOML before frpc executes it. Only the keys
/// our own server-side generate_visitor_toml emits are permitted, so a compromised or
/// malicious server cannot inject arbitrary frpc config — notably a `[[proxies]]` block
/// or a visitor plugin (static_file/http_proxy) that would expose local files/network
/// through the frpc process (3.59). Returns the parsed TOML.
///
/// Keep the key lists of [`validate_visitor_table`] in sync with the server's
/// `generate_visitor_toml` and `_tls_client_block`
/// (apps/server/app/modules/frp/config_generator.py): adding a server-side key without
/// listing it here would reject real tunnels. Under `auth` and `transport` too, only the keys
/// those two emit are allowed, `auth.method` only as `token`. A visitor needs a `name` no other
/// visitor has, its `bindAddr` may only be `127.0.0.1`, and its `bindPort` must be a port from 1
/// to 65535 that no other visitor has.
fn validate_visitor_toml(toml_str: &str) -> Result<toml::Value, AppError> {
    let value: toml::Value =
        toml::from_str(toml_str).map_err(|e| parse_error("visitor.toml", toml_str, &e))?;
    let table = value
        .as_table()
        .ok_or_else(|| AppError::Validation("visitor.toml: kein TOML-Table".to_string()))?;
    validate_visitor_table(table)?;
    Ok(value)
}

/// [`validate_visitor_toml`] for a TOML [`named_server_toml`] made: `transport.tls.serverName`
/// may hold [`FRPS_TLS_NAME`], and nothing else.
fn validate_named_toml(toml_str: &str) -> Result<toml::Value, AppError> {
    let value: toml::Value =
        toml::from_str(toml_str).map_err(|e| parse_error("visitor.toml", toml_str, &e))?;
    let table = value
        .as_table()
        .ok_or_else(|| AppError::Validation("visitor.toml: kein TOML-Table".to_string()))?;
    validate_named_table(table)?;
    Ok(value)
}

/// [`validate_visitor_table`] with the name of [`validate_named_toml`].
fn validate_named_table(table: &toml::Table) -> Result<(), AppError> {
    let mut rest = table.clone();
    if let Some(tls) = rest
        .get_mut("transport")
        .and_then(|transport| transport.get_mut("tls"))
        .and_then(toml::Value::as_table_mut)
    {
        if let Some(name) = tls.remove("serverName") {
            if name.as_str() != Some(FRPS_TLS_NAME) {
                return Err(AppError::Validation(
                    "visitor.toml: transport.tls.serverName is not the frps name".to_string(),
                ));
            }
        }
    }
    validate_visitor_table(&rest)
}

/// The allow-list of [`validate_visitor_toml`] over a parsed root table.
fn validate_visitor_table(table: &toml::Table) -> Result<(), AppError> {
    const TOP_KEYS: &[&str] = &[
        "serverAddr",
        "serverPort",
        "user",
        "auth",
        "transport",
        "visitors",
    ];
    const VISITOR_KEYS: &[&str] = &[
        "name",
        "type",
        "serverName",
        "serverUser",
        "secretKey",
        "bindAddr",
        "bindPort",
    ];
    const AUTH_KEYS: &[&str] = &["method", "token"];
    const TRANSPORT_KEYS: &[&str] = &["tls"];
    const TLS_KEYS: &[&str] = &["enable", "trustedCaFile", "certFile", "keyFile"];

    for key in table.keys() {
        if !TOP_KEYS.contains(&key.as_str()) {
            return Err(AppError::Validation(format!(
                "visitor.toml: unerlaubter Top-Level-Key '{key}'"
            )));
        }
    }

    if let Some(auth) = table.get("auth") {
        let auth = allowed_table(auth, "auth", AUTH_KEYS)?;
        if auth
            .get("method")
            .is_some_and(|method| method.as_str() != Some("token"))
        {
            return Err(AppError::Validation(
                "visitor.toml: auth.method must be \"token\"".to_string(),
            ));
        }
    }
    if let Some(transport) = table.get("transport") {
        let transport = allowed_table(transport, "transport", TRANSPORT_KEYS)?;
        if let Some(tls) = transport.get("tls") {
            allowed_table(tls, "transport.tls", TLS_KEYS)?;
        }
    }

    if let Some(visitors) = table.get("visitors") {
        let arr = visitors.as_array().ok_or_else(|| {
            AppError::Validation("visitor.toml: [[visitors]] ist kein Array".to_string())
        })?;
        let mut names = std::collections::HashSet::new();
        let mut ports = std::collections::HashSet::new();
        for v in arr {
            let vt = v.as_table().ok_or_else(|| {
                AppError::Validation("visitor.toml: ein [[visitors]]-Eintrag ist kein Table".into())
            })?;
            if vt.get("type").and_then(|t| t.as_str()) != Some("stcp") {
                return Err(AppError::Validation(
                    "visitor.toml: nur type=\"stcp\"-Visitors erlaubt".to_string(),
                ));
            }
            for key in vt.keys() {
                if !VISITOR_KEYS.contains(&key.as_str()) {
                    return Err(AppError::Validation(format!(
                        "visitor.toml: unerlaubter Visitor-Key '{key}'"
                    )));
                }
            }
            let Some(name) = vt.get("name").and_then(toml::Value::as_str) else {
                return Err(AppError::Validation(
                    "visitor.toml: a visitor needs a name".to_string(),
                ));
            };
            // The name is the visitor's key in the port map.
            if !names.insert(name) {
                return Err(AppError::Validation(
                    "visitor.toml: two visitors have the same name".to_string(),
                ));
            }
            if vt
                .get("bindAddr")
                .is_some_and(|addr| addr.as_str() != Some("127.0.0.1"))
            {
                return Err(AppError::Validation(
                    "visitor.toml: a visitor's bindAddr must be \"127.0.0.1\"".to_string(),
                ));
            }
            let Some(port) = vt
                .get("bindPort")
                .and_then(toml::Value::as_integer)
                .filter(|port| (1..=65535).contains(port))
            else {
                return Err(AppError::Validation(
                    "visitor.toml: a visitor's bindPort must be a port from 1 to 65535".to_string(),
                ));
            };
            // A target on loopback at the port resolves to its visitor (tunnel.rs).
            if !ports.insert(port) {
                return Err(AppError::Validation(
                    "visitor.toml: two visitors have the same bindPort".to_string(),
                ));
            }
        }
    }
    Ok(())
}

/// A TOML parse error of `text` that names only line and column (1-based, columns in characters),
/// not the parser's text: that quotes the line, and a line here can hold a token or a secretKey.
fn parse_error(what: &str, text: &str, error: &toml::de::Error) -> AppError {
    let position = error
        .span()
        .and_then(|span| text.get(..span.start))
        .map(|before| {
            let line_start = before.rfind('\n').map_or(0, |nl| nl + 1);
            format!(
                " (line {}, column {})",
                before.matches('\n').count() + 1,
                before[line_start..].chars().count() + 1
            )
        })
        .unwrap_or_default();
    AppError::Validation(format!("{what} does not parse{position}"))
}

/// `value` as a table that holds no key but `keys`; `name` is its path in the visitor TOML.
fn allowed_table<'a>(
    value: &'a toml::Value,
    name: &str,
    keys: &[&str],
) -> Result<&'a toml::Table, AppError> {
    let table = value
        .as_table()
        .ok_or_else(|| AppError::Validation(format!("visitor.toml: {name} is not a table")))?;
    match table.keys().find(|key| !keys.contains(&key.as_str())) {
        Some(key) => Err(AppError::Validation(format!(
            "visitor.toml: key '{name}.{key}' is not allowed"
        ))),
        None => Ok(table),
    }
}

/// User of frpc's local admin API; the generated password is the secret.
const ADMIN_API_USER: &str = "adminhelper";

/// How long frpc may take to answer a reload before the reconciliation restarts it instead.
const RELOAD_TIMEOUT: Duration = Duration::from_secs(5);

/// How long a frpc an aborted run left behind may take to answer its stop, and then to close its
/// admin port.
const STOP_TIMEOUT: Duration = Duration::from_secs(2);

/// The config frpc runs: the allow-listed server TOML with the desktop's local head in its root,
/// as the text frpc reads. `loginFailExit = false` keeps frpc retrying while frps is unreachable
/// (frp's default ends it after the first failed login); `webServer.*` opens frpc's admin API on
/// loopback for the reload. The head goes in only after `validate_named_toml`, so the allow-list
/// stays as it is and still rejects a server that sends `webServer` or `loginFailExit` itself. The
/// password is never optional — without user and password frp serves the admin API,
/// `GET /api/config` with the frps token and every `secretKey` included, to every local process —
/// and it is the desktop's own hex; anything else is refused.
///
/// frpc gets exactly what was checked: the text is generated from the checked table, not taken
/// from the server, and every string in it stands on one line. toml writes a string with a line
/// break over several lines, so such a value is refused.
fn with_local_head(server_toml: &str, port: u16, password: &str) -> Result<String, AppError> {
    let server = validate_named_toml(server_toml)?;
    if password.is_empty() || !password.bytes().all(|b| b.is_ascii_hexdigit()) {
        return Err(AppError::Validation(
            "frpc admin API password is not hex".to_string(),
        ));
    }
    single_line_strings(&server)?;
    let mut root = server.as_table().cloned().unwrap_or_default();
    root.insert("loginFailExit".to_string(), false.into());
    root.insert(
        "webServer".to_string(),
        toml::Value::Table(admin_api(port, password)),
    );
    toml::to_string(&root)
        .map_err(|e| AppError::Validation(format!("frpc config does not serialize: {e}")))
}

/// The `webServer` table of the local head: frpc's admin API on loopback.
fn admin_api(port: u16, password: &str) -> toml::Table {
    let mut web_server = toml::Table::new();
    web_server.insert("addr".to_string(), "127.0.0.1".into());
    web_server.insert("port".to_string(), i64::from(port).into());
    web_server.insert("user".to_string(), ADMIN_API_USER.into());
    web_server.insert("password".to_string(), password.into());
    web_server
}

/// Refuse a string with a line break anywhere in `value`.
fn single_line_strings(value: &toml::Value) -> Result<(), AppError> {
    match value {
        toml::Value::String(s) if s.contains('\n') => Err(AppError::Validation(
            "visitor.toml: a value holds a line break".to_string(),
        )),
        toml::Value::Array(items) => items.iter().try_for_each(single_line_strings),
        toml::Value::Table(table) => table.values().try_for_each(single_line_strings),
        _ => Ok(()),
    }
}

/// Refuse a text that holds `{{`.
fn no_template_delimiter(text: &str) -> Result<(), AppError> {
    if text.contains("{{") {
        return Err(AppError::Validation(
            "frpc config: '{{' is not allowed".to_string(),
        ));
    }
    Ok(())
}

/// The text frpc runs: the server TOML with `identity_dir` filled in and `head` in its root, as
/// [`with_local_head`] generates it. The identity dir goes into the checked value, so the
/// filled-in TOML is checked again, and so is the generated text: its root holds the head exactly
/// as set and otherwise only what the allow-list admits. frp renders the config file as a Go
/// template before it reads the TOML (`pkg/config/load.go`, `RenderWithTemplate`), so neither the
/// server TOML nor the generated text, the identity dir in it, holds `{{` — an escape in the
/// server TOML can spell it in a value.
fn frpc_config(
    server_toml: &str,
    identity_dir: &str,
    head: &LocalHead,
) -> Result<String, AppError> {
    // The placeholder is the one `{{` the server TOML may hold; filled in, it is gone from the TLS
    // paths, and one anywhere else fails the check of the generated text below.
    no_template_delimiter(&server_toml.replace(IDENTITY_DIR_PLACEHOLDER, ""))?;
    let mut server = validate_named_toml(server_toml)?;
    rewrite_identity_paths(&mut server, identity_dir);
    let server_toml = toml::to_string(&server)
        .map_err(|e| AppError::Validation(format!("visitor.toml does not serialize: {e}")))?;
    let config = with_local_head(&server_toml, head.port, &head.password)?;
    no_template_delimiter(&config)?;
    let parsed: toml::Value =
        toml::from_str(&config).map_err(|e| parse_error("frpc config", &config, &e))?;
    let mut root = parsed.as_table().cloned().unwrap_or_default();

    if root.remove("loginFailExit") != Some(toml::Value::Boolean(false))
        || root.remove("webServer")
            != Some(toml::Value::Table(admin_api(head.port, &head.password)))
    {
        return Err(AppError::Validation(
            "frpc config: the local head is not as written".to_string(),
        ));
    }
    validate_named_table(&root)?;
    Ok(config)
}

/// What a reconciliation does with the server TOML it fetched.
#[derive(Debug, PartialEq, Eq)]
enum RefreshPlan {
    /// No frpc runs: start one.
    Start,
    /// The common part changed (`serverAddr`, `serverPort`, `user`, `auth`, `transport`): frp
    /// reads it only at start, so stop and start again.
    Restart,
    /// Only the visitors changed: frpc reloads them, unchanged visitors keep their connections.
    Reload,
    /// Nothing changed.
    Unchanged,
}

/// Decide what to do with the server TOML `next`. `running` is the server TOML the running frpc
/// applied, `None` when no frpc runs. Both are compared parsed, so a reformatted TOML is
/// unchanged.
fn plan_refresh(running: Option<&toml::Value>, next: &toml::Value) -> RefreshPlan {
    let Some(running) = running else {
        return RefreshPlan::Start;
    };
    if common_part(running) != common_part(next) {
        RefreshPlan::Restart
    } else if running.get("visitors") != next.get("visitors") {
        RefreshPlan::Reload
    } else {
        RefreshPlan::Unchanged
    }
}

/// The root table without `visitors`: everything frp takes only at start.
fn common_part(config: &toml::Value) -> Option<toml::Table> {
    let mut root = config.as_table()?.clone();
    root.remove("visitors");
    Some(root)
}

/// The file frpc reads its config from, in the run dir of the workspace.
pub(crate) const VISITOR_CONFIG: &str = "visitor.toml";

/// Where the runtime files of the tunnel lie in the local app data dir: `run/` of the workspace
/// of this process. Local, because a roaming profile would copy the frp token and the private key
/// in them to the profile server. The launcher has none and starts no tunnel.
fn runtime_dir(ctx: &AppContext) -> Result<PathBuf, AppError> {
    Ok(ctx.workspace()?.run_dir(ctx.local_base()))
}

/// Makes `run_dir` and any parent it lacks, 0700 on Unix: what goes into it is the frp token,
/// the admin API password and the private key.
fn make_run_dir(run_dir: &Path) -> std::io::Result<()> {
    let mut builder = std::fs::DirBuilder::new();
    #[cfg(unix)]
    std::os::unix::fs::DirBuilderExt::mode(&mut builder, 0o700);
    builder.recursive(true).create(run_dir)
}

/// Removes everything in `run_dir` and keeps the dir; a missing one holds nothing. A `run_dir`
/// that is no directory itself, a symlink or a junction, is an error: emptying it would empty
/// whatever it points to.
fn empty_run_dir(run_dir: &Path) -> Result<(), AppError> {
    let not_removed = |e: std::io::Error| {
        AppError::Io(std::io::Error::new(
            e.kind(),
            format!(
                "the runtime files of the tunnel in {} were not removed: {e}",
                run_dir.display()
            ),
        ))
    };
    match std::fs::symlink_metadata(run_dir) {
        Ok(meta) if meta.is_dir() => {}
        Ok(_) => {
            return Err(not_removed(std::io::Error::other(
                "it is a symlink, a junction or a file, not a directory",
            )))
        }
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => return Ok(()),
        Err(e) => return Err(not_removed(e)),
    }
    for entry in std::fs::read_dir(run_dir).map_err(not_removed)? {
        let entry = entry.map_err(not_removed)?;
        let removed = if entry.file_type().map_err(not_removed)?.is_dir() {
            std::fs::remove_dir_all(entry.path())
        } else {
            std::fs::remove_file(entry.path())
        };
        removed.map_err(not_removed)?;
    }
    Ok(())
}

/// Removes the runtime files versions before workspaces kept in the app data dir `data_dir`
/// (`visitor.toml`, `identity/`): nothing writes or removes them there any more. One that is
/// gone already is fine, also when another workspace process removed it first; one that cannot
/// go is logged, and the tunnel starts all the same. Such a version writes both again at its
/// next tunnel start, the identity coming from the keyring.
fn remove_legacy_runtime_files(data_dir: &Path) {
    let config = data_dir.join(VISITOR_CONFIG);
    log_unless_gone(&config, std::fs::remove_file(&config));
    // A symlink here goes itself; remove_dir_all does not follow it.
    let identity = data_dir.join("identity");
    log_unless_gone(&identity, std::fs::remove_dir_all(&identity));
}

/// Logs the failed removal of `path` unless `path` is gone all the same.
fn log_unless_gone(path: &Path, removed: std::io::Result<()>) {
    let Err(e) = removed else {
        return;
    };
    let gone = std::fs::symlink_metadata(path)
        .is_err_and(|missing| missing.kind() == std::io::ErrorKind::NotFound);
    if !gone {
        log::warn!(
            "[frpc] runtime files of an earlier version at {} were not removed: {e}",
            path.display()
        );
    }
}

/// Write the config frpc runs to `run_dir` and export the enrolled identity it
/// references (F2). The server ships only the TOML; the desktop supplies its own
/// mTLS identity for the visitor.
fn write_visitor_config(
    ctx: &AppContext,
    run_dir: &Path,
    server_toml: &str,
    head: &LocalHead,
) -> Result<(), AppError> {
    make_run_dir(run_dir)?;

    // Reject a server-supplied config that isn't a plain STCP visitor before writing
    // and executing it (3.59).
    let identity_dir = run_dir.join("identity");
    let config = frpc_config(server_toml, &identity_dir.to_string_lossy(), head)?;
    // The checked table decides, not the text: TOML may write the TLS table as a header, in
    // dotted keys or inline.
    let checked: toml::Value =
        toml::from_str(&config).map_err(|e| parse_error("frpc config", &config, &e))?;
    if checked
        .get("transport")
        .and_then(|transport| transport.get("tls"))
        .is_some()
    {
        export_identity(ctx, &identity_dir)?;
    }

    // visitor.toml contains the frp auth token and the admin API password -> 0600 on Unix.
    write_secret(&run_dir.join(VISITOR_CONFIG), config.as_bytes())?;
    Ok(())
}

/// What a reconciliation does to the disk and the sidecar, kept apart from its course so the
/// course is testable without either.
trait Sidecar {
    /// The dir [`Sidecar::write`] writes into. Its files lie only while a frpc runs: the first
    /// reconciliation of a process empties it before anything is written, every one that leaves
    /// no frpc running empties it after, and so does every stop ([`stop_frpc`]).
    fn run_dir(&self) -> &Path;
    /// The app data dir: versions before workspaces kept the runtime files there, and the first
    /// reconciliation of a process removes them ([`remove_legacy_runtime_files`]).
    fn data_dir(&self) -> &Path;
    /// Write the config frpc reads: `server_toml`, the server TOML with its visitors at their local
    /// ports as the serializer writes it, behind `head`.
    fn write(&self, server_toml: &str, head: &LocalHead) -> Result<(), AppError>;
    /// Spawn frpc on the written config into `process`, which is `state` locked by the caller.
    fn spawn(
        &self,
        state: &FrpcState,
        process: &mut FrpcProcess,
        applied: Applied,
    ) -> Result<(), AppError>;
}

/// The real one: `visitor.toml` in `run/` of the workspace, frpc through the shell plugin.
struct AppSidecar<'a> {
    ctx: &'a AppContext,
    app: &'a tauri::AppHandle,
    run_dir: PathBuf,
}

impl Sidecar for AppSidecar<'_> {
    fn run_dir(&self) -> &Path {
        &self.run_dir
    }

    fn data_dir(&self) -> &Path {
        self.ctx.base()
    }

    fn write(&self, server_toml: &str, head: &LocalHead) -> Result<(), AppError> {
        write_visitor_config(self.ctx, &self.run_dir, server_toml, head)
    }

    fn spawn(
        &self,
        state: &FrpcState,
        process: &mut FrpcProcess,
        applied: Applied,
    ) -> Result<(), AppError> {
        let config_path = self.run_dir.join(VISITOR_CONFIG);
        start_frpc(self.app, &config_path, state, process, applied)
    }
}

/// Start frpc as a sidecar process with the given config path. `guard` is `state`, locked by the
/// caller across the spawn.
fn start_frpc(
    app: &tauri::AppHandle,
    config_path: &std::path::Path,
    state: &FrpcState,
    guard: &mut FrpcProcess,
    applied: Applied,
) -> Result<(), AppError> {
    if guard.child.is_some() {
        return Err(AppError::Validation("frpc laeuft bereits".to_string()));
    }

    let config_str = config_path
        .to_str()
        .ok_or_else(|| AppError::Validation("Ungültiger Konfigurationspfad".to_string()))?;

    let shell = app.shell();
    let command = shell
        .sidecar("frpc")
        .map_err(|e| AppError::Connection(format!("frpc-Sidecar nicht gefunden: {e}")))?;

    let (mut rx, child) = command
        .args(["-c", config_str])
        .spawn()
        .map_err(|e| AppError::Connection(format!("frpc konnte nicht gestartet werden: {e}")))?;

    // `child` holds the process handle of frpc, so its pid names this frpc even if it already
    // ended.
    #[cfg(windows)]
    end_with_this_process(child.pid());

    // Tag this spawn with a generation. A stop→start restart kills the old process and spawns a
    // new one, but the killed process's Terminated event arrives asynchronously — often AFTER
    // the new spawn. Without this check its log task would wipe the NEW tunnel's child (the
    // handle is dropped so the process keeps running un-killable, status shows "disconnected",
    // and a re-start fails on the taken visitor port) (4.29).
    guard.generation += 1;
    let my_gen = guard.generation;

    // Log frpc output in background
    let app_handle = app.clone();
    let state_for_task = state.clone();
    tauri::async_runtime::spawn(async move {
        use tauri_plugin_shell::process::CommandEvent;
        while let Some(event) = rx.recv().await {
            match event {
                CommandEvent::Stdout(line) => {
                    let line = String::from_utf8_lossy(&line);
                    log::info!("[frpc stdout] {line}");
                    if let Ok(mut guard) = state_for_task.lock() {
                        guard.observe_log(my_gen, &line);
                    }
                }
                CommandEvent::Stderr(line) => {
                    let line = String::from_utf8_lossy(&line);
                    log::warn!("[frpc stderr] {line}");
                    if let Ok(mut guard) = state_for_task.lock() {
                        guard.observe_log(my_gen, &line);
                    }
                }
                CommandEvent::Terminated(payload) => {
                    log::warn!("[frpc] Prozess beendet: {:?}", payload);
                    // Reconcile the shared state so a stale `child` doesn't block a
                    // later restart with "frpc laeuft bereits". The lock waits for
                    // start_frpc to finish its own guard first (same mutex).
                    // Only reconcile and announce if this is still the current process — a
                    // stale Terminated event from a restarted-away process must neither wipe
                    // the new child (4.29) nor mark the running tunnel disconnected (R-0247).
                    // A poisoned lock leaves the generation unknown, so it announces as before.
                    let current = match state_for_task.lock() {
                        Ok(mut guard) => guard.reconcile_terminated(my_gen),
                        Err(_) => true,
                    };
                    if current {
                        let _ = app_handle.emit("frpc-terminated", payload.code);
                    }
                }
                CommandEvent::Error(err) => {
                    log::error!("[frpc error] {}", err);
                    // Same rule as Terminated: only the current process may announce, and a
                    // poisoned lock leaves the generation unknown, so it announces as before.
                    let current = match state_for_task.lock() {
                        Ok(guard) => guard.is_current(my_gen),
                        Err(_) => true,
                    };
                    if current {
                        let _ = app_handle.emit("frpc-error", err);
                    }
                }
                _ => {}
            }
        }
    });

    guard.child = Some(child);
    guard.visitor_name = Some(applied.who.username.clone());
    guard.connected_since = Some(chrono::Utc::now().to_rfc3339());
    guard.applied = Some(applied);
    guard.login = Some(TunnelLogin::Connecting);

    Ok(())
}

/// The sign-in after `line` of frpc's log, from `now`. The lines are those of frp v0.72.0's
/// login loop (`client/service.go`, `loopLoginUntilSuccess`), no documented contract, so a
/// test pins them. frpc writes "try to connect" before every attempt: after a failed one the
/// state stays "no contact" until an attempt succeeds, and only a lost sign-in goes back to
/// "connecting".
fn login_after(now: TunnelLogin, line: &str) -> TunnelLogin {
    if line.contains("login to server success") {
        TunnelLogin::LoggedIn
    } else if line.contains("connect to server error") {
        TunnelLogin::NoContact
    } else if line.contains("try to connect to server") && now == TunnelLogin::LoggedIn {
        TunnelLogin::Connecting
    } else {
        now
    }
}

/// Puts frpc (`pid`) into the job object of this process, so Windows ends frpc when this process
/// ends, on any path ("End task" and crashes too): frpc does not end with the process that started
/// it, and Windows has no SIGPIPE to end it at its next log line. If that fails, frpc runs on as
/// before and the first reconciliation of the next start stops it.
#[cfg(windows)]
fn end_with_this_process(pid: u32) {
    // A static is never dropped: the handle stays open while this process lives, only this
    // process holds it, and Windows closes it when the process ends.
    static JOB: std::sync::OnceLock<std::io::Result<std::os::windows::io::OwnedHandle>> =
        std::sync::OnceLock::new();
    let assigned = match JOB.get_or_init(kill_on_close_job) {
        Ok(job) => assign_to_job(job, pid).map_err(|e| format!("not assigned to the job: {e}")),
        Err(e) => Err(format!("no job object: {e}")),
    };
    if let Err(e) = assigned {
        log::warn!("[frpc] frpc (pid {pid}) does not end with this process, {e}");
    }
}

/// A new job object whose processes Windows ends when its last handle closes. The handle is not
/// inheritable: a child of this process holding it would keep the job, and frpc, alive.
#[cfg(windows)]
fn kill_on_close_job() -> std::io::Result<std::os::windows::io::OwnedHandle> {
    use std::os::windows::io::{AsRawHandle, FromRawHandle, OwnedHandle};
    use windows::core::PCWSTR;
    use windows::Win32::Foundation::HANDLE;
    use windows::Win32::System::JobObjects::{
        CreateJobObjectW, JobObjectExtendedLimitInformation, SetInformationJobObject,
        JOBOBJECT_EXTENDED_LIMIT_INFORMATION, JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
    };

    // SAFETY: no security attributes (the handle is not inheritable) and no name; the call reads
    // nothing else.
    let job = unsafe { CreateJobObjectW(None, PCWSTR::null()) }?;
    // SAFETY: CreateJobObjectW succeeded, so the handle is open, and nothing else owns it.
    let job = unsafe { OwnedHandle::from_raw_handle(job.0) };
    let mut limits = JOBOBJECT_EXTENDED_LIMIT_INFORMATION::default();
    limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
    // SAFETY: `job` is open, `limits` is the struct the class names, lives across the call, and
    // the length is its size.
    unsafe {
        SetInformationJobObject(
            HANDLE(job.as_raw_handle()),
            JobObjectExtendedLimitInformation,
            std::ptr::from_ref(&limits).cast(),
            std::mem::size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>() as u32,
        )
    }?;
    Ok(job)
}

/// Puts the process `pid` into `job`.
#[cfg(windows)]
fn assign_to_job(job: &std::os::windows::io::OwnedHandle, pid: u32) -> std::io::Result<()> {
    use std::os::windows::io::{AsRawHandle, FromRawHandle, OwnedHandle};
    use windows::Win32::Foundation::HANDLE;
    use windows::Win32::System::JobObjects::AssignProcessToJobObject;
    use windows::Win32::System::Threading::{OpenProcess, PROCESS_SET_QUOTA, PROCESS_TERMINATE};

    // SAFETY: the call takes plain values and returns a new handle or an error.
    let process = unsafe { OpenProcess(PROCESS_SET_QUOTA | PROCESS_TERMINATE, false, pid) }?;
    // SAFETY: OpenProcess succeeded, so the handle is open, and nothing else owns it; dropping it
    // closes it.
    let process = unsafe { OwnedHandle::from_raw_handle(process.0) };
    // SAFETY: both handles are open across the call.
    unsafe {
        AssignProcessToJobObject(HANDLE(job.as_raw_handle()), HANDLE(process.as_raw_handle()))
    }?;
    Ok(())
}

/// Stop the running frpc process and remove its runtime files: they lie only while it runs. The
/// process stops even if they cannot go; the error then says so, and the log too, as the stops on
/// a sign-in change and at exit drop the error.
pub fn stop_frpc(state: &FrpcState) -> Result<(), AppError> {
    let mut guard = state.lock().unwrap_or_else(|e| e.into_inner()); // recover poison (2.84)
    if let Some(child) = guard.retire() {
        let _ = child.kill();
    }
    match &guard.run_dir {
        Some(run_dir) => empty_run_dir(run_dir).inspect_err(|e| log::warn!("[frpc] {e}")),
        None => Ok(()),
    }
}

/// Get current tunnel status.
pub fn tunnel_status(state: &FrpcState) -> TunnelStatus {
    let guard = state.lock().unwrap_or_else(|e| e.into_inner());
    TunnelStatus {
        running: guard.child.is_some(),
        visitor_name: guard.visitor_name.clone(),
        connected_since: guard.connected_since.clone(),
        visitors: guard.visitors(),
        bindings: guard.bindings(),
        login: guard.login,
    }
}

/// Where the visitors of the running frpc listen, if it runs for `who`: the bindings a stored
/// password and the tunnel resolution may use. Empty while none runs and while it runs for
/// another sign-in.
pub fn bindings_for(state: &FrpcState, who: &SignedIn) -> Vec<VisitorBinding> {
    let guard = state.lock().unwrap_or_else(|e| e.into_inner()); // recover poison (2.84)
    guard
        .applied
        .as_ref()
        .filter(|applied| same_sign_in(&applied.who, who))
        .map(|applied| applied.bindings.clone())
        .unwrap_or_default()
}

/// Whether `a` and `b` are the same user on the same server, as
/// [`SessionState::ensure_signed_in`] compares them.
fn same_sign_in(a: &SignedIn, b: &SignedIn) -> bool {
    a.server_url == b.server_url && a.username == b.username
}

/// A client for frpc's admin API on loopback. An own one: no proxy may see the password, it
/// follows no redirect, and a call that hangs past `timeout` counts as failed.
fn admin_api_client(timeout: Duration) -> Result<reqwest::Client, AppError> {
    let client = crate::http_client::with_timeouts(reqwest::Client::builder())
        .no_proxy()
        .redirect(reqwest::redirect::Policy::none())
        .timeout(timeout)
        .build()?;
    Ok(client)
}

/// Ask the running frpc to reload its config file through its admin API on loopback.
async fn request_reload(head: &LocalHead) -> Result<(), AppError> {
    let response = admin_api_client(RELOAD_TIMEOUT)?
        .get(format!("http://127.0.0.1:{}/api/reload", head.port))
        .basic_auth(ADMIN_API_USER, Some(head.password.as_str()))
        .send()
        .await?;
    if !response.status().is_success() {
        return Err(AppError::Connection(format!(
            "frpc reload answered {}",
            response.status()
        )));
    }
    Ok(())
}

/// Ask the frpc behind `head` to stop through its admin API on loopback.
async fn request_stop(head: &LocalHead) -> Result<(), AppError> {
    let response = admin_api_client(STOP_TIMEOUT)?
        .post(format!("http://127.0.0.1:{}/api/stop", head.port))
        .basic_auth(ADMIN_API_USER, Some(head.password.as_str()))
        .send()
        .await?;
    if !response.status().is_success() {
        return Err(AppError::Connection(format!(
            "frpc stop answered {}",
            response.status()
        )));
    }
    Ok(())
}

/// The local head in `config`, the text of a frpc config: `webServer` exactly as
/// [`with_local_head`] writes it, on 127.0.0.1 for [`ADMIN_API_USER`] with a port from 1 to 65535
/// and a hex password, and nothing else in it. The error never holds the password.
fn local_head_in(config: &str) -> Result<LocalHead, AppError> {
    let parsed: toml::Value =
        toml::from_str(config).map_err(|e| parse_error("frpc config", config, &e))?;
    let web_server = parsed.get("webServer").and_then(toml::Value::as_table);
    let port = web_server
        .and_then(|table| table.get("port"))
        .and_then(toml::Value::as_integer)
        .and_then(|port| u16::try_from(port).ok())
        .filter(|&port| port != 0);
    let password = web_server
        .and_then(|table| table.get("password"))
        .and_then(toml::Value::as_str)
        .filter(|password| !password.is_empty() && password.bytes().all(|b| b.is_ascii_hexdigit()));
    match (web_server, port, password) {
        (Some(web_server), Some(port), Some(password))
            if *web_server == admin_api(port, password) =>
        {
            Ok(LocalHead {
                port,
                password: Zeroizing::new(password.to_string()),
            })
        }
        _ => Err(AppError::Validation(
            "frpc config: webServer is not the desktop's local head".to_string(),
        )),
    }
}

/// The local head in the `visitor.toml` an earlier process of this workspace left in `run_dir`;
/// `None`, logged without the password, if there is none or it is not the desktop's.
fn head_left_behind(run_dir: &Path) -> Option<LocalHead> {
    // Like `empty_run_dir`, before anything is read: a symlink or a junction is no run dir of ours.
    if let Ok(meta) = std::fs::symlink_metadata(run_dir) {
        if !meta.is_dir() {
            log::warn!(
                "[frpc] {} is a symlink, a junction or a file, not a run dir: no frpc left behind to stop",
                run_dir.display()
            );
            return None;
        }
    }
    let path = run_dir.join(VISITOR_CONFIG);
    let head = match std::fs::read_to_string(&path) {
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => {
            log::info!("[frpc] no frpc config left behind in {}", run_dir.display());
            return None;
        }
        read => read
            .map_err(AppError::from)
            .and_then(|config| local_head_in(&config)),
    };
    head.inspect_err(|e| {
        log::warn!(
            "[frpc] {} names no frpc left behind to stop: {e}",
            path.display()
        )
    })
    .ok()
}

/// Stop the frpc an aborted earlier process of this workspace left running behind `head`, and
/// wait up to [`STOP_TIMEOUT`] for its admin port to close: then it has ended and let go of the
/// visitors' ports too. A failure is logged only; there is no frpc any more, or the one there is
/// not ours.
async fn stop_left_behind(head: &LocalHead) {
    if let Err(e) = request_stop(head).await {
        log::warn!(
            "[frpc] the frpc left behind on admin port {} was not stopped: {e}",
            head.port
        );
        return;
    }
    let closed = async {
        let admin_port = (std::net::Ipv4Addr::LOCALHOST, head.port);
        while tokio::net::TcpStream::connect(admin_port).await.is_ok() {
            tokio::time::sleep(Duration::from_millis(50)).await;
        }
    };
    match tokio::time::timeout(STOP_TIMEOUT, closed).await {
        Ok(()) => log::info!(
            "[frpc] stopped the frpc left behind on admin port {}",
            head.port
        ),
        Err(_) => log::warn!(
            "[frpc] the admin port {} of the stopped frpc left behind did not close within {}s",
            head.port,
            STOP_TIMEOUT.as_secs()
        ),
    }
}

/// Give every visitor of `config` its local port from the port map and rewrite it to listen there
/// (see [`remap_visitors`]). The port map's file lock and bind tests run on a blocking thread;
/// `recheck` as [`PortRegistry::assign`] takes it.
async fn assign_ports(
    ctx: &AppContext,
    config: &mut toml::Value,
    recheck: bool,
) -> Result<Vec<VisitorBinding>, AppError> {
    let wanted = visitor_ports(config);
    // The ports belong to the workspace of this process; the launcher has none and gets none.
    let workspace_id = ctx.workspace()?.id.to_string();
    let registry = PortRegistry::new(ctx.base());
    let assigned = tauri::async_runtime::spawn_blocking(move || {
        registry.assign(&workspace_id, &wanted, recheck)
    })
    .await
    .map_err(|e| AppError::Io(std::io::Error::other(format!("port map: {e}"))))??;
    // assign answers for every visitor visitor_ports lists, and remap_visitors asks for exactly
    // those, so the server port below never stands in for a local one.
    Ok(remap_visitors(config, &|name, server_port| {
        assigned
            .iter()
            .find(|(assigned, _)| assigned == name)
            .map_or(server_port, |&(_, local_port)| local_port)
    }))
}

/// Bring frpc in line with `server_toml`, the user's visitor TOML as fetched and named
/// ([`named_server_toml`]); `None` means no
/// tunnels and stops frpc. `since` is the generation before the fetch: a stop since then wins and
/// nothing starts. A TOML the allow-list rejects leaves the running frpc alone. frpc gets the
/// visitors at their local ports from the port map, and the comparison with the running frpc is on
/// that rewritten TOML. `who` is the sign-in the TOML was fetched for: a frpc that runs for
/// another one restarts, whatever the TOML. The runtime files in the sidecar's run dir lie only
/// while a frpc runs (see [`Sidecar::run_dir`]).
async fn reconcile(
    ctx: &AppContext,
    state: &FrpcState,
    sidecar: &impl Sidecar,
    server_toml: Option<&str>,
    who: SignedIn,
    since: u64,
) -> Result<RefreshOutcome, AppError> {
    // The start of the process cleaned up already (`clean_at_start`); this is for one where that
    // failed.
    clean_left_behind(state, sidecar.run_dir(), sidecar.data_dir()).await?;
    let outcome = bring_in_line(ctx, state, sidecar, server_toml, who, since).await;
    // A stop meanwhile, a failed write or spawn: the files of a frpc that does not run go. Not
    // while one runs: a reload has it read its config again.
    let guard = state.lock().unwrap_or_else(|e| e.into_inner()); // recover poison (2.84)
    let emptied = match (&guard.applied, &guard.run_dir) {
        (None, Some(run_dir)) => empty_run_dir(run_dir),
        _ => Ok(()),
    };
    let outcome = outcome?;
    emptied?;
    Ok(outcome)
}

/// Clean up, once per process, what an earlier process of this workspace that ended without a
/// stop (a crash, a kill) left in `run_dir`, and the runtime files of versions before workspaces
/// in the app data dir `data_dir`. Its frpc goes first, should it still run: frpc does not end with
/// the process that started it, and it keeps the tunnels of its sign-in open and the visitors'
/// ports taken. The head in its visitor.toml reaches exactly that frpc, the password is its own.
/// The caller holds the [`RefreshLock`]: no reconciliation writes meanwhile.
async fn clean_left_behind(
    state: &FrpcState,
    run_dir: &Path,
    data_dir: &Path,
) -> Result<(), AppError> {
    // No guard across the await.
    let left_behind = {
        let guard = state.lock().unwrap_or_else(|e| e.into_inner()); // recover poison (2.84)
        if guard.run_dir.is_none() {
            head_left_behind(run_dir)
        } else {
            None
        }
    };
    if let Some(head) = left_behind {
        stop_left_behind(&head).await;
    }
    let mut guard = state.lock().unwrap_or_else(|e| e.into_inner()); // recover poison (2.84)
    if guard.run_dir.is_none() {
        // No frpc of this process ran yet, so what lies there is left from one that ended
        // without a stop.
        empty_run_dir(run_dir)?;
        remove_legacy_runtime_files(data_dir);
        guard.run_dir = Some(run_dir.to_path_buf());
    }
    Ok(())
}

/// Removes `run/` of the workspace in the roaming app data dir, where versions before this one
/// kept the runtime files on Windows; `run_dir` is the one in use now. Nothing to do where both
/// are the same, as on Linux and macOS. A failure is logged only.
async fn remove_roaming_run_dir(ctx: &AppContext, run_dir: &Path) {
    let Ok(workspace) = ctx.workspace() else {
        return;
    };
    let old = workspace.run_dir(ctx.base());
    if old != run_dir {
        // Its frpc first: without the config in it nothing finds that frpc's admin port any more.
        if let Some(head) = head_left_behind(&old) {
            stop_left_behind(&head).await;
        }
        // A symlink here goes itself; remove_dir_all does not follow it.
        log_unless_gone(&old, std::fs::remove_dir_all(&old));
    }
}

/// Clean up at the start of a workspace process, before any sign-in: what an earlier process of
/// the workspace left behind ([`clean_left_behind`]) would otherwise lie until the first
/// reconciliation, and its frpc would keep the tunnels open until then.
pub async fn clean_at_start(
    ctx: &AppContext,
    state: &FrpcState,
    lock: &RefreshLock,
) -> Result<(), AppError> {
    let _serial = lock.0.lock().await;
    let run_dir = runtime_dir(ctx)?;
    remove_roaming_run_dir(ctx, &run_dir).await;
    clean_left_behind(state, &run_dir, ctx.base()).await
}

/// Stop frpc and end the app in order on SIGTERM, SIGINT or SIGHUP, as on a close of its window:
/// otherwise the signal ends the process and frpc runs on with the runtime files in place.
#[cfg(unix)]
pub async fn stop_on_signal(app: tauri::AppHandle, state: FrpcState) {
    use tokio::signal::unix::{signal, SignalKind};
    let streams = [
        SignalKind::terminate(),
        SignalKind::interrupt(),
        SignalKind::hangup(),
    ]
    .map(signal);
    let [Ok(mut term), Ok(mut int), Ok(mut hup)] = streams else {
        log::warn!("[frpc] no handler for SIGTERM, SIGINT and SIGHUP: frpc outlives such a signal");
        return;
    };
    tokio::select! {
        _ = term.recv() => {}
        _ = int.recv() => {}
        _ = hup.recv() => {}
    }
    log::info!("[frpc] signal received: stopping frpc and ending the app");
    let _ = stop_frpc(&state);
    app.exit(0);
    // The handlers stay installed: a second signal has to end a process whose exit hangs.
    tokio::select! {
        _ = term.recv() => {}
        _ = int.recv() => {}
        _ = hup.recv() => {}
    }
    std::process::exit(1);
}

/// [`reconcile`] without the runtime files.
async fn bring_in_line(
    ctx: &AppContext,
    state: &FrpcState,
    sidecar: &impl Sidecar,
    server_toml: Option<&str>,
    who: SignedIn,
    since: u64,
) -> Result<RefreshOutcome, AppError> {
    let Some(server_toml) = server_toml else {
        stop_frpc(state)?;
        return Ok(RefreshOutcome::Stopped);
    };
    let mut server = validate_named_toml(server_toml)?;

    let frpc_runs = {
        let guard = state.lock().unwrap_or_else(|e| e.into_inner()); // recover poison (2.84)
        if guard.generation != since {
            return Ok(RefreshOutcome::Stopped);
        }
        guard.applied.is_some()
    };
    // While no frpc of ours runs, nothing of ours holds the visitors' ports: one that does not
    // bind now went to someone else and moves.
    let bindings = assign_ports(ctx, &mut server, !frpc_runs).await?;
    let config = toml::to_string(&server)
        .map_err(|e| AppError::Validation(format!("visitor.toml does not serialize: {e}")))?;
    let next = Remapped { server, bindings };

    let (plan, head) = {
        let mut guard = state.lock().unwrap_or_else(|e| e.into_inner()); // recover poison (2.84)
        if guard.generation != since {
            return Ok(RefreshOutcome::Stopped);
        }
        let plan = match guard.applied.as_ref() {
            // A frpc of another sign-in neither reloads nor stays as it is: `Applied` would then
            // hold the visitors of `who` under that other sign-in.
            Some(applied) if !same_sign_in(&applied.who, &who) => RefreshPlan::Restart,
            applied => plan_refresh(applied.map(|applied| &applied.server), &next.server),
        };
        if let (RefreshPlan::Unchanged, Some(applied)) = (&plan, guard.applied.as_mut()) {
            // frpc keeps its ports; a server port may have moved behind one.
            applied.bindings = next.bindings;
            return Ok(RefreshOutcome::Unchanged);
        }
        (
            plan,
            guard.applied.as_ref().map(|applied| applied.head.clone()),
        )
    };

    match (plan, head) {
        (RefreshPlan::Unchanged, _) => Ok(RefreshOutcome::Unchanged),
        (RefreshPlan::Reload, Some(head)) => {
            reload(state, sidecar, &config, next, who, head, since).await
        }
        (RefreshPlan::Start, _) => start_fresh(
            state,
            sidecar,
            &config,
            next,
            who,
            since,
            RefreshOutcome::Started,
        ),
        (RefreshPlan::Restart | RefreshPlan::Reload, _) => start_fresh(
            state,
            sidecar,
            &config,
            next,
            who,
            since,
            RefreshOutcome::Restarted,
        ),
    }
}

/// Write `config`, the rewritten server TOML, behind the running frpc's own head and have it
/// reload; it takes the visitors from the file. A failed reload restarts frpc with a new head.
/// The running frpc runs for `who` already ([`reconcile`]).
async fn reload(
    state: &FrpcState,
    sidecar: &impl Sidecar,
    config: &str,
    next: Remapped,
    who: SignedIn,
    head: LocalHead,
    since: u64,
) -> Result<RefreshOutcome, AppError> {
    sidecar.write(config, &head)?;
    if let Err(e) = request_reload(&head).await {
        log::warn!("[frpc] reload failed, restarting: {e}");
        return start_fresh(
            state,
            sidecar,
            config,
            next,
            who,
            since,
            RefreshOutcome::Restarted,
        );
    }

    let mut guard = state.lock().unwrap_or_else(|e| e.into_inner()); // recover poison (2.84)
    if guard.generation != since {
        return Ok(RefreshOutcome::Stopped);
    }
    if let Some(applied) = guard.applied.as_mut() {
        applied.server = next.server;
        applied.bindings = next.bindings;
    }
    Ok(RefreshOutcome::Reloaded)
}

/// Stop whatever frpc runs and start one for `who` on `config`, the rewritten server TOML, with a
/// new head, reporting `outcome` — unless a stop came in since `since`, then nothing starts.
fn start_fresh(
    state: &FrpcState,
    sidecar: &impl Sidecar,
    config: &str,
    next: Remapped,
    who: SignedIn,
    since: u64,
    outcome: RefreshOutcome,
) -> Result<RefreshOutcome, AppError> {
    let head = LocalHead::fresh()?;
    sidecar.write(config, &head)?;

    let mut guard = state.lock().unwrap_or_else(|e| e.into_inner()); // recover poison (2.84)
    if guard.generation != since {
        return Ok(RefreshOutcome::Stopped);
    }
    if let Some(child) = guard.retire() {
        let _ = child.kill();
    }
    let applied = Applied {
        server: next.server,
        bindings: next.bindings,
        head,
        who,
    };
    sidecar.spawn(state, &mut guard, applied)?;
    Ok(outcome)
}

/// One reconciliation: fetch the visitor bundle and bring frpc in line with it — start, restart,
/// reload or leave it; no tunnels (404, or 403: access refused, then named in `refused`) stop
/// it. A failure before that (network, 5xx, a 401 the refresh could not cure, a session that
/// changed meanwhile) leaves the running frpc alone. The fetch goes to the signed-in server
/// with the session's current access token (see [`auth::authenticated_get`]).
pub async fn refresh_tunnel(
    ctx: &AppContext,
    app: tauri::AppHandle,
    state: FrpcState,
    lock: &RefreshLock,
    session: &SessionState,
) -> Result<TunnelRefresh, AppError> {
    let _serial = lock.0.lock().await;
    let since = state.lock().unwrap_or_else(|e| e.into_inner()).generation;
    let run_dir = runtime_dir(ctx)?;
    let (reply, who) = fetch_visitor_bundle(ctx, session).await?;
    let sidecar = AppSidecar {
        ctx,
        app: &app,
        run_dir,
    };
    let server_toml = reply.bundle.as_ref().map(named_server_toml).transpose()?;
    let outcome = reconcile(ctx, &state, &sidecar, server_toml.as_deref(), who, since).await?;
    Ok(TunnelRefresh {
        status: tunnel_status(&state),
        outcome,
        refused: reply.refused,
    })
}

#[cfg(test)]
mod tests;
