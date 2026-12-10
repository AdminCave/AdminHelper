// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

package enroll

import (
	"adminhelper-agent/internal/testpki"
	"context"
	"crypto/ecdsa"
	"crypto/elliptic"
	"crypto/rand"
	"crypto/sha256"
	"crypto/tls"
	"crypto/x509"
	"crypto/x509/pkix"
	"encoding/base64"
	"encoding/json"
	"encoding/pem"
	"errors"
	"math/big"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"sync/atomic"
	"testing"
	"time"
)

// selfSigned builds a self-signed leaf + PKCS#8 key PEM with the given validity.
func selfSigned(t *testing.T, cn string, notBefore, notAfter time.Time) (certPEM, keyPEM []byte) {
	t.Helper()
	key, err := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
	if err != nil {
		t.Fatal(err)
	}
	tmpl := &x509.Certificate{
		SerialNumber:          big.NewInt(1),
		Subject:               pkix.Name{CommonName: cn},
		NotBefore:             notBefore,
		NotAfter:              notAfter,
		KeyUsage:              x509.KeyUsageDigitalSignature,
		BasicConstraintsValid: true,
	}
	der, err := x509.CreateCertificate(rand.Reader, tmpl, tmpl, &key.PublicKey, key)
	if err != nil {
		t.Fatal(err)
	}
	certPEM = pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: der})
	keyDER, _ := x509.MarshalPKCS8PrivateKey(key)
	keyPEM = pem.EncodeToMemory(&pem.Block{Type: "PRIVATE KEY", Bytes: keyDER})
	return certPEM, keyPEM
}

// gatewayCert is a server identity of the gateway's shape: a leaf for 127.0.0.1 under
// the access intermediate, which the agent's mTLS client demands (httpclient.NewMTLS).
type gatewayCert struct {
	cert  tls.Certificate // leaf + access intermediate, as the gateway presents them
	caPEM []byte          // the root, for the agent's CA bundle
}

func gatewayServerCert(t *testing.T) gatewayCert {
	t.Helper()
	newKey := func() *ecdsa.PrivateKey {
		k, err := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
		if err != nil {
			t.Fatal(err)
		}
		return k
	}
	issue := func(tmpl, parent *x509.Certificate, pub *ecdsa.PublicKey, signer *ecdsa.PrivateKey) (*x509.Certificate, []byte) {
		der, err := x509.CreateCertificate(rand.Reader, tmpl, parent, pub, signer)
		if err != nil {
			t.Fatal(err)
		}
		c, err := x509.ParseCertificate(der)
		if err != nil {
			t.Fatal(err)
		}
		return c, der
	}
	ca := func(serial int64, cn string) *x509.Certificate {
		return &x509.Certificate{
			SerialNumber:          big.NewInt(serial),
			Subject:               pkix.Name{CommonName: cn},
			NotBefore:             time.Now().Add(-time.Hour),
			NotAfter:              time.Now().Add(time.Hour),
			IsCA:                  true,
			KeyUsage:              x509.KeyUsageCertSign,
			BasicConstraintsValid: true,
		}
	}
	rootKey, interKey, leafKey := newKey(), newKey(), newKey()
	rootTmpl := ca(1, "AdminHelper Root CA")
	root, rootDER := issue(rootTmpl, rootTmpl, &rootKey.PublicKey, rootKey)
	inter, interDER := issue(ca(2, "AdminHelper Access Intermediate"), root, &interKey.PublicKey, rootKey)
	_, leafDER := issue(&x509.Certificate{
		SerialNumber: big.NewInt(3),
		Subject:      pkix.Name{CommonName: "gateway"},
		NotBefore:    time.Now().Add(-time.Hour),
		NotAfter:     time.Now().Add(time.Hour),
		KeyUsage:     x509.KeyUsageDigitalSignature,
		ExtKeyUsage:  []x509.ExtKeyUsage{x509.ExtKeyUsageServerAuth},
		IPAddresses:  []net.IP{net.IPv4(127, 0, 0, 1)},
	}, inter, &leafKey.PublicKey, interKey)
	return gatewayCert{
		cert:  tls.Certificate{Certificate: [][]byte{leafDER, interDER}, PrivateKey: leafKey},
		caPEM: pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: rootDER}),
	}
}

func TestNeedsRenewal(t *testing.T) {
	now := time.Now()
	day := 24 * time.Hour
	cases := []struct {
		name          string
		before, after time.Time
		wantDue       bool
	}{
		{"fresh 11pct", now.Add(-10 * day), now.Add(80 * day), false},
		{"just past half", now.Add(-46 * day), now.Add(44 * day), true},
		{"well past half", now.Add(-80 * day), now.Add(10 * day), true},
		{"degenerate window", now, now, true},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			certPEM, _ := selfSigned(t, "x", tc.before, tc.after)
			due, err := NeedsRenewal(certPEM, RenewalFraction)
			if err != nil {
				t.Fatalf("NeedsRenewal: %v", err)
			}
			if due != tc.wantDue {
				t.Fatalf("due = %v, erwartet %v", due, tc.wantDue)
			}
		})
	}
}

func TestNeedsRenewalRejectsGarbage(t *testing.T) {
	if _, err := NeedsRenewal([]byte("nope"), RenewalFraction); err == nil {
		t.Fatal("erwartet Fehler bei Nicht-PEM")
	}
}

