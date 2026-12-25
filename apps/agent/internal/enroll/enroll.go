// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// Package enroll implements the agent side of the PKI enrollment (ADR 0001 §3.3).
//
// On provisioning the agent generates an ECDSA key on-device (the private key
// never leaves the host), builds a CSR, and redeems the one-time enrollment
// token at the gateway's certless enroll plane. The ca-issuer signs a tunnel-
// scoped client leaf; the agent persists key (0600) + cert + the pinned trust
// bundle (intermediate + root) and from then on presents the client cert on all
// server pushes. Renewal (without a token) is in renew.go.
package enroll

import (
	"bytes"
	"context"
	"crypto/ecdsa"
	"crypto/elliptic"
	"crypto/rand"
	"crypto/sha256"
	"crypto/x509"
	"crypto/x509/pkix"
	"encoding/hex"
	"encoding/json"
	"encoding/pem"
	"fmt"
	"net/http"
	"os"
	"path/filepath"
	"runtime"
	"strings"

	"adminhelper-agent/internal/config"
	"adminhelper-agent/internal/httpclient"
	"adminhelper-agent/internal/securefs"
)

// File layout inside the agent identity directory.
const (
	KeyFileName  = "agent.key" // EC private key, 0600 (never leaves the host)
	CertFileName = "agent.crt" // fullchain leaf + intermediate (presented)
	CAFileName   = "ca.crt"    // pinned trust bundle intermediate + root
)

// KeyPath, CertPath and CAPath resolve the identity files inside dir.
func KeyPath(dir string) string  { return filepath.Join(dir, KeyFileName) }
func CertPath(dir string) string { return filepath.Join(dir, CertFileName) }
func CAPath(dir string) string   { return filepath.Join(dir, CAFileName) }

// Request is the body the ca-issuer /enroll expects (token + PEM CSR).
type Request struct {
	Token string `json:"token"`
	CSR   string `json:"csr"`
	// Replaces names the certificate this agent held before (R-0224): the issuer
	// revokes its device line. Empty on a first provisioning.
	Replaces string `json:"replaces,omitempty"`
}

// IssueResponse is what /enroll and /renew return.
//
//	cert      the leaf alone
//	fullchain leaf + signing intermediate (what we present to the gateway)
//	chain     intermediate + root (what we pin and verify the gateway against)
type IssueResponse struct {
	Cert      string `json:"cert"`
	Fullchain string `json:"fullchain"`
	Chain     string `json:"chain"`
}

// GenerateKey returns a fresh ECDSA P-256 key (D10: fits the Windows keyring
// limit, modern, ideal for short-lived certs).
func GenerateKey() (*ecdsa.PrivateKey, error) {
	return ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
}

// BuildCSR builds a PEM CSR for the given CN. The issuer dictates the real
// identity (CN + scope) from the server-minted grant, so the CSR subject is only
// cosmetic — a client cannot widen its identity through the CSR.
func BuildCSR(key *ecdsa.PrivateKey, cn string) ([]byte, error) {
	der, err := x509.CreateCertificateRequest(
		rand.Reader, &x509.CertificateRequest{Subject: pkix.Name{CommonName: cn}}, key,
	)
	if err != nil {
		return nil, fmt.Errorf("CSR erstellen: %w", err)
	}
	return pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE REQUEST", Bytes: der}), nil
}

// encodeKeyPEM serializes an EC key to PKCS#8 PEM.
func encodeKeyPEM(key *ecdsa.PrivateKey) ([]byte, error) {
	der, err := x509.MarshalPKCS8PrivateKey(key)
	if err != nil {
		return nil, fmt.Errorf("Key serialisieren: %w", err)
	}
	return pem.EncodeToMemory(&pem.Block{Type: "PRIVATE KEY", Bytes: der}), nil
}

// Submit POSTs a JSON body (a Request, or a {csr} renewal) to the issuer
// endpoint via the given client and decodes the issued materials. The client
// carries the TLS trust: a TOFU-pinned gateway cert on enroll, the persisted
// pinned CA on renew. The request ends with ctx or at the client's timeout,
// whichever comes first.
func Submit(ctx context.Context, client *http.Client, endpoint string, body any) (*IssueResponse, error) {
	payload, err := json.Marshal(body)
	if err != nil {
		return nil, err
	}
	req, err := http.NewRequestWithContext(ctx, "POST", endpoint, bytes.NewReader(payload))
	if err != nil {
		return nil, err
	}
	req.Header.Set("Content-Type", "application/json")

	data, err := httpclient.Do(client, req)
	if err != nil {
		return nil, fmt.Errorf("Issuer-Aufruf: %w", err)
	}

	var out IssueResponse
	if err := json.Unmarshal(data, &out); err != nil {
		return nil, fmt.Errorf("Issuer-Antwort parsen: %w", err)
	}
	if out.Fullchain == "" || out.Chain == "" {
		return nil, fmt.Errorf("unvollstaendige Issuer-Antwort (fullchain/chain fehlt)")
	}
	return &out, nil
}

