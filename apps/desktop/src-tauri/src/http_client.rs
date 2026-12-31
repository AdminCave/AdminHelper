// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//! Central TLS client factory. Previously this lived in [`crate::auth`], which
//! made that module both the session store AND the client factory — while
//! `enrollment`, `sync`, `notifications` and the api proxy all reached back into
//! `auth` just to build a client. Hosting the factory on its own leaves `auth`
//! with only session concerns and lets every caller depend on this leaf instead.

use crate::context::AppContext;
use crate::error::AppError;
use std::sync::{LazyLock, Mutex};
use std::time::Duration;
use zeroize::Zeroizing;

/// The client cache of a context. Rebuilding the client per request means an empty connection
/// pool — every request pays a fresh TCP+TLS handshake and keep-alive is useless. The device
/// identity it needs comes from what `enrollment` read once (R-0644), not from the keyring. The
/// cached client (a cheap Arc clone) keeps a warm pool. The key covers the trust-anchor inputs; an
/// identity/pin change invalidates it explicitly via [`ClientCache::invalidate`], because
/// `is_enrolled()` alone can't see a client-cert swap (5.1).
///
/// One cached client and the count of invalidations. A client is built outside the lock, from
/// trust material read before; an invalidation while it is built makes that material stale, so
/// the client then serves its own call only and is not kept.
#[derive(Default)]
pub struct ClientCache(Mutex<CacheSlot>);

#[derive(Default)]
struct CacheSlot {
    generation: u64,
    entry: Option<(String, reqwest::Client)>,
}

impl ClientCache {
    /// Read before the trust material a client is built from, for [`ClientCache::keep`].
    fn generation(&self) -> u64 {
        self.0.lock().unwrap().generation
    }

    fn cached(&self, key: &str) -> Option<reqwest::Client> {
        match self.0.lock().unwrap().entry.as_ref() {
            Some((cached_key, client)) if cached_key == key => Some(client.clone()),
            _ => None,
        }
    }

    /// Keep `client` under `key`, unless the cache was invalidated since `generation`.
    fn keep(&self, generation: u64, key: String, client: &reqwest::Client) {
        let mut slot = self.0.lock().unwrap();
        if slot.generation == generation {
            slot.entry = Some((key, client.clone()));
        }
    }

    /// Drop the cached client so the next [`build_client`] rebuilds it. Must be called on any
    /// change to the trust material the client bakes in: the enrollment identity (store/clear) or
    /// a TOFU pin reset — `is_enrolled()` in the cache key can't distinguish a cert swap on its
    /// own (5.1).
    pub fn invalidate(&self) {
        let mut slot = self.0.lock().unwrap();
        slot.generation += 1;
        slot.entry = None;
    }
}

/// Connect timeout: cap the TCP/TLS handshake so a DROP firewall / SYN blackhole can't
/// make login/enroll/proxy await forever (4.2).
const CONNECT_TIMEOUT: Duration = Duration::from_secs(10);
/// Read (not client-global) timeout: a request stalls out after this, but the SSE
/// notification stream survives — the server's 15 s heartbeat comment keeps it well under
/// this cap. A client-global `timeout()` would instead tear the stream down every cycle.
const READ_TIMEOUT: Duration = Duration::from_secs(45);

/// Apply the shared connect/read timeouts, the redirect policy and the public-CA TLS config.
/// Every client build path routes through this so no reqwest client is ever built without a
/// timeout (4.2), nor without a TLS config: reqwest runs without a crypto provider of its own.
/// The TOFU and mTLS paths replace the TLS config with theirs afterwards.
pub fn with_timeouts(builder: reqwest::ClientBuilder) -> reqwest::ClientBuilder {
    builder
        .connect_timeout(CONNECT_TIMEOUT)
        .read_timeout(READ_TIMEOUT)
        .redirect(same_origin_redirects())
        .tls_backend_preconfigured(PUBLIC_CA_TLS.clone())
}

