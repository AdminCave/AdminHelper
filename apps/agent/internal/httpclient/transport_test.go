// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

package httpclient

import (
	"crypto/sha256"
	"encoding/pem"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

// Every constructor must build on http.DefaultTransport: a bare Transport has no
// Proxy func, no dial/handshake timeouts and no HTTP/2 attempt (R-0706).
func TestConstructorsCloneTheDefaultTransport(t *testing.T) {
	c := makeThreeTier(t, "AdminHelper Access Intermediate")
	certPath, keyPath, caPath := writeMTLSFiles(t, c, c.rootDER)
	plain, err := New("", false, time.Second)
	if err != nil {
		t.Fatal(err)
	}
	mtls, err := NewMTLS(certPath, keyPath, caPath, time.Second)
	if err != nil {
		t.Fatal(err)
	}
	gw, err := NewGateway(caPath, time.Second)
	if err != nil {
		t.Fatal(err)
	}
	fp := NewCAFingerprint(sha256.Sum256(c.rootDER), "gw.example.test", time.Second)
	for name, client := range map[string]*http.Client{"New": plain, "NewMTLS": mtls, "NewGateway": gw, "NewCAFingerprint": fp} {
		tr, ok := client.Transport.(*http.Transport)
		if !ok {
			t.Fatalf("%s: transport %T", name, client.Transport)
		}
		if tr.Proxy == nil {
			t.Errorf("%s: Proxy is nil, HTTPS_PROXY would be ignored", name)
		}
		if !tr.ForceAttemptHTTP2 {
			t.Errorf("%s: ForceAttemptHTTP2 is off", name)
		}
		if tr.TLSHandshakeTimeout == 0 || tr.IdleConnTimeout == 0 {
			t.Errorf("%s: default timeouts missing", name)
		}
		if tr.TLSClientConfig == nil {
			t.Errorf("%s: TLSClientConfig not set", name)
		}
	}
	// Clone() itself sets HTTP/2 defaults (NextProtos) on DefaultTransport; none of
	// our trust settings may land there.
	if d := http.DefaultTransport.(*http.Transport).TLSClientConfig; d != nil &&
		(d.InsecureSkipVerify || d.RootCAs != nil || d.VerifyPeerCertificate != nil || len(d.Certificates) > 0) {
		t.Error("a constructor changed http.DefaultTransport instead of a clone")
	}
}

// net/http reads the proxy variables once per process, and never proxies a loopback
// target, so the request runs in a child process against example.com (a name the
// httptest certificate carries); the proxy answers its CONNECT by dialling the
// local TLS server. The pinned CA check still happens in the child, end to end.
func TestClientTunnelsThroughHTTPSProxyFromEnvironment(t *testing.T) {
	if os.Getenv("AH_PROXY_CHILD") == "1" {
		client, err := New(os.Getenv("AH_PROXY_CA"), false, 30*time.Second)
		if err != nil {
			t.Fatal(err)
		}
		req, _ := http.NewRequest("GET", os.Getenv("AH_PROXY_TARGET"), nil)
		body, err := Do(client, req)
		if err != nil {
			t.Fatal(err)
		}
		fmt.Printf("BODY=%s\n", body)
		return
	}
	srv := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_, _ = w.Write([]byte("via-proxy"))
	}))
	defer srv.Close()
	caPath := filepath.Join(t.TempDir(), "ca.pem")
	if err := os.WriteFile(caPath, pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: srv.Certificate().Raw}), 0o600); err != nil {
		t.Fatal(err)
	}
	connects := make(chan string, 4)
	proxy := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodConnect {
			http.Error(w, "CONNECT only", http.StatusMethodNotAllowed)
			return
		}
		connects <- r.Host
		upstream, err := net.Dial("tcp", srv.Listener.Addr().String())
		if err != nil {
			http.Error(w, err.Error(), http.StatusBadGateway)
			return
		}
		conn, _, err := w.(http.Hijacker).Hijack()
		if err != nil {
			upstream.Close()
			return
		}
		_, _ = conn.Write([]byte("HTTP/1.1 200 Connection established\r\n\r\n"))
		go func() { _, _ = io.Copy(upstream, conn); upstream.Close() }()
		_, _ = io.Copy(conn, upstream)
		conn.Close()
	}))
	defer proxy.Close()

	_, port, _ := net.SplitHostPort(srv.Listener.Addr().String())
	target := (&url.URL{Scheme: "https", Host: net.JoinHostPort("example.com", port), Path: "/"}).String()
	cmd := exec.Command(os.Args[0], "-test.run=^TestClientTunnelsThroughHTTPSProxyFromEnvironment$", "-test.v")
	for _, kv := range os.Environ() {
		if !strings.HasSuffix(strings.ToUpper(strings.SplitN(kv, "=", 2)[0]), "_PROXY") {
			cmd.Env = append(cmd.Env, kv)
		}
	}
	cmd.Env = append(cmd.Env, "AH_PROXY_CHILD=1", "AH_PROXY_CA="+caPath, "AH_PROXY_TARGET="+target,
		"HTTPS_PROXY="+proxy.URL, "https_proxy="+proxy.URL)
	out, err := cmd.CombinedOutput()
	if err != nil {
		t.Fatalf("child failed: %v\n%s", err, out)
	}
	if !strings.Contains(string(out), "BODY=via-proxy") {
		t.Fatalf("child did not reach the server:\n%s", out)
	}
	select {
	case host := <-connects:
		if host != net.JoinHostPort("example.com", port) {
			t.Errorf("CONNECT to %q, want example.com:%s", host, port)
		}
	default:
		t.Fatal("the request did not go through the proxy")
	}
}