// tmpSuffix marks the staging copies written before the atomic rename.
const tmpSuffix = ".tmp"

// createTemp is os.CreateTemp; tests swap it to make a staged write fail.
var createTemp = os.CreateTemp

// Store persists the issued identity under dir: key 0600, cert (the fullchain we
// present) and the pinned trust bundle. Renewal mints a NEW key, so the write
// must be crash-atomic: writing the key in place and then the cert would, if
// interrupted in between, leave a new key paired with the OLD cert — a mismatch
// that breaks every subsequent mTLS handshake and locks the agent out until it
// is re-provisioned (ADR 0001 §3.3). Instead the new material is fully staged to
// temp files and then renamed into place, so an interrupted renew leaves the
// previous consistent pair untouched.
//
// The caller holds LockIdentity(dir) from its first read of the identity to this
// commit (R-0384): the renames run one after another, and two Stores that
// interleave leave the key of one with the cert of the other. Store does not lock
// itself, because a second lock in the same process would wait for the caller's.
func Store(dir string, key *ecdsa.PrivateKey, resp *IssueResponse) error {
	if err := checkIssued(key, resp); err != nil {
		return err
	}
	// 0700 on Linux, a protected ACL on Windows, after the data root above it.
	if err := config.EnsureDataDir(dir); err != nil {
		return fmt.Errorf("Identity-Verzeichnis anlegen: %w", err)
	}
	commit, err := stageIdentity(dir, key, resp)
	if err != nil {
		return err
	}
	if err := commit(); err != nil {
		return err
	}
	refreshRepoCA([]byte(resp.Chain))
	return nil
}

// checkIssued refuses an issuer answer that would leave the agent without a working
// identity once Store has replaced the old one (R-1960): fullchain and chain must be PEM
// certificates, the leaf must carry key's public key and verify against chain.
func checkIssued(key *ecdsa.PrivateKey, resp *IssueResponse) error {
	fullchain, err := parseCerts(resp.Fullchain)
	if err != nil {
		return fmt.Errorf("issuer answer: fullchain: %w", err)
	}
	chain, err := parseCerts(resp.Chain)
	if err != nil {
		return fmt.Errorf("issuer answer: chain: %w", err)
	}
	leaf := fullchain[0]
	if !key.PublicKey.Equal(leaf.PublicKey) {
		return fmt.Errorf("issuer answer: the certificate is not for this agent's key")
	}
	opts := x509.VerifyOptions{
		Roots:         x509.NewCertPool(),
		Intermediates: x509.NewCertPool(),
		KeyUsages:     []x509.ExtKeyUsage{x509.ExtKeyUsageAny},
		// The leaf's own start: the issuer clamps the leaf into the intermediate's validity,
		// and the agent's clock may lag the issuer's. Expiry is renew's business, not this check's.
		CurrentTime: leaf.NotBefore,
	}
	for _, c := range chain {
		opts.Roots.AddCert(c)
	}
	for _, c := range fullchain[1:] {
		opts.Intermediates.AddCert(c)
	}
	if _, err := leaf.Verify(opts); err != nil {
		return fmt.Errorf("issuer answer: the certificate does not verify against the chain: %w", err)
	}
	return nil
}

// parseCerts decodes every CERTIFICATE block of a PEM bundle; anything else in it, or no
// certificate at all, is an error.
func parseCerts(bundle string) ([]*x509.Certificate, error) {
	var certs []*x509.Certificate
	rest := []byte(bundle)
	for {
		var block *pem.Block
		block, rest = pem.Decode(rest)
		if block == nil {
			break
		}
		if block.Type != "CERTIFICATE" {
			return nil, fmt.Errorf("unexpected PEM block %q", block.Type)
		}
		c, err := x509.ParseCertificate(block.Bytes)
		if err != nil {
			return nil, err
		}
		certs = append(certs, c)
	}
	if len(certs) == 0 {
		return nil, fmt.Errorf("no PEM certificate")
	}
	return certs, nil
}