/// As many redirects as reqwest's default policy follows.
const MAX_REDIRECTS: usize = 10;

/// Redirects only on the origin (scheme, host, port) of the request (R-2040): another host must
/// not get a request meant for the server, nor an https request turn into http. A redirect
/// elsewhere fails the request.
fn same_origin_redirects() -> reqwest::redirect::Policy {
    reqwest::redirect::Policy::custom(|attempt| {
        // `previous` starts with the request itself, which is no redirect.
        if attempt.previous().len() > MAX_REDIRECTS {
            attempt.error("too many redirects")
        } else if follows(attempt.previous(), attempt.url()) {
            attempt.follow()
        } else {
            attempt.error("redirect to another origin refused")
        }
    })
}

fn follows(previous: &[reqwest::Url], next: &reqwest::Url) -> bool {
    previous
        .first()
        .is_some_and(|request| request.origin() == next.origin())
}

/// Full validation against the webpki roots, on ring; an unknown issuer names the presented
/// certificate (`tofu::PublicCaVerifier`, R-2041).
static PUBLIC_CA_TLS: LazyLock<rustls::ClientConfig> = LazyLock::new(|| {
    let roots = rustls::RootCertStore {
        roots: webpki_roots::TLS_SERVER_ROOTS.to_vec(),
    };
    rustls::ClientConfig::builder_with_provider(crate::tofu::ring_provider())
        .with_safe_default_protocol_versions()
        .expect("ring supports the default TLS versions")
        .dangerous()
        .with_custom_certificate_verifier(std::sync::Arc::new(crate::tofu::PublicCaVerifier::new(
            roots,
        )))
        .with_no_client_auth()
});

/// The most an answer of the login, account, refresh, enrollment and renewal routes may hold: a
/// few tokens or certificates.
pub const MAX_AUTH_ANSWER: usize = 64 * 1024;

/// The most an answer passed through to the webview may hold (R-2164).
pub const MAX_PROXY_ANSWER: usize = 16 * 1024 * 1024;

/// How long reading one body may take as a whole. [`READ_TIMEOUT`] bounds the wait for each
/// chunk only, so an answer that drips stays under it and would hold the fetch open.
const BODY_DEADLINE: Duration = Duration::from_secs(120);

/// The body of `response`, for "the `what` could not be loaded" errors. A body over `max_bytes`
/// is refused by its declared length before any of it is read, else as soon as more has arrived;
/// one that takes longer than [`BODY_DEADLINE`] is refused too. No error quotes the answer.
pub async fn read_bounded(
    response: reqwest::Response,
    max_bytes: usize,
    what: &str,
) -> Result<Vec<u8>, AppError> {
    read_within(response, max_bytes, what, BODY_DEADLINE).await
}

/// The JSON of `response`, read as [`read_bounded`] reads it.
pub async fn read_json<T: serde::de::DeserializeOwned>(
    response: reqwest::Response,
    max_bytes: usize,
    what: &str,
) -> Result<T, AppError> {
    // It may carry a token.
    let body = Zeroizing::new(read_bounded(response, max_bytes, what).await?);
    Ok(serde_json::from_slice(&body)?)
}

/// The text of an error answer, read as [`read_bounded`] reads it; one that cannot be read in
/// full counts as empty, as an unreadable error body always did.
pub async fn error_text(response: reqwest::Response, max_bytes: usize) -> String {
    read_bounded(response, max_bytes, "error answer")
        .await
        .map(|body| String::from_utf8_lossy(&body).into_owned())
        .unwrap_or_default()
}

