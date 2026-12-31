// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//! What the server sends for the visitors and what of it frpc gets: the allow-list, the ports of
//! this device, and the head of the config that is the app's own.

use serde::Deserialize;
use zeroize::{Zeroize, Zeroizing};

use crate::auth;
use crate::context::AppContext;
use crate::error::AppError;
use crate::models::VisitorBinding;
use crate::session::{SessionState, SignedIn};

/// A server TOML the allow-list admitted, its visitors rewritten to their local ports (see
/// [`remap_visitors`]), and where each went.
pub(super) struct Remapped {
    pub(super) server: toml::Value,
    pub(super) bindings: Vec<VisitorBinding>,
}

/// The desktop's own part of frpc's config: the loopback port of frpc's admin API and its
/// password.
#[derive(Clone)]
pub(super) struct LocalHead {
    pub(super) port: u16,
    pub(super) password: Zeroizing<String>,
}

impl LocalHead {
    /// A head for a new frpc: a free loopback port and a new password. Every start takes a new
    /// one, a restart after a failed reload included; no head outlives its process.
    pub(super) fn fresh() -> Result<Self, AppError> {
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

/// The `name` of every visitor in a server TOML.
pub(super) fn visitor_names(config: &toml::Value) -> Vec<String> {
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
pub(super) fn visitor_ports(config: &toml::Value) -> Vec<(String, u16)> {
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
pub(super) fn remap_visitors(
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
pub(super) struct VisitorBundle {
    pub(super) toml: String,
    // The server no longer ships PKI material (F2/F3: D6 — the server holds no
    // signing capability). The visitor presents the desktop's own enrolled
    // identity instead; any `pki` field the server still sends is ignored.
    /// The name only the frps leaf carries, see [`named_server_toml`]. A server before R-1121
    /// sends none.
    #[serde(default)]
    pub(super) frps_tls_name: Option<String>,
}

/// The DNS name only the frps leaf carries (R-1112). Counterparts: `FRPS_TLS_NAME` in
/// apps/ca-issuer/app/config.py and apps/server/app/modules/frp/generate_router.py,
/// `frpsTLSName` in apps/agent/internal/frpc/rewrite.go.
pub(super) const FRPS_TLS_NAME: &str = "frps.adminhelper.invalid";

/// The server TOML of `bundle` as the desktop runs it (R-1121): checked against the allow-list,
/// which keeps refusing a `serverName` in `transport.tls`, and then, if the bundle names the frps
/// leaf, with that name as `transport.tls.serverName`, so frpc takes only a frps certificate that
/// carries it. The one name allowed is [`FRPS_TLS_NAME`]; any other refuses the bundle. A bundle
/// without the name, from an older server, stays as it is, so an update cuts no tunnel off.
pub(super) fn named_server_toml(bundle: &VisitorBundle) -> Result<String, AppError> {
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
pub(super) struct BundleReply {
    pub(super) bundle: Option<VisitorBundle>,
    pub(super) refused: Option<u16>,
}

/// Fetch the visitor bundle from the server. TOML only — the server no longer
/// ships PKI (D6); the identity comes from enrollment. Comes with the sign-in it was fetched
/// for; a bundle that arrives after that user signed out, or after someone else signed in, is
/// refused, so frpc never takes over the tunnels of a session that is gone.
pub(super) async fn fetch_visitor_bundle(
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
pub(super) async fn bundle_from(response: reqwest::Response) -> Result<BundleReply, AppError> {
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
pub(super) fn carries_bundle(status: reqwest::StatusCode) -> Result<bool, AppError> {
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
pub(super) const NO_IDENTITY_HINT: &str =
    "No mTLS certificate on this device — enroll it with a one-time \
     enrollment token from your administrator first, then start the tunnel.";

/// Replace the server's `{{IDENTITY_DIR}}` placeholder in the three file paths of
/// `transport.tls` of a parsed visitor TOML with the absolute identity dir the desktop exported
/// its mTLS material into. Every other value stays as it is, a placeholder in it included.
///
/// In the value, not the text: the serializer then writes the dir as a valid TOML string, the
/// backslashes of a Windows path (`\U` of `C:\Users`, `\A` of `\AppData`) and a `'` of a Windows
/// user name included.
pub(super) fn rewrite_identity_paths(config: &mut toml::Value, abs_identity_dir: &str) {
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
pub(super) fn validate_visitor_toml(toml_str: &str) -> Result<toml::Value, AppError> {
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
pub(super) fn validate_named_toml(toml_str: &str) -> Result<toml::Value, AppError> {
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
pub(super) fn parse_error(what: &str, text: &str, error: &toml::de::Error) -> AppError {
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
pub(super) const ADMIN_API_USER: &str = "adminhelper";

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
pub(super) fn with_local_head(
    server_toml: &str,
    port: u16,
    password: &str,
) -> Result<String, AppError> {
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
pub(super) fn admin_api(port: u16, password: &str) -> toml::Table {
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
pub(super) fn frpc_config(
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

/// The root table without `visitors`: everything frp takes only at start.
pub(super) fn common_part(config: &toml::Value) -> Option<toml::Table> {
    let mut root = config.as_table()?.clone();
    root.remove("visitors");
    Some(root)
}
