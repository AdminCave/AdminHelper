// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// Package httpclient builds the TLS-aware HTTP client shared by the agent
// components (frpc sync, monitor push, provisioning).
package httpclient

import (
	"crypto/sha256"
	"crypto/tls"
	"crypto/x509"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"strings"
	"time"
)

// ErrPermanent marks an HTTP failure that a retry cannot fix — the agent's
// credentials or identity are the problem (rotated/revoked API key, deleted
// server), not a transient outage. A oneshot run (systemd timer) surfaces it as a
// non-zero exit, so the unit shows as failed in systemctl and the journal instead of
// silently staying green while misconfigured (4.80/4.81).
var ErrPermanent = errors.New("permanenter Fehler")

// isPermanentStatus classifies the 4xx codes an agent retry cannot resolve: 401
// (rotated/revoked key), 403 (key lacks the server binding), 404 (server
// deprovisioned). Everything else (5xx, 429, network/timeout) is transient.
func isPermanentStatus(code int) bool {
	return code == http.StatusUnauthorized ||
		code == http.StatusForbidden ||
		code == http.StatusNotFound
}

// noRedirect makes a client return a 3xx as its final response instead of
// following it. Go only strips Authorization/Cookie on a cross-host redirect, so the
// agent's custom auth headers (X-API-Key, X-Provision-Token) would otherwise leak to
// a redirect target chosen by a compromised server. No legitimate agent endpoint
// (activate, config, config-hash, report, enroll, renew) redirects (3.43).
func noRedirect(req *http.Request, via []*http.Request) error {
	return http.ErrUseLastResponse
}

// newTransport clones http.DefaultTransport and sets tlsCfg on it. A bare
// &http.Transport{} has no Proxy func, no dial/TLS-handshake/idle timeouts, and with a
// custom TLSClientConfig it does not attempt HTTP/2; the clone keeps all three, so the
// agent honours HTTPS_PROXY/NO_PROXY from its service environment (R-0706).
func newTransport(tlsCfg *tls.Config) *http.Transport {
	t := http.DefaultTransport.(*http.Transport).Clone()
	t.TLSClientConfig = tlsCfg
	return t
}

// New creates an HTTP client with optional TLS settings: a pinned CA
// certificate (cacert, PEM file path) or disabled verification (insecure).
func New(cacert string, insecure bool, timeout time.Duration) (*http.Client, error) {
	tlsCfg := &tls.Config{MinVersion: tls.VersionTLS12}
	if insecure {
		tlsCfg.InsecureSkipVerify = true
	} else if cacert != "" {
		pem, err := os.ReadFile(cacert)
		if err != nil {
			return nil, fmt.Errorf("CA-Zertifikat lesen: %w", err)
		}
		pool := x509.NewCertPool()
		if !pool.AppendCertsFromPEM(pem) {
			return nil, fmt.Errorf("CA-Zertifikat ungueltig")
		}
		tlsCfg.RootCAs = pool
	}
	return &http.Client{
		Timeout:       timeout,
		Transport:     newTransport(tlsCfg),
		CheckRedirect: noRedirect,
	}, nil
}

// NewMTLS builds a client that presents the given client certificate (cert +
// key PEM files) and trusts ONLY the given CA bundle — system roots are NOT
// added (ADR 0001 D2: validate every leaf against our pinned CA, so even a
// compromised public CA is rejected). Used for all server pushes once the agent
// is enrolled; those all go to the gateway, so the server certificate must also
// be issued by the access intermediate (verifyGatewayIssuer).
func NewMTLS(certPath, keyPath, caPath string, timeout time.Duration) (*http.Client, error) {
	cert, err := tls.LoadX509KeyPair(certPath, keyPath)
	if err != nil {
		return nil, fmt.Errorf("Client-Zertifikat laden: %w", err)
	}
	tlsCfg, err := gatewayTLS(caPath)
	if err != nil {
		return nil, err
	}
	tlsCfg.Certificates = []tls.Certificate{cert}
	return &http.Client{
		Timeout:       timeout,
		Transport:     newTransport(tlsCfg),
		CheckRedirect: noRedirect,
	}, nil
}