async fn read_within(
    mut response: reqwest::Response,
    max_bytes: usize,
    what: &str,
    deadline: Duration,
) -> Result<Vec<u8>, AppError> {
    let too_large = || {
        let limit = if max_bytes >= 1024 * 1024 {
            format!("{} MiB", max_bytes / (1024 * 1024))
        } else {
            format!("{} KiB", max_bytes / 1024)
        };
        AppError::Validation(format!(
            "the {what} could not be loaded (answer larger than {limit})"
        ))
    };
    if response
        .content_length()
        .is_some_and(|length| length > max_bytes as u64)
    {
        return Err(too_large());
    }
    // The declared length up front, checked above, and without one the most there can be: a body
    // that grows is copied, and the old buffer stays behind with its tokens.
    let capacity = response
        .content_length()
        .map_or(max_bytes, |length| length as usize);
    let read = async {
        let mut body = Vec::with_capacity(capacity);
        while let Some(chunk) = response.chunk().await? {
            if body.len() + chunk.len() > max_bytes {
                return Err(too_large());
            }
            body.extend_from_slice(&chunk);
        }
        Ok(body)
    };
    tokio::time::timeout(deadline, read).await.map_err(|_| {
        AppError::Validation(format!(
            "the {what} could not be loaded (answer took longer than {} s)",
            deadline.as_secs_f32()
        ))
    })?
}

/// Build the reqwest client for talking to `server_url`, choosing the strongest
/// available trust anchor.
pub fn build_client(
    ctx: &AppContext,
    server_url: &str,
    allow_self_signed: bool,
) -> Result<reqwest::Client, AppError> {
    client_for(ctx, server_url, allow_self_signed, true)
}

/// Like [`build_client`], but never with the device identity: no mTLS client
/// certificate and no enrollment CA pin, the client of a device that isn't
/// enrolled (TOFU on the self-signed path, public CA otherwise). For the sync
/// source of a sync workspace: every sync loads without the identity, which is
/// for the server of a workspace only.
pub fn build_client_without_identity(
    ctx: &AppContext,
    server_url: &str,
    allow_self_signed: bool,
) -> Result<reqwest::Client, AppError> {
    client_for(ctx, server_url, allow_self_signed, false)
}

fn client_for(
    ctx: &AppContext,
    server_url: &str,
    allow_self_signed: bool,
    with_identity: bool,
) -> Result<reqwest::Client, AppError> {
    // Choke point for every authenticated request (login, refresh, me, get,
    // logout) plus api_proxy and the tunnel/connection JWT paths: refuse to send
    // credentials to a non-TLS server. The scheme is never relaxed.
    crate::validation::validate_server_url_secure(server_url)?;

    let generation = ctx.clients().generation();
    // One is_enrolled() check (the held identity; the keyring is read while none is held), for both
    // the cache key and the trust-anchor choice below.
    // The key carries the choice, so a client built without the identity never answers a call
    // that wants it (and the other way round).
    // A keyring that fails to answer ends the call here, not at the gateway (R-2163).
    let mtls = with_identity && crate::enrollment::is_enrolled(ctx)?;
    let key = format!("{server_url}|{allow_self_signed}|{mtls}");
    if let Some(client) = ctx.clients().cached(&key) {
        return Ok(client);
    }

    // Once this device is enrolled (A5) and the call wants its identity, present
    // the mTLS client cert and verify the server against the pinned CA chain.
    // This supersedes the self-signed /
    // public-CA paths below — the pinned CA is a stronger trust anchor than a
    // single leaf pin and survives gateway leaf rotation (D2).
    let client = if mtls {
        crate::enrollment::enrolled_client(ctx)?
    } else if allow_self_signed {
        // NOT danger_accept_invalid_certs(true) — that would disable chain AND
        // hostname checks with no pinning, leaving every credential open to an
        // on-path MITM. Pin the server's certificate on first use instead.
        crate::tofu::pinning_client(ctx, server_url)?
    } else {
        // Public-CA path: full validation against the webpki roots from with_timeouts.
        with_timeouts(reqwest::Client::builder())
            .build()
            .map_err(AppError::from)?
    };

    ctx.clients().keep(generation, key, &client);
    Ok(client)
}

#[cfg(test)]
mod tests {
    use super::{
        build_client, build_client_without_identity, follows, read_within, with_timeouts,
        ClientCache, READ_TIMEOUT,
    };
    use crate::context::AppContext;
    use crate::keyring_store::{MemoryKeyring, SecretStore};
    use crate::workspace::Workspace;
    use std::path::Path;
    use std::time::Duration;