func TestServerClientFallsBackWhenNotProvisioned(t *testing.T) {
	dir := t.TempDir() // empty -> not provisioned
	client, err := ServerClient(dir, "", true, time.Second)
	if err != nil || client == nil {
		t.Fatalf("Fallback-Client erwartet, err=%v", err)
	}
}

func TestServerClientUsesIdentityWhenProvisioned(t *testing.T) {
	dir := t.TempDir()
	now := time.Now()
	certPEM, keyPEM := selfSigned(t, "agent", now.Add(-time.Hour), now.Add(time.Hour))
	mustWrite(t, CertPath(dir), certPEM)
	mustWrite(t, KeyPath(dir), keyPEM)
	mustWrite(t, CAPath(dir), certPEM) // any valid CA bundle
	if !Provisioned(dir) {
		t.Fatal("sollte provisioned sein")
	}
	client, err := ServerClient(dir, "", false, time.Second)
	if err != nil || client == nil {
		t.Fatalf("mTLS-Client erwartet, err=%v", err)
	}
}

// TestRenewSwapsIdentity drives a real renewal against a TLS test server: the
// agent presents its current cert (mTLS), the server returns a new fullchain,
// and Renew must persist it (new key + cert).
func TestRenewSwapsIdentity(t *testing.T) {
	dir := t.TempDir()
	now := time.Now()
	certPEM, keyPEM := selfSigned(t, "agent", now.Add(-time.Hour), now.Add(time.Hour))
	mustWrite(t, CertPath(dir), certPEM)
	mustWrite(t, KeyPath(dir), keyPEM)

	// Enforce mTLS: the server must actually demand + verify the agent's client cert, so a
	// regression where the client stops presenting it (or falls into the legacy fallback) fails the
	// handshake instead of staying green (6.13). The agent cert is self-signed, so it is its own
	// client CA.
	pool := x509.NewCertPool()
	if !pool.AppendCertsFromPEM(certPEM) {
		t.Fatal("Agent-Cert nicht als Client-CA ladbar")
	}
	pki := testpki.New(t)
	var issued IssueResponse // written by the handler, read after Renew returned
	srv := httptest.NewUnstartedServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/ca/renew" {
			t.Errorf("Pfad = %q, erwartet /ca/renew", r.URL.Path)
		}
		if len(r.TLS.PeerCertificates) == 0 {
			t.Error("Server sah kein Client-Zertifikat (mTLS nicht präsentiert)")
		}
		var body RenewRequest
		_ = json.NewDecoder(r.Body).Decode(&body)
		if body.CSR == "" {
			t.Error("CSR fehlt im Renew-Body")
		}
		if err := checkRenewProof(r.TLS.PeerCertificates, body); err != nil {
			t.Errorf("proof: %v", err)
		}
		issued = IssueResponse(pki.IssueCSR(t, body.CSR))
		_ = json.NewEncoder(w).Encode(issued)
	}))
	gw := gatewayServerCert(t)
	srv.TLS = &tls.Config{
		ClientAuth: tls.RequireAndVerifyClientCert, ClientCAs: pool, Certificates: []tls.Certificate{gw.cert},
	}
	srv.StartTLS()
	defer srv.Close()

	// The agent's CA bundle holds the root; the server presents a gateway leaf under it.
	mustWrite(t, CAPath(dir), gw.caPEM)

	if err := Renew(context.Background(), dir, srv.URL, 5*time.Second); err != nil {
		t.Fatalf("Renew: %v", err)
	}

	if issued.Fullchain == "" {
		t.Fatal("der Issuer wurde nicht erreicht")
	}
	if got, _ := os.ReadFile(CertPath(dir)); string(got) != issued.Fullchain {
		t.Fatalf("agent.crt = %q, erwartet die Fullchain des Issuers", string(got))
	}
	if got, _ := os.ReadFile(CAPath(dir)); string(got) != issued.Chain {
		t.Fatalf("ca.crt = %q, erwartet die Chain des Issuers", string(got))
	}
	if got, _ := os.ReadFile(KeyPath(dir)); string(got) == string(keyPEM) {
		t.Fatal("Key wurde nicht rotiert")
	}
	// The renewed leaf belongs to the rotated key: the identity loads.
	wantLoadable(t, dir)
}

// checkRenewProof verifies body.Proof the way the issuer does: against the key of
// the presented client certificate, over RenewProofPrefix + the CSR's DER.
func checkRenewProof(peers []*x509.Certificate, body RenewRequest) error {
	if len(peers) == 0 {
		return errors.New("no client certificate")
	}
	pub, ok := peers[0].PublicKey.(*ecdsa.PublicKey)
	if !ok {
		return errors.New("client key is not ECDSA")
	}
	block, _ := pem.Decode([]byte(body.CSR))
	if block == nil {
		return errors.New("CSR is not PEM")
	}
	sig, err := base64.StdEncoding.DecodeString(body.Proof)
	if err != nil {
		return err
	}
	digest := sha256.Sum256(append([]byte(RenewProofPrefix), block.Bytes...))
	if !ecdsa.VerifyASN1(pub, digest[:], sig) {
		return errors.New("signature does not verify")
	}
	return nil
}