// NewGateway is NewMTLS without a client certificate, for the gateway's repo plane :8445,
// which asks for none: the same pinned CA bundle and the same check that the server
// certificate is issued by the access intermediate (R-1769).
func NewGateway(caPath string, timeout time.Duration) (*http.Client, error) {
	tlsCfg, err := gatewayTLS(caPath)
	if err != nil {
		return nil, err
	}
	return &http.Client{
		Timeout:       timeout,
		Transport:     newTransport(tlsCfg),
		CheckRedirect: noRedirect,
	}, nil
}

// gatewayTLS trusts only the CA bundle at caPath and verifies the gateway's issuer.
func gatewayTLS(caPath string) (*tls.Config, error) {
	caPEM, err := os.ReadFile(caPath)
	if err != nil {
		return nil, fmt.Errorf("CA-Zertifikat lesen: %w", err)
	}
	pool := x509.NewCertPool()
	if !pool.AppendCertsFromPEM(caPEM) {
		return nil, fmt.Errorf("CA-Zertifikat ungueltig")
	}
	return &tls.Config{
		RootCAs:          pool,
		MinVersion:       tls.VersionTLS12,
		VerifyConnection: verifyGatewayIssuer,
	}, nil
}

// verifyGatewayIssuer runs after the default chain verification. The agent's CA
// bundle holds the root and its tunnel intermediate, so a leaf of any scope under
// the root verifies, the frps leaf among them; only the gateway's leaf is issued
// by the access intermediate.
func verifyGatewayIssuer(cs tls.ConnectionState) error {
	for _, chain := range cs.VerifiedChains {
		if len(chain) > 1 && isAccessIntermediate(chain[1]) {
			return nil
		}
	}
	issuer := "none"
	if len(cs.PeerCertificates) > 0 {
		issuer = cs.PeerCertificates[0].Issuer.CommonName
	}
	return fmt.Errorf(
		"the presented server certificate is not issued by the access intermediate "+
			"(issuer %q) — not the gateway of this server", issuer)
}

// ParseCAFingerprint normalizes a user-supplied SHA-256 certificate fingerprint
// (as generated by the desktop's provisioning tab or `openssl -fingerprint`):
// whitespace, colons and a `sha256:`/`sha256=` prefix are tolerated, case is
// ignored. Exactly 32 bytes of hex are required — fail-closed on anything else.
func ParseCAFingerprint(s string) ([sha256.Size]byte, error) {
	var fp [sha256.Size]byte
	clean := strings.ToLower(strings.TrimSpace(s))
	clean = strings.TrimPrefix(clean, "sha256:")
	clean = strings.TrimPrefix(clean, "sha256=")
	clean = strings.NewReplacer(":", "", " ", "").Replace(clean)
	raw, err := hex.DecodeString(clean)
	if err != nil || len(raw) != sha256.Size {
		return fp, fmt.Errorf(
			"CA fingerprint must be SHA-256 hex (64 hex chars, colons allowed): %q", s)
	}
	copy(fp[:], raw)
	return fp, nil
}

// NewCAFingerprint builds a client that accepts a server ONLY if the presented
// chain contains a certificate with the given SHA-256 fingerprint, the leaf
// cryptographically chains to it (anchor verify) AND the leaf names host. The
// check runs INSIDE the TLS handshake, so not a single request byte — in
// particular the one-time provision token — leaves the host before the server
// proved its identity. The hostname is enforced because every later call
// (enrollment, monitor push, frpc sync) verifies it against the pinned CA: a
// first contact that took a leaf without the host would spend the token on an
// agent whose every run then fails. Gateway leaf rotation under the same CA
// survives, the pin is the CA.
func NewCAFingerprint(fp [sha256.Size]byte, host string, timeout time.Duration) *http.Client {
	tlsCfg := &tls.Config{
		MinVersion: tls.VersionTLS12,
		// Disables only the DEFAULT verification (system roots + hostname);
		// VerifyPeerCertificate below is the actual, stricter gate.
		InsecureSkipVerify: true,
		VerifyPeerCertificate: func(rawCerts [][]byte, _ [][]*x509.Certificate) error {
			return verifyAnchorFingerprint(rawCerts, fp, host)
		},
	}
	return &http.Client{
		Timeout:       timeout,
		Transport:     newTransport(tlsCfg),
		CheckRedirect: noRedirect,
	}
}

