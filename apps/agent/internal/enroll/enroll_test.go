// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

package enroll

import (
	"bytes"
	"context"
	"crypto/ecdsa"
	"crypto/elliptic"
	"crypto/sha256"
	"crypto/tls"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
	"time"

	"adminhelper-agent/internal/testpki"
	"crypto/x509"
	"encoding/pem"
)

// issuedFor is a real answer of the issuer for key: the leaf, its fullchain and the chain
// as PEM. A placeholder text would let a test pass over an identity nothing can load.
func issuedFor(t *testing.T, key *ecdsa.PrivateKey) *IssueResponse {
	t.Helper()
	r := IssueResponse(testpki.New(t).Issue(t, "srv-1", &key.PublicKey))
	return &r
}

// wantLoadable fails unless the stored cert and key form an identity TLS can load.
func wantLoadable(t *testing.T, dir string) {
	t.Helper()
	if _, err := tls.LoadX509KeyPair(CertPath(dir), KeyPath(dir)); err != nil {
		t.Fatalf("the stored identity does not load: %v", err)
	}
}

func TestGenerateKeyIsP256(t *testing.T) {
	key, err := GenerateKey()
	if err != nil {
		t.Fatalf("GenerateKey: %v", err)
	}
	if key.Curve != elliptic.P256() {
		t.Fatalf("erwartet P-256, bekam %v", key.Curve.Params().Name)
	}
}

func TestBuildCSRRoundtrips(t *testing.T) {
	key, _ := GenerateKey()
	csrPEM, err := BuildCSR(key, "srv-123")
	if err != nil {
		t.Fatalf("BuildCSR: %v", err)
	}
	block, _ := pem.Decode(csrPEM)
	if block == nil || block.Type != "CERTIFICATE REQUEST" {
		t.Fatalf("kein CSR-PEM: %q", string(csrPEM))
	}
	csr, err := x509.ParseCertificateRequest(block.Bytes)
	if err != nil {
		t.Fatalf("CSR parsen: %v", err)
	}
	if csr.Subject.CommonName != "srv-123" {
		t.Fatalf("CN = %q, erwartet srv-123", csr.Subject.CommonName)
	}
	if err := csr.CheckSignature(); err != nil {
		t.Fatalf("CSR-Signatur ungueltig: %v", err)
	}
}

func TestSubmitParsesIssueResponse(t *testing.T) {
	key, _ := GenerateKey()
	want := *issuedFor(t, key)
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("Content-Type") != "application/json" {
			t.Errorf("Content-Type fehlt: %q", r.Header.Get("Content-Type"))
		}
		var got Request
		_ = json.NewDecoder(r.Body).Decode(&got)
		if got.Token != "tok" || got.CSR != "csr-pem" {
			t.Errorf("Body falsch: %+v", got)
		}
		_ = json.NewEncoder(w).Encode(want)
	}))
	defer srv.Close()

	got, err := Submit(context.Background(), srv.Client(), srv.URL, Request{Token: "tok", CSR: "csr-pem"})
	if err != nil {
		t.Fatalf("Submit: %v", err)
	}
	if *got != want {
		t.Fatalf("Antwort falsch: %+v", got)
	}
}

func TestSubmitRejectsHTTPError(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		http.Error(w, "bad token", http.StatusForbidden)
	}))
	defer srv.Close()
	if _, err := Submit(context.Background(), srv.Client(), srv.URL, Request{}); err == nil {
		t.Fatal("erwartet Fehler bei HTTP 403")
	}
}

func TestSubmitRejectsIncompleteResponse(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		// leaf only, no fullchain/chain -> unusable
		_ = json.NewEncoder(w).Encode(IssueResponse{Cert: "leaf"})
	}))
	defer srv.Close()
	if _, err := Submit(context.Background(), srv.Client(), srv.URL, Request{}); err == nil {
		t.Fatal("erwartet Fehler bei unvollstaendiger Antwort")
	}
}