// The ctx of a run ends a renewal whose request the issuer holds, long before the
// client's timeout, and the stored identity stays as it was.
func TestRenewEndsWithTheContext(t *testing.T) {
	dir := t.TempDir()
	now := time.Now()
	certPEM, keyPEM := selfSigned(t, "agent", now.Add(-time.Hour), now.Add(time.Hour))
	mustWrite(t, CertPath(dir), certPEM)
	mustWrite(t, KeyPath(dir), keyPEM)

	pool := x509.NewCertPool()
	if !pool.AppendCertsFromPEM(certPEM) {
		t.Fatal("agent cert not loadable as a client CA")
	}
	arrived := make(chan struct{}, 1)
	release := make(chan struct{})
	srv := httptest.NewUnstartedServer(http.HandlerFunc(func(http.ResponseWriter, *http.Request) {
		select {
		case arrived <- struct{}{}:
		default:
		}
		// Released when the test ends; the empty answer is no identity to store.
		<-release
	}))
	gw := gatewayServerCert(t)
	srv.TLS = &tls.Config{
		ClientAuth: tls.RequireAndVerifyClientCert, ClientCAs: pool, Certificates: []tls.Certificate{gw.cert},
	}
	srv.StartTLS()
	defer srv.Close()
	defer close(release) // runs first: Close waits for the held handler
	mustWrite(t, CAPath(dir), gw.caPEM)

	files := []string{KeyPath(dir), CertPath(dir), CAPath(dir)}
	before := make([][]byte, len(files))
	for i, p := range files {
		data, err := os.ReadFile(p)
		if err != nil {
			t.Fatal(err)
		}
		before[i] = data
	}

	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	res := make(chan error, 1)
	go func() { res <- Renew(ctx, dir, srv.URL, 30*time.Second) }()
	select {
	case <-arrived:
	case <-time.After(30 * time.Second):
		t.Fatal("the renewal request did not reach the issuer")
	}
	cancel()
	select {
	case err := <-res:
		if !errors.Is(err, context.Canceled) {
			t.Fatalf("want an error that wraps context.Canceled, got %v", err)
		}
	// 15 s, half the client's own 30 s timeout: long enough for a loaded runner, short
	// enough to tell the ctx's end from that timeout.
	case <-time.After(15 * time.Second):
		t.Fatal("Renew did not end with its ctx (client timeout 30s)")
	}

	for i, p := range files {
		got, err := os.ReadFile(p)
		if err != nil {
			t.Fatal(err)
		}
		if string(got) != string(before[i]) {
			t.Errorf("%s changed by a renewal that ended with its ctx", filepath.Base(p))
		}
	}
}

// TestServerClientMTLSPresentationVsFallback proves the security-critical property directly: the
// provisioned client presents its cert and is accepted by an mTLS-enforcing server, while the
// fallback (unprovisioned) client — which presents no client cert — is rejected at the handshake.
// A plain `client != nil` assertion cannot tell these two apart (6.13).
func TestServerClientMTLSPresentationVsFallback(t *testing.T) {
	dir := t.TempDir()
	now := time.Now()
	certPEM, keyPEM := selfSigned(t, "agent", now.Add(-time.Hour), now.Add(time.Hour))
	mustWrite(t, CertPath(dir), certPEM)
	mustWrite(t, KeyPath(dir), keyPEM)

	pool := x509.NewCertPool()
	if !pool.AppendCertsFromPEM(certPEM) {
		t.Fatal("Agent-Cert nicht als Client-CA ladbar")
	}
	srv := httptest.NewUnstartedServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		w.WriteHeader(http.StatusOK)
	}))
	gw := gatewayServerCert(t)
	srv.TLS = &tls.Config{
		ClientAuth: tls.RequireAndVerifyClientCert, ClientCAs: pool, Certificates: []tls.Certificate{gw.cert},
	}
	srv.StartTLS()
	defer srv.Close()
	mustWrite(t, CAPath(dir), gw.caPEM)

	// Provisioned client presents the agent cert -> accepted.
	client, err := ServerClient(dir, "", false, 5*time.Second)
	if err != nil {
		t.Fatalf("ServerClient (provisioned): %v", err)
	}
	resp, err := client.Get(srv.URL)
	if err != nil {
		t.Fatalf("provisionierter Client abgelehnt: %v", err)
	}
	resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		t.Fatalf("Status = %d, erwartet 200", resp.StatusCode)
	}

	// Fallback client (unprovisioned dir, insecure so it trusts the server cert) presents no client
	// cert -> the mTLS server rejects the handshake.
	fallback, err := ServerClient(t.TempDir(), "", true, 5*time.Second)
	if err != nil {
		t.Fatalf("ServerClient (fallback): %v", err)
	}
	if _, err := fallback.Get(srv.URL); err == nil {
		t.Fatal("Fallback-Client ohne Client-Cert wurde akzeptiert — erwartet Handshake-Fehler")
	}
}

func mustWrite(t *testing.T, path string, data []byte) {
	t.Helper()
	if err := os.WriteFile(path, data, 0600); err != nil {
		t.Fatal(err)
	}
}