// RepoCACopy is the public copy of ca.crt that apt pins the AdminHelper repo to:
// agent-install.sh lays it down with the CAInfo line. apt reads the CA as _apt, which
// cannot enter the 0700 data directory (R-0810).
var RepoCACopy = "/etc/apt/adminhelper-ca.crt"

// repoCAOS is runtime.GOOS; tests set it to run both sides on every platform.
var repoCAOS = runtime.GOOS

// refreshRepoCA replaces the public copy with the stored trust bundle, so that a new
// trust generation does not break the next apt update. Only where the installer laid
// the copy down; a failure only warns, because the identity is already stored.
func refreshRepoCA(chain []byte) {
	// Linux only: on Windows the path resolves to \etc\apt on the system drive, whose
	// root lets any user create folders, and the agent writes there as SYSTEM.
	if repoCAOS != "linux" {
		return
	}
	if _, err := os.Lstat(RepoCACopy); err != nil {
		return
	}
	dir := filepath.Dir(RepoCACopy)
	tmp, err := writeTemp(dir, filepath.Base(RepoCACopy), chain, 0644)
	if err == nil {
		if err = os.Rename(tmp, RepoCACopy); err != nil {
			_ = os.Remove(tmp)
		}
	}
	if err != nil {
		logger.Warnf("refresh the repo CA copy %s for apt: %v", RepoCACopy, err)
	}
}

// repoCAStale reports whether the public copy exists and differs from the stored bundle: a
// commit broken off before the refresh, or a refresh that failed (R-2469).
func repoCAStale(dir string) bool {
	if repoCAOS != "linux" {
		return false
	}
	stored, err := os.ReadFile(CAPath(dir))
	if err != nil || len(stored) == 0 {
		return false
	}
	public, err := os.ReadFile(RepoCACopy)
	return err == nil && !bytes.Equal(public, stored)
}

// storableProbe is what CheckStorable writes per file: more than Store writes (a key
// PEM, a fullchain, a chain, each well under 4 KiB) and one block of the usual 4 KiB,
// because an empty file needs no data block and would pass on a disk without free space.
// Not zeros: a compressing file system stores a block of zeros as a hole.
var storableProbe = bytes.Repeat([]byte("x"), 4096)

// CheckStorable reports whether dir can take a new identity: the staged writes Store
// does, with placeholders of their size, fsynced and removed again. A provisioning runs
// it before the enrollment request, because that request already names the earlier
// certificate as replaced and the issuer revokes its line at once (R-0293). Each probe
// is a file of its own, so a renewal the service stages meanwhile keeps its files
// (R-0308); the check removes exactly its probes.
func CheckStorable(dir string) error {
	if err := config.EnsureDataDir(dir); err != nil {
		return fmt.Errorf("create the identity directory: %w", err)
	}
	var probes []string
	defer func() {
		for _, p := range probes {
			_ = os.Remove(p)
		}
	}()
	for _, name := range []string{KeyFileName, CertFileName, CAFileName} {
		p, err := writeTemp(dir, name, storableProbe, 0600)
		if err != nil {
			return err
		}
		probes = append(probes, p)
	}
	return nil
}

// staged is one identity file: its temp copy, its final path, its mode.
type staged struct {
	tmp   string
	final string
	perm  os.FileMode
}

// commitMarker names the staged files of a commit that has begun renaming them into
// place: a process that dies between the renames leaves a new key beside the old cert,
// and RemoveStaleTemps finishes such a commit instead of deleting what it needs (R-2149).
const commitMarker = "identity.commit"

// rename is os.Rename; tests swap it to break a commit off between its renames.
var rename = os.Rename