func TestStoreAndProvisioned(t *testing.T) {
	dir := filepath.Join(t.TempDir(), "identity") // not pre-created -> Store must mkdir
	if Provisioned(dir) {
		t.Fatal("frisches Verzeichnis darf nicht provisioned sein")
	}

	key, _ := GenerateKey()
	resp := issuedFor(t, key)
	if err := Store(dir, key, resp); err != nil {
		t.Fatalf("Store: %v", err)
	}
	if !Provisioned(dir) {
		t.Fatal("nach Store muss provisioned sein")
	}

	if b, _ := os.ReadFile(CertPath(dir)); string(b) != resp.Fullchain {
		t.Fatalf("agent.crt = %q, erwartet fullchain", string(b))
	}
	if b, _ := os.ReadFile(CAPath(dir)); string(b) != resp.Chain {
		t.Fatalf("ca.crt = %q, erwartet chain", string(b))
	}
	wantLoadable(t, dir)
	// The key must be a parseable EC PKCS#8 PEM.
	keyBytes, _ := os.ReadFile(KeyPath(dir))
	block, _ := pem.Decode(keyBytes)
	if block == nil {
		t.Fatal("agent.key ist kein PEM")
	}
	if _, err := x509.ParsePKCS8PrivateKey(block.Bytes); err != nil {
		t.Fatalf("agent.key nicht parsebar: %v", err)
	}

	// The private key must not be world-readable (POSIX only).
	if runtime.GOOS != "windows" {
		info, _ := os.Stat(KeyPath(dir))
		if perm := info.Mode().Perm(); perm != 0600 {
			t.Fatalf("agent.key Perm = %o, erwartet 600", perm)
		}
	}
}

// TestMain keeps every Store of the package off the host's real repo CA copy, which a run
// as root on an enrolled apt host would otherwise overwrite with a test chain.
func TestMain(m *testing.M) {
	dir, err := os.MkdirTemp("", "enroll-repo-ca-")
	if err != nil {
		panic(err)
	}
	RepoCACopy = filepath.Join(dir, "adminhelper-ca.crt")
	code := m.Run()
	_ = os.RemoveAll(dir)
	os.Exit(code)
}