func TestMaybeRenewSkipsWhenNotProvisioned(t *testing.T) {
	orig := renewFunc
	called := false
	renewFunc = func(context.Context, string, string, time.Duration) error { called = true; return nil }
	t.Cleanup(func() { renewFunc = orig })
	asked := answerTrust(t, "", nil)

	dir := filepath.Join(t.TempDir(), "identity")
	renewal, err := MaybeRenew(context.Background(), dir, "https://x", time.Second)
	if err != nil || renewal != NoRenewal {
		t.Fatalf("not provisioned -> (NoRenewal, nil), got (%v, %v)", renewal, err)
	}
	if called {
		t.Error("renewFunc darf bei nicht-provisioniert nicht laufen")
	}
	if n := asked.Load(); n != 0 {
		t.Errorf("not provisioned -> no trust query, got %d", n)
	}
	// No lock either: taking it would create the directory and the lock file.
	if _, err := os.Stat(dir); !os.IsNotExist(err) {
		t.Errorf("not provisioned -> no identity directory, Stat: %v", err)
	}
}

func TestMaybeRenewSkipsWhenNotDue(t *testing.T) {
	orig := renewFunc
	called := false
	renewFunc = func(context.Context, string, string, time.Duration) error { called = true; return nil }
	t.Cleanup(func() { renewFunc = orig })
	asked := answerTrust(t, "", nil)

	dir := t.TempDir()
	now := time.Now()
	day := 24 * time.Hour
	certPEM, keyPEM := selfSigned(t, "agent", now.Add(-10*day), now.Add(80*day)) // 11% through -> not due
	mustWrite(t, CertPath(dir), certPEM)
	mustWrite(t, KeyPath(dir), keyPEM)

	renewal, err := MaybeRenew(context.Background(), dir, "https://x", time.Second)
	if err != nil || renewal != NoRenewal {
		t.Fatalf("not due -> (NoRenewal, nil), got (%v, %v)", renewal, err)
	}
	if called {
		t.Error("renewFunc darf bei nicht-faelligem Cert nicht laufen")
	}
	if n := asked.Load(); n != 1 {
		t.Errorf("not due -> one trust query, got %d", n)
	}
}

func TestMaybeRenewRenewsWhenDue(t *testing.T) {
	orig := renewFunc
	called := false
	renewFunc = func(context.Context, string, string, time.Duration) error { called = true; return nil }
	t.Cleanup(func() { renewFunc = orig })

	dir := t.TempDir()
	now := time.Now()
	day := 24 * time.Hour
	certPEM, keyPEM := selfSigned(t, "agent", now.Add(-80*day), now.Add(10*day)) // well past half -> due
	mustWrite(t, CertPath(dir), certPEM)
	mustWrite(t, KeyPath(dir), keyPEM)

	renewal, err := MaybeRenew(context.Background(), dir, "https://x", time.Second)
	if err != nil || renewal != HalfLife {
		t.Fatalf("due -> (HalfLife, nil), got (%v, %v)", renewal, err)
	}
	if !called {
		t.Error("renewFunc muss bei faelligem Cert laufen")
	}
}

// R-0384: MaybeRenew holds the identity lock from reading the certificate to the
// commit, so it never interleaves with a provisioning and sees what one stored first.

type renewResult struct {
	renewal Renewal
	err     error
}

// maybeRenewBehindLock stores a due identity in dir, takes the identity lock and starts
// MaybeRenew, which must neither renew nor return while the lock is held. It returns
// MaybeRenew's result, the calls of renewFunc and the unlock of the held lock.
func maybeRenewBehindLock(t *testing.T, dir string) (<-chan renewResult, <-chan struct{}, func()) {
	t.Helper()
	orig := renewFunc
	renewed := make(chan struct{}, 1)
	renewFunc = func(context.Context, string, string, time.Duration) error { renewed <- struct{}{}; return nil }
	t.Cleanup(func() { renewFunc = orig })

	now := time.Now()
	day := 24 * time.Hour
	certPEM, keyPEM := selfSigned(t, "agent", now.Add(-80*day), now.Add(10*day)) // due
	mustWrite(t, CertPath(dir), certPEM)
	mustWrite(t, KeyPath(dir), keyPEM)

	unlock, err := LockIdentity(context.Background(), dir)
	if err != nil {
		t.Fatalf("LockIdentity: %v", err)
	}
	res := make(chan renewResult, 1)
	go func() {
		renewal, err := MaybeRenew(context.Background(), dir, "https://x", time.Second)
		res <- renewResult{renewal, err}
	}()
	select {
	case <-renewed:
		unlock()
		t.Fatal("MaybeRenew renewed while the identity lock was held")
	case r := <-res:
		unlock()
		t.Fatalf("MaybeRenew returned (%v, %v) while the identity lock was held", r.renewal, r.err)
	case <-time.After(500 * time.Millisecond):
	}
	return res, renewed, unlock
}

func awaitRenewResult(t *testing.T, res <-chan renewResult) renewResult {
	t.Helper()
	select {
	case r := <-res:
		return r
	case <-time.After(30 * time.Second):
		t.Fatal("MaybeRenew did not return after the identity lock was released")
		return renewResult{}
	}
}

func TestMaybeRenewWaitsForTheIdentityLock(t *testing.T) {
	res, renewed, unlock := maybeRenewBehindLock(t, t.TempDir())
	unlock()
	if r := awaitRenewResult(t, res); r.err != nil || r.renewal != HalfLife {
		t.Fatalf("after unlock -> (HalfLife, nil), got (%v, %v)", r.renewal, r.err)
	}
	select {
	case <-renewed:
	default:
		t.Fatal("MaybeRenew reported a renewal without calling renewFunc")
	}
}