    /// Serve one HTTP answer without a length on a fresh loopback port: `parts` one after the
    /// other, `pause` apart, then the connection closes.
    async fn serve_dripping(parts: Vec<&'static str>, pause: Duration) -> String {
        use tokio::io::{AsyncReadExt, AsyncWriteExt};

        let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
        let url = format!(
            "http://127.0.0.1:{}/",
            listener.local_addr().unwrap().port()
        );
        tokio::spawn(async move {
            let (mut tcp, _) = listener.accept().await.unwrap();
            let mut head = Vec::new();
            let mut buf = [0u8; 1024];
            while !head.windows(4).any(|w| w == b"\r\n\r\n") {
                let n = tcp.read(&mut buf).await.unwrap();
                if n == 0 {
                    return;
                }
                head.extend_from_slice(&buf[..n]);
            }
            let _ = tcp
                .write_all(b"HTTP/1.1 200 OK\r\nconnection: close\r\n\r\n")
                .await;
            for part in parts {
                tokio::time::sleep(pause).await;
                if tcp.write_all(part.as_bytes()).await.is_err() {
                    return;
                }
            }
            let _ = tcp.shutdown().await;
        });
        url
    }

    async fn get(url: &str) -> reqwest::Response {
        with_timeouts(reqwest::Client::builder())
            .build()
            .unwrap()
            .get(url)
            .send()
            .await
            .unwrap()
    }

    #[tokio::test]
    async fn read_within_refuses_an_answer_that_drips_past_the_deadline() {
        // Each part comes well inside READ_TIMEOUT, the whole answer not inside the deadline.
        let url = serve_dripping(vec!["["; 40], Duration::from_millis(50)).await;
        let read = tokio::time::timeout(
            Duration::from_secs(30),
            read_within(get(&url).await, 1024, "list", Duration::from_millis(300)),
        )
        .await
        .expect("the read outlived its deadline");
        let message = read.err().map(|e| e.to_string()).unwrap_or_default();
        assert!(
            message.contains("the list could not be loaded (answer took longer than"),
            "{message}"
        );
    }

    #[tokio::test]
    async fn read_within_refuses_an_answer_without_a_length_once_it_is_too_large() {
        // No content-length: only the count of what has arrived can refuse it. The rest would
        // take far longer than the test waits.
        let mut parts = vec!["12345678"; 3];
        parts.extend(["never read"; 600]);
        let url = serve_dripping(parts, Duration::from_millis(100)).await;
        let response = get(&url).await;
        assert_eq!(response.content_length(), None);
        let read = tokio::time::timeout(
            Duration::from_secs(30),
            read_within(response, 20, "list", Duration::from_secs(60)),
        )
        .await
        .expect("the answer was read to its end");
        let message = read.err().map(|e| e.to_string()).unwrap_or_default();
        assert!(message.contains("answer larger than"), "{message}");
    }

    #[tokio::test]
    async fn read_within_returns_an_answer_that_ends_inside_the_deadline() {
        let url = serve_dripping(vec!["[1,", "2]"], Duration::from_millis(20)).await;
        let body = read_within(get(&url).await, 1024, "list", Duration::from_secs(30))
            .await
            .unwrap();
        assert_eq!(body, b"[1,2]");
    }