func TestDoCutsALongErrorBody(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusInternalServerError)
		_, _ = w.Write([]byte(strings.Repeat("x", 10<<10)))
	}))
	defer srv.Close()
	req, _ := http.NewRequest("GET", srv.URL, nil)
	_, err := Do(srv.Client(), req)
	if err == nil {
		t.Fatal("want an error for HTTP 500")
	}
	if len(err.Error()) > 1024 || !strings.Contains(err.Error(), "500") || !strings.Contains(err.Error(), "bytes truncated") {
		t.Errorf("error text not cut (%d bytes): %.120q", len(err.Error()), err.Error())
	}
}

func TestErrorBodyKeepsShortBodiesAndValidUTF8(t *testing.T) {
	if got := ErrorBody([]byte(`{"detail":"nope"}`)); got != `{"detail":"nope"}` {
		t.Errorf("short body changed: %q", got)
	}
	// 511 ASCII bytes, then a two-byte rune across the cut at 512.
	got := ErrorBody([]byte(strings.Repeat("a", 511) + "ü" + strings.Repeat("b", 100)))
	if !strings.HasPrefix(got, strings.Repeat("a", 511)+"...") {
		t.Errorf("cut rune not dropped: %.40q", got[500:])
	}
}

// A 422 from the server (FastAPI) echoes each rejected value in the field input; the
// error text goes to the journal, so ErrorBody leaves that field out (R-1868).
func TestErrorBodyDropsTheInputOfA422(t *testing.T) {
	body := `{"detail":[{"type":"string_too_short","loc":["body","token"],"msg":"String should have at least 32 characters","input":"VALUE-FROM-THE-REQUEST","ctx":{"min_length":32}},` +
		`{"type":"missing","loc":["body","server"],"msg":"Field required","input":{"token":"VALUE-FROM-THE-REQUEST"}}]}`
	got := ErrorBody([]byte(body))
	if strings.Contains(got, "VALUE-FROM-THE-REQUEST") || strings.Contains(got, `"input"`) {
		t.Errorf("input kept: %s", got)
	}
	for _, want := range []string{`"loc":["body","token"]`, "String should have at least 32 characters", `"msg":"Field required"`, `"min_length":32`} {
		if !strings.Contains(got, want) {
			t.Errorf("%s missing: %s", want, got)
		}
	}
}

func TestErrorBodyKeepsOtherBodies(t *testing.T) {
	for _, body := range []string{
		`{"detail":"nope"}`,
		`{"detail":[{"msg":"no input here"}]}`,
		`{"detail":[1,2]}`,
		`not json {"input":"x"}`,
		`<html>502</html>`,
	} {
		if got := ErrorBody([]byte(body)); got != body {
			t.Errorf("%q changed: %q", body, got)
		}
	}
}

func TestDoDropsTheInputOfA422AndCuts(t *testing.T) {
	long := strings.Repeat("m", 2<<10)
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(http.StatusUnprocessableEntity)
		_, _ = fmt.Fprintf(w, `{"detail":[{"type":"value_error","loc":["body","code"],"msg":"bad","input":"VALUE-FROM-THE-REQUEST"},{"type":"value_error","loc":["body","x"],"msg":"%s","input":"VALUE-FROM-THE-REQUEST"}]}`, long)
	}))
	defer srv.Close()
	req, _ := http.NewRequest("POST", srv.URL, nil)
	_, err := Do(srv.Client(), req)
	if err == nil {
		t.Fatal("want an error for HTTP 422")
	}
	if !strings.Contains(err.Error(), "HTTP 422") {
		t.Errorf("status not named: %v", err)
	}
	if strings.Contains(err.Error(), "VALUE-FROM-THE-REQUEST") || !strings.Contains(err.Error(), `"loc":["body","code"]`) || !strings.Contains(err.Error(), "bytes truncated") {
		t.Errorf("422 text: %.300q", err.Error())
	}
}