// stageIdentity writes the new key/cert/CA to fsynced temp files and returns a
// commit closure that renames them into place. Until commit runs the live identity
// files are untouched. Before the first rename the commit makes a marker durable that
// lists the staged files, and removes it after the last: a commit broken off in between
// is rolled forward by RemoveStaleTemps under the next holder of the lock.
func stageIdentity(dir string, key *ecdsa.PrivateKey, resp *IssueResponse) (func() error, error) {
	keyPEM, err := encodeKeyPEM(key)
	if err != nil {
		return nil, err
	}
	items := []staged{
		{final: KeyPath(dir), perm: 0600},
		{final: CertPath(dir), perm: 0644},
		{final: CAPath(dir), perm: 0644},
	}
	contents := [][]byte{keyPEM, []byte(resp.Fullchain), []byte(resp.Chain)}
	for i := range items {
		tmp, err := writeTemp(dir, filepath.Base(items[i].final), contents[i], items[i].perm)
		// On Windows a new file can belong to the account that writes it (local
		// policy); EnsureSecureDir expects the agent's files to be the Administrators'.
		if err == nil {
			if err = securefs.OwnByAdministrators(tmp); err != nil {
				_ = os.Remove(tmp)
			}
		}
		if err != nil {
			for _, done := range items[:i] { // best-effort cleanup of staged temps
				_ = os.Remove(done.tmp)
			}
			return nil, err
		}
		items[i].tmp = tmp
	}
	return func() error {
		var marker strings.Builder
		for _, it := range items {
			fmt.Fprintf(&marker, "%s %s\n", filepath.Base(it.tmp), filepath.Base(it.final))
		}
		if err := writeMarker(dir, marker.String()); err != nil {
			return err
		}
		// On an error the marker stays: the next RemoveStaleTemps finishes the commit.
		for _, it := range items {
			if err := rename(it.tmp, it.final); err != nil {
				return fmt.Errorf("%s aktivieren: %w", filepath.Base(it.final), err)
			}
		}
		if err := syncDir(dir); err != nil {
			return err
		}
		if err := os.Remove(filepath.Join(dir, commitMarker)); err != nil {
			logger.Warnf("remove the commit marker: %v", err)
		}
		return nil
	}, nil
}

// writeMarker makes the commit marker durable in dir: staged and fsynced like the
// identity files, renamed into place, the directory synced.
func writeMarker(dir, content string) error {
	tmp, err := writeTemp(dir, commitMarker, []byte(content), 0600)
	if err == nil {
		if err = securefs.OwnByAdministrators(tmp); err != nil {
			_ = os.Remove(tmp)
		}
	}
	if err != nil {
		return err
	}
	if err := os.Rename(tmp, filepath.Join(dir, commitMarker)); err != nil {
		_ = os.Remove(tmp)
		return fmt.Errorf("commit marker: %w", err)
	}
	return syncDir(dir)
}

// finishCommit rolls a broken-off commit forward: every staged file the marker lists
// that is still there is renamed into place, then the marker goes. It returns the
// staged names it could not move, which RemoveStaleTemps must keep for the next try; a
// marker it cannot read or trust is removed, and its files are stale temps like others.
func finishCommit(dir string) map[string]bool {
	data, err := os.ReadFile(filepath.Join(dir, commitMarker))
	if err != nil {
		if !os.IsNotExist(err) {
			logger.Warnf("read the commit marker: %v", err)
		}
		return nil
	}
	type move struct{ tmp, final string }
	var moves []move
	for _, line := range strings.Split(strings.TrimSpace(string(data)), "\n") {
		tmp, final, ok := strings.Cut(line, " ")
		// Only names the commit writes: a staged identity file onto its own final name.
		if !ok || !isStagedName(tmp) || !strings.HasPrefix(tmp, final+".") ||
			(final != KeyFileName && final != CertFileName && final != CAFileName) {
			logger.Warnf("the commit marker is damaged; its staged files are removed")
			moves = nil
			break
		}
		moves = append(moves, move{tmp, final})
	}
	// The commit's own order holds here too: after a failed rename the later files stay
	// staged, as a roll-forward that went on would pair a new cert with the old key.
	kept := map[string]bool{}
	for _, m := range moves {
		if len(kept) == 0 {
			err := rename(filepath.Join(dir, m.tmp), filepath.Join(dir, m.final))
			if err == nil || os.IsNotExist(err) {
				continue
			}
			logger.Warnf("finish the identity commit: %s: %v", m.final, err)
		}
		kept[m.tmp] = true
	}
	if len(kept) > 0 {
		return kept
	}
	if err := syncDir(dir); err == nil {
		if err := os.Remove(filepath.Join(dir, commitMarker)); err != nil {
			logger.Warnf("remove the commit marker: %v", err)
		}
	}
	return nil
}

// Provisioned reports whether an enrolled identity (cert + key) exists in dir.
func Provisioned(dir string) bool {
	return fileExists(CertPath(dir)) && fileExists(KeyPath(dir))
}

// LeafFingerprint is the SHA-256 (lowercase hex, over DER) of the leaf stored in
// dir — the first certificate of agent.crt, the fullchain — or "" when there is
// none to read.
func LeafFingerprint(dir string) string {
	if !Provisioned(dir) {
		return ""
	}
	pemBytes, err := os.ReadFile(CertPath(dir))
	if err != nil {
		return ""
	}
	block, _ := pem.Decode(pemBytes)
	if block == nil {
		return ""
	}
	sum := sha256.Sum256(block.Bytes)
	return hex.EncodeToString(sum[:])
}