    /// A loopback listener that answers every request with `answer(path)` and counts requests.
    async fn serve_redirects(
        answer: fn(&str) -> String,
    ) -> (String, std::sync::Arc<std::sync::atomic::AtomicUsize>) {
        use std::sync::atomic::Ordering;
        use tokio::io::{AsyncReadExt, AsyncWriteExt};

        let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
        let base = format!("http://127.0.0.1:{}", listener.local_addr().unwrap().port());
        let hits = std::sync::Arc::new(std::sync::atomic::AtomicUsize::new(0));
        let counted = hits.clone();
        tokio::spawn(async move {
            while let Ok((mut tcp, _)) = listener.accept().await {
                counted.fetch_add(1, Ordering::SeqCst);
                let mut head = Vec::new();
                let mut buf = [0u8; 1024];
                while !head.windows(4).any(|w| w == b"\r\n\r\n") {
                    match tcp.read(&mut buf).await {
                        Ok(0) | Err(_) => break,
                        Ok(n) => head.extend_from_slice(&buf[..n]),
                    }
                }
                let line = String::from_utf8_lossy(&head).to_string();
                let path = line.split(' ').nth(1).unwrap_or("/").to_string();
                let _ = tcp.write_all(answer(&path).as_bytes()).await;
                let _ = tcp.shutdown().await;
            }
        });
        (base, hits)
    }

    #[tokio::test]
    async fn a_redirect_to_another_origin_is_refused() {
        use std::sync::atomic::Ordering;
        // R-2040: the other port is another origin; it must not see the request.
        let (other, other_hits) = serve_redirects(|_| {
            "HTTP/1.1 200 OK\r\ncontent-length: 2\r\nconnection: close\r\n\r\nok".to_string()
        })
        .await;
        static OTHER: std::sync::OnceLock<String> = std::sync::OnceLock::new();
        OTHER.set(other).unwrap();
        let (server, _) = serve_redirects(|_| {
            format!(
                "HTTP/1.1 307 Temporary Redirect\r\nlocation: {}/api/x\r\ncontent-length: 0\r\nconnection: close\r\n\r\n",
                OTHER.get().unwrap()
            )
        })
        .await;
        let client = with_timeouts(reqwest::Client::builder()).build().unwrap();
        let sent = client
            .post(format!("{server}/api/x"))
            .body("secret")
            .send()
            .await;
        let error = sent.expect_err("a redirect to another origin is refused");
        // Not a connection that failed for some other reason.
        assert!(error.is_redirect(), "{error:?}");
        assert_eq!(other_hits.load(Ordering::SeqCst), 0);
    }

    #[tokio::test]
    async fn a_redirect_on_the_same_origin_is_followed() {
        let (server, hits) = serve_redirects(|path| {
            if path == "/old" {
                "HTTP/1.1 307 Temporary Redirect\r\nlocation: /new\r\ncontent-length: 0\r\nconnection: close\r\n\r\n".to_string()
            } else {
                "HTTP/1.1 200 OK\r\ncontent-length: 3\r\nconnection: close\r\n\r\nnew".to_string()
            }
        })
        .await;
        let client = with_timeouts(reqwest::Client::builder()).build().unwrap();
        let answer = client.post(format!("{server}/old")).send().await.unwrap();
        assert_eq!(answer.text().await.unwrap(), "new");
        assert_eq!(hits.load(std::sync::atomic::Ordering::SeqCst), 2);
    }

    #[test]
    fn a_redirect_keeps_scheme_host_and_port() {
        let url = |raw: &str| reqwest::Url::parse(raw).unwrap();
        let request = [url("https://server.example/api/x")];
        assert!(follows(&request, &url("https://server.example/api/y")));
        assert!(follows(&request, &url("https://server.example:443/y")));
        assert!(!follows(&request, &url("http://server.example/api/x")));
        assert!(!follows(&request, &url("https://other.example/api/x")));
        assert!(!follows(
            &request,
            &url("https://server.example:8443/api/x")
        ));
    }

    #[test]
    fn with_timeouts_builds_a_valid_client() {
        // 4.2: the shared connect/read timeouts must produce a buildable client — a guard
        // that the read_timeout/connect_timeout config stays valid across reqwest bumps.
        assert!(with_timeouts(reqwest::Client::builder()).build().is_ok());
    }