// verifyAnchorFingerprint implements the NewCAFingerprint gate: find the
// fingerprint-matched certificate in the presented chain, verify the leaf
// against it as the ONLY trust anchor, then check that the leaf names host. A
// chain that merely CONTAINS the pinned cert but whose leaf does not chain to it
// (an attacker appending the public CA cert to its own leaf) is rejected by the
// Verify step.
func verifyAnchorFingerprint(rawCerts [][]byte, fp [sha256.Size]byte, host string) error {
	if len(rawCerts) == 0 {
		return fmt.Errorf("server presented no certificates")
	}
	certs := make([]*x509.Certificate, 0, len(rawCerts))
	var anchor *x509.Certificate
	for _, raw := range rawCerts {
		c, err := x509.ParseCertificate(raw)
		if err != nil {
			return fmt.Errorf("presented certificate not parseable: %w", err)
		}
		certs = append(certs, c)
		if anchor == nil && sha256.Sum256(raw) == fp {
			anchor = c
		}
	}
	if anchor == nil {
		return fmt.Errorf(
			"no presented certificate carries the expected CA fingerprint " +
				"(possible MITM — or a wrong/outdated --ca-fp value)")
	}
	leaf := certs[0]
	roots := x509.NewCertPool()
	roots.AddCert(anchor)
	if leaf.Equal(anchor) {
		// The pinned certificate IS the leaf — direct pin, nothing to chain. Verify against
		// itself as the only root still enforces its validity and EKU, as the chain does.
		if _, err := leaf.Verify(x509.VerifyOptions{Roots: roots}); err != nil {
			return fmt.Errorf("the pinned certificate the server presented does not verify: %w", err)
		}
		return verifyLeafNamesHost(leaf, host)
	}
	intermediates := x509.NewCertPool()
	for _, c := range certs[1:] {
		if !c.Equal(anchor) {
			intermediates.AddCert(c)
		}
	}
	// No DNSName here: the hostname is checked after the chain (verifyLeafNamesHost);
	// expiry/EKU stay enforced.
	chains, err := leaf.Verify(x509.VerifyOptions{Roots: roots, Intermediates: intermediates})
	if err != nil {
		return fmt.Errorf("server leaf does not verify against the pinned CA fingerprint: %w", err)
	}
	// A pin on the root would otherwise accept a server leaf of any scope under it
	// (the frps leaf of the tunnel intermediate, too). A pin on the issuer itself is
	// an older --ca-fp of the access intermediate and needs no name check.
	if issuer := chains[0][1]; !issuer.Equal(anchor) && !isAccessIntermediate(issuer) {
		return fmt.Errorf(
			"the presented server certificate is not issued by the access intermediate "+
				"(issuer %q) — not the gateway of this server", issuer.Subject.CommonName)
	}
	return verifyLeafNamesHost(leaf, host)
}

// accessIntermediateCN is the CN the ca-issuer gives the access intermediate; a
// rotation appends " <label>" (apps/ca-issuer/app/pki.py, build_intermediate_ca).
const accessIntermediateCN = "AdminHelper Access Intermediate"

func isAccessIntermediate(c *x509.Certificate) bool {
	cn := c.Subject.CommonName
	return cn == accessIntermediateCN || strings.HasPrefix(cn, accessIntermediateCN+" ")
}