// What a provisioning that holds the lock first leaves behind is what MaybeRenew
// checks: it reads the identity only under the lock.
func TestMaybeRenewChecksTheIdentityUnderTheLock(t *testing.T) {
	cases := []struct {
		name   string
		change func(t *testing.T, dir string)
	}{
		{"a fresh identity was stored", func(t *testing.T, dir string) {
			now := time.Now()
			day := 24 * time.Hour
			certPEM, keyPEM := selfSigned(t, "agent", now.Add(-10*day), now.Add(80*day)) // not due
			mustWrite(t, CertPath(dir), certPEM)
			mustWrite(t, KeyPath(dir), keyPEM)
		}},
		{"the identity was removed", func(t *testing.T, dir string) {
			if err := RemoveIdentity(dir); err != nil {
				t.Fatalf("RemoveIdentity: %v", err)
			}
		}},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			dir := t.TempDir()
			res, renewed, unlock := maybeRenewBehindLock(t, dir)
			tc.change(t, dir)
			unlock()
			if r := awaitRenewResult(t, res); r.err != nil || r.renewal != NoRenewal {
				t.Fatalf("after unlock -> (NoRenewal, nil), got (%v, %v)", r.renewal, r.err)
			}
			select {
			case <-renewed:
				t.Fatal("MaybeRenew renewed an identity it had read before the lock")
			default:
			}
		})
	}
}

// A lock that is not released holds up the service cycle for the wait of
// LockIdentity at most, and only when the identity is due.

// recordRenewals swaps renewFunc for one that counts its calls; read the count only
// after MaybeRenew has returned.
func recordRenewals(t *testing.T) *int {
	t.Helper()
	orig := renewFunc
	calls := new(int)
	renewFunc = func(context.Context, string, string, time.Duration) error { *calls++; return nil }
	t.Cleanup(func() { renewFunc = orig })
	return calls
}

// storeIdentityAt writes a key and a cert into dir that is due for renewal or not.
func storeIdentityAt(t *testing.T, dir string, due bool) {
	t.Helper()
	now := time.Now()
	day := 24 * time.Hour
	notBefore, notAfter := now.Add(-10*day), now.Add(80*day) // 11% through -> not due
	if due {
		notBefore, notAfter = now.Add(-80*day), now.Add(10*day)
	}
	certPEM, keyPEM := selfSigned(t, "agent", notBefore, notAfter)
	mustWrite(t, CertPath(dir), certPEM)
	mustWrite(t, KeyPath(dir), keyPEM)
}

func TestMaybeRenewDoesNotLockAnIdentityThatIsNotDue(t *testing.T) {
	shortenLockWait(t, 300*time.Millisecond)
	renewals := recordRenewals(t)
	answerTrust(t, "", nil)
	dir := t.TempDir()
	storeIdentityAt(t, dir, false)
	unlock, err := LockIdentity(context.Background(), dir)
	if err != nil {
		t.Fatalf("LockIdentity: %v", err)
	}
	defer unlock()

	// Had it waited for the held lock, it would return the error of LockIdentity.
	renewal, err := MaybeRenew(context.Background(), dir, "https://x", time.Second)
	if err != nil || renewal != NoRenewal {
		t.Fatalf("not due, lock held -> (NoRenewal, nil), got (%v, %v)", renewal, err)
	}
	if *renewals != 0 {
		t.Errorf("renewFunc ran %d times for an identity that is not due", *renewals)
	}
}

func TestMaybeRenewGivesUpOnAnIdentityLockThatIsNotReleased(t *testing.T) {
	shortenLockWait(t, 300*time.Millisecond)
	renewals := recordRenewals(t)
	dir := t.TempDir()
	storeIdentityAt(t, dir, true)
	unlock, err := LockIdentity(context.Background(), dir)
	if err != nil {
		t.Fatalf("LockIdentity: %v", err)
	}
	defer unlock()

	res := make(chan renewResult, 1)
	go func() {
		renewal, err := MaybeRenew(context.Background(), dir, "https://x", time.Second)
		res <- renewResult{renewal, err}
	}()
	select {
	case r := <-res:
		if r.err == nil || r.renewal != NoRenewal {
			t.Fatalf("lock not released -> (NoRenewal, error), got (%v, %v)", r.renewal, r.err)
		}
		if lockFile := filepath.Join(dir, LockFileName); !strings.Contains(r.err.Error(), lockFile) {
			t.Fatalf("the error does not name the lock file %s: %v", lockFile, r.err)
		}
	case <-time.After(30 * time.Second):
		t.Fatal("MaybeRenew did not give up on the held identity lock")
	}
	if *renewals != 0 {
		t.Errorf("renewFunc ran %d times without the identity lock", *renewals)
	}
}