// useRepoCACopy points RepoCACopy into a temp directory and sets the OS refreshRepoCA sees;
// with old != "" the copy exists.
func useRepoCACopy(t *testing.T, goos, old string) string {
	t.Helper()
	path := filepath.Join(t.TempDir(), "adminhelper-ca.crt")
	if old != "" {
		if err := os.WriteFile(path, []byte(old), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	origPath, origOS := RepoCACopy, repoCAOS
	RepoCACopy, repoCAOS = path, goos
	t.Cleanup(func() { RepoCACopy, repoCAOS = origPath, origOS })
	return path
}

// Outside Linux the agent never touches the path, even where it exists: on Windows it lies
// on the system drive, where any user may create it, and the agent runs as SYSTEM.
func TestStoreLeavesTheRepoCACopyAloneOutsideLinux(t *testing.T) {
	for _, goos := range []string{"windows", "freebsd"} {
		path := useRepoCACopy(t, goos, "old-chain")
		key, _ := GenerateKey()
		if err := Store(filepath.Join(t.TempDir(), "identity"), key, issuedFor(t, key)); err != nil {
			t.Fatalf("%s: Store: %v", goos, err)
		}
		if b, _ := os.ReadFile(path); string(b) != "old-chain" {
			t.Fatalf("%s: repo CA copy = %q, want it untouched", goos, b)
		}
		if left, _ := filepath.Glob(path + ".*" + tmpSuffix); len(left) != 0 {
			t.Fatalf("%s: staged copies written: %v", goos, left)
		}
	}
}

// R-0810: apt reads the CA it pins the repo to as _apt and cannot enter the 0700 data
// directory, so it reads a public copy; a renewal with a new trust bundle must update it.
func TestStoreRefreshesTheRepoCACopy(t *testing.T) {
	path := useRepoCACopy(t, "linux", "old-chain")
	key, _ := GenerateKey()
	resp := issuedFor(t, key)
	if err := Store(filepath.Join(t.TempDir(), "identity"), key, resp); err != nil {
		t.Fatalf("Store: %v", err)
	}
	if b, _ := os.ReadFile(path); string(b) != resp.Chain {
		t.Fatalf("repo CA copy = %q, want the stored chain", b)
	}
	if runtime.GOOS != "windows" {
		info, _ := os.Stat(path)
		if perm := info.Mode().Perm(); perm != 0o644 {
			t.Fatalf("repo CA copy perm = %o, want 644 (apt reads it as _apt)", perm)
		}
	}
	if left, _ := filepath.Glob(path + ".*" + tmpSuffix); len(left) != 0 {
		t.Fatalf("staged copies left: %v", left)
	}
}

// A process that dies between the renames, or after the last one and before the refresh,
// leaves the copy on the old trust generation, as does a refresh that failed. The next
// MaybeRenew brings the copy to ca.crt although no renewal is due (R-2469).
func TestMaybeRenewRefreshesARepoCACopyLeftBehind(t *testing.T) {
	for name, midway := range map[string]bool{"between the renames": true, "after the commit": false} {
		t.Run(name, func(t *testing.T) {
			path := useRepoCACopy(t, "linux", "old-chain")
			dir := filepath.Join(t.TempDir(), "identity")
			key, _ := GenerateKey()
			resp := issuedFor(t, key)
			if midway {
				breakCommitAt(t, 3)
				if err := Store(dir, key, resp); err == nil {
					t.Fatal("the broken commit reported success")
				}
				rename = os.Rename
			} else {
				if err := Store(dir, key, resp); err != nil {
					t.Fatal(err)
				}
				mustWrite(t, path, []byte("old-chain"))
			}
			orig := trustFunc
			t.Cleanup(func() { trustFunc = orig })
			trustFunc = func(context.Context, string, string, time.Duration) (string, error) {
				return "", errors.New("not reachable")
			}

			_, _ = MaybeRenew(context.Background(), dir, "https://ca.invalid", time.Second)

			if b, _ := os.ReadFile(path); string(b) != resp.Chain {
				t.Fatalf("repo CA copy = %q, want the stored chain", b)
			}
		})
	}
}

// The copy is written only where it differs from a stored bundle, and never created.
func TestRemoveStaleTempsLeavesOtherRepoCACopiesAlone(t *testing.T) {
	for name, tc := range map[string]struct{ goos, public, stored string }{
		"no stored bundle":    {"linux", "public", ""},
		"empty stored bundle": {"linux", "public", "-"},
		"no copy":             {"linux", "", "stored"},
		"outside Linux":       {"windows", "public", "stored"},
	} {
		t.Run(name, func(t *testing.T) {
			path := useRepoCACopy(t, tc.goos, tc.public)
			dir := t.TempDir()
			if tc.stored != "" {
				mustWrite(t, CAPath(dir), []byte(strings.TrimPrefix(tc.stored, "-")))
			}
			RemoveStaleTemps(dir)
			if b, _ := os.ReadFile(path); string(b) != tc.public {
				t.Fatalf("repo CA copy = %q, want %q", b, tc.public)
			}
		})
	}
}

// Without the copy (no apt pin, dnf) Store creates none.
func TestStoreLeavesAMissingRepoCACopyAbsent(t *testing.T) {
	path := useRepoCACopy(t, "linux", "")
	key, _ := GenerateKey()
	if err := Store(filepath.Join(t.TempDir(), "identity"), key, issuedFor(t, key)); err != nil {
		t.Fatalf("Store: %v", err)
	}
	if _, err := os.Lstat(path); !os.IsNotExist(err) {
		t.Fatalf("Store created the repo CA copy (stat err = %v)", err)
	}
}

// A copy that cannot be refreshed costs the renewal nothing: the identity is stored.
func TestStoreSucceedsWhenTheRepoCACopyCannotBeWritten(t *testing.T) {
	path := useRepoCACopy(t, "linux", "old-chain")
	created := failWriteOf(t, filepath.Base(path))
	dir := filepath.Join(t.TempDir(), "identity")
	key, _ := GenerateKey()
	resp := issuedFor(t, key)
	if err := Store(dir, key, resp); err != nil {
		t.Fatalf("Store must not fail on the repo CA copy: %v", err)
	}
	if b, _ := os.ReadFile(CAPath(dir)); string(b) != resp.Chain {
		t.Fatalf("ca.crt = %q, want the new chain", b)
	}
	if b, _ := os.ReadFile(path); string(b) != "old-chain" {
		t.Fatalf("repo CA copy = %q, want it untouched after the failed write", b)
	}
	if len(*created) != 5 {
		t.Fatalf("want the three identity temps, the commit marker's and the copy's, created: %v", *created)
	}
	if _, err := os.Stat((*created)[4]); !os.IsNotExist(err) {
		t.Fatalf("the failed copy's temp must be removed, stat err = %v", err)
	}
}

// TestStoreStagesBeforeCommit reproduces the F5 lockout window: a renewal mints a
// NEW key, so a crash between writing the key and the cert must NOT leave a new
// key paired with the old cert (the mismatch breaks mTLS → silent lockout, ADR
// 0001 §3.3). The staged write keeps the live identity untouched until the
// atomic commit, so an interrupted renew leaves the consistent old pair.
func TestStoreStagesBeforeCommit(t *testing.T) {
	dir := filepath.Join(t.TempDir(), "identity")

	keyA, _ := GenerateKey()
	respA := issuedFor(t, keyA)
	if err := Store(dir, keyA, respA); err != nil {
		t.Fatalf("Store A: %v", err)
	}
	keyABytes, _ := os.ReadFile(KeyPath(dir))

	// Stage a renewal (new key + new cert) but do NOT commit — this is the
	// power-loss-before-rename window.
	keyB, _ := GenerateKey()
	respB := issuedFor(t, keyB)
	commit, err := stageIdentity(dir, keyB, respB)
	if err != nil {
		t.Fatalf("stageIdentity B: %v", err)
	}

	// Before the commit the live identity must still be the consistent A pair.
	if b, _ := os.ReadFile(CertPath(dir)); string(b) != respA.Fullchain {
		t.Fatalf("vor commit: agent.crt = %q, erwartet fullA", string(b))
	}
	if b, _ := os.ReadFile(KeyPath(dir)); string(b) != string(keyABytes) {
		t.Fatal("vor commit: agent.key wurde bereits veraendert (Mismatch-Fenster!)")
	}
	wantLoadable(t, dir)

	// The commit swaps atomically to B.
	if err := commit(); err != nil {
		t.Fatalf("commit B: %v", err)
	}
	if b, _ := os.ReadFile(CertPath(dir)); string(b) != respB.Fullchain {
		t.Fatalf("nach commit: agent.crt = %q, erwartet fullB", string(b))
	}
	if b, _ := os.ReadFile(CAPath(dir)); string(b) != respB.Chain {
		t.Fatalf("nach commit: ca.crt = %q, erwartet chainB", string(b))
	}
	wantLoadable(t, dir)

	// No staging leftovers in the identity dir.
	entries, _ := os.ReadDir(dir)
	for _, e := range entries {
		if strings.HasSuffix(e.Name(), tmpSuffix) {
			t.Fatalf("Staging-Datei nicht aufgeraeumt: %s", e.Name())
		}
	}
}

// failWriteOf makes the staged write of the identity file name fail after its temp file
// was created: createTemp hands that file out opened read-only. It returns the paths of
// all temp files created meanwhile.
func failWriteOf(t *testing.T, name string) *[]string {
	t.Helper()
	orig := createTemp
	var created []string
	createTemp = func(dir, pattern string) (*os.File, error) {
		f, err := orig(dir, pattern)
		if err != nil {
			return nil, err
		}
		created = append(created, f.Name())
		if !strings.HasPrefix(pattern, name+".") {
			return f, nil
		}
		if err := f.Close(); err != nil {
			return nil, err
		}
		return os.Open(f.Name())
	}
	t.Cleanup(func() { createTemp = orig })
	return &created
}

// TestStageIdentityCleansUpStagedTempsOnWriteError pins the best-effort cleanup in stageIdentity:
// if a later staging write fails, the temps already written must be removed so no .tmp corpses linger
// to confuse the next renewal (6.98).
func TestStageIdentityCleansUpStagedTempsOnWriteError(t *testing.T) {
	dir := filepath.Join(t.TempDir(), "identity")
	if err := os.MkdirAll(dir, 0o755); err != nil {
		t.Fatal(err)
	}

	key, _ := GenerateKey()
	resp := issuedFor(t, key)

	// Fail the SECOND staging write (agent.crt). The first write (agent.key) succeeds and must then
	// be cleaned up.
	created := failWriteOf(t, CertFileName)

	if _, err := stageIdentity(dir, key, resp); err == nil {
		t.Fatal("erwartet Schreibfehler, wenn agent.crt nicht geschrieben werden kann")
	}

	// The already-written key temp must be gone — no .tmp leftovers after the aborted staging,
	// and neither the cert temp whose write failed.
	if len(*created) != 2 {
		t.Fatalf("erwartet die Temp-Dateien für agent.key und agent.crt, angelegt: %v", *created)
	}
	for _, p := range *created {
		if _, statErr := os.Stat(p); !os.IsNotExist(statErr) {
			t.Errorf("%s muss nach dem Schreibfehler aufgeraeumt sein, stat err = %v", filepath.Base(p), statErr)
		}
	}
}

// R-0224: re-provisioning names the leaf it replaces, so the issuer revokes its line.

func TestLeafFingerprintIsTheSHA256OfTheStoredLeaf(t *testing.T) {
	dir := t.TempDir()
	if got := LeafFingerprint(dir); got != "" {
		t.Fatalf("ohne Identität erwartet leer, bekam %q", got)
	}
	now := time.Now()
	leaf, key := selfSigned(t, "srv-1", now.Add(-time.Hour), now.Add(time.Hour))
	other, _ := selfSigned(t, "intermediate", now.Add(-time.Hour), now.Add(time.Hour))
	mustWrite(t, CertPath(dir), append(append([]byte{}, leaf...), other...)) // fullchain
	mustWrite(t, KeyPath(dir), key)

	block, _ := pem.Decode(leaf)
	sum := sha256.Sum256(block.Bytes)
	if got, want := LeafFingerprint(dir), hex.EncodeToString(sum[:]); got != want {
		t.Fatalf("Fingerprint = %q, erwartet %q (das erste Zertifikat der Fullchain)", got, want)
	}
}

func TestRequestNamesReplacesOnlyWhenSet(t *testing.T) {
	first, _ := json.Marshal(Request{Token: "t", CSR: "c"})
	if strings.Contains(string(first), "replaces") {
		t.Fatalf("Erst-Provisionierung trägt replaces: %s", first)
	}
	again, _ := json.Marshal(Request{Token: "t", CSR: "c", Replaces: "ab12"})
	if !strings.Contains(string(again), `"replaces":"ab12"`) {
		t.Fatalf("replaces fehlt: %s", again)
	}
}

func TestReprovisionHintNamesTheProvisionCommand(t *testing.T) {
	// R-0280: the agent has no "enroll" subcommand; a new identity comes from provision.
	for _, part := range []string{"adminhelper-agent provision", "--url", "--token", "--server-id"} {
		if !strings.Contains(reprovisionHint, part) {
			t.Fatalf("Hinweis ohne %q: %q", part, reprovisionHint)
		}
	}
	if strings.Contains(reprovisionHint, "enroll") {
		t.Fatalf("Hinweis nennt den falschen Befehl: %q", reprovisionHint)
	}
}

// R-0293: the check before an enrollment request does the staged writes of Store and
// leaves nothing behind.

func TestCheckStorableLeavesNothingBehind(t *testing.T) {
	dir := filepath.Join(t.TempDir(), "identity") // not there yet, as on a first provisioning
	if err := CheckStorable(dir); err != nil {
		t.Fatalf("CheckStorable: %v", err)
	}
	entries, err := os.ReadDir(dir)
	if err != nil {
		t.Fatal(err)
	}
	if len(entries) != 0 {
		t.Fatalf("Reste der Prüfung: %v", entries)
	}
}

func TestCheckStorableReportsAStagedFileThatCannotBeWritten(t *testing.T) {
	dir := t.TempDir()
	// A file the check did not write, as a renewal stages it.
	foreign := filepath.Join(dir, CertFileName+".1"+tmpSuffix)
	mustWrite(t, foreign, []byte("staged"))
	created := failWriteOf(t, CertFileName)
	if err := CheckStorable(dir); err == nil {
		t.Fatal("erwartet Fehler, wenn agent.crt nicht geschrieben werden kann")
	}
	if len(*created) != 2 {
		t.Fatalf("erwartet die Proben für agent.key und agent.crt, angelegt: %v", *created)
	}
	for _, p := range *created {
		if _, err := os.Stat(p); !os.IsNotExist(err) {
			t.Errorf("die Probe %s blieb liegen, stat err = %v", filepath.Base(p), err)
		}
	}
	// What the check did not write is not the check's to remove.
	if b, err := os.ReadFile(foreign); err != nil || string(b) != "staged" {
		t.Errorf("die fremde Datei ist weg oder verändert: %q, %v", b, err)
	}
}

// R-0308: a provisioning's check and the service's renewal write files of their own, so
// a check between the staging and the commit of a renewal leaves the renewal intact.

func TestCheckStorableDuringAStagedRenewKeepsTheRenewal(t *testing.T) {
	dir := filepath.Join(t.TempDir(), "identity")
	if err := os.MkdirAll(dir, 0o700); err != nil {
		t.Fatal(err)
	}
	now := time.Now()
	leaf, _ := selfSigned(t, "srv-1", now.Add(-time.Hour), now.Add(time.Hour))
	chain, _ := selfSigned(t, "intermediate", now.Add(-time.Hour), now.Add(time.Hour))
	fullchain := append(append([]byte{}, leaf...), chain...)
	key, _ := GenerateKey()
	keyPEM, err := encodeKeyPEM(key)
	if err != nil {
		t.Fatal(err)
	}

	// The service stages a renewal, a provisioning checks the directory, the renewal commits.
	commit, err := stageIdentity(dir, key, &IssueResponse{Cert: string(leaf), Fullchain: string(fullchain), Chain: string(chain)})
	if err != nil {
		t.Fatalf("stageIdentity: %v", err)
	}
	if err := CheckStorable(dir); err != nil {
		t.Fatalf("CheckStorable: %v", err)
	}
	if err := commit(); err != nil {
		t.Fatalf("commit: %v", err)
	}

	head := func(b []byte) []byte { return b[:min(len(b), 24)] }
	for _, f := range []struct {
		path string
		want []byte
	}{{KeyPath(dir), keyPEM}, {CertPath(dir), fullchain}, {CAPath(dir), chain}} {
		got, err := os.ReadFile(f.path)
		if err != nil {
			t.Errorf("%s: %v", filepath.Base(f.path), err)
			continue
		}
		if !bytes.Equal(got, f.want) {
			t.Errorf("%s: erwartet die Erneuerung %q, beobachtet %q", filepath.Base(f.path), head(f.want), head(got))
		}
	}
	entries, err := os.ReadDir(dir)
	if err != nil {
		t.Fatal(err)
	}
	if len(entries) != 3 {
		t.Errorf("erwartet nur agent.key, agent.crt und ca.crt, im Verzeichnis: %v", entries)
	}
}

// R-0312: reading the CN of the stored leaf and dropping an identity.

func TestLeafCommonNameIsTheCNOfTheFirstCertificate(t *testing.T) {
	dir := t.TempDir()
	if got := LeafCommonName(dir); got != "" {
		t.Fatalf("ohne Identität erwartet leer, bekam %q", got)
	}
	now := time.Now()
	leaf, key := selfSigned(t, "srv-9", now.Add(-time.Hour), now.Add(time.Hour))
	other, _ := selfSigned(t, "intermediate", now.Add(-time.Hour), now.Add(time.Hour))
	mustWrite(t, CertPath(dir), append(append([]byte{}, leaf...), other...)) // fullchain
	mustWrite(t, KeyPath(dir), key)
	if got := LeafCommonName(dir); got != "srv-9" {
		t.Fatalf("CN = %q, erwartet srv-9 (das erste Zertifikat der Fullchain)", got)
	}
}

func TestRemoveIdentityRemovesKeyCertAndCA(t *testing.T) {
	dir := t.TempDir()
	for _, p := range []string{KeyPath(dir), CertPath(dir), CAPath(dir)} {
		mustWrite(t, p, []byte("x"))
	}
	if err := RemoveIdentity(dir); err != nil {
		t.Fatalf("RemoveIdentity: %v", err)
	}
	for _, p := range []string{KeyPath(dir), CertPath(dir), CAPath(dir)} {
		if _, err := os.Stat(p); !os.IsNotExist(err) {
			t.Errorf("%s ist noch da: %v", p, err)
		}
	}
	if err := RemoveIdentity(dir); err != nil {
		t.Fatalf("ein zweites RemoveIdentity ohne Dateien: %v", err)
	}
}

// R-0385: an interrupted Store or CheckStorable leaves its staged copies behind; the
// next run under the identity lock removes exactly those.
func TestStaleTempsAreRemoved(t *testing.T) {
	dir := t.TempDir()
	stale := []string{"agent.key.123.tmp", "agent.crt.9.tmp", "ca.crt.4294967295.tmp"}
	kept := []string{
		"agent.key", "agent.crt", "ca.crt", "agent.lock",
		"agent.key.abc.tmp", "agent.key..tmp", "agent.key.12a.tmp", "agent.key.123.tmp.bak",
		"other.123.tmp", "ca.123.tmp", "xagent.key.123.tmp",
	}
	for _, n := range append(append([]string{}, stale...), kept...) {
		mustWrite(t, filepath.Join(dir, n), []byte("x"))
	}
	// A directory of a staged name is no staged file.
	if err := os.Mkdir(filepath.Join(dir, "agent.crt.5.tmp"), 0700); err != nil {
		t.Fatal(err)
	}
	kept = append(kept, "agent.crt.5.tmp")

	RemoveStaleTemps(dir)

	for _, n := range stale {
		if _, err := os.Lstat(filepath.Join(dir, n)); !os.IsNotExist(err) {
			t.Errorf("%s is still there (err %v)", n, err)
		}
	}
	for _, n := range kept {
		if _, err := os.Lstat(filepath.Join(dir, n)); err != nil {
			t.Errorf("%s is gone: %v", n, err)
		}
	}
}

// The names RemoveStaleTemps removes are the ones writeTemp gives.
func TestStaleTempsMatchWhatWriteTempNames(t *testing.T) {
	dir := t.TempDir()
	for _, name := range []string{KeyFileName, CertFileName, CAFileName} {
		p, err := writeTemp(dir, name, []byte("x"), 0600)
		if err != nil {
			t.Fatal(err)
		}
		if !isStagedName(filepath.Base(p)) {
			t.Errorf("writeTemp named %s, which RemoveStaleTemps would keep", filepath.Base(p))
		}
	}
	RemoveStaleTemps(dir)
	if entries, _ := os.ReadDir(dir); len(entries) != 0 {
		t.Errorf("left %d file(s) of writeTemp", len(entries))
	}
}

// A 200 answer of the issuer that is no usable identity must leave the stored one as it
// was: Store replacing it would lock the agent out until it is re-provisioned (R-1960).
func TestStoreRefusesAnIssuerAnswerThatIsNoUsableIdentity(t *testing.T) {
	key, _ := GenerateKey()
	good := issuedFor(t, key)
	otherKey, _ := GenerateKey()
	cases := []struct {
		name string
		resp func() *IssueResponse
	}{
		{"fullchain is no PEM", func() *IssueResponse { r := *good; r.Fullchain = "leaf"; return &r }},
		{"chain is no PEM", func() *IssueResponse { r := *good; r.Chain = "ca"; return &r }},
		{"chain carries a key block", func() *IssueResponse {
			r := *good
			keyPEM, _ := encodeKeyPEM(key)
			r.Chain = good.Chain + string(keyPEM)
			return &r
		}},
		{"leaf for another key", func() *IssueResponse { return issuedFor(t, otherKey) }},
		{"leaf not signed by chain", func() *IssueResponse {
			r := *good
			r.Chain = issuedFor(t, key).Chain // a second, unrelated PKI
			return &r
		}},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			dir := filepath.Join(t.TempDir(), "identity")
			oldKey, _ := GenerateKey()
			if err := Store(dir, oldKey, issuedFor(t, oldKey)); err != nil {
				t.Fatalf("Store old identity: %v", err)
			}
			before := map[string][]byte{}
			for _, p := range []string{KeyPath(dir), CertPath(dir), CAPath(dir)} {
				before[p], _ = os.ReadFile(p)
			}
			if err := Store(dir, key, tc.resp()); err == nil {
				t.Fatal("Store accepted an answer that is no usable identity")
			}
			for p, want := range before {
				if got, _ := os.ReadFile(p); !bytes.Equal(got, want) {
					t.Fatalf("%s changed although Store refused", filepath.Base(p))
				}
			}
			entries, _ := os.ReadDir(dir)
			if len(entries) != 3 {
				t.Fatalf("Store left %d files behind, want the 3 of the old identity", len(entries))
			}
			wantLoadable(t, dir)
		})
	}
	// The same check passes the issuer's real answer, so the refusals above are its doing.
	if err := Store(filepath.Join(t.TempDir(), "identity"), key, good); err != nil {
		t.Fatalf("Store refused the real answer: %v", err)
	}
}

