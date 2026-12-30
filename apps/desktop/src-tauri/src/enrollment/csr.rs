// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//! The key made on this device, its CSR, and the proof a renewal signs.

use rustls::pki_types::pem::PemObject;
use zeroize::Zeroizing;

use crate::error::AppError;

/// What the renew proof signs before the CSR DER; the issuer checks the same bytes (R-1812).
pub(super) const RENEW_PROOF_PREFIX: &[u8] = b"AdminHelper renew v1\0";

/// A freshly generated on-device key (PKCS#8 PEM) and its CSR (PEM). The issuer
/// dictates the real identity (CN + scope) from the server-minted grant, so the
/// CSR subject is only cosmetic — a client cannot widen its identity via the CSR.
pub struct KeyAndCsr {
    pub key_pem: Zeroizing<String>,
    pub csr_pem: String,
}

/// Serialize a PEM CSR for `common_name` signed by `key_pair`. The issuer
/// dictates the real identity, so the CSR subject is only cosmetic.
fn build_csr(key_pair: &rcgen::KeyPair, common_name: &str) -> Result<String, AppError> {
    use rcgen::{CertificateParams, DistinguishedName, DnType};

    let mut params =
        CertificateParams::new(vec![]).map_err(|e| AppError::Validation(format!("CSR: {e}")))?;
    let mut dn = DistinguishedName::new();
    dn.push(DnType::CommonName, common_name);
    params.distinguished_name = dn;

    let csr = params
        .serialize_request(key_pair)
        .map_err(|e| AppError::Validation(format!("CSR signieren: {e}")))?;
    csr.pem()
        .map_err(|e| AppError::Validation(format!("CSR-PEM: {e}")))
}

/// Generate an ECDSA P-256 keypair and a CSR for `common_name` (D10: fits the
/// Windows keyring limit, modern, ideal for short-lived certs).
pub fn generate_key_and_csr(common_name: &str) -> Result<KeyAndCsr, AppError> {
    use rcgen::{KeyPair, PKCS_ECDSA_P256_SHA256};

    let key_pair = KeyPair::generate_for(&PKCS_ECDSA_P256_SHA256)
        .map_err(|e| AppError::Validation(format!("Schlüssel erzeugen: {e}")))?;
    let csr_pem = build_csr(&key_pair, common_name)?;

    Ok(KeyAndCsr {
        key_pem: Zeroizing::new(key_pair.serialize_pem()),
        csr_pem,
    })
}

/// Build a CSR for an EXISTING on-device key (renewal reuses the key). Reusing
/// the key is what keeps the keyring swap crash-safe: the keyring cannot
/// atomically replace a key+cert pair, so minting a fresh key would risk leaving
/// a new key paired with the old cert if interrupted between the two writes — a
/// mismatch that breaks mTLS and locks the device out (F5 / ADR 0001 §3.3).
pub(super) fn csr_for_existing_key(key_pem: &str, common_name: &str) -> Result<String, AppError> {
    let key_pair = rcgen::KeyPair::from_pem(key_pem)
        .map_err(|e| AppError::Validation(format!("Vorhandenen Schlüssel laden: {e}")))?;
    build_csr(&key_pair, common_name)
}

/// The proof of possession for `/ca/renew` (R-1812): the kept key signs the prefix and the
/// CSR DER, so a renew needs the key of the presented cert, not only the cert.
pub(super) fn renew_proof(key_pem: &str, csr_pem: &str) -> Result<String, AppError> {
    use base64::Engine;
    use rcgen::SigningKey;
    use rustls::pki_types::CertificateSigningRequestDer;

    let key_pair = rcgen::KeyPair::from_pem(key_pem)
        .map_err(|e| AppError::Validation(format!("Load the existing key: {e}")))?;
    let csr = CertificateSigningRequestDer::from_pem_slice(csr_pem.as_bytes())
        .map_err(|e| AppError::Validation(format!("Read the CSR: {e}")))?;
    let signature = key_pair
        .sign(&[RENEW_PROOF_PREFIX, csr.as_ref()].concat())
        .map_err(|e| AppError::Validation(format!("Sign the renew: {e}")))?;
    Ok(base64::engine::general_purpose::STANDARD.encode(signature))
}
