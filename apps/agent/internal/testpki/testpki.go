// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

// Package testpki issues real certificate chains for tests: a root, an intermediate and
// leaves for a given public key, as the issuer's /enroll and /renew answer them. It
// imports no agent package, so internal tests of any of them can use it.
package testpki

import (
	"crypto/ecdsa"
	"crypto/elliptic"
	"crypto/rand"
	"crypto/x509"
	"crypto/x509/pkix"
	"encoding/pem"
	"math/big"
	"net"
	"sync/atomic"
	"testing"
	"time"
)

// Issued has the three PEM texts of an issuer answer; its fields match enroll.IssueResponse,
// so `enroll.IssueResponse(issued)` converts it.
type Issued struct {
	Cert      string // the leaf alone
	Fullchain string // leaf + intermediate
	Chain     string // intermediate + root
}

// PKI is a root and an intermediate under it.
type PKI struct {
	root, inter       *x509.Certificate
	rootDER, interDER []byte
	interKey          *ecdsa.PrivateKey
	serial            atomic.Int64
}

func newKey(t testing.TB) *ecdsa.PrivateKey {
	t.Helper()
	k, err := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
	if err != nil {
		t.Fatal(err)
	}
	return k
}

func create(t testing.TB, tmpl, parent *x509.Certificate, pub *ecdsa.PublicKey, signer *ecdsa.PrivateKey) (*x509.Certificate, []byte) {
	t.Helper()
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

// New builds a fresh root and intermediate.
func New(t testing.TB) *PKI {
	t.Helper()
	return NewWithIntermediate(t, "Test Intermediate")
}

// NewWithIntermediate is New with an intermediate of the given common name: the agent tells the
// gateway's issuer by it.
func NewWithIntermediate(t testing.TB, interCN string) *PKI {
	t.Helper()
	p := &PKI{}
	ca := func(serial int64, cn string) *x509.Certificate {
		return &x509.Certificate{
			SerialNumber:          big.NewInt(serial),
			Subject:               pkix.Name{CommonName: cn},
			NotBefore:             time.Now().Add(-time.Hour),
			NotAfter:              time.Now().Add(24 * time.Hour),
			IsCA:                  true,
			KeyUsage:              x509.KeyUsageCertSign,
			BasicConstraintsValid: true,
		}
	}
	rootKey := newKey(t)
	rootTmpl := ca(1, "Test Root CA")
	p.root, p.rootDER = create(t, rootTmpl, rootTmpl, &rootKey.PublicKey, rootKey)
	p.interKey = newKey(t)
	p.inter, p.interDER = create(t, ca(2, interCN), p.root, &p.interKey.PublicKey, rootKey)
	p.serial.Store(100)
	return p
}

func block(der []byte) string {
	return string(pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: der}))
}

// RootPEM is the root alone, as a CA bundle carries it.
func (p *PKI) RootPEM() []byte {
	return []byte(block(p.rootDER))
}

// CADER is the DER of the root and of the intermediate.
func (p *PKI) CADER() (root, inter []byte) {
	return p.rootDER, p.interDER
}

// Issue signs a leaf with the CN and the public key, valid for an hour.
func (p *PKI) Issue(t testing.TB, cn string, pub *ecdsa.PublicKey) Issued {
	t.Helper()
	_, leafDER := create(t, &x509.Certificate{
		SerialNumber: big.NewInt(p.serial.Add(1)),
		Subject:      pkix.Name{CommonName: cn},
		NotBefore:    time.Now().Add(-time.Minute),
		NotAfter:     time.Now().Add(time.Hour),
		KeyUsage:     x509.KeyUsageDigitalSignature,
		ExtKeyUsage:  []x509.ExtKeyUsage{x509.ExtKeyUsageClientAuth},
	}, p.inter, pub, p.interKey)
	leaf := block(leafDER)
	chain := block(p.interDER) + block(p.rootDER)
	return Issued{Cert: leaf, Fullchain: leaf + block(p.interDER), Chain: chain}
}

// IssueServer signs a TLS server leaf for the public key, valid for an hour and for the IPs, as the
// gateway's certificate is.
func (p *PKI) IssueServer(t testing.TB, pub *ecdsa.PublicKey, ips ...net.IP) Issued {
	t.Helper()
	_, leafDER := create(t, &x509.Certificate{
		SerialNumber: big.NewInt(p.serial.Add(1)),
		Subject:      pkix.Name{CommonName: "gateway"},
		NotBefore:    time.Now().Add(-time.Minute),
		NotAfter:     time.Now().Add(time.Hour),
		KeyUsage:     x509.KeyUsageDigitalSignature,
		ExtKeyUsage:  []x509.ExtKeyUsage{x509.ExtKeyUsageServerAuth},
		IPAddresses:  ips,
	}, p.inter, pub, p.interKey)
	leaf := block(leafDER)
	return Issued{Cert: leaf, Fullchain: leaf + block(p.interDER), Chain: block(p.interDER) + block(p.rootDER)}
}

// IssueCSR signs a leaf for the key of a PEM CSR, as the issuer does.
func (p *PKI) IssueCSR(t testing.TB, csrPEM string) Issued {
	t.Helper()
	b, _ := pem.Decode([]byte(csrPEM))
	if b == nil {
		t.Fatal("testpki: the CSR is not PEM")
	}
	csr, err := x509.ParseCertificateRequest(b.Bytes)
	if err != nil {
		t.Fatal(err)
	}
	pub, ok := csr.PublicKey.(*ecdsa.PublicKey)
	if !ok {
		t.Fatal("testpki: the CSR key is not ECDSA")
	}
	return p.Issue(t, csr.Subject.CommonName, pub)
}