    #[tokio::test]
    async fn a_request_nobody_answers_ends_at_the_read_timeout() {
        use tokio::io::AsyncReadExt;

        let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
        let url = format!("http://{}/", listener.local_addr().unwrap());
        let client = with_timeouts(reqwest::Client::builder()).build().unwrap();
        let start = tokio::time::Instant::now();
        let request = tokio::spawn(client.get(url).send());
        // Bounded: a request that never reaches the server fails here instead of hanging.
        let _tcp = tokio::time::timeout(Duration::from_secs(30), async {
            let (mut tcp, _) = listener.accept().await.unwrap();
            assert!(tcp.read(&mut [0u8; 1024]).await.unwrap() > 0);
            tcp
        })
        .await
        .expect("the request never reached the server");
        // Connected on the real clock; from here tokio skips to the next timer.
        tokio::time::pause();
        let error = tokio::time::timeout(READ_TIMEOUT * 2, request)
            .await
            .expect("no timeout ends the request")
            .unwrap()
            .unwrap_err();
        assert!(error.is_timeout() && !error.is_connect(), "{error:?}");
        let waited = start.elapsed();
        assert!(
            waited >= READ_TIMEOUT && waited < READ_TIMEOUT + Duration::from_secs(10),
            "{waited:?}"
        );
    }

    #[test]
    fn a_client_built_across_an_invalidation_is_not_kept() {
        let cache = ClientCache::default();
        let client = with_timeouts(reqwest::Client::builder()).build().unwrap();
        let key = "https://server.example|true|true";

        // Built from trust material read before the invalidation: it must not answer later calls.
        let generation = cache.generation();
        cache.invalidate();
        cache.keep(generation, key.to_string(), &client);
        assert!(cache.cached(key).is_none());

        // Built after it: kept.
        let generation = cache.generation();
        cache.keep(generation, key.to_string(), &client);
        assert!(cache.cached(key).is_some());
        assert!(cache.cached("https://other.example|true|true").is_none());

        cache.invalidate();
        assert!(cache.cached(key).is_none());
    }

    fn standard() -> Workspace {
        Workspace {
            legacy_keys: true,
            ..Workspace::for_test("standard")
        }
    }

    #[test]
    fn sync_identity_choice_is_part_of_the_client_cache_key() {
        // An enrolled identity that can't build an mTLS client: the identity path fails and the
        // path without it doesn't, so each result shows which client came back, cached or not.
        let keyring = MemoryKeyring::default();
        let ctx = &AppContext::with_secrets(Path::new(""), Some(standard()), keyring.clone());
        for key in ["enroll|key", "enroll|cert", "enroll|ca"] {
            keyring.set(key, "not a pem").unwrap();
        }
        assert!(crate::enrollment::is_enrolled(ctx).unwrap());
        let url = "https://cache-choice.example/connections.json";

        assert!(build_client(ctx, url, false).is_err());
        assert!(build_client_without_identity(ctx, url, false).is_ok());
        assert!(
            build_client(ctx, url, false).is_err(),
            "the cached client without identity must not answer a call that wants the identity"
        );
    }

    #[test]
    fn without_a_readable_keyring_no_client_goes_without_the_identity() {
        let keyring = MemoryKeyring::default();
        let ctx = &AppContext::with_secrets(Path::new(""), Some(standard()), keyring.clone());
        keyring.lock();
        let url = "https://locked-keyring.example/";

        let error = build_client(ctx, url, false).map(|_| ()).unwrap_err();
        assert_eq!(error.code(), "ERR_KEYRING", "{error}");
        assert!(build_client_without_identity(ctx, url, false).is_ok());
    }

    // One client per process answered every context before R-0710, pins and all.
    #[test]
    fn two_contexts_share_no_client() {
        let (a, b) = (AppContext::blank(), AppContext::blank());
        let url = "https://two-contexts.example";
        let key = format!("{url}|false|false");

        build_client(&a, url, false).unwrap();
        assert!(a.clients().cached(&key).is_some());
        assert!(b.clients().cached(&key).is_none());

        // Nor does one drop the client of the other.
        b.clients().invalidate();
        assert!(a.clients().cached(&key).is_some());
    }
}
