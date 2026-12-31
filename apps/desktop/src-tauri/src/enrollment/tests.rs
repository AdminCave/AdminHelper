// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

use super::client::*;
use super::csr::*;
use super::export::*;
use super::identity::*;
use super::renew::*;
use super::reset::*;
use super::*;
use crate::keyring_store::MemoryKeyring;
use crate::keyring_store::{self, SecretStore};
use crate::models::DeviceIdentity;
use crate::workspace::{Workspace, WorkspaceId};
use rustls::client::danger::ServerCertVerifier;
use rustls::client::WebPkiServerVerifier;
use rustls::pki_types::pem::PemObject;
use rustls::pki_types::{CertificateDer, PrivateKeyDer, ServerName, UnixTime};
use rustls::{Error as TlsError, RootCertStore};
use std::path::Path;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::Arc;
use zeroize::Zeroizing;

#[test]
fn generate_key_and_csr_yields_ec_key_and_csr_pem() {
    let a = generate_key_and_csr("user-01").unwrap();
    assert!(
        a.key_pem.contains("PRIVATE KEY"),
        "kein Key-PEM: {}",
        a.key_pem.as_str()
    );
    assert!(
        a.csr_pem.contains("CERTIFICATE REQUEST"),
        "kein CSR-PEM: {}",
        a.csr_pem
    );
}

#[test]
fn the_renew_proof_verifies_with_the_kept_key_over_prefix_and_csr() {
    use base64::Engine;
    use ring::signature::{UnparsedPublicKey, ECDSA_P256_SHA256_ASN1};
    use rustls::pki_types::CertificateSigningRequestDer;

    let a = generate_key_and_csr("user-01").unwrap();
    let csr_pem = csr_for_existing_key(&a.key_pem, "renew").unwrap();
    let proof = renew_proof(&a.key_pem, &csr_pem).unwrap();
    let signature = base64::engine::general_purpose::STANDARD
        .decode(&proof)
        .unwrap();
    let csr = CertificateSigningRequestDer::from_pem_slice(csr_pem.as_bytes()).unwrap();
    let public = rcgen::KeyPair::from_pem(&a.key_pem)
        .unwrap()
        .public_key_raw()
        .to_vec();
    let key = UnparsedPublicKey::new(&ECDSA_P256_SHA256_ASN1, public);
    let message = [RENEW_PROOF_PREFIX, csr.as_ref()].concat();
    assert!(key.verify(&message, &signature).is_ok());
    // Bound to this CSR and to this key.
    assert!(key.verify(csr.as_ref(), &signature).is_err());
    let other = generate_key_and_csr("user-01").unwrap();
    let other_proof = renew_proof(&other.key_pem, &csr_pem).unwrap();
    let other_signature = base64::engine::general_purpose::STANDARD
        .decode(&other_proof)
        .unwrap();
    assert!(key.verify(&message, &other_signature).is_err());
}

// The vector the issuer checks too (apps/ca-issuer/tests/test_renew_proof_vector.py): a
// RENEW_PROOF_PREFIX that drifts from the issuer's fails here instead of every renew with a
// 403 (R-1812).
#[test]
fn the_shared_renew_proof_vector_verifies_with_our_prefix() {
    use base64::Engine;
    use ring::signature::{UnparsedPublicKey, ECDSA_P256_SHA256_ASN1};
    use rustls::pki_types::CertificateSigningRequestDer;

    let vector: serde_json::Value = serde_json::from_str(include_str!(
        "../../../../ca-issuer/tests/fixtures/renew_proof_vector.json"
    ))
    .unwrap();
    let field = |name: &str| vector[name].as_str().unwrap().replace("\r\n", "\n");
    let cert_pem = field("cert");
    let pem = x509_parser::pem::Pem::read(std::io::Cursor::new(cert_pem.as_bytes()))
        .unwrap()
        .0;
    let (_, cert) = x509_parser::parse_x509_certificate(&pem.contents).unwrap();
    let public = cert.public_key().subject_public_key.data.to_vec();
    let csr_pem = field("csr");
    let csr = CertificateSigningRequestDer::from_pem_slice(csr_pem.as_bytes()).unwrap();
    let signature = base64::engine::general_purpose::STANDARD
        .decode(field("proof"))
        .unwrap();
    let key = UnparsedPublicKey::new(&ECDSA_P256_SHA256_ASN1, public);
    let message = [RENEW_PROOF_PREFIX, csr.as_ref()].concat();
    assert!(key.verify(&message, &signature).is_ok());
}

#[test]
fn each_keypair_is_fresh() {
    // No two on-device keys may be identical.
    let a = generate_key_and_csr("x").unwrap();
    let b = generate_key_and_csr("x").unwrap();
    assert_ne!(a.key_pem, b.key_pem);
}

#[test]
fn renew_reuses_the_existing_key() {
    // F5: renewal must NOT mint a new key — the CSR it submits must carry the
    // SAME public key as the stored key, so a crash during the keyring write
    // can never leave a new key paired with the old cert (mismatch → lockout).
    use x509_parser::prelude::FromDer;

    let original = generate_key_and_csr("device").unwrap();
    let want_spki = rcgen::PublicKeyData::subject_public_key_info(
        &rcgen::KeyPair::from_pem(&original.key_pem).unwrap(),
    );

    let csr_pem = csr_for_existing_key(&original.key_pem, "renew").unwrap();
    let (pem, _) = x509_parser::pem::Pem::read(std::io::Cursor::new(csr_pem.as_bytes())).unwrap();
    let (_, csr) =
        x509_parser::certification_request::X509CertificationRequest::from_der(&pem.contents)
            .unwrap();
    let got_spki = csr.certification_request_info.subject_pki.raw;

    assert_eq!(
        got_spki,
        want_spki.as_slice(),
        "Renew muss den vorhandenen Schlüssel wiederverwenden, nicht neu erzeugen"
    );
}

/// A keyring double for `replace_identity`: the entries plus a budget of
/// calls after which every call fails — a crash between two writes.
struct FakeKeyring {
    entries: std::collections::HashMap<String, String>,
    budget: usize,
}

impl FakeKeyring {
    fn with(entries: &[(&str, &str)], budget: usize) -> std::cell::RefCell<Self> {
        std::cell::RefCell::new(Self {
            entries: entries
                .iter()
                .map(|(k, v)| (k.to_string(), v.to_string()))
                .collect(),
            budget,
        })
    }

    fn spend(&mut self) -> Result<(), AppError> {
        if self.budget == 0 {
            return Err(AppError::Keyring("simulated crash".to_string()));
        }
        self.budget -= 1;
        Ok(())
    }
}

const OLD: [(&str, &str); 3] = [
    (KEYRING_KEY, "old-key"),
    (KEYRING_CERT, "old-cert"),
    (KEYRING_CA, "old-ca"),
];

fn replace_on(store: &std::cell::RefCell<FakeKeyring>) -> Result<(), AppError> {
    let issued = IssuedIdentity {
        fullchain: "new-cert".to_string(),
        chain: "new-ca".to_string(),
    };
    replace_identity(
        "new-key",
        &issued,
        |k| {
            let mut s = store.borrow_mut();
            s.spend()?;
            // A missing entry is success, as in keyring_store::delete.
            s.entries.remove(k);
            Ok(())
        },
        |k, v| {
            let mut s = store.borrow_mut();
            s.spend()?;
            s.entries.insert(k.to_string(), v.to_string());
            Ok(())
        },
    )
}

#[test]
fn replace_identity_never_pairs_a_new_key_with_the_old_cert() {
    // R-0220: whatever call the crash hits, the keyring holds the old identity,
    // no identity, or the new one — never a key of one identity next to the
    // cert of the other, which locks the device out under enforced mTLS, and
    // never key and cert (is_enrolled) without the CA chain load_identity needs.
    for budget in 0..=6 {
        let store = FakeKeyring::with(&OLD, budget);
        let result = replace_on(&store);
        let s = store.borrow();
        let key = s.entries.get(KEYRING_KEY).map(String::as_str);
        let cert = s.entries.get(KEYRING_CERT).map(String::as_str);
        let ca = s.entries.get(KEYRING_CA).map(String::as_str);
        if (1..=5).contains(&budget) {
            // The first delete went through and the new identity is not complete.
            assert!(
                key.is_none() || cert.is_none(),
                "budget {budget}: an identity is left, key {key:?}, cert {cert:?}"
            );
        }
        if let (Some(key), Some(cert)) = (key, cert) {
            let identity = cert.split('-').next();
            assert_eq!(
                key.split('-').next(),
                identity,
                "budget {budget}: key {key} next to cert {cert}"
            );
            assert_eq!(
                ca.and_then(|ca| ca.split('-').next()),
                identity,
                "budget {budget}: cert {cert} next to CA {ca:?}"
            );
        }
        assert_eq!(result.is_ok(), budget >= 6, "budget {budget}");
    }
}

#[test]
fn replace_identity_writes_nothing_when_a_delete_fails() {
    // Only the delete fails here and every write would go through: a failed
    // delete has to stop the replace before the first write, whichever entry
    // it hits — else the old cert could stay next to the new key.
    let issued = IssuedIdentity {
        fullchain: "new-cert".to_string(),
        chain: "new-ca".to_string(),
    };
    for failing in [KEYRING_CERT, KEYRING_KEY, KEYRING_CA] {
        let mut writes: Vec<String> = Vec::new();
        let result = replace_identity(
            "new-key",
            &issued,
            |k| {
                if k == failing {
                    Err(AppError::Keyring("delete failed".to_string()))
                } else {
                    Ok(())
                }
            },
            |k, _| {
                writes.push(k.to_string());
                Ok(())
            },
        );
        assert!(result.is_err(), "{failing}: the replace went on");
        assert!(writes.is_empty(), "{failing}: wrote {writes:?}");
    }
}

#[test]
fn replace_identity_without_an_old_identity_stores_the_new_one() {
    let store = FakeKeyring::with(&[], 6);
    replace_on(&store).unwrap();
    let s = store.borrow();
    assert_eq!(
        s.entries.get(KEYRING_KEY).map(String::as_str),
        Some("new-key")
    );
    assert_eq!(
        s.entries.get(KEYRING_CERT).map(String::as_str),
        Some("new-cert")
    );
    assert_eq!(
        s.entries.get(KEYRING_CA).map(String::as_str),
        Some("new-ca")
    );
}

// ── R-0224: replaces and the reset ─────────────────────────────────────

#[test]
fn the_enroll_body_names_the_replaced_certificate_only_when_there_is_one() {
    let with = serde_json::to_value(EnrollRequest {
        token: "t",
        csr: "c",
        replaces: Some("ab12"),
    })
    .unwrap();
    assert_eq!(with["replaces"], "ab12");
    let without = serde_json::to_value(EnrollRequest {
        token: "t",
        csr: "c",
        replaces: None,
    })
    .unwrap();
    assert!(without.get("replaces").is_none(), "{without}");
}

#[test]
fn an_enrollment_replaces_the_held_leaf_before_a_remembered_one() {
    let held = Some("held".to_string());
    let remembered = Some("remembered".to_string());
    let device = EnrollmentKind::Device;
    assert_eq!(replaces_for(device, held.clone(), remembered.clone()), held);
    assert_eq!(replaces_for(device, None, remembered.clone()), remembered);
    assert_eq!(replaces_for(device, None, None), None);
}

#[test]
fn a_browser_export_replaces_nothing_even_while_the_desktop_holds_a_leaf() {
    let held = Some("desktop-leaf".to_string());
    let remembered = Some("remembered".to_string());
    assert_eq!(
        replaces_for(EnrollmentKind::Browser, held, remembered),
        None
    );
}

#[test]
fn the_server_answer_counts_as_revoked_when_done_or_already_refused() {
    assert!(revoked_by(204, ""));
    assert!(revoked_by(
        403,
        r#"{"detail":"ERR_CERT_REVOKED: no longer valid","code":"ERR_CERT_REVOKED"}"#
    ));
    // Only the field `code` counts, not the code somewhere in the text.
    assert!(!revoked_by(
        403,
        r#"{"detail":"server ERR_CERT_REVOKED","code":"ERR_CERT_USER_MISMATCH"}"#
    ));
    // A server without `code` (before R-0664) names it as prefix of `detail`.
    assert!(revoked_by(
        403,
        r#"{"detail":"ERR_CERT_REVOKED: no longer valid"}"#
    ));
    assert!(!revoked_by(
        403,
        r#"{"detail":"Kein gültiges Client-Zertifikat"}"#
    ));
    assert!(!revoked_by(409, "no device"));
    assert!(!revoked_by(502, ""));
}

#[tokio::test]
async fn on_blocking_thread_returns_the_value_from_another_thread() {
    let caller = std::thread::current().id();
    let (value, worker) =
        on_blocking_thread(&AppContext::blank(), |_| (7, std::thread::current().id()))
            .await
            .unwrap();
    assert_eq!(value, 7);
    assert_ne!(worker, caller);
}

#[tokio::test]
async fn on_blocking_thread_turns_a_panic_into_an_error() {
    let err = on_blocking_thread(&AppContext::blank(), |_| -> u8 { panic!("keyring gone") })
        .await
        .unwrap_err();
    assert!(matches!(err, AppError::Io(_)), "{err:?}");
    assert!(err.to_string().contains("did not finish"), "{err}");
}