func TestMaybeRenewReportsAnIdentityLockItCannotTake(t *testing.T) {
	renewals := recordRenewals(t)
	dir := t.TempDir()
	storeIdentityAt(t, dir, true)
	if err := os.Mkdir(filepath.Join(dir, LockFileName), 0700); err != nil {
		t.Fatal(err)
	}

	renewal, err := MaybeRenew(context.Background(), dir, "https://x", time.Second)
	if err == nil || renewal != NoRenewal {
		t.Fatalf("lock file unusable -> (NoRenewal, error), got (%v, %v)", renewal, err)
	}
	if *renewals != 0 {
		t.Errorf("renewFunc ran %d times without the identity lock", *renewals)
	}
}

// The ctx of a run ends MaybeRenew's wait for a held lock, long before the wait of
// LockIdentity, and nothing is renewed.
func TestMaybeRenewLockEndsWithTheContext(t *testing.T) {
	renewals := recordRenewals(t)
	dir := t.TempDir()
	storeIdentityAt(t, dir, true)
	unlock, err := LockIdentity(context.Background(), dir)
	if err != nil {
		t.Fatalf("LockIdentity: %v", err)
	}
	defer unlock()

	ctx, cancel := context.WithTimeout(context.Background(), 100*time.Millisecond)
	defer cancel()
	res := make(chan renewResult, 1)
	go func() {
		renewal, err := MaybeRenew(ctx, dir, "https://x", time.Second)
		res <- renewResult{renewal, err}
	}()
	select {
	case r := <-res:
		if r.err == nil || r.renewal != NoRenewal {
			t.Fatalf("ctx ended, lock held -> (NoRenewal, error), got (%v, %v)", r.renewal, r.err)
		}
		if !errors.Is(r.err, context.DeadlineExceeded) {
			t.Fatalf("want an error that wraps context.DeadlineExceeded, got %v", r.err)
		}
	case <-time.After(30 * time.Second): // far below identityLockWait (60 s), which is what it must not take
		t.Fatalf("MaybeRenew did not end with its ctx (identityLockWait %s)", identityLockWait)
	}
	if *renewals != 0 {
		t.Errorf("renewFunc ran %d times without the identity lock", *renewals)
	}
}

func TestLeafExpired(t *testing.T) {
	now := time.Now()

	valid, _ := selfSigned(t, "agent", now.Add(-time.Hour), now.Add(time.Hour))
	if exp, _, err := leafExpired(valid); err != nil || exp {
		t.Errorf("gueltiges Leaf: expired=%v err=%v, want false/nil", exp, err)
	}

	stale, _ := selfSigned(t, "agent", now.Add(-2*time.Hour), now.Add(-time.Hour))
	exp, notAfter, err := leafExpired(stale)
	if err != nil || !exp {
		t.Errorf("abgelaufenes Leaf: expired=%v err=%v, want true/nil", exp, err)
	}
	if notAfter.After(now) {
		t.Errorf("abgelaufenes Leaf: notAfter %v sollte in der Vergangenheit liegen", notAfter)
	}

	if _, _, err := leafExpired([]byte("kein PEM")); err == nil {
		t.Error("Muell-PEM: want error, got nil")
	}
}

// R-0385: a due renewal holds the identity lock and removes what an interrupted one left;
// an identity that is not due takes no lock and touches nothing.
func TestStaleTempsRemovedByMaybeRenew(t *testing.T) {
	orig := renewFunc
	renewFunc = func(context.Context, string, string, time.Duration) error { return nil }
	t.Cleanup(func() { renewFunc = orig })
	answerTrust(t, "", nil)
	now := time.Now()
	day := 24 * time.Hour
	for name, c := range map[string]struct {
		notBefore, notAfter time.Time
		removed             bool
	}{
		"due":     {now.Add(-80 * day), now.Add(10 * day), true},
		"not due": {now.Add(-1 * day), now.Add(89 * day), false},
	} {
		dir := t.TempDir()
		certPEM, keyPEM := selfSigned(t, "agent", c.notBefore, c.notAfter)
		mustWrite(t, CertPath(dir), certPEM)
		mustWrite(t, KeyPath(dir), keyPEM)
		stale := filepath.Join(dir, "agent.key.77.tmp")
		mustWrite(t, stale, []byte("x"))

		if _, err := MaybeRenew(context.Background(), dir, "https://x", time.Second); err != nil {
			t.Fatalf("%s: %v", name, err)
		}
		if _, err := os.Lstat(stale); os.IsNotExist(err) != c.removed {
			t.Errorf("%s: stale staged file removed %v, want %v", name, os.IsNotExist(err), c.removed)
		}
	}
}

// R-1054: an identity that is not yet at half of its lifetime renews as soon as the issuer
// names another trust generation than that of its ca.crt, at most once in a run.

// answerTrust swaps trustFunc for one that answers generation and err and counts its calls.
func answerTrust(t *testing.T, generation string, err error) *atomic.Int32 {
	t.Helper()
	orig := trustFunc
	calls := new(atomic.Int32)
	trustFunc = func(context.Context, string, string, time.Duration) (string, error) {
		calls.Add(1)
		return generation, err
	}
	t.Cleanup(func() { trustFunc = orig })
	return calls
}

// renewWith swaps renewFunc for one that stores bundle as the new ca.crt, as Store keeps
// the issuer's chain, and counts its calls.
func renewWith(t *testing.T, bundle []byte) *atomic.Int32 {
	t.Helper()
	orig := renewFunc
	calls := new(atomic.Int32)
	renewFunc = func(_ context.Context, dir, _ string, _ time.Duration) error {
		calls.Add(1)
		return os.WriteFile(CAPath(dir), bundle, 0600)
	}
	t.Cleanup(func() { renewFunc = orig })
	return calls
}