// breakCommitAt makes the n-th rename of a commit fail without renaming, the state a
// process killed before it leaves behind.
func breakCommitAt(t *testing.T, n int) {
	t.Helper()
	calls := 0
	rename = func(from, to string) error {
		calls++
		if calls >= n {
			return os.ErrDeadlineExceeded
		}
		return os.Rename(from, to)
	}
	t.Cleanup(func() { rename = os.Rename })
}

// A commit broken off between its renames leaves the new key beside the old cert; the
// next RemoveStaleTemps finishes it instead of deleting the staged files it needs (R-2149).
func TestRemoveStaleTempsFinishesABrokenOffCommit(t *testing.T) {
	for _, after := range []int{1, 2} {
		t.Run(fmt.Sprintf("after rename %d", after), func(t *testing.T) {
			dir := filepath.Join(t.TempDir(), "identity")
			oldKey, _ := GenerateKey()
			if err := Store(dir, oldKey, issuedFor(t, oldKey)); err != nil {
				t.Fatal(err)
			}
			newKey, _ := GenerateKey()
			breakCommitAt(t, after+1)
			if err := Store(dir, newKey, issuedFor(t, newKey)); err == nil {
				t.Fatal("the broken commit reported success")
			}
			rename = os.Rename

			RemoveStaleTemps(dir)

			wantLoadable(t, dir)
			wantKey, _ := encodeKeyPEM(newKey)
			if got, _ := os.ReadFile(KeyPath(dir)); !bytes.Equal(got, wantKey) {
				t.Fatal("the commit was not finished: the key is not the new one")
			}
			entries, _ := os.ReadDir(dir)
			if len(entries) != 3 {
				var names []string
				for _, e := range entries {
					names = append(names, e.Name())
				}
				t.Fatalf("left in dir: %v, want only the 3 identity files", names)
			}
		})
	}
}