#[tokio::test]
async fn a_reset_revokes_at_the_server_before_it_deletes_here() {
    let calls = std::cell::RefCell::new(Vec::new());
    let outcome = reset_with(
        Some("fp".to_string()),
        || async {
            calls.borrow_mut().push("revoke");
            Ok(true)
        },
        || async {
            calls.borrow_mut().push("clear");
            Ok(())
        },
        |_| async {
            calls.borrow_mut().push("remember");
            Ok(())
        },
    )
    .await
    .unwrap();
    assert_eq!(outcome, ResetOutcome::Revoked);
    assert_eq!(*calls.borrow(), vec!["revoke", "clear"]);
}

#[tokio::test]
async fn a_reset_the_server_did_not_take_deletes_and_remembers_the_leaf() {
    for answer in [
        Ok(false),
        Err(AppError::Connection("unreachable".to_string())),
    ] {
        let calls = std::cell::RefCell::new(Vec::new());
        let remembered = std::cell::RefCell::new(None);
        let outcome = reset_with(
            Some("fp".to_string()),
            || async { answer },
            || async {
                calls.borrow_mut().push("clear");
                Ok(())
            },
            |fp: String| async {
                calls.borrow_mut().push("remember");
                *remembered.borrow_mut() = Some(fp);
                Ok(())
            },
        )
        .await
        .unwrap();
        assert_eq!(outcome, ResetOutcome::LocalOnly);
        assert_eq!(*calls.borrow(), vec!["remember", "clear"]);
        assert_eq!(remembered.borrow().as_deref(), Some("fp"));
    }
}

#[tokio::test]
async fn a_reset_that_cannot_remember_the_leaf_deletes_nothing() {
    let cleared = std::cell::Cell::new(false);
    let err = reset_with(
        Some("fp".to_string()),
        || async { Ok(false) },
        || async {
            cleared.set(true);
            Ok(())
        },
        |_| async { Err(AppError::Keyring("full".to_string())) },
    )
    .await
    .unwrap_err();
    assert_eq!(err.code(), "ERR_KEYRING");
    let said = err.to_string();
    assert!(
        said.contains("not deleted") && said.contains("full"),
        "{said}"
    );
    assert!(!cleared.get(), "the identity went without a trace");
}

#[tokio::test]
async fn a_reset_without_an_identity_asks_no_server() {
    let calls = std::cell::RefCell::new(Vec::new());
    let outcome = reset_with(
        None,
        || async {
            calls.borrow_mut().push("revoke");
            Ok(true)
        },
        || async {
            calls.borrow_mut().push("clear");
            Ok(())
        },
        |_| async {
            calls.borrow_mut().push("remember");
            Ok(())
        },
    )
    .await
    .unwrap();
    assert_eq!(outcome, ResetOutcome::NotEnrolled);
    assert_eq!(*calls.borrow(), vec!["clear"]);
}

// R-0871: a delete that fails is no reset; the error says whether the server revoked it.
#[tokio::test]
async fn a_reset_whose_delete_fails_is_an_error() {
    for (answer, said) in [
        (Ok(true), "the server revoked it, but deleting it"),
        (Ok(false), "deleting it on this device failed"),
    ] {
        let result = reset_with(
            Some("fp".to_string()),
            || async { answer },
            || async { Err(AppError::Keyring("locked".to_string())) },
            |_| async { Ok(()) },
        )
        .await;
        let err = result
            .expect_err("a failed delete reported success")
            .to_string();
        assert!(err.contains(said) && err.contains("locked"), "{err}");
    }
    let result = reset_with(
        None,
        || async { Ok(true) },
        || async { Err(AppError::Keyring("locked".to_string())) },
        |_| async { Ok(()) },
    )
    .await;
    assert!(result.is_err());
}

#[test]
fn the_reset_outcome_reaches_the_ui_in_camel_case() {
    assert_eq!(
        serde_json::to_value(ResetOutcome::LocalOnly).unwrap(),
        "localOnly"
    );
    assert_eq!(
        serde_json::to_value(ResetOutcome::NotEnrolled).unwrap(),
        "notEnrolled"
    );
    assert_eq!(
        serde_json::to_value(ResetOutcome::Unreadable).unwrap(),
        "unreadable"
    );
    assert_eq!(
        serde_json::to_value(ResetOutcome::Revoked).unwrap(),
        "revoked"
    );
}

#[test]
fn ca_fingerprint_is_the_first_chain_cert() {
    use rcgen::{CertificateParams, KeyPair, PKCS_ECDSA_P256_SHA256};

    // The helper takes the FIRST cert of a chain: the leaf of a fullchain
    // (`leaf_fingerprint`); the pinned CA is the root, see the test below.
    let make = || {
        let key = KeyPair::generate_for(&PKCS_ECDSA_P256_SHA256).unwrap();
        CertificateParams::new(vec![])
            .unwrap()
            .self_signed(&key)
            .unwrap()
    };
    let inter = make();
    let root = make();
    let chain = format!("{}{}", inter.pem(), root.pem());

    let got = ca_fingerprint_of_chain(&chain).unwrap();
    assert_eq!(got, crate::tofu::fingerprint(inter.der()));
    assert_ne!(got, crate::tofu::fingerprint(root.der()));
    assert_eq!(ca_fingerprint_of_chain("kein pem"), None);
}

#[test]
fn pinned_ca_fingerprint_is_the_root() {
    use rcgen::{CertificateParams, KeyPair, PKCS_ECDSA_P256_SHA256};

    let make = || {
        let key = KeyPair::generate_for(&PKCS_ECDSA_P256_SHA256).unwrap();
        CertificateParams::new(vec![])
            .unwrap()
            .self_signed(&key)
            .unwrap()
    };
    let inter = make();
    let root = make();

    let got = root_fingerprint_of_chain(&format!("{}{}", inter.pem(), root.pem())).unwrap();
    assert_eq!(got, crate::tofu::fingerprint(root.der()));
    assert_ne!(got, crate::tofu::fingerprint(inter.der()));
    assert_eq!(
        root_fingerprint_of_chain(&root.pem()),
        Some(crate::tofu::fingerprint(root.der()))
    );
    assert_eq!(root_fingerprint_of_chain("kein pem"), None);
}

#[test]
fn enroll_endpoint_swaps_port_and_path() {
    assert_eq!(
        enroll_endpoint("https://srm.example:443/api", 8444).unwrap(),
        "https://srm.example:8444/enroll"
    );
    assert_eq!(
        enroll_endpoint("https://srm.example", 8444).unwrap(),
        "https://srm.example:8444/enroll"
    );
}

#[test]
fn decoupled_enroll_targets_the_default_enroll_plane() {
    // ADR 0003: the token-direct flow has no server grant, so it must derive
    // the enroll plane from the default port — the certless :8444 /enroll.
    assert_eq!(DEFAULT_ENROLL_PORT, 8444);
    assert_eq!(
        enroll_endpoint("https://srm.example", DEFAULT_ENROLL_PORT).unwrap(),
        "https://srm.example:8444/enroll"
    );
}

#[test]
fn neither_grant_nor_request_shows_its_token_in_debug_output() {
    let grant: EnrollGrant = serde_json::from_str(
        r#"{"token":"grant-secret","subjectId":"admin","scope":"access","enrollPort":8444}"#,
    )
    .unwrap();
    let shown = format!("{grant:?}");
    assert!(!shown.contains("grant-secret"), "{shown}");
    assert!(shown.contains("admin"), "{shown}");

    let request = EnrollRequest {
        token: "request-secret",
        csr: "CSR",
        replaces: None,
    };
    let shown = format!("{request:?}");
    assert!(!shown.contains("request-secret"), "{shown}");
    assert!(shown.contains("CSR"), "{shown}");
}

#[test]
fn enroll_grant_deserializes_server_response() {
    let grant: EnrollGrant = serde_json::from_str(
        r#"{"token":"t","subjectId":"admin","scope":"access","enrollPort":8444}"#,
    )
    .unwrap();
    assert_eq!(grant.subject_id, "admin");
    assert_eq!(grant.scope, "access");
    assert_eq!(grant.enroll_port, 8444);
}

/// Answer one request on a fresh loopback port with `response`; the handle yields the
/// request head.
async fn answer_once(response: String) -> (String, tokio::task::JoinHandle<String>) {
    use tokio::io::{AsyncReadExt, AsyncWriteExt};

    let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
    let url = format!("http://127.0.0.1:{}", listener.local_addr().unwrap().port());
    let request = tokio::spawn(async move {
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
        tcp.write_all(response.as_bytes()).await.unwrap();
        let _ = tcp.shutdown().await;
        String::from_utf8_lossy(&head).into_owned()
    });
    (url, request)
}

#[tokio::test]
async fn the_browser_grant_is_minted_on_the_session_server_with_its_token() {
    let grant = r#"{"token":"t","subjectId":"ops-admin","scope":"access","enrollPort":8444}"#;
    let (server, request) = answer_once(format!(
        "HTTP/1.1 200 OK\r\ncontent-length: {}\r\nconnection: close\r\n\r\n{grant}",
        grant.len()
    ))
    .await;
    let session = SessionState::default();
    session
        .set(
            server.clone(),
            "access-1".to_string(),
            "refresh-1".to_string(),
            "ops-admin".to_string(),
            true,
        )
        .await;

    let (minted, minted_for) = mint_token(&AppContext::blank(), &session).await.unwrap();

    let request = request.await.unwrap();
    assert!(
        request.starts_with("POST /api/enrollment/token?browser=true HTTP/1.1\r\n"),
        "{request}"
    );
    assert!(
        request
            .lines()
            .any(|line| line.eq_ignore_ascii_case("authorization: Bearer access-1")),
        "{request}"
    );
    assert_eq!(minted.subject_id, "ops-admin");
    // The certificate is enrolled where the grant was minted, with the certificate
    // choice of that sign-in.
    assert_eq!(minted_for.server_url, server);
    assert!(minted_for.allow_self_signed);
}

fn json_response(status: &str, body: &str) -> String {
    format!(
        "HTTP/1.1 {status}\r\ncontent-type: application/json\r\ncontent-length: {}\r\nconnection: close\r\n\r\n{body}",
        body.len()
    )
}

#[tokio::test]
async fn redeem_posts_json_to_the_endpoint_and_returns_the_issued_chains() {
    let (url, request) = answer_once(json_response(
        "200 OK",
        r#"{"fullchain":"LEAF+ACCESS","chain":"ACCESS+ROOT"}"#,
    ))
    .await;
    let issued = redeem(
        &AppContext::blank(),
        &format!("{url}/enroll"),
        "tok-1",
        "CSR-PEM",
        Some("ab:cd"),
        &url,
        false,
    )
    .await
    .unwrap();
    assert_eq!(issued.fullchain, "LEAF+ACCESS");
    assert_eq!(issued.chain, "ACCESS+ROOT");
    let head = request.await.unwrap();
    assert!(head.starts_with("POST /enroll HTTP/1.1\r\n"), "{head}");
    assert!(
        head.lines()
            .any(|l| l.eq_ignore_ascii_case("content-type: application/json")),
        "{head}"
    );
}

#[tokio::test]
async fn redeem_names_the_status_of_a_refusal_and_masks_secrets_in_its_body() {
    let (url, _request) = answer_once(json_response(
        "403 Forbidden",
        r#"{"detail":"token expired","refresh":"Bearer abc.def.ghi"}"#,
    ))
    .await;
    let err = redeem(
        &AppContext::blank(),
        &format!("{url}/enroll"),
        "tok",
        "CSR",
        None,
        &url,
        false,
    )
    .await
    .unwrap_err();
    assert!(matches!(err, AppError::Validation(_)), "{err:?}");
    let message = err.to_string();
    assert!(message.contains("403"), "{message}");
    assert!(message.contains("token expired"), "{message}");
    assert!(!message.contains("abc.def.ghi"), "{message}");
}

#[tokio::test]
async fn redeem_refuses_an_oversized_answer_by_its_size() {
    let body = "x".repeat(crate::http_client::MAX_AUTH_ANSWER + 1);
    let (url, _request) = answer_once(json_response("200 OK", &body)).await;

    let err = redeem(
        &AppContext::blank(),
        &format!("{url}/enroll"),
        "tok",
        "CSR",
        None,
        &url,
        false,
    )
    .await
    .unwrap_err();

    assert!(err.to_string().contains("larger than 64 KiB"), "{err}");
}

#[tokio::test]
async fn an_oversized_grant_is_refused_by_its_size() {
    let body = "x".repeat(crate::http_client::MAX_AUTH_ANSWER + 1);
    let (server, _request) = answer_once(json_response("200 OK", &body)).await;
    let session = SessionState::default();
    session
        .set(
            server.clone(),
            "access-1".to_string(),
            "refresh-1".to_string(),
            "ops-admin".to_string(),
            true,
        )
        .await;

    let Err(err) = mint_token(&AppContext::blank(), &session).await else {
        panic!("an oversized grant was taken");
    };

    assert!(err.to_string().contains("larger than 64 KiB"), "{err}");
}