// rotatedBundle is a trust bundle of another generation than vectorPEM, and that generation.
func rotatedBundle(t *testing.T) ([]byte, string) {
	t.Helper()
	now := time.Now()
	bundle, _ := selfSigned(t, "AdminHelper Root CA 2", now.Add(-time.Hour), now.Add(time.Hour))
	generation, err := TrustGeneration(bundle)
	if err != nil || generation == vectorGeneration {
		t.Fatalf("TrustGeneration(rotated) = (%q, %v), want another generation", generation, err)
	}
	return bundle, generation
}

// storeTrustedIdentity writes an identity into dir that is not due, with vectorPEM as ca.crt.
func storeTrustedIdentity(t *testing.T, dir string) {
	t.Helper()
	storeIdentityAt(t, dir, false)
	mustWrite(t, CAPath(dir), []byte(vectorPEM))
}

func TestMaybeRenewRenewsForANewTrustGeneration(t *testing.T) {
	bundle, generation := rotatedBundle(t)
	asked := answerTrust(t, generation, nil)
	renewals := renewWith(t, bundle)
	out := captureLog(t)
	dir := t.TempDir()
	storeTrustedIdentity(t, dir)

	renewal, err := MaybeRenew(context.Background(), dir, "https://x", time.Second)
	if err != nil || renewal != NewTrust {
		t.Fatalf("new trust generation -> (NewTrust, nil), got (%v, %v)", renewal, err)
	}
	if a, r := asked.Load(), renewals.Load(); a != 1 || r != 1 {
		t.Fatalf("asked %d times and renewed %d times, want once each", a, r)
	}
	if strings.Contains(out.String(), "level=WARN") {
		t.Errorf("the renewed ca.crt has the issuer's generation, yet the log warns: %q", out.String())
	}
}

// Should the agent and the issuer ever compute the generation differently, every run
// renews again: the log names that.
func TestMaybeRenewWarnsWhenTheRenewedTrustBundleStillDiffers(t *testing.T) {
	_, generation := rotatedBundle(t)
	answerTrust(t, generation, nil)
	renewals := renewWith(t, []byte(vectorPEM))
	out := captureLog(t)
	dir := t.TempDir()
	storeTrustedIdentity(t, dir)

	renewal, err := MaybeRenew(context.Background(), dir, "https://x", time.Second)
	if err != nil || renewal != NewTrust || renewals.Load() != 1 {
		t.Fatalf("new trust generation -> (NewTrust, nil) and one renewal, got (%v, %v) and %d", renewal, err, renewals.Load())
	}
	for _, want := range []string{"level=WARN", vectorGeneration, generation, "the next run renews again"} {
		if !strings.Contains(out.String(), want) {
			t.Errorf("log %q is missing %q", out.String(), want)
		}
	}
}

// The same generation, or a server that does not know the route, renews nothing and
// takes no lock: had it waited for the held lock, it would return the error of LockIdentity.
func TestMaybeRenewKeepsAnIdentityOfTheIssuersTrustGeneration(t *testing.T) {
	shortenLockWait(t, 300*time.Millisecond)
	for name, generation := range map[string]string{
		"the same generation":        vectorGeneration,
		"a server without the route": "",
	} {
		t.Run(name, func(t *testing.T) {
			asked := answerTrust(t, generation, nil)
			renewals := recordRenewals(t)
			dir := t.TempDir()
			storeTrustedIdentity(t, dir)
			unlock, err := LockIdentity(context.Background(), dir)
			if err != nil {
				t.Fatalf("LockIdentity: %v", err)
			}
			defer unlock()

			renewal, err := MaybeRenew(context.Background(), dir, "https://x", time.Second)
			if err != nil || renewal != NoRenewal {
				t.Fatalf("-> (NoRenewal, nil), got (%v, %v)", renewal, err)
			}
			if a := asked.Load(); a != 1 || *renewals != 0 {
				t.Fatalf("asked %d times and renewed %d times, want once and never", a, *renewals)
			}
		})
	}
}

// A failed query (429, a network error) renews nothing and takes no lock; the error goes
// to the run, which logs it and goes on.
func TestMaybeRenewKeepsTheIdentityWhenTheTrustQueryFails(t *testing.T) {
	shortenLockWait(t, 300*time.Millisecond)
	failure := errors.New("HTTP 429: slow down")
	answerTrust(t, "", failure)
	renewals := recordRenewals(t)
	dir := t.TempDir()
	storeTrustedIdentity(t, dir)
	unlock, err := LockIdentity(context.Background(), dir)
	if err != nil {
		t.Fatalf("LockIdentity: %v", err)
	}
	defer unlock()

	renewal, err := MaybeRenew(context.Background(), dir, "https://x", time.Second)
	if !errors.Is(err, failure) || renewal != NoRenewal || !strings.Contains(err.Error(), "trust generation") {
		t.Fatalf("failed query -> (NoRenewal, the query's error), got (%v, %v)", renewal, err)
	}
	if *renewals != 0 {
		t.Errorf("renewFunc ran %d times after a failed query", *renewals)
	}
}