// LeafCommonName is the CN of the leaf stored in dir — the server ID an agent
// identity was issued for — or "" when there is none to read.
func LeafCommonName(dir string) string {
	if !Provisioned(dir) {
		return ""
	}
	pemBytes, err := os.ReadFile(CertPath(dir))
	if err != nil {
		return ""
	}
	block, _ := pem.Decode(pemBytes)
	if block == nil {
		return ""
	}
	leaf, err := x509.ParseCertificate(block.Bytes)
	if err != nil {
		return ""
	}
	return leaf.Subject.CommonName
}

// RemoveIdentity deletes the identity in dir: key, certificate and CA. A file that is
// not there is fine.
func RemoveIdentity(dir string) error {
	for _, p := range []string{KeyPath(dir), CertPath(dir), CAPath(dir)} {
		if err := os.Remove(p); err != nil && !os.IsNotExist(err) {
			return fmt.Errorf("remove %s: %w", filepath.Base(p), err)
		}
	}
	return nil
}

// RemoveStaleTemps first finishes a commit an interrupted Store left in dir (its marker,
// finishCommit) and brings the repo CA copy to the stored bundle where it differs, then
// removes the staged copies an interrupted Store or CheckStorable left there: regular files
// <agent.key|agent.crt|ca.crt|identity.commit>.<digits>.tmp, the names writeTemp gives
// them. The caller holds LockIdentity(dir): every writer of these files holds it too, so
// none of them is still being written. Best effort: a file it cannot remove stays for the
// next run.
func RemoveStaleTemps(dir string) {
	entries, err := os.ReadDir(dir)
	if err != nil {
		return
	}
	kept := finishCommit(dir)
	if repoCAStale(dir) {
		if chain, err := os.ReadFile(CAPath(dir)); err == nil {
			refreshRepoCA(chain)
		}
	}
	for _, e := range entries {
		if !e.Type().IsRegular() || !isStagedName(e.Name()) || kept[e.Name()] {
			continue
		}
		if err := os.Remove(filepath.Join(dir, e.Name())); err != nil && !os.IsNotExist(err) {
			logger.Warnf("remove the stale staged file %s: %v", e.Name(), err)
		}
	}
}

// isStagedName reports whether name is <identity file>.<digits>.tmp, as os.CreateTemp
// names the pattern writeTemp passes.
func isStagedName(name string) bool {
	for _, base := range []string{KeyFileName, CertFileName, CAFileName, commitMarker} {
		rest, ok := strings.CutPrefix(name, base+".")
		if !ok {
			continue
		}
		digits, ok := strings.CutSuffix(rest, tmpSuffix)
		if ok && digits != "" && strings.Trim(digits, "0123456789") == "" {
			return true
		}
	}
	return false
}

// writeTemp writes data to a new file <name>.*.tmp in dir with the given mode and
// fsyncs it, so the bytes are durable before the rename that activates the staged
// file, and returns its path. Every call gets a file of its own: a provisioning's
// check and the service's renewal never write into each other's files (R-0308). On
// an error the file is removed again.
func writeTemp(dir, name string, data []byte, perm os.FileMode) (string, error) {
	f, err := createTemp(dir, name+".*"+tmpSuffix)
	if err != nil {
		return "", fmt.Errorf("stage %s: %w", name, err)
	}
	_, err = f.Write(data)
	if err == nil {
		err = f.Sync()
	}
	// CreateTemp creates the file 0600; the certificate and the CA are 0644.
	if err == nil {
		err = f.Chmod(perm)
	}
	if cerr := f.Close(); err == nil {
		err = cerr
	}
	if err != nil {
		_ = os.Remove(f.Name())
		return "", fmt.Errorf("stage %s: %w", name, err)
	}
	return f.Name(), nil
}

// syncDir fsyncs a directory so the renames within it are durable.
func syncDir(dir string) error {
	d, err := os.Open(dir)
	if err != nil {
		return err
	}
	defer d.Close()
	if err := d.Sync(); err != nil {
		// Some filesystems reject directory fsync; the renames are still atomic.
		return nil
	}
	return nil
}

func fileExists(path string) bool {
	info, err := os.Stat(path)
	return err == nil && !info.IsDir()
}