#[tokio::test]
async fn redeem_refuses_an_answer_without_a_chain() {
    for body in [
        r#"{"fullchain":"","chain":"ACCESS+ROOT"}"#,
        r#"{"fullchain":"LEAF","chain":""}"#,
    ] {
        let (url, _request) = answer_once(json_response("200 OK", body)).await;
        let err = redeem(
            &AppContext::blank(),
            &format!("{url}/enroll"),
            "tok",
            "CSR",
            None,
            &url,
            false,
        )
        .await
        .unwrap_err();
        assert!(
            matches!(&err, AppError::Validation(m) if m.contains("Unvollständige")),
            "{body}: {err:?}"
        );
    }
}

#[tokio::test]
async fn a_keyring_that_refuses_writes_spends_no_token() {
    // The keyring of a blank context refuses every write.
    // Nobody accepts: a request that went out would sit in the backlog when enroll_at
    // returns. The timeout only keeps such a run from waiting for an answer forever.
    let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
    listener.set_nonblocking(true).unwrap();
    let url = format!("http://127.0.0.1:{}", listener.local_addr().unwrap().port());

    let outcome = tokio::time::timeout(
        std::time::Duration::from_secs(30),
        enroll_at(
            &AppContext::blank(),
            &format!("{url}/enroll"),
            &url,
            "one-time",
            false,
        ),
    )
    .await;

    let accepted = listener.accept();
    assert!(
        matches!(&accepted, Err(e) if e.kind() == std::io::ErrorKind::WouldBlock),
        "the token reached the endpoint: {accepted:?}"
    );
    let err = outcome.expect("enroll_at returned").unwrap_err();
    assert!(matches!(err, AppError::Keyring(_)), "{err:?}");
}

#[tokio::test]
async fn the_keyring_probe_leaves_no_entry_and_lets_the_token_through() {
    let (ctx, keyring) = process(standard());
    let (url, request) = answer_once(json_response(
        "200 OK",
        r#"{"fullchain":"LEAF+ACCESS","chain":"ACCESS+ROOT"}"#,
    ))
    .await;

    enroll_at(&ctx, &format!("{url}/enroll"), &url, "one-time", false)
        .await
        .unwrap();

    assert!(request
        .await
        .unwrap()
        .starts_with("POST /enroll HTTP/1.1\r\n"));
    assert_eq!(keyring.get(KEYRING_CERT).as_deref(), Some("LEAF+ACCESS"));
    assert_eq!(keyring.get(KEYRING_PROBE), None);
}

#[test]
fn the_probe_overwrites_a_stale_entry_and_removes_it() {
    let keyring = MemoryKeyring::default();
    // The value stored under the probe key before is overwritten, read back and gone.
    keyring.set(KEYRING_PROBE, "stale").unwrap();
    probe_keyring(&keyring, "").unwrap();
    assert_eq!(keyring.get(KEYRING_PROBE), None);
}

#[tokio::test]
async fn minting_without_a_session_is_refused_with_the_known_error() {
    let result = mint_token(&AppContext::blank(), &SessionState::default()).await;

    let message = result.err().map(|e| e.to_string());
    assert_eq!(
        message.as_deref(),
        Some("Keine aktive Sitzung — Anfrage abgelehnt")
    );
}

#[test]
fn needs_renewal_decides_by_lifetime_fraction() {
    use rcgen::{date_time_ymd, CertificateParams, KeyPair, PKCS_ECDSA_P256_SHA256};

    let make = |nb, na| -> String {
        let key = KeyPair::generate_for(&PKCS_ECDSA_P256_SHA256).unwrap();
        let mut p = CertificateParams::new(vec![]).unwrap();
        p.not_before = nb;
        p.not_after = na;
        p.self_signed(&key).unwrap().pem()
    };

    let nb = date_time_ymd(2026, 1, 1);
    let na = date_time_ymd(2026, 12, 31); // ~1 year
    let cert = make(nb, na);

    // ~9 % elapsed -> not due.
    assert!(!needs_renewal(&cert, 0.5, date_time_ymd(2026, 2, 1).unix_timestamp()).unwrap());
    // ~58 % elapsed -> due.
    assert!(needs_renewal(&cert, 0.5, date_time_ymd(2026, 8, 1).unix_timestamp()).unwrap());
    // Degenerate window (not_before == not_after) -> due.
    let degen = make(nb, nb);
    assert!(needs_renewal(&degen, 0.5, nb.unix_timestamp()).unwrap());
}

#[test]
fn package_pkcs12_roundtrips_ec_key_with_password() {
    use rcgen::{CertificateParams, DnType, KeyPair, PKCS_ECDSA_P256_SHA256};

    // A self-signed EC leaf — enough to exercise the PKCS12 packaging.
    let key = KeyPair::generate_for(&PKCS_ECDSA_P256_SHA256).unwrap();
    let mut p = CertificateParams::new(vec![]).unwrap();
    p.distinguished_name.push(DnType::CommonName, "user-01");
    let cert = p.self_signed(&key).unwrap();

    let der = package_pkcs12(
        &key.serialize_pem(),
        &cert.pem(),
        "s3cret-p4ssw0rd",
        "AdminHelper",
    )
    .unwrap();

    // The .p12 must round-trip: MAC valid under the password (and only it),
    // and both the cert and the (EC) key extractable.
    let pfx = p12::PFX::parse(&der).unwrap();
    assert!(pfx.verify_mac("s3cret-p4ssw0rd"));
    assert!(!pfx.verify_mac("wrong"));
    assert_eq!(pfx.cert_x509_bags("s3cret-p4ssw0rd").unwrap().len(), 1);
    assert_eq!(pfx.key_bags("s3cret-p4ssw0rd").unwrap().len(), 1);
}

#[test]
fn package_pkcs12_rejects_short_password() {
    use rcgen::{CertificateParams, KeyPair, PKCS_ECDSA_P256_SHA256};

    // 3.58: the weak PKCS12 KDF makes a short export password an offline
    // brute-force target, so it is refused before packaging. Use VALID PEM so only
    // the length check can error — otherwise the test would pass vacuously (old
    // code without the check would fail on the bogus PEM with the same error kind).
    let key = KeyPair::generate_for(&PKCS_ECDSA_P256_SHA256).unwrap();
    let cert = CertificateParams::new(vec![])
        .unwrap()
        .self_signed(&key)
        .unwrap();
    let err =
        package_pkcs12(&key.serialize_pem(), &cert.pem(), "short", "AdminHelper").unwrap_err();
    assert!(matches!(err, AppError::Validation(_)));
}

// Real-handshake proof of the enrolled mTLS client: an in-process TLS server
// that REQUIRES a client cert (trusting a test CA) and presents a server cert
// under the same CA. The client built by build_mtls_client must present its
// cert, accept the server because it chains to the pinned CA — even when the
// hostname does not match (connect by IP, server SAN is "localhost") — and
// reject a server cert under a foreign CA.
mod mtls {
    use super::*;

    use rcgen::{
        BasicConstraints, CertificateParams, DnType, ExtendedKeyUsagePurpose, IsCa, KeyPair,
        PKCS_ECDSA_P256_SHA256,
    };
    use rustls::server::WebPkiClientVerifier;
    use rustls::ServerConfig;
    use tokio::net::TcpListener;

    use crate::test_tls::{get, serve_once};

    struct Ca {
        cert: rcgen::Certificate,
        params: CertificateParams,
        key: KeyPair,
    }

    // Pinned and issuing at once, so it carries the access intermediate's CN:
    // the desktop takes only a server leaf of that intermediate.
    fn make_ca() -> Ca {
        let key = KeyPair::generate_for(&PKCS_ECDSA_P256_SHA256).unwrap();
        let mut params = CertificateParams::new(vec![]).unwrap();
        params.is_ca = IsCa::Ca(BasicConstraints::Unconstrained);
        params
            .distinguished_name
            .push(DnType::CommonName, "AdminHelper Access Intermediate");
        let cert = params.self_signed(&key).unwrap();
        Ca { cert, params, key }
    }

    /// (cert_pem, key_pem) for a leaf signed by `ca`.
    fn make_leaf(
        ca: &Ca,
        cn: &str,
        sans: Vec<String>,
        eku: ExtendedKeyUsagePurpose,
    ) -> (String, String) {
        let key = KeyPair::generate_for(&PKCS_ECDSA_P256_SHA256).unwrap();
        let mut params = CertificateParams::new(sans).unwrap();
        params.distinguished_name.push(DnType::CommonName, cn);
        params.extended_key_usages.push(eku);
        let issuer = rcgen::Issuer::from_params(&ca.params, &ca.key);
        let cert = params.signed_by(&key, &issuer).unwrap();
        (cert.pem(), key.serialize_pem())
    }

    fn server_config(ca: &Ca, srv_cert_pem: &str, srv_key_pem: &str) -> Arc<ServerConfig> {
        let mut roots = RootCertStore::empty();
        roots.add(ca.cert.der().clone()).unwrap();
        let verifier = WebPkiClientVerifier::builder_with_provider(
            Arc::new(roots),
            crate::tofu::ring_provider(),
        )
        .build()
        .unwrap();
        let certs: Vec<CertificateDer<'static>> =
            CertificateDer::pem_slice_iter(srv_cert_pem.as_bytes())
                .collect::<Result<_, _>>()
                .unwrap();
        let key = PrivateKeyDer::from_pem_slice(srv_key_pem.as_bytes()).unwrap();
        let config = ServerConfig::builder_with_provider(crate::tofu::ring_provider())
            .with_safe_default_protocol_versions()
            .unwrap()
            .with_client_cert_verifier(verifier)
            .with_single_cert(certs, key)
            .unwrap();
        Arc::new(config)
    }

    #[tokio::test(flavor = "multi_thread", worker_threads = 2)]
    async fn presents_cert_and_pins_ca_ignoring_hostname() {
        let ca = make_ca();
        let (srv_cert, srv_key) = make_leaf(
            &ca,
            "server",
            vec!["localhost".to_string()],
            ExtendedKeyUsagePurpose::ServerAuth,
        );
        let (cli_cert, cli_key) =
            make_leaf(&ca, "user-01", vec![], ExtendedKeyUsagePurpose::ClientAuth);

        let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let port = listener.local_addr().unwrap().port();
        tokio::spawn(serve_once(
            listener,
            server_config(&ca, &srv_cert, &srv_key),
        ));

        let client = build_mtls_client(&cli_key, &cli_cert, &ca.cert.pem()).unwrap();
        assert_eq!(get(&client, port).await, Ok(reqwest::StatusCode::OK));
    }

    #[tokio::test(flavor = "multi_thread", worker_threads = 2)]
    async fn rejects_server_cert_under_a_foreign_ca() {
        let ca = make_ca();
        let foreign = make_ca();
        // Server cert is signed by the FOREIGN CA; the client pins OUR ca.
        let (srv_cert, srv_key) = make_leaf(
            &foreign,
            "server",
            vec!["localhost".to_string()],
            ExtendedKeyUsagePurpose::ServerAuth,
        );
        // The server still trusts OUR ca for client auth, so the client cert
        // is accepted server-side; the rejection must come from the client.
        let (cli_cert, cli_key) =
            make_leaf(&ca, "user-01", vec![], ExtendedKeyUsagePurpose::ClientAuth);

        let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let port = listener.local_addr().unwrap().port();
        tokio::spawn(serve_once(
            listener,
            server_config(&ca, &srv_cert, &srv_key),
        ));

        let client = build_mtls_client(&cli_key, &cli_cert, &ca.cert.pem()).unwrap();
        assert_eq!(get(&client, port).await, Err(()));
    }

    #[tokio::test(flavor = "multi_thread", worker_threads = 2)]
    async fn an_enrollment_beside_a_damaged_entry_keeps_the_pinned_ca() {
        let (ca, foreign) = (make_ca(), make_ca());
        let (cert, key) = make_leaf(&ca, "user-01", vec![], ExtendedKeyUsagePurpose::ClientAuth);
        for (entry, value) in [
            (KEYRING_KEY, keyring_store::DAMAGED),
            (KEYRING_CERT, keyring_store::DAMAGED),
            (KEYRING_CERT, "no PEM"),
        ] {
            for (issuer, trusted) in [(&ca, true), (&foreign, false)] {
                let (ctx, keyring) = process(standard());
                keyring.set(KEYRING_KEY, &key).unwrap();
                keyring.set(KEYRING_CERT, &cert).unwrap();
                keyring.set(KEYRING_CA, &ca.cert.pem()).unwrap();
                keyring.set(entry, value).unwrap();
                reload_identity(&ctx);
                let (srv_cert, srv_key) = make_leaf(
                    issuer,
                    "server",
                    vec!["localhost".to_string()],
                    ExtendedKeyUsagePurpose::ServerAuth,
                );
                let config = ServerConfig::builder_with_provider(crate::tofu::ring_provider())
                    .with_safe_default_protocol_versions()
                    .unwrap()
                    .with_no_client_auth()
                    .with_single_cert(
                        CertificateDer::pem_slice_iter(srv_cert.as_bytes())
                            .collect::<Result<_, _>>()
                            .unwrap(),
                        PrivateKeyDer::from_pem_slice(srv_key.as_bytes()).unwrap(),
                    )
                    .unwrap();
                let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
                let port = listener.local_addr().unwrap().port();
                let url = format!("https://127.0.0.1:{port}");
                tokio::spawn(serve_once(listener, Arc::new(config)));

                if trusted {
                    let client = enroll_client(&ctx, &url, true).unwrap();
                    assert_eq!(get(&client, port).await, Ok(reqwest::StatusCode::OK));
                } else {
                    let err = enroll_at(&ctx, &format!("{url}/enroll"), &url, "one-time", true)
                        .await
                        .unwrap_err();
                    assert_eq!(err.code(), "ERR_CA_PIN_MISMATCH", "{entry}: {err}");
                    assert_eq!(keyring.get(KEYRING_CA), Some(ca.cert.pem()));
                }
            }
        }
    }