// A due identity renews without asking: the renewal brings the current chain anyway.
func TestMaybeRenewAsksNoTrustGenerationForADueIdentity(t *testing.T) {
	asked := answerTrust(t, "", errors.New("asked"))
	renewals := recordRenewals(t)
	dir := t.TempDir()
	storeIdentityAt(t, dir, true)
	mustWrite(t, CAPath(dir), []byte(vectorPEM))

	renewal, err := MaybeRenew(context.Background(), dir, "https://x", time.Second)
	if err != nil || renewal != HalfLife {
		t.Fatalf("due -> (HalfLife, nil), got (%v, %v)", renewal, err)
	}
	if a := asked.Load(); a != 0 || *renewals != 1 {
		t.Fatalf("asked %d times and renewed %d times, want never and once", a, *renewals)
	}
}

// A provisioning that holds the lock while the generations differ may store the new trust
// bundle: MaybeRenew compares again under the lock and renews only what still differs.
func TestMaybeRenewChecksTheTrustGenerationUnderTheLock(t *testing.T) {
	for name, c := range map[string]struct {
		provisioned bool
		want        Renewal
		renewals    int32
	}{
		"a provisioning stored the new bundle": {true, NoRenewal, 0},
		"the old bundle stayed":                {false, NewTrust, 1},
	} {
		t.Run(name, func(t *testing.T) {
			bundle, generation := rotatedBundle(t)
			asked := answerTrust(t, generation, nil)
			renewals := renewWith(t, bundle)
			dir := t.TempDir()
			storeTrustedIdentity(t, dir)
			unlock, err := LockIdentity(context.Background(), dir)
			if err != nil {
				t.Fatalf("LockIdentity: %v", err)
			}
			res := make(chan renewResult, 1)
			go func() {
				renewal, err := MaybeRenew(context.Background(), dir, "https://x", time.Second)
				res <- renewResult{renewal, err}
			}()
			select {
			case r := <-res:
				unlock()
				t.Fatalf("MaybeRenew returned (%v, %v) while the identity lock was held", r.renewal, r.err)
			case <-time.After(500 * time.Millisecond):
			}
			if a := asked.Load(); a != 1 {
				unlock()
				t.Fatalf("asked %d times before the lock, want once", a)
			}
			if c.provisioned {
				mustWrite(t, CAPath(dir), bundle)
			}
			unlock()
			if r := awaitRenewResult(t, res); r.err != nil || r.renewal != c.want {
				t.Fatalf("after unlock -> (%v, nil), got (%v, %v)", c.want, r.renewal, r.err)
			}
			if r := renewals.Load(); r != c.renewals {
				t.Fatalf("renewed %d times, want %d", r, c.renewals)
			}
		})
	}
}

// TestRenewProofVector checks the vector the issuer checks too
// (apps/ca-issuer/tests/test_renew_proof_vector.py) with RenewProofPrefix: a prefix that drifts
// from the issuer's fails here instead of every renew with a 403 (R-1812).
func TestRenewProofVector(t *testing.T) {
	raw, err := os.ReadFile(filepath.Join("..", "..", "..", "ca-issuer", "tests", "fixtures", "renew_proof_vector.json"))
	if err != nil {
		t.Fatal(err)
	}
	var vector struct{ Cert, CSR, Proof string }
	if err := json.Unmarshal(raw, &vector); err != nil {
		t.Fatal(err)
	}
	block, _ := pem.Decode([]byte(vector.Cert))
	if block == nil {
		t.Fatal("cert is not PEM")
	}
	cert, err := x509.ParseCertificate(block.Bytes)
	if err != nil {
		t.Fatal(err)
	}
	if err := checkRenewProof([]*x509.Certificate{cert}, RenewRequest{CSR: vector.CSR, Proof: vector.Proof}); err != nil {
		t.Fatalf("shared vector: %v", err)
	}
}

// A commit broken off after its first rename leaves the new key beside the old cert, which
// is not yet due: MaybeRenew finishes the commit before its trust request needs the pair.
func TestMaybeRenewFinishesABrokenOffCommitFirst(t *testing.T) {
	recordRenewals(t)
	dir := filepath.Join(t.TempDir(), "identity")
	oldKey, _ := GenerateKey()
	if err := Store(dir, oldKey, issuedFor(t, oldKey)); err != nil {
		t.Fatal(err)
	}
	newKey, _ := GenerateKey()
	breakCommitAt(t, 2)
	if err := Store(dir, newKey, issuedFor(t, newKey)); err == nil {
		t.Fatal("the broken commit reported success")
	}
	rename = os.Rename

	orig := trustFunc
	trustFunc = func(_ context.Context, dir, _ string, _ time.Duration) (string, error) {
		// What httpclient.NewMTLS needs first.
		_, err := tls.LoadX509KeyPair(CertPath(dir), KeyPath(dir))
		return "", err
	}
	t.Cleanup(func() { trustFunc = orig })

	if _, err := MaybeRenew(context.Background(), dir, "https://x", time.Second); err != nil {
		t.Fatalf("MaybeRenew: %v", err)
	}
	wantLoadable(t, dir)
	if _, err := os.Lstat(filepath.Join(dir, commitMarker)); !os.IsNotExist(err) {
		t.Fatalf("the commit marker is still there (err %v)", err)
	}
}