// verifyLeafNamesHost checks that the leaf names host, as every later call does. It
// runs only on a leaf that already proved the pin: its error tells the operator to
// use one of the leaf's names, advice that must never point at a foreign leaf.
func verifyLeafNamesHost(leaf *x509.Certificate, host string) error {
	if leaf.VerifyHostname(host) == nil {
		return nil
	}
	names := append([]string{}, leaf.DNSNames...)
	for _, ip := range leaf.IPAddresses {
		names = append(names, ip.String())
	}
	named := "none"
	if len(names) > 0 {
		named = strings.Join(names, ", ")
	}
	return fmt.Errorf(
		"the server certificate does not name %s (it names: %s): provision with one of these names in --url, "+
			"or have the server issue its certificate with %s in EXTRA_SANS", host, named, host)
}

// MaxResponseBytes caps how much of a response body is read into memory, so a
// compromised server (or a MITM under persisted INSECURE) cannot OOM the agent with a
// multi-GB response. Legitimate bodies (frpc.toml, JSON, PEM chains) are a few KB to a
// few MB. Exported so hand-rolled reads (provision.callActivate) share the same cap.
const MaxResponseBytes int64 = 10 << 20 // 10 MiB

// maxErrorBody caps how much of an error response goes into the error text: the text
// ends up in the journal on every failed run, and a server error page can be megabytes.
// The first bytes (FastAPI's {"detail": ...}) are what helps the operator.
const maxErrorBody = 512

// ErrorBody renders an error response body for an error message, cut to maxErrorBody
// bytes with a marker naming the full length, without the rejected values of a 422.
func ErrorBody(body []byte) string {
	body = withoutInput(body)
	if len(body) <= maxErrorBody {
		return string(body)
	}
	return fmt.Sprintf("%s... (%d bytes truncated)", strings.ToValidUTF8(string(body[:maxErrorBody]), ""), len(body)-maxErrorBody)
}

// withoutInput leaves the field input out of every entry of a FastAPI 422
// ({"detail": [{"loc", "msg", "type", "input", ...}]}): it holds the rejected value from
// the request, which has no place in the journal (R-1868). Any other body is returned
// as it is.
func withoutInput(body []byte) []byte {
	var doc map[string]json.RawMessage
	if json.Unmarshal(body, &doc) != nil {
		return body
	}
	var entries []map[string]json.RawMessage
	if json.Unmarshal(doc["detail"], &entries) != nil {
		return body
	}
	dropped := false
	for _, e := range entries {
		if _, ok := e["input"]; ok {
			delete(e, "input")
			dropped = true
		}
	}
	if !dropped {
		return body
	}
	detail, err := json.Marshal(entries)
	if err != nil {
		return body
	}
	doc["detail"] = detail
	out, err := json.Marshal(doc)
	if err != nil {
		return body
	}
	return out
}

// Do executes req, reads the full body (capped at MaxResponseBytes), and maps a
// >=300 status to an error (with the start of the body for context, ErrorBody). Consolidates the
// request/do/read/status pattern that was hand-rolled across the GET/POST helpers so
// behaviour (size, error text) lives in one place. Callers that need the raw
// *http.Response (e.g. the TLS peer certs for TOFU pinning) keep doing client.Do
// directly.
func Do(client *http.Client, req *http.Request) ([]byte, error) {
	resp, err := client.Do(req)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	body, err := io.ReadAll(io.LimitReader(resp.Body, MaxResponseBytes+1))
	if err != nil {
		return nil, err
	}
	if int64(len(body)) > MaxResponseBytes {
		return nil, fmt.Errorf("Antwort ueberschreitet %d Bytes", MaxResponseBytes)
	}
	if resp.StatusCode >= 300 {
		if isPermanentStatus(resp.StatusCode) {
			return nil, fmt.Errorf("%w: HTTP %d: %s", ErrPermanent, resp.StatusCode, ErrorBody(body))
		}
		return nil, fmt.Errorf("HTTP %d: %s", resp.StatusCode, ErrorBody(body))
	}
	return body, nil
}