    #[test]
    fn an_enrollment_beside_a_damaged_ca_entry_is_refused() {
        let (ctx, keyring) = process(standard());
        let (cert, key, _) = leaf();
        keyring.set(KEYRING_KEY, &key).unwrap();
        keyring.set(KEYRING_CERT, &cert).unwrap();
        keyring.set(KEYRING_CA, keyring_store::DAMAGED).unwrap();
        reload_identity(&ctx);
        let err = enroll_client(&ctx, "https://127.0.0.1", true).unwrap_err();
        assert!(matches!(err, AppError::KeyringDamaged(_)), "{err:?}");
    }

    // A cert that does NOT chain to the pinned CA (server reinstall / MITM)
    // must surface our explicit, danger-aware message — not the raw rustls
    // error — carrying the stable ERR_CA_PIN_MISMATCH code the login screen
    // keys its recovery action off.
    #[test]
    fn unpinned_ca_yields_danger_message() {
        let ca = make_ca();
        let foreign = make_ca();
        let (leaf_pem, _) = make_leaf(
            &foreign,
            "server",
            vec!["localhost".to_string()],
            ExtendedKeyUsagePurpose::ServerAuth,
        );

        let mut roots = RootCertStore::empty();
        roots.add(ca.cert.der().clone()).unwrap();
        let inner = WebPkiServerVerifier::builder_with_provider(
            Arc::new(roots),
            crate::tofu::ring_provider(),
        )
        .build()
        .unwrap();
        let verifier = CaPinVerifier { inner };

        let leaf_der = CertificateDer::pem_slice_iter(leaf_pem.as_bytes())
            .next()
            .unwrap()
            .unwrap();
        let name = ServerName::try_from("localhost").unwrap();
        let result = verifier.verify_server_cert(&leaf_der, &[], &name, &[], UnixTime::now());

        match result {
            Err(TlsError::General(msg)) => {
                assert!(
                    msg.contains("ERR_CA_PIN_MISMATCH"),
                    "Meldung muss den stabilen Fehlercode fuer das Login-Recovery tragen, war: {msg}"
                );
            }
            other => panic!("erwartet General-Gefahrenmeldung, war: {other:?}"),
        }
    }

    // The PKI through a root renewal (`rotate-root`, R-1021): the old root R,
    // the new root N, an access intermediate under each, and the cross
    // certificate X (subject and key of N, issued by R) that `switch` puts into
    // the gateway's chain. Built like `apps/ca-issuer/app/pki.py`.
    struct Renewal {
        old_root: Ca,
        new_root: Ca,
        old_access: Ca,
        new_access: Ca,
        cross: rcgen::Certificate,
    }

    fn ca_params(cn: &str, constraints: BasicConstraints) -> CertificateParams {
        let mut params = CertificateParams::new(vec![]).unwrap();
        params.is_ca = IsCa::Ca(constraints);
        params.distinguished_name.push(DnType::CommonName, cn);
        params
    }

    fn make_renewal() -> Renewal {
        let root = |cn: &str| {
            let key = KeyPair::generate_for(&PKCS_ECDSA_P256_SHA256).unwrap();
            let params = ca_params(cn, BasicConstraints::Unconstrained);
            let cert = params.self_signed(&key).unwrap();
            Ca { cert, params, key }
        };
        let intermediate = |cn: &str, root: &Ca| {
            let key = KeyPair::generate_for(&PKCS_ECDSA_P256_SHA256).unwrap();
            let params = ca_params(cn, BasicConstraints::Constrained(0));
            let cert = params
                .signed_by(&key, &rcgen::Issuer::from_params(&root.params, &root.key))
                .unwrap();
            Ca { cert, params, key }
        };
        let old_root = root("AdminHelper Root CA");
        let new_root = root("AdminHelper Root CA 2026-11-02");
        let cross = ca_params(
            "AdminHelper Root CA 2026-11-02",
            BasicConstraints::Constrained(1),
        )
        .signed_by(
            &new_root.key,
            &rcgen::Issuer::from_params(&old_root.params, &old_root.key),
        )
        .unwrap();
        let old_access = intermediate("AdminHelper Access Intermediate", &old_root);
        let new_access = intermediate("AdminHelper Access Intermediate 2026-11-02", &new_root);
        Renewal {
            old_root,
            new_root,
            old_access,
            new_access,
            cross,
        }
    }

    fn pems(certs: &[&rcgen::Certificate]) -> String {
        certs.iter().map(|cert| cert.pem()).collect()
    }

    /// (chain_pem, key_pem) of the gateway on :443: a server leaf under
    /// `access`, then `access`, then `rest`.
    fn gateway(access: &Ca, rest: &[&rcgen::Certificate]) -> (String, String) {
        let (leaf, key) = make_leaf(
            access,
            "gateway",
            vec!["localhost".to_string()],
            ExtendedKeyUsagePurpose::ServerAuth,
        );
        (format!("{leaf}{}{}", access.cert.pem(), pems(rest)), key)
    }

    /// Serve `gateway` once and connect with a desktop that holds `anchors` as
    /// its `enroll|ca`. The gateway's check of the desktop's leaf is not under
    /// test: it trusts the intermediate the leaf comes from.
    async fn connect(
        client_ca: &Ca,
        gateway: &(String, String),
        anchors: &str,
    ) -> Result<reqwest::Response, reqwest::Error> {
        let (cli_cert, cli_key) = make_leaf(
            client_ca,
            "user-01",
            vec![],
            ExtendedKeyUsagePurpose::ClientAuth,
        );
        let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let port = listener.local_addr().unwrap().port();
        tokio::spawn(serve_once(
            listener,
            server_config(client_ca, &gateway.0, &gateway.1),
        ));
        let client = build_mtls_client(&cli_key, &cli_cert, anchors).unwrap();
        tokio::time::timeout(
            std::time::Duration::from_secs(30),
            client.get(format!("https://127.0.0.1:{port}/")).send(),
        )
        .await
        .expect("the handshake did not finish within 30s")
    }

    // The pin the provisioning tab hands the agent as `--ca-fp` is the last PEM
    // of `enroll|ca`: the root :8444 presents in that phase, R while staged and
    // N from the switch on (spec: contract `chain`).
    #[test]
    fn the_pin_is_the_last_root_of_the_chain_in_every_phase() {
        let r = make_renewal();
        let fingerprint = |cert: &rcgen::Certificate| crate::tofu::fingerprint(cert.der());
        let staged = pems(&[&r.old_access.cert, &r.new_root.cert, &r.old_root.cert]);
        let switched = pems(&[&r.new_access.cert, &r.old_root.cert, &r.new_root.cert]);
        let finished = pems(&[&r.new_access.cert, &r.new_root.cert]);

        assert_eq!(
            root_fingerprint_of_chain(&staged),
            Some(fingerprint(&r.old_root.cert))
        );
        assert_eq!(
            root_fingerprint_of_chain(&switched),
            Some(fingerprint(&r.new_root.cert))
        );
        assert_eq!(
            root_fingerprint_of_chain(&finished),
            Some(fingerprint(&r.new_root.cert))
        );
    }

    // A desktop keeps its `enroll|ca` from its last enroll or renew until the
    // next one, so every phase's bundle must accept the gateway of the phase
    // after it: R alone the cross chain, a bundle with N the chain after finish.
    #[tokio::test(flavor = "multi_thread", worker_threads = 2)]
    async fn keeps_the_gateway_through_a_root_renewal() {
        let r = make_renewal();
        let before_stage = pems(&[&r.old_access.cert, &r.old_root.cert]);
        let staged = pems(&[&r.old_access.cert, &r.new_root.cert, &r.old_root.cert]);
        let switched = pems(&[&r.new_access.cert, &r.old_root.cert, &r.new_root.cert]);
        let compromised = pems(&[&r.new_access.cert, &r.new_root.cert]);
        let gateway_staged = gateway(&r.old_access, &[&r.old_root.cert]);
        let gateway_switched = gateway(&r.new_access, &[&r.cross, &r.old_root.cert]);
        let gateway_finished = gateway(&r.new_access, &[&r.new_root.cert]);

        let cases = [
            (
                "staged bundle, gateway before the switch",
                &staged,
                &gateway_staged,
            ),
            (
                "bundle from before the stage, switched gateway",
                &before_stage,
                &gateway_switched,
            ),
            (
                "staged bundle, switched gateway",
                &staged,
                &gateway_switched,
            ),
            (
                "staged bundle, finished gateway",
                &staged,
                &gateway_finished,
            ),
            (
                "switched bundle, switched gateway",
                &switched,
                &gateway_switched,
            ),
            (
                "switched bundle, finished gateway",
                &switched,
                &gateway_finished,
            ),
            (
                "compromised bundle, switched gateway",
                &compromised,
                &gateway_switched,
            ),
        ];
        for (case, anchors, gateway) in cases {
            let response = connect(&r.old_access, gateway, anchors).await;
            assert_eq!(
                response.map(|resp| resp.status()).ok(),
                Some(reqwest::StatusCode::OK),
                "{case}"
            );
        }
    }

    // The counter-case: a desktop that last renewed before the stage trusts R
    // only, and after finish the gateway no longer chains to R. It must fail on
    // the pin, the same gateway still serving a desktop that holds N.
    #[tokio::test(flavor = "multi_thread", worker_threads = 2)]
    async fn loses_the_gateway_after_finish_with_a_bundle_from_before_the_stage() {
        let r = make_renewal();
        let before_stage = pems(&[&r.old_access.cert, &r.old_root.cert]);
        let staged = pems(&[&r.old_access.cert, &r.new_root.cert, &r.old_root.cert]);
        let gateway_finished = gateway(&r.new_access, &[&r.new_root.cert]);

        let held_n = connect(&r.old_access, &gateway_finished, &staged).await;
        assert_eq!(
            held_n.map(|resp| resp.status()).ok(),
            Some(reqwest::StatusCode::OK)
        );

        let err = connect(&r.old_access, &gateway_finished, &before_stage)
            .await
            .expect_err("a bundle with R only reached the finished gateway");
        let mut causes = Vec::new();
        let mut cause: Option<&dyn std::error::Error> = Some(&err);
        while let Some(current) = cause {
            causes.push(current.to_string());
            cause = current.source();
        }
        assert!(
            causes.iter().any(|c| c.contains("ERR_CA_PIN_MISMATCH")),
            "expected the pin mismatch, got: {causes:?}"
        );
    }

    // A serverAuth leaf under the same root but of the tunnel intermediate (the
    // frps leaf) chains to the pin and, by IP, fails only on the name: it is
    // still not the gateway. No ERR_CA_PIN_MISMATCH, a reset would not help.
    #[tokio::test(flavor = "multi_thread", worker_threads = 2)]
    async fn refuses_a_server_leaf_of_another_intermediate_under_the_pinned_root() {
        let r = make_renewal();
        let key = KeyPair::generate_for(&PKCS_ECDSA_P256_SHA256).unwrap();
        let params = ca_params(
            "AdminHelper Tunnel Intermediate",
            BasicConstraints::Constrained(0),
        );
        let cert = params
            .signed_by(
                &key,
                &rcgen::Issuer::from_params(&r.old_root.params, &r.old_root.key),
            )
            .unwrap();
        let tunnel = Ca { cert, params, key };
        let anchors = pems(&[&r.old_access.cert, &r.old_root.cert]);
        let frps = gateway(&tunnel, &[&r.old_root.cert]);

        let err = connect(&r.old_access, &frps, &anchors)
            .await
            .expect_err("a leaf of the tunnel intermediate reached the desktop");
        let mut causes = Vec::new();
        let mut cause: Option<&dyn std::error::Error> = Some(&err);
        while let Some(current) = cause {
            causes.push(current.to_string());
            cause = current.source();
        }
        assert!(
            causes
                .iter()
                .any(|c| c.contains("not issued by the access intermediate")),
            "expected the issuer check, got: {causes:?}"
        );
        assert!(
            !causes.iter().any(|c| c.contains("ERR_CA_PIN_MISMATCH")),
            "the issuer check is no pin mismatch, got: {causes:?}"
        );

        let gateway = gateway(&r.old_access, &[&r.old_root.cert]);
        let response = connect(&r.old_access, &gateway, &anchors).await;
        assert_eq!(
            response.map(|resp| resp.status()).ok(),
            Some(reqwest::StatusCode::OK)
        );
    }

    // ── R-1054: the trust generation at /ca/trust, over mTLS ───────────

