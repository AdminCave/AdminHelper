// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

//! The browser certificate as a PKCS12.

use rustls::pki_types::pem::PemObject;
use rustls::pki_types::{CertificateDer, PrivateKeyDer};

use crate::context::AppContext;
use crate::error::AppError;
use crate::session::SessionState;

use super::csr::generate_key_and_csr;
use super::identity::{pending_replaces, EnrollmentKind};
use super::{enroll_endpoint, mint_token, redeem};

// ── Browser PKCS12 export (A5c) ───────────────────────────────────────────

/// Package a leaf cert + its PKCS#8 key as a password-protected PKCS12 (.p12)
/// for import into a browser's certificate store. The key is opaque PKCS8 bytes
/// to the builder, so the ECDSA leaf packages fine. Split out for a structural
/// round-trip test.
/// The p12 crate emits a classic PKCS12 container (PBE-SHA1/RC2, low iteration count),
/// so the .p12's key-encryption KDF is weak. The file carries a long-lived browser
/// client key and is written to disk, so a short/weak export password would be a
/// realistic offline brute-force target if the file leaks — require a strong one to
/// keep the wrapping robust despite the weak KDF (3.58).
fn check_export_password(password: &str) -> Result<(), AppError> {
    if password.chars().count() < 12 {
        return Err(AppError::Validation(
            "Export-Passwort zu kurz (mindestens 12 Zeichen)".to_string(),
        ));
    }
    Ok(())
}

pub(super) fn package_pkcs12(
    key_pem: &str,
    cert_pem: &str,
    password: &str,
    friendly_name: &str,
) -> Result<Vec<u8>, AppError> {
    check_export_password(password)?; // defense in depth; export_browser_p12 checks early
    let cert = CertificateDer::pem_slice_iter(cert_pem.as_bytes())
        .next()
        .ok_or_else(|| AppError::Validation("Kein Zertifikat im PEM".to_string()))?
        .map_err(|e| AppError::Validation(format!("Zertifikat nicht lesbar: {e}")))?;
    let key = PrivateKeyDer::from_pem_slice(key_pem.as_bytes())
        .map_err(|e| AppError::Validation(format!("Schlüssel nicht lesbar: {e}")))?;
    let pfx = p12::PFX::new(
        cert.as_ref(),
        key.secret_der(),
        None,
        password,
        friendly_name,
    )
    .ok_or_else(|| AppError::Validation("PKCS12 erstellen fehlgeschlagen".to_string()))?;
    Ok(pfx.to_der())
}

/// Enroll a long-lived browser cert (D5: the browser cannot auto-renew) at the
/// signed-in server and return it as a PKCS12 blob for the user to import. Does
/// NOT touch the desktop's own keyring identity — this is a cert FOR the browser.
/// The enrollment reaches the server with the certificate choice of the sign-in.
pub async fn export_browser_p12(
    ctx: &AppContext,
    session: &SessionState,
    password: &str,
) -> Result<Vec<u8>, AppError> {
    // Fail fast before minting + enrolling a throwaway long-lived cert (3.58).
    check_export_password(password)?;
    // Before minting as well: a keyring that cannot be read would leave the token unused.
    let replaces = pending_replaces(ctx, EnrollmentKind::Browser)?;
    let (grant, minted_for) = mint_token(ctx, session).await?;
    if grant.scope != "access" {
        return Err(AppError::Validation(format!(
            "Unerwarteter Enrollment-Scope '{}' (erwartet 'access')",
            grant.scope
        )));
    }
    let key_and_csr = generate_key_and_csr(&grant.subject_id)?;
    let endpoint = enroll_endpoint(&minted_for.server_url, grant.enroll_port)?;
    let issued = redeem(
        ctx,
        &endpoint,
        &grant.token,
        &key_and_csr.csr_pem,
        replaces.as_deref(),
        &minted_for.server_url,
        minted_for.allow_self_signed,
    )
    .await?;
    package_pkcs12(
        &key_and_csr.key_pem,
        &issued.fullchain,
        password,
        &grant.subject_id,
    )
}