// Staged files without a marker were never being committed: they are removed as before,
// and so are those of a marker that names anything but the commit's own files.
func TestRemoveStaleTempsDropsTempsOfADamagedMarker(t *testing.T) {
	dir := t.TempDir()
	mustWrite(t, filepath.Join(dir, "agent.key"), []byte("old"))
	mustWrite(t, filepath.Join(dir, "agent.key.1.tmp"), []byte("new"))
	mustWrite(t, filepath.Join(dir, "identity.commit.7.tmp"), []byte("x"))
	mustWrite(t, filepath.Join(dir, commitMarker), []byte("agent.key.1.tmp ../agent.key\n"))

	RemoveStaleTemps(dir)

	if got, _ := os.ReadFile(filepath.Join(dir, "agent.key")); string(got) != "old" {
		t.Fatalf("agent.key = %q, want the old one kept", got)
	}
	for _, n := range []string{"agent.key.1.tmp", "identity.commit.7.tmp", commitMarker} {
		if _, err := os.Lstat(filepath.Join(dir, n)); !os.IsNotExist(err) {
			t.Errorf("%s is still there (err %v)", n, err)
		}
	}
}

// The roll-forward keeps the commit's order: once a rename fails, it and every later
// staged file wait for the next run, so no new cert lands beside the old key (R-2149).
func TestRemoveStaleTempsKeepsTheRestAfterAFailedRename(t *testing.T) {
	for _, failAt := range []int{1, 2} {
		t.Run(fmt.Sprintf("rename %d fails", failAt), func(t *testing.T) {
			dir := filepath.Join(t.TempDir(), "identity")
			oldKey, _ := GenerateKey()
			if err := Store(dir, oldKey, issuedFor(t, oldKey)); err != nil {
				t.Fatal(err)
			}
			newKey, _ := GenerateKey()
			breakCommitAt(t, 1)
			if err := Store(dir, newKey, issuedFor(t, newKey)); err == nil {
				t.Fatal("the broken commit reported success")
			}

			// Only this one rename fails: had the roll-forward gone on, the later ones would land.
			calls := 0
			rename = func(from, to string) error {
				if calls++; calls == failAt {
					return os.ErrDeadlineExceeded
				}
				return os.Rename(from, to)
			}
			RemoveStaleTemps(dir)
			staged, _ := filepath.Glob(filepath.Join(dir, "*.tmp"))
			if len(staged) != 4-failAt {
				t.Fatalf("staged files left: %v, want %d", staged, 4-failAt)
			}
			if _, err := os.Lstat(filepath.Join(dir, commitMarker)); err != nil {
				t.Fatalf("the marker must stay for the next run: %v", err)
			}
			if failAt == 1 {
				wantLoadable(t, dir)
			}

			rename = os.Rename
			RemoveStaleTemps(dir)
			wantLoadable(t, dir)
			wantKey, _ := encodeKeyPEM(newKey)
			if got, _ := os.ReadFile(KeyPath(dir)); !bytes.Equal(got, wantKey) {
				t.Fatal("the next run did not finish the commit")
			}
		})
	}
}