    /// A gateway that demands the client certificate, as on :443, and answers one request
    /// with `response`: the client presenting it, the gateway's URL, and the request head.
    async fn answers_once(
        response: String,
    ) -> (reqwest::Client, String, tokio::task::JoinHandle<String>) {
        use tokio::io::{AsyncReadExt, AsyncWriteExt};

        let ca = make_ca();
        let (srv_cert, srv_key) = make_leaf(
            &ca,
            "server",
            vec!["localhost".to_string()],
            ExtendedKeyUsagePurpose::ServerAuth,
        );
        let (cli_cert, cli_key) =
            make_leaf(&ca, "user-01", vec![], ExtendedKeyUsagePurpose::ClientAuth);
        let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let url = format!(
            "https://127.0.0.1:{}",
            listener.local_addr().unwrap().port()
        );
        let acceptor = tokio_rustls::TlsAcceptor::from(server_config(&ca, &srv_cert, &srv_key));
        let request = tokio::spawn(async move {
            let (tcp, _) = listener.accept().await.unwrap();
            let mut tls = acceptor.accept(tcp).await.unwrap();
            let mut head = Vec::new();
            let mut buf = [0u8; 1024];
            while !head.windows(4).any(|w| w == b"\r\n\r\n") {
                match tls.read(&mut buf).await {
                    Ok(0) | Err(_) => break,
                    Ok(n) => head.extend_from_slice(&buf[..n]),
                }
            }
            // The client stops reading an answer that is too long.
            let _ = tls.write_all(response.as_bytes()).await;
            let _ = tls.shutdown().await;
            String::from_utf8_lossy(&head).into_owned()
        });
        let client = build_mtls_client(&cli_key, &cli_cert, &ca.cert.pem()).unwrap();
        (client, url, request)
    }

    fn answer(status: &str, content_type: &str, body: &str) -> String {
        format!(
            "HTTP/1.1 {status}\r\ncontent-type: {content_type}\r\ncontent-length: {}\r\nconnection: close\r\n\r\n{body}",
            body.len()
        )
    }

    const NAMED: &str = "139a62a94601003257d9e50a799f24575ed90c88d9e7e3802f4fe8a7098da902";

    fn named(generation: &str) -> String {
        format!(r#"{{"generation":"{generation}"}}"#)
    }

    #[tokio::test(flavor = "multi_thread", worker_threads = 2)]
    async fn the_issuer_names_its_trust_generation_over_mtls() {
        let (client, url, request) =
            answers_once(answer("200 OK", "application/json", &named(NAMED))).await;

        let generation = trust_generation_at(&client, &format!("{url}/")).await;

        assert_eq!(generation.unwrap(), Some(NAMED.to_string()));
        let head = request.await.unwrap();
        assert!(head.starts_with("GET /ca/trust HTTP/1.1\r\n"), "{head}");
    }

    #[tokio::test(flavor = "multi_thread", worker_threads = 2)]
    async fn the_media_type_counts_not_its_case_or_parameters() {
        let (client, url, _) = answers_once(answer(
            "200 OK",
            "Application/JSON; charset=utf-8",
            &named(NAMED),
        ))
        .await;
        assert_eq!(
            trust_generation_at(&client, &url).await.unwrap(),
            Some(NAMED.to_string())
        );
    }

    #[tokio::test(flavor = "multi_thread", worker_threads = 2)]
    async fn a_server_without_the_route_names_no_trust_generation() {
        for response in [
            answer(
                "404 Not Found",
                "application/json",
                r#"{"detail":"Not Found"}"#,
            ),
            // What the server answers behind a gateway without the location: the web UI.
            answer(
                "200 OK",
                "text/html; charset=utf-8",
                "<!doctype html><title>AdminHelper</title>",
            ),
            answer("200 OK", "text/plain", &named(NAMED)),
        ] {
            let (client, url, _) = answers_once(response.clone()).await;
            assert_eq!(
                trust_generation_at(&client, &url).await.unwrap(),
                None,
                "{response}"
            );
        }
    }

    #[tokio::test(flavor = "multi_thread", worker_threads = 2)]
    async fn every_other_answer_is_an_error() {
        let padded = format!(
            r#"{{"generation":"{NAMED}","padding":"{}"}}"#,
            "x".repeat(MAX_TRUST_ANSWER)
        );
        for (response, expected) in [
            (
                answer("403 Forbidden", "application/json", r#"{"detail":"no"}"#),
                "the issuer answered 403 Forbidden",
            ),
            (
                answer("429 Too Many Requests", "text/html", "slow down"),
                "the issuer answered 429 Too Many Requests",
            ),
            (
                answer("502 Bad Gateway", "text/html", "<html>bad gateway</html>"),
                "the issuer answered 502 Bad Gateway",
            ),
            (
                answer("200 OK", "application/json", r#"{"generation":"#),
                "parse the answer",
            ),
            (
                answer("200 OK", "application/json", r#"{"other":"x"}"#),
                "parse the answer",
            ),
            (
                answer("200 OK", "application/json", &named(&NAMED.to_uppercase())),
                "names no trust generation",
            ),
            (
                answer("200 OK", "application/json", &named(&NAMED[1..])),
                "names no trust generation",
            ),
            (
                answer("200 OK", "application/json", &padded),
                "the answer exceeds 4096 bytes",
            ),
            // It announces more than it sends: the read stops at the cap, before an end
            // that never comes.
            (
                format!(
                    "HTTP/1.1 200 OK\r\ncontent-type: application/json\r\ncontent-length: 1000000\r\nconnection: close\r\n\r\n{padded}"
                ),
                "the answer exceeds 4096 bytes",
            ),
        ] {
            let (client, url, _) = answers_once(response).await;
            let error = trust_generation_at(&client, &url)
                .await
                .unwrap_err()
                .to_string();
            assert!(error.contains(expected), "{expected:?} not in {error:?}");
        }
    }
}

// The steps of the enroll flows that touch only the keyring, against the
// in-memory keyring (R-0294), in the migrated workspace: its entries carry no
// prefix, so the constants are its keys.

/// (cert_pem, key_pem, fingerprint) of a self-signed leaf.
fn leaf() -> (String, String, String) {
    use rcgen::{CertificateParams, KeyPair, PKCS_ECDSA_P256_SHA256};
    let key = KeyPair::generate_for(&PKCS_ECDSA_P256_SHA256).unwrap();
    let cert = CertificateParams::new(vec![])
        .unwrap()
        .self_signed(&key)
        .unwrap();
    (
        cert.pem(),
        key.serialize_pem(),
        crate::tofu::fingerprint(cert.der()),
    )
}

#[test]
fn a_device_enrollment_names_the_held_leaf_before_a_remembered_one() {
    let (ctx, keyring) = process(standard());
    let (cert, _, fingerprint) = leaf();
    keyring.set(KEYRING_CERT, &cert).unwrap();
    keyring.set(KEYRING_REPLACES, "remembered").unwrap();
    assert_eq!(
        pending_replaces(&ctx, EnrollmentKind::Device).unwrap(),
        Some(fingerprint)
    );
}

#[test]
fn a_device_enrollment_without_an_identity_names_the_remembered_leaf() {
    let (ctx, keyring) = process(standard());
    keyring.set(KEYRING_REPLACES, "remembered").unwrap();
    assert_eq!(
        pending_replaces(&ctx, EnrollmentKind::Device)
            .unwrap()
            .as_deref(),
        Some("remembered")
    );
}

#[test]
fn a_browser_export_names_nothing_from_the_keyring() {
    let (ctx, keyring) = process(standard());
    let (cert, _, _) = leaf();
    keyring.set(KEYRING_CERT, &cert).unwrap();
    keyring.set(KEYRING_REPLACES, "remembered").unwrap();
    assert_eq!(
        pending_replaces(&ctx, EnrollmentKind::Browser).unwrap(),
        None
    );
}

#[test]
fn only_a_stored_enrollment_drops_the_remembered_leaf() {
    let (ctx, keyring) = process(standard());
    keyring.set(KEYRING_REPLACES, "remembered").unwrap();
    settle_replaces(&ctx, &Err(AppError::Keyring("write failed".to_string())));
    assert_eq!(keyring.get(KEYRING_REPLACES).as_deref(), Some("remembered"));
    settle_replaces(&ctx, &Ok(()));
    assert_eq!(keyring.get(KEYRING_REPLACES), None);
}

#[tokio::test]
async fn a_reset_with_the_server_out_of_reach_remembers_the_leaf_and_deletes_the_identity() {
    let (ctx, keyring) = process(standard());
    let (cert, key, fingerprint) = leaf();
    keyring.set(KEYRING_KEY, &key).unwrap();
    keyring.set(KEYRING_CERT, &cert).unwrap();
    keyring.set(KEYRING_CA, &cert).unwrap();
    // The identity is sound; what fails is reaching the server.
    assert!(enrolled_client(&ctx).is_ok());
    // Held, not freed: nobody listens on the port, and no parallel test's
    // server can be handed it.
    let (_reserved, port) = crate::test_tls::refused_port();

    let outcome = reset_identity(&ctx, &format!("https://127.0.0.1:{port}"))
        .await
        .unwrap();

    assert_eq!(outcome, ResetOutcome::LocalOnly);
    assert_eq!(keyring.get(KEYRING_REPLACES), Some(fingerprint));
    for entry in [KEYRING_KEY, KEYRING_CERT, KEYRING_CA] {
        assert_eq!(keyring.get(entry), None, "{entry}");
    }
}

#[tokio::test]
async fn a_reset_while_the_keyring_cannot_be_read_keeps_the_identity() {
    let (ctx, keyring) = process(standard());
    let (cert, key, _) = leaf();
    for (entry, value) in [(KEYRING_KEY, &key), (KEYRING_CERT, &cert)] {
        keyring.set(entry, value).unwrap();
    }
    keyring.lock();

    let err = reset_identity(&ctx, "https://192.0.2.1").await.unwrap_err();

    assert_eq!(err.code(), "ERR_KEYRING");
    assert_eq!(keyring.get(KEYRING_KEY), Some(key));
    assert_eq!(keyring.get(KEYRING_CERT), Some(cert));
}

#[tokio::test]
async fn a_damaged_entry_does_not_keep_an_identity_from_being_reset() {
    let (ctx, keyring) = process(standard());
    let (cert, key, fingerprint) = leaf();
    let (_reserved, port) = crate::test_tls::refused_port();
    let server = format!("https://127.0.0.1:{port}");

    // The leaf can still be read: the next enrollment names it.
    keyring.set(KEYRING_KEY, keyring_store::DAMAGED).unwrap();
    keyring.set(KEYRING_CERT, &cert).unwrap();
    let outcome = reset_identity(&ctx, &server).await.unwrap();
    assert_eq!(outcome, ResetOutcome::LocalOnly);
    assert_eq!(keyring.get(KEYRING_REPLACES), Some(fingerprint));
    assert_eq!(keyring.get(KEYRING_KEY), None);

    // It cannot: there is nothing left to name, and the outcome says so.
    let no_cert = "-----BEGIN CERTIFICATE-----\nZ2FyYmFnZQ==\n-----END CERTIFICATE-----\n";
    for unreadable in [keyring_store::DAMAGED, "no PEM", no_cert] {
        keyring.set(KEYRING_KEY, &key).unwrap();
        keyring.set(KEYRING_CERT, unreadable).unwrap();
        reload_identity(&ctx);
        let outcome = reset_identity(&ctx, &server).await.unwrap();
        assert_eq!(outcome, ResetOutcome::Unreadable, "{unreadable:?}");
        assert_eq!(keyring.get(KEYRING_CERT), None);
    }
    assert_eq!(
        reset_identity(&ctx, &server).await.unwrap(),
        ResetOutcome::NotEnrolled
    );
}

#[tokio::test]
async fn one_entry_that_cannot_be_read_stops_a_reset_and_an_enrollment() {
    let (ctx, keyring) = process(standard());
    let (cert, key, _) = leaf();
    for (key, cert) in [
        (key.as_str(), keyring_store::REFUSED),
        (keyring_store::REFUSED, cert.as_str()),
        (keyring_store::DAMAGED, keyring_store::REFUSED),
    ] {
        keyring.set(KEYRING_KEY, key).unwrap();
        keyring.set(KEYRING_CERT, cert).unwrap();
        reload_identity(&ctx);
        let err = reset_identity(&ctx, "https://192.0.2.1").await.unwrap_err();
        assert_eq!(err.code(), "ERR_KEYRING");
        assert_eq!(keyring.get(KEYRING_KEY).as_deref(), Some(key));
        assert_eq!(keyring.get(KEYRING_CERT).as_deref(), Some(cert));
        assert!(pending_replaces(&ctx, EnrollmentKind::Device).is_err());
    }
}

#[test]
fn a_damaged_entry_does_not_keep_a_device_from_enrolling() {
    let (ctx, keyring) = process(standard());
    keyring.set(KEYRING_CERT, keyring_store::DAMAGED).unwrap();
    keyring.set(KEYRING_REPLACES, "remembered").unwrap();
    let device = || pending_replaces(&ctx, EnrollmentKind::Device).unwrap();
    assert_eq!(device().as_deref(), Some("remembered"));
    keyring
        .set(KEYRING_REPLACES, keyring_store::DAMAGED)
        .unwrap();
    assert_eq!(device(), None);
}

#[tokio::test]
async fn an_enrollment_says_whether_it_took_the_place_of_an_unreadable_leaf() {
    const NO_CERT: &str = "-----BEGIN CERTIFICATE-----\nZ2FyYmFnZQ==\n-----END CERTIFICATE-----\n";
    const DAMAGED: &str = keyring_store::DAMAGED;
    let (readable, key, _) = leaf();
    for (cert, key, remembered, expected) in [
        (None, None, None, false),
        (Some(readable.as_str()), Some(key.as_str()), None, false),
        (Some(DAMAGED), Some(&key), None, true),
        (Some("no PEM"), Some(&key), None, true),
        (Some(NO_CERT), Some(&key), None, true),
        // The leaf is read, and named, beside a damaged key.
        (Some(&readable), Some(DAMAGED), None, false),
        // A leaf a reset remembered is named, whatever is left of the entry.
        (Some(DAMAGED), Some(&key), Some("remembered"), false),
        (None, None, Some(DAMAGED), true),
    ] {
        let (ctx, keyring) = process(standard());
        for (entry, value) in [
            (KEYRING_CERT, cert),
            (KEYRING_KEY, key),
            (KEYRING_CA, key.map(|_| readable.as_str())),
            (KEYRING_REPLACES, remembered),
        ] {
            if let Some(value) = value {
                keyring.set(entry, value).unwrap();
            }
        }
        reload_identity(&ctx);
        let (url, _request) = answer_once(json_response(
            "200 OK",
            r#"{"fullchain":"LEAF+ACCESS","chain":"ACCESS+ROOT"}"#,
        ))
        .await;

        let unreadable = enroll_at(&ctx, &format!("{url}/enroll"), &url, "one-time", false)
            .await
            .unwrap();

        assert_eq!(
            unreadable,
            expected,
            "{cert:?}, key damaged {}, {remembered:?}",
            key == Some(DAMAGED)
        );
    }
}

#[test]
fn a_device_enrollment_does_not_call_an_unreadable_remembered_leaf_none() {
    let (ctx, keyring) = process(standard());
    keyring
        .set(KEYRING_REPLACES, keyring_store::REFUSED)
        .unwrap();
    let err = pending_replaces(&ctx, EnrollmentKind::Device).unwrap_err();
    assert_eq!(err.code(), "ERR_KEYRING");
}

// The identity line of the settings (R-0240), against the in-memory keyring.

/// A fullchain as the issuer returns it: a leaf for `cn` (no CN at all for
/// `None`) that expires on 2027-01-13, then the intermediate that signed it.
fn fullchain(cn: Option<&str>) -> String {
    use rcgen::{
        date_time_ymd, BasicConstraints, CertificateParams, DistinguishedName, DnType, IsCa,
        KeyPair, PKCS_ECDSA_P256_SHA256,
    };
    let ca_key = KeyPair::generate_for(&PKCS_ECDSA_P256_SHA256).unwrap();
    let mut ca = CertificateParams::new(vec![]).unwrap();
    ca.is_ca = IsCa::Ca(BasicConstraints::Unconstrained);
    ca.distinguished_name.push(DnType::CommonName, "Access CA");
    let ca_cert = ca.self_signed(&ca_key).unwrap();
    let issuer = rcgen::Issuer::new(ca, ca_key);

    let key = KeyPair::generate_for(&PKCS_ECDSA_P256_SHA256).unwrap();
    let mut params = CertificateParams::new(vec![]).unwrap();
    params.distinguished_name = DistinguishedName::new();
    if let Some(cn) = cn {
        params.distinguished_name.push(DnType::CommonName, cn);
    }
    params.not_after = date_time_ymd(2027, 1, 13);
    let leaf = params.signed_by(&key, &issuer).unwrap();
    format!("{}{}", leaf.pem(), ca_cert.pem())
}

/// Store `cert` next to a key, as an enrollment does.
fn enrolled_with(keyring: &MemoryKeyring, cert: &str) {
    let (_, key, _) = leaf();
    keyring.set(KEYRING_KEY, &key).unwrap();
    keyring.set(KEYRING_CERT, cert).unwrap();
}

#[test]
fn a_held_leaf_counts_as_expired_from_its_not_after_on() {
    let (ctx, keyring) = process(standard());
    let not_after = chrono::DateTime::parse_from_rfc3339("2027-01-13T00:00:00Z")
        .unwrap()
        .timestamp();
    assert!(!held_leaf_expired_at(&ctx, not_after), "not enrolled");

    enrolled_with(&keyring, &fullchain(Some("admin")));
    reload_identity(&ctx);

    assert!(!held_leaf_expired_at(&ctx, not_after - 1));
    assert!(held_leaf_expired_at(&ctx, not_after));
    assert!(held_leaf_expired_at(&ctx, not_after + 86_400));
    assert!(!leaf_expired_at("not a certificate", not_after + 86_400));
}

#[test]
fn the_identity_is_the_name_and_expiry_of_the_leaf_not_the_intermediate() {
    let (ctx, keyring) = process(standard());
    enrolled_with(&keyring, &fullchain(Some("admin")));

    let identity = device_identity(&ctx).unwrap().expect("enrolled");

    assert_eq!(identity.name, "admin");
    assert_eq!(identity.not_after, "2027-01-13T00:00:00+00:00");
}

#[test]
fn a_leaf_without_a_common_name_is_an_error() {
    let (ctx, keyring) = process(standard());
    enrolled_with(&keyring, &fullchain(None));
    assert!(matches!(
        device_identity(&ctx),
        Err(AppError::Validation(_))
    ));
}

#[test]
fn a_stored_cert_that_does_not_parse_is_an_error() {
    let (ctx, keyring) = process(standard());
    enrolled_with(
        &keyring,
        "-----BEGIN CERTIFICATE-----\nZ2FyYmFnZQ==\n-----END CERTIFICATE-----\n",
    );
    assert!(matches!(
        device_identity(&ctx),
        Err(AppError::Validation(_))
    ));
    enrolled_with(&keyring, "kein pem");
    assert!(matches!(
        device_identity(&ctx),
        Err(AppError::Validation(_))
    ));
}

#[test]
fn without_a_key_there_is_no_identity() {
    let (ctx, keyring) = process(standard());
    keyring
        .set(KEYRING_CERT, &fullchain(Some("admin")))
        .unwrap();
    assert!(matches!(device_identity(&ctx), Ok(None)));
}

#[test]
fn without_a_cert_there_is_no_identity() {
    let (ctx, keyring) = process(standard());
    let (_, key, _) = leaf();
    keyring.set(KEYRING_KEY, &key).unwrap();
    assert!(matches!(device_identity(&ctx), Ok(None)));
}

// ── R-0431: one identity per workspace ─────────────────────────────────

/// The process of `workspace`, and its keyring, empty at the start.
fn process(workspace: Workspace) -> (AppContext, MemoryKeyring) {
    let keyring = MemoryKeyring::default();
    (process_on(&keyring, Some(workspace)), keyring)
}

/// The process of `workspace` (none: the launcher) on `keyring`.
fn process_on(keyring: &MemoryKeyring, workspace: Option<Workspace>) -> AppContext {
    AppContext::with_secrets(Path::new("/nonexistent"), workspace, keyring.clone())
}

/// A migrated workspace: its keys carry no prefix, as before workspaces.
fn standard() -> Workspace {
    Workspace {
        id: WorkspaceId::parse("standard").unwrap(),
        name: "Standard".to_string(),
        legacy_keys: true,
    }
}

/// A workspace created after the migration: its keys carry its id.
fn created(id: &str) -> Workspace {
    Workspace {
        id: WorkspaceId::parse(id).unwrap(),
        name: id.to_string(),
        legacy_keys: false,
    }
}

const ENTRIES: [&str; 4] = [KEYRING_KEY, KEYRING_CERT, KEYRING_CA, KEYRING_REPLACES];

/// The identity as an enrollment before workspaces left it: entries without a prefix.
fn enrolled_before_workspaces(keyring: &MemoryKeyring) -> (String, String) {
    let (cert, key, _) = leaf();
    keyring.set(KEYRING_KEY, &key).unwrap();
    keyring.set(KEYRING_CERT, &cert).unwrap();
    keyring.set(KEYRING_CA, &cert).unwrap();
    (key, cert)
}

fn issued(cert: &str) -> IssuedIdentity {
    IssuedIdentity {
        fullchain: cert.to_string(),
        chain: cert.to_string(),
    }
}

// R-0644: the identity is read once, and again after enrolling, renewing and resetting.

#[test]
fn two_calls_share_the_held_identity_instead_of_copying_the_key() {
    let (ctx, keyring) = process(standard());
    enrolled_before_workspaces(&keyring);
    let first = held_identity(&ctx).unwrap().unwrap();
    let second = held_identity(&ctx).unwrap().unwrap();
    assert!(Arc::ptr_eq(&first, &second));
}

// One cell per process held one identity before R-0710, whatever keyring it came from.
#[test]
fn two_contexts_share_no_identity() {
    let ((a, of_a), (b, of_b)) = (process(standard()), process(standard()));
    let (key_a, _) = enrolled_before_workspaces(&of_a);
    let (key_b, cert_b) = enrolled_before_workspaces(&of_b);
    assert_eq!(*load_identity(&a).unwrap().unwrap().0, key_a);
    assert_eq!(*load_identity(&b).unwrap().unwrap().0, key_b);

    // A reset in one neither deletes nor reloads what the other holds.
    of_b.delete(KEYRING_KEY).unwrap();
    clear_identity(&a).unwrap();
    assert!(!is_enrolled(&a).unwrap());
    assert_eq!(of_b.get(KEYRING_CERT), Some(cert_b));
    assert!(is_enrolled(&b).unwrap());
}

#[test]
fn the_identity_is_read_once_not_on_every_call() {
    let (ctx, keyring) = process(standard());
    let (key, cert) = enrolled_before_workspaces(&keyring);
    assert!(is_enrolled(&ctx).unwrap());
    let identity = device_identity(&ctx).unwrap();
    // Gone from the keyring behind enrollment's back: the calls keep what they read.
    for entry in [KEYRING_KEY, KEYRING_CERT, KEYRING_CA] {
        keyring.delete(entry).unwrap();
    }
    assert!(is_enrolled(&ctx).unwrap());
    assert_eq!(
        load_identity(&ctx).unwrap(),
        Some((Zeroizing::new(key), cert.clone(), cert))
    );
    assert_eq!(
        device_identity(&ctx).unwrap().map(|i| i.name),
        identity.map(|i| i.name)
    );
}

#[test]
fn clearing_tries_every_entry_and_reports_the_first_failure() {
    let (ctx, keyring) = process(standard());
    enrolled_before_workspaces(&keyring);
    let tried = std::cell::RefCell::new(Vec::new());

    let result = clear_identity_with(&ctx, |key| {
        tried.borrow_mut().push(key.to_string());
        if key.ends_with(KEYRING_KEY) {
            Err(AppError::Keyring("locked".to_string()))
        } else {
            keyring.delete(key)
        }
    });

    assert_eq!(result.unwrap_err().to_string(), "locked");
    assert_eq!(tried.borrow().len(), 4);
}

#[test]
fn the_leftover_probe_of_a_crashed_run_goes_with_the_identity() {
    let (ctx, keyring) = process(standard());
    for forget in [clear_identity, purge_identity] {
        enrolled_before_workspaces(&keyring);
        keyring.set(KEYRING_PROBE, "p").unwrap();
        forget(&ctx).unwrap();
        assert_eq!(keyring.get(KEYRING_PROBE), None);
    }
}

#[tokio::test]
async fn a_failed_renewal_keeps_the_old_identity() {
    let (ctx, _) = process(standard());
    let (cert, key, _) = leaf();
    store_identity(&ctx, &key, &issued(&cert)).unwrap();
    let before = load_identity(&ctx).unwrap().unwrap();
    // Whole and valid but for its size: only the bound can refuse it.
    let oversized = format!(
        r#"{{"fullchain":"NEW","chain":"NEW","pad":"{}"}}"#,
        "x".repeat(crate::http_client::MAX_AUTH_ANSWER)
    );
    for (answer, expected) in [
        (json_response("200 OK", &oversized), "larger than 64 KiB"),
        (
            json_response("403 Forbidden", r#"{"detail":"revoked"}"#),
            "403",
        ),
        (
            json_response("200 OK", r#"{"fullchain":"NEW","chain":""}"#),
            "Unvollständige Renew-Antwort",
        ),
    ] {
        let (url, _request) = answer_once(answer).await;
        let client = crate::http_client::with_timeouts(reqwest::Client::builder())
            .build()
            .unwrap();
        let err = renew_with(&ctx, client, &url).await.unwrap_err();
        assert!(err.to_string().contains(expected), "{expected}: {err}");
        // From the keyring, not from what the process holds.
        reload_identity(&ctx);
        assert_eq!(
            load_identity(&ctx).unwrap().as_ref(),
            Some(&before),
            "{expected}"
        );
    }
}

#[test]
fn resetting_and_storing_read_the_identity_again() {
    let (ctx, keyring) = process(standard());
    enrolled_before_workspaces(&keyring);
    assert!(is_enrolled(&ctx).unwrap());

    clear_identity(&ctx).unwrap();
    assert!(!is_enrolled(&ctx).unwrap());

    let (cert, key, _) = leaf();
    store_identity(&ctx, &key, &issued(&cert)).unwrap();
    assert_eq!(
        load_identity(&ctx).unwrap(),
        Some((Zeroizing::new(key), cert.clone(), cert))
    );

    purge_identity(&ctx).unwrap();
    assert!(load_identity(&ctx).unwrap().is_none());
}

#[test]
fn a_failed_read_is_not_held_and_the_next_call_reads_again() {
    let (ctx, keyring) = process(standard());
    enrolled_before_workspaces(&keyring);
    let failing = |_: &str| Err(AppError::Keyring("locked".to_string()));
    let Err(err) = held_identity_with(&ctx, failing) else {
        panic!("a failed keyring read is held as no identity");
    };
    let err = err.to_string();
    assert!(err.contains("keyring") && err.contains("locked"), "{err}");

    let reads = std::cell::Cell::new(0);
    let counting = |key: &str| {
        reads.set(reads.get() + 1);
        keyring.try_get(key)
    };
    assert!(held_identity_with(&ctx, counting).unwrap().is_some());
    assert_eq!(reads.get(), 3, "the failed read was held");
    assert!(held_identity_with(&ctx, counting).unwrap().is_some());
    assert_eq!(reads.get(), 3, "the second call read the keyring again");
}

#[tokio::test]
async fn a_locked_keyring_is_reported_not_taken_for_a_missing_identity() {
    let (ctx, keyring) = process(standard());
    enrolled_before_workspaces(&keyring);
    keyring.lock();
    reload_identity(&ctx);

    let client = enrolled_client(&ctx).map(|_| ()).unwrap_err();
    let renewal = maybe_renew_with(
        &ctx,
        "https://192.0.2.1",
        RENEW_BUDGET,
        |_| async { panic!("asked for the trust generation without an identity") },
        |_| async { panic!("renewed without an identity") },
    )
    .await
    .map(|_| ())
    .unwrap_err();

    for error in [client, renewal] {
        assert_eq!(error.code(), "ERR_KEYRING");
        assert!(error.to_string().contains("could not be read"), "{error}");
    }
}

#[test]
fn a_ca_fingerprint_that_cannot_be_read_is_an_error() {
    let (ctx, keyring) = process(standard());
    enrolled_before_workspaces(&keyring);
    let failing = |_: &str| Err(AppError::Keyring("locked".to_string()));
    let err = pinned_ca_fingerprint_with(&ctx, failing)
        .unwrap_err()
        .to_string();
    assert!(err.contains("keyring") && err.contains("locked"), "{err}");
    // The keyring answers again: nothing of the failure is held.
    assert!(pinned_ca_fingerprint(&ctx).unwrap().is_some());

    keyring.set(KEYRING_CA, "not a certificate").unwrap();
    reload_identity(&ctx);
    assert!(pinned_ca_fingerprint(&ctx).is_err());

    // An enrolled device whose chain is gone is not "not enrolled".
    keyring.delete(KEYRING_CA).unwrap();
    reload_identity(&ctx);
    assert!(is_enrolled(&ctx).unwrap());
    assert!(pinned_ca_fingerprint(&ctx).is_err());
}

#[test]
fn a_read_that_a_reload_overlaps_is_not_held() {
    let (ctx, keyring) = process(standard());
    enrolled_before_workspaces(&keyring);
    let reads = std::cell::Cell::new(0);
    let reloading = |key: &str| {
        reads.set(reads.get() + 1);
        if reads.get() == 1 {
            reload_identity(&ctx);
        }
        keyring.try_get(key)
    };
    assert!(held_identity_with(&ctx, reloading).unwrap().is_some());
    let counting = |key: &str| {
        reads.set(reads.get() + 1);
        keyring.try_get(key)
    };
    assert!(held_identity_with(&ctx, counting).unwrap().is_some());
    assert_eq!(reads.get(), 6, "the overlapped read was held");
}

#[test]
fn workspace_keys_standard_reads_the_identity_from_before_workspaces() {
    let (ctx, keyring) = process(standard());
    let (key, cert) = enrolled_before_workspaces(&keyring);

    assert!(is_enrolled(&ctx).unwrap());
    assert_eq!(
        load_identity(&ctx).unwrap(),
        Some((Zeroizing::new(key), cert.clone(), cert))
    );
    assert!(pinned_ca_fingerprint(&ctx).unwrap().is_some());
}

#[test]
fn workspace_keys_a_new_workspace_stores_its_identity_behind_its_prefix() {
    let workspace = created("w-0a1b2c3d");
    let prefix = workspace.keyring_prefix();
    let (ctx, keyring) = process(workspace);
    let (cert, key, _) = leaf();

    store_identity(&ctx, &key, &issued(&cert)).unwrap();

    assert!(is_enrolled(&ctx).unwrap());
    for entry in [KEYRING_KEY, KEYRING_CERT, KEYRING_CA] {
        assert!(
            keyring.get(&format!("{prefix}{entry}")).is_some(),
            "{entry}"
        );
        assert_eq!(keyring.get(entry), None, "{entry} without a prefix");
    }
}

#[test]
fn workspace_keys_two_new_workspaces_never_see_each_others_identity() {
    let keyring = MemoryKeyring::default();
    let (cert, key, _) = leaf();
    {
        let a = created("a");
        let replaces = format!("{}{KEYRING_REPLACES}", a.keyring_prefix());
        let ctx = process_on(&keyring, Some(a));
        store_identity(&ctx, &key, &issued(&cert)).unwrap();
        keyring.set(&replaces, "remembered-a").unwrap();
        assert!(is_enrolled(&ctx).unwrap());
    }

    let ctx = process_on(&keyring, Some(created("b")));
    assert!(!is_enrolled(&ctx).unwrap());
    assert_eq!(load_identity(&ctx).unwrap(), None);
    assert!(matches!(device_identity(&ctx), Ok(None)));
    assert_eq!(pinned_ca_fingerprint(&ctx).unwrap(), None);
    assert_eq!(
        pending_replaces(&ctx, EnrollmentKind::Device).unwrap(),
        None
    );
    assert!(enrolled_client(&ctx).is_err());
    // Nor does the migrated workspace see it.
    let ctx = process_on(&keyring, Some(standard()));
    assert!(!is_enrolled(&ctx).unwrap());
}

#[test]
fn workspace_keys_a_new_workspace_never_reads_the_identity_from_before_workspaces() {
    let (ctx, keyring) = process(created("w-0a1b2c3d"));
    enrolled_before_workspaces(&keyring);
    keyring.set(KEYRING_REPLACES, "remembered").unwrap();

    assert!(!is_enrolled(&ctx).unwrap());
    assert_eq!(load_identity(&ctx).unwrap(), None);
    assert!(matches!(device_identity(&ctx), Ok(None)));
    assert_eq!(
        pending_replaces(&ctx, EnrollmentKind::Device).unwrap(),
        None
    );
}

#[test]
fn login_binding_the_launcher_sees_whether_a_workspace_holds_an_identity() {
    let keyring = MemoryKeyring::default();
    let a = created("w-0000000a").keyring_prefix();
    assert!(!holds_identity(&keyring, &a).unwrap());

    // The leaf a reset remembers is no identity.
    keyring
        .set(&format!("{a}{KEYRING_REPLACES}"), "remembered")
        .unwrap();
    assert!(!holds_identity(&keyring, &a).unwrap());
    // Any entry of one is, even one a crash between the writes left alone.
    for entry in [KEYRING_KEY, KEYRING_CERT, KEYRING_CA] {
        let key = format!("{a}{entry}");
        keyring.set(&key, "pem").unwrap();
        assert!(holds_identity(&keyring, &a).unwrap(), "{entry}");
        keyring.delete(&key).unwrap();
    }

    // Behind its own prefix only: the identity from before workspaces is the migrated ones'.
    enrolled_before_workspaces(&keyring);
    assert!(!holds_identity(&keyring, &a).unwrap());
    assert!(!holds_identity(&keyring, &created("w-0000000b").keyring_prefix()).unwrap());
    assert!(holds_identity(&keyring, &standard().keyring_prefix()).unwrap());
}

#[tokio::test]
async fn login_binding_a_reset_asks_no_server_over_plain_http() {
    let workspace = created("w-0000000a");
    let prefix = workspace.keyring_prefix();
    let (ctx, keyring) = process(workspace);
    let (cert, key, fingerprint) = leaf();
    store_identity(&ctx, &key, &issued(&cert)).unwrap();
    // On loopback too: any program of this machine may listen there and say "revoked".
    let (url, request) =
        answer_once("HTTP/1.1 204 No Content\r\nconnection: close\r\n\r\n".to_string()).await;

    let outcome = reset_identity(&ctx, &url).await.unwrap();

    assert_eq!(outcome, ResetOutcome::LocalOnly);
    request.abort();
    assert!(
        request.await.is_err_and(|e| e.is_cancelled()),
        "the reset asked {url}"
    );
    // Gone here, and remembered for the next enrollment to name as replaced.
    for entry in [KEYRING_KEY, KEYRING_CERT, KEYRING_CA] {
        assert_eq!(keyring.get(&format!("{prefix}{entry}")), None);
    }
    assert_eq!(
        keyring.get(&format!("{prefix}{KEYRING_REPLACES}")),
        Some(fingerprint)
    );
}

#[tokio::test]
async fn workspace_keys_a_reset_in_a_new_workspace_leaves_the_others_alone() {
    let workspace = created("a");
    let prefix = workspace.keyring_prefix();
    let (ctx, keyring) = process(workspace);
    let (key, cert) = enrolled_before_workspaces(&keyring);
    let (_reserved, port) = crate::test_tls::refused_port();
    store_identity(&ctx, &key, &issued(&cert)).unwrap();

    let outcome = reset_identity(&ctx, &format!("http://127.0.0.1:{port}"))
        .await
        .unwrap();

    assert_eq!(outcome, ResetOutcome::LocalOnly);
    for entry in [KEYRING_KEY, KEYRING_CERT, KEYRING_CA] {
        assert_eq!(keyring.get(&format!("{prefix}{entry}")), None);
    }
    assert!(keyring
        .get(&format!("{prefix}{KEYRING_REPLACES}"))
        .is_some());
    // The identity from before workspaces belongs to the migrated workspace.
    assert_eq!(keyring.get(KEYRING_KEY), Some(key));
    assert_eq!(keyring.get(KEYRING_CERT), Some(cert));
    assert_eq!(keyring.get(KEYRING_REPLACES), None);
}

#[tokio::test]
async fn workspace_keys_the_launcher_has_no_identity_and_stores_none() {
    let keyring = MemoryKeyring::default();
    let ctx = process_on(&keyring, None);
    let (key, cert) = enrolled_before_workspaces(&keyring);
    keyring.set(KEYRING_REPLACES, "remembered").unwrap();
    let before: Vec<_> = ENTRIES.map(|entry| keyring.get(entry)).into();

    assert!(!is_enrolled(&ctx).unwrap());
    assert_eq!(load_identity(&ctx).unwrap(), None);
    assert!(matches!(device_identity(&ctx), Ok(None)));
    assert_eq!(pinned_ca_fingerprint(&ctx).unwrap(), None);
    assert_eq!(
        pending_replaces(&ctx, EnrollmentKind::Device).unwrap(),
        None
    );
    assert!(enrolled_client(&ctx).is_err());
    assert!(store_identity(&ctx, &key, &issued(&cert)).is_err());
    settle_replaces(&ctx, &Ok(()));
    clear_identity(&ctx).unwrap();
    let (_reserved, port) = crate::test_tls::refused_port();
    let url = format!("http://127.0.0.1:{port}");
    assert_eq!(
        reset_identity(&ctx, &url).await.unwrap(),
        ResetOutcome::NotEnrolled
    );
    // Refused before the token reaches a server: a one-time token stays unspent.
    let no_workspace = ctx.workspace().unwrap_err().to_string();
    match enroll_with_token(&ctx, &url, "one-time", false).await {
        Err(e) => assert_eq!(e.to_string(), no_workspace),
        Ok(_) => panic!("the launcher enrolled"),
    }

    // Nothing fell back to the entries without a prefix.
    assert_eq!(Vec::from(ENTRIES.map(|entry| keyring.get(entry))), before);
}

#[test]
fn the_identity_reaches_the_ui_in_camel_case() {
    let identity = DeviceIdentity {
        name: "admin".to_string(),
        not_after: "2027-01-13T00:00:00+00:00".to_string(),
    };
    assert_eq!(
        serde_json::to_value(identity).unwrap(),
        serde_json::json!({ "name": "admin", "notAfter": "2027-01-13T00:00:00+00:00" })
    );
}

// ── R-1054: the trust generation ───────────────────────────────────────

/// The vector of apps/ca-issuer/tests/test_trust_generation.py, word for word: an
/// intermediate, then the root that signed it, and their generation. A desktop that
/// hashed differently from the issuer would renew at every check.
const VECTOR_PEM: &str = "-----BEGIN CERTIFICATE-----
MIIBWzCCAQGgAwIBAgIBAjAKBggqhkjOPQQDAjAnMSUwIwYDVQQDDBxUcnVzdCBH
ZW5lcmF0aW9uIFZlY3RvciBSb290MB4XDTI2MDEwMTAwMDAwMFoXDTM2MDEwMTAw
MDAwMFowLzEtMCsGA1UEAwwkVHJ1c3QgR2VuZXJhdGlvbiBWZWN0b3IgSW50ZXJt
ZWRpYXRlMFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAENlpWuP/Az/ZpCk4QzhC/
oanl8a5JQqNqiu4RuDGYA7LvXSImYisiXPSf8ZrxCMhxi/IGSdKm0+MTpc3ayqcJ
waMWMBQwEgYDVR0TAQH/BAgwBgEB/wIBADAKBggqhkjOPQQDAgNIADBFAiEAukbS
+Wub4BgO39JMC2y9J2e+4NqLTmKUmIcjoJLOEmYCIB1ZoZXCZLjd9XLnClmiFqjU
3TN40JGcBWyry5BynfNd
-----END CERTIFICATE-----
-----BEGIN CERTIFICATE-----
MIIBUzCB+aADAgECAgEBMAoGCCqGSM49BAMCMCcxJTAjBgNVBAMMHFRydXN0IEdl
bmVyYXRpb24gVmVjdG9yIFJvb3QwHhcNMjYwMTAxMDAwMDAwWhcNMzYwMTAxMDAw
MDAwWjAnMSUwIwYDVQQDDBxUcnVzdCBHZW5lcmF0aW9uIFZlY3RvciBSb290MFkw
EwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAESKtAajl1thCHlE0v5zSOXeAdmO6VXsrV
8SbexteJY1W85otFaj/hQWZ38U8Joetfv3f8+rTjRtFZdgPblbFmCqMWMBQwEgYD
VR0TAQH/BAgwBgEB/wIBATAKBggqhkjOPQQDAgNJADBGAiEAh2XmSsMTWV+hnvvl
IIs7rSJKt2ktd5KRjwSgjuwT8JMCIQDeuD64qoEs0BA6QdgH2gzpsVZb6iZHVZAx
s1nQfUzhBA==
-----END CERTIFICATE-----
";

const VECTOR_GENERATION: &str = "139a62a94601003257d9e50a799f24575ed90c88d9e7e3802f4fe8a7098da902";

/// The two certificate blocks of the vector, each with its line end.
fn vector_blocks() -> (&'static str, &'static str) {
    let end = "-----END CERTIFICATE-----\n";
    VECTOR_PEM.split_at(VECTOR_PEM.find(end).unwrap() + end.len())
}

const KEY_BLOCK: &str =
    "-----BEGIN EC PRIVATE KEY-----\nMHcCAQEEIA==\n-----END EC PRIVATE KEY-----\n";

#[test]
fn the_trust_generation_matches_the_issuer_vector() {
    assert_eq!(trust_generation(VECTOR_PEM).unwrap(), VECTOR_GENERATION);
}

/// Only the certificates count, as for the issuer: line ends, text around them and
/// other PEM blocks leave the generation as it is.
#[test]
fn the_trust_generation_reads_only_the_certificates() {
    let (intermediate, root) = vector_blocks();
    for (name, bundle) in [
        ("CRLF line ends", VECTOR_PEM.replace('\n', "\r\n")),
        (
            "text and blank lines",
            format!("issued chain\n\n{intermediate}\n{root}\nend\n"),
        ),
        (
            "a key block between",
            format!("{intermediate}{KEY_BLOCK}{root}"),
        ),
        (
            "no line end at the end",
            VECTOR_PEM.trim_end_matches('\n').to_string(),
        ),
        (
            "a key block at the head",
            format!("{KEY_BLOCK}{VECTOR_PEM}"),
        ),
    ] {
        assert_eq!(
            trust_generation(&bundle).ok().as_deref(),
            Some(VECTOR_GENERATION),
            "{name}"
        );
    }
}

/// The order is part of the generation: the issuer hashes `chain` as it hands it out.
#[test]
fn the_trust_generation_keeps_the_order() {
    let (intermediate, root) = vector_blocks();
    let swapped = trust_generation(&format!("{root}{intermediate}")).unwrap();
    let only = trust_generation(intermediate).unwrap();
    assert_ne!(swapped, VECTOR_GENERATION);
    assert_ne!(only, VECTOR_GENERATION);
    assert_ne!(only, swapped);
}

#[test]
fn a_bundle_without_certificates_has_no_trust_generation() {
    let (intermediate, _) = vector_blocks();
    let garbled = "-----BEGIN CERTIFICATE-----\nbm8gY2VydGlmaWNhdGU=\n-----END CERTIFICATE-----\n";
    // The intermediate's DER (351 bytes, so no padding) and three zero bytes after it.
    let trailing = intermediate.replace("BynfNd\n", "BynfNdAAAA\n");
    for (name, bundle) in [
        ("empty", String::new()),
        ("text", "not a bundle".to_string()),
        ("only a key", KEY_BLOCK.to_string()),
        ("a garbled block", garbled.to_string()),
        ("garbled after one", format!("{VECTOR_PEM}{garbled}")),
        ("trailing bytes in a block", trailing),
    ] {
        assert!(
            matches!(trust_generation(&bundle), Err(AppError::Validation(_))),
            "{name}: {:?}",
            trust_generation(&bundle)
        );
    }
}

/// The calls of the stand-ins for the trust query and the renewal.
#[derive(Default)]
struct Calls {
    queries: AtomicUsize,
    renewals: AtomicUsize,
}

impl Calls {
    fn seen(&self) -> (usize, usize) {
        (
            self.queries.load(Ordering::SeqCst),
            self.renewals.load(Ordering::SeqCst),
        )
    }
}

/// `maybe_renew_with` against an issuer that names `named` and whose renewal stores
/// `renewed` under `key`.
async fn check(
    ctx: &AppContext,
    named: Result<Option<String>, AppError>,
    key: &str,
    renewed: &IssuedIdentity,
    calls: &Calls,
) -> Result<Option<Renewal>, AppError> {
    maybe_renew_with(
        ctx,
        "https://gateway.test",
        RENEW_BUDGET,
        move |_| async move {
            calls.queries.fetch_add(1, Ordering::SeqCst);
            // Where a real query waits for the network, the other check may run.
            tokio::task::yield_now().await;
            named
        },
        move |_| async move {
            calls.renewals.fetch_add(1, Ordering::SeqCst);
            store_identity(ctx, key, renewed)
        },
    )
    .await
}

/// A leaf that is not yet due, pinned to `chain`: its key and fullchain.
fn enrolled_under(ctx: &AppContext, chain: &str) -> (String, String) {
    let (cert, key, _) = leaf();
    store_identity(
        ctx,
        &key,
        &IssuedIdentity {
            fullchain: cert.clone(),
            chain: chain.to_string(),
        },
    )
    .unwrap();
    (key, cert)
}

/// The identity a renewal after a rotation stores: the same leaf, another chain.
fn rotated(cert: &str) -> IssuedIdentity {
    let (chain, _, _) = leaf();
    IssuedIdentity {
        fullchain: cert.to_string(),
        chain,
    }
}

#[tokio::test]
async fn the_same_trust_generation_renews_nothing() {
    let (ctx, _) = process(standard());
    let (key, cert) = enrolled_under(&ctx, VECTOR_PEM);
    let calls = Calls::default();

    let named = Ok(Some(VECTOR_GENERATION.to_string()));
    let outcome = check(&ctx, named, &key, &rotated(&cert), &calls).await;

    assert_eq!(outcome.unwrap(), None);
    assert_eq!(calls.seen(), (1, 0));
    assert_eq!(load_identity(&ctx).unwrap().unwrap().2, VECTOR_PEM);
}

#[tokio::test]
async fn a_new_trust_generation_renews_at_once() {
    let (ctx, _) = process(standard());
    let (key, cert) = enrolled_under(&ctx, VECTOR_PEM);
    let renewed = rotated(&cert);
    let calls = Calls::default();

    let named = Ok(Some(trust_generation(&renewed.chain).unwrap()));
    let outcome = check(&ctx, named, &key, &renewed, &calls).await;

    assert_eq!(outcome.unwrap(), Some(Renewal::NewTrust));
    assert_eq!(calls.seen(), (1, 1));
    assert_eq!(load_identity(&ctx).unwrap().unwrap().2, renewed.chain);
}

#[tokio::test]
async fn a_server_without_the_route_leaves_the_renewal_at_the_half() {
    let (ctx, _) = process(standard());
    let (key, cert) = enrolled_under(&ctx, VECTOR_PEM);
    let calls = Calls::default();

    let outcome = check(&ctx, Ok(None), &key, &rotated(&cert), &calls).await;

    assert_eq!(outcome.unwrap(), None);
    assert_eq!(calls.seen(), (1, 0));
}

#[tokio::test]
async fn a_due_leaf_renews_without_asking_for_the_trust_generation() {
    let (ctx, _) = process(standard());
    let (_, key, _) = leaf();
    let due = IssuedIdentity {
        fullchain: fullchain(Some("admin")),
        chain: VECTOR_PEM.to_string(),
    };
    store_identity(&ctx, &key, &due).unwrap();
    let calls = Calls::default();

    let named = Ok(Some(VECTOR_GENERATION.to_string()));
    let outcome = check(&ctx, named, &key, &due, &calls).await;

    assert_eq!(outcome.unwrap(), Some(Renewal::HalfLife));
    assert_eq!(calls.seen(), (0, 1));
}

#[tokio::test]
async fn without_an_identity_nothing_is_asked_or_renewed() {
    let (ctx, _) = process(standard());
    let (cert, key, _) = leaf();
    let calls = Calls::default();

    let named = Ok(Some(VECTOR_GENERATION.to_string()));
    let outcome = check(&ctx, named, &key, &rotated(&cert), &calls).await;

    assert_eq!(outcome.unwrap(), None);
    assert_eq!(calls.seen(), (0, 0));
}

#[tokio::test]
async fn a_failed_query_is_an_error_and_renews_nothing() {
    let (ctx, _) = process(standard());
    let (key, cert) = enrolled_under(&ctx, VECTOR_PEM);
    let calls = Calls::default();

    let failed = Err(AppError::Validation(
        "the issuer answered 502 Bad Gateway: ".to_string(),
    ));
    let outcome = check(&ctx, failed, &key, &rotated(&cert), &calls).await;

    match outcome {
        Err(AppError::Connection(msg)) => assert_eq!(
            msg,
            "trust generation: the issuer answered 502 Bad Gateway: "
        ),
        other => panic!("expected a connection error, got {other:?}"),
    }
    assert_eq!(calls.seen(), (1, 0));
}

#[tokio::test]
async fn an_unreadable_pinned_chain_is_an_error_and_renews_nothing() {
    let (ctx, _) = process(standard());
    let (key, cert) = enrolled_under(&ctx, "not a bundle");
    let calls = Calls::default();

    let named = Ok(Some(VECTOR_GENERATION.to_string()));
    let outcome = check(&ctx, named, &key, &rotated(&cert), &calls).await;

    assert!(
        matches!(outcome, Err(AppError::Validation(_))),
        "{outcome:?}"
    );
    assert_eq!(calls.seen(), (1, 0));
}

/// The sign-in and the hourly check may meet: both see the new generation, one renews.
#[tokio::test]
async fn two_checks_at_once_renew_once() {
    let (ctx, _) = process(standard());
    let (key, cert) = enrolled_under(&ctx, VECTOR_PEM);
    let renewed = rotated(&cert);
    let generation = trust_generation(&renewed.chain).unwrap();
    let calls = Calls::default();

    let (first, second) = tokio::join!(
        check(&ctx, Ok(Some(generation.clone())), &key, &renewed, &calls),
        check(&ctx, Ok(Some(generation)), &key, &renewed, &calls),
    );

    let mut outcomes = [first.unwrap(), second.unwrap()];
    outcomes.sort_by_key(|outcome| outcome.is_some());
    assert_eq!(outcomes, [None, Some(Renewal::NewTrust)]);
    assert_eq!(calls.seen(), (2, 1));
}

/// A pinned server that never answers holds neither the sign-in nor the lock (R-1216).
#[tokio::test]
async fn a_query_without_an_answer_ends_at_the_budget_and_frees_the_lock() {
    let (ctx, _) = process(standard());
    let (key, cert) = enrolled_under(&ctx, VECTOR_PEM);
    let calls = Calls::default();

    let outcome = maybe_renew_with(
        &ctx,
        "https://gateway.test",
        std::time::Duration::from_millis(500),
        |_| async {
            calls.queries.fetch_add(1, Ordering::SeqCst);
            std::future::pending().await
        },
        |_| async {
            calls.renewals.fetch_add(1, Ordering::SeqCst);
            Ok(())
        },
    )
    .await;

    match outcome {
        Err(AppError::Connection(msg)) => {
            assert_eq!(msg, "certificate renewal: no result within 0.5 s")
        }
        other => panic!("expected a connection error, got {other:?}"),
    }
    assert_eq!(calls.seen(), (1, 0));
    // The next check takes the lock and runs.
    let named = Ok(Some(VECTOR_GENERATION.to_string()));
    assert_eq!(
        check(&ctx, named, &key, &rotated(&cert), &calls)
            .await
            .unwrap(),
        None
    );
    assert_eq!(calls.seen(), (2, 0));
}

/// The wait for a check that holds the lock counts against the budget too.
#[tokio::test]
async fn the_wait_for_the_lock_counts_against_the_budget() {
    let calls = Calls::default();

    let held = RENEWING.lock().await;
    let outcome = maybe_renew_with(
        &AppContext::blank(),
        "https://gateway.test",
        std::time::Duration::from_millis(100),
        |_| async {
            calls.queries.fetch_add(1, Ordering::SeqCst);
            Ok(None)
        },
        |_| async { Ok(()) },
    )
    .await;
    drop(held);

    assert!(
        matches!(outcome, Err(AppError::Connection(_))),
        "{outcome:?}"
    );
    assert_eq!(calls.seen(), (0, 0));
}
