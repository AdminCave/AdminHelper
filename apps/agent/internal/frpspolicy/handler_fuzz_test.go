// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

package frpspolicy

import (
	"bytes"
	"encoding/json"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"path/filepath"
	"testing"
)

// FuzzHandler: no panic for any body and op; the answer is one of the plugin's statuses, and
// an admitted answer never carries the host's key in the metadatas.
func FuzzHandler(f *testing.F) {
	policy, err := os.ReadFile("testdata/policy.json")
	if err != nil {
		f.Fatal(err)
	}
	request, err := os.ReadFile("testdata/newproxy.json")
	if err != nil {
		f.Fatal(err)
	}
	path := filepath.Join(f.TempDir(), "frps-policy.json")
	if err := os.WriteFile(path, policy, 0o644); err != nil {
		f.Fatal(err)
	}
	h := NewHandler(NewSource(path), pluginPath, slog.New(slog.NewTextHandler(&bytes.Buffer{}, nil)))
	login := `{"version":"0.1.0","op":"Login","content":{"user":"` + serverA + `","run_id":"","metas":{"` + KeyMeta + `":"` + keyA + `"}}}`
	f.Add("NewProxy", request)
	f.Add("Login", []byte(login))
	f.Add("NewUserConn", []byte(`{"op":"NewUserConn","content":{"user":{"user":"`+serverA+`"},"proxy_name":"x"}}`))
	f.Add("Login", []byte("{"))
	f.Add("", []byte(nil))
	f.Fuzz(func(t *testing.T, op string, body []byte) {
		rec := httptest.NewRecorder()
		h.ServeHTTP(rec, httptest.NewRequest(http.MethodPost, pluginPath+"?op="+url.QueryEscape(op), bytes.NewReader(body)))
		switch rec.Code {
		case http.StatusOK, http.StatusBadRequest, http.StatusRequestEntityTooLarge:
		default:
			t.Fatalf("status %d for op %q", rec.Code, op)
		}
		var got struct {
			Content map[string]any `json:"content"`
		}
		if rec.Code != http.StatusOK || json.Unmarshal(rec.Body.Bytes(), &got) != nil {
			return
		}
		if metas, ok := got.Content["metas"].(map[string]any); ok {
			if _, has := metas[KeyMeta]; has {
				t.Fatalf("answer keeps %s: %s", KeyMeta, rec.Body)
			}
		}
	})
}

// FuzzParse: no panic; an accepted policy holds only SHA-256 hashes as host keys.
func FuzzParse(f *testing.F) {
	policy, err := os.ReadFile("testdata/policy.json")
	if err != nil {
		f.Fatal(err)
	}
	f.Add(policy)
	f.Add([]byte("{}"))
	f.Add([]byte(nil))
	f.Fuzz(func(t *testing.T, data []byte) {
		p, err := Parse(data)
		if err != nil {
			return
		}
		for id, srv := range p.Servers {
			if !isHash(srv.KeyHash) {
				t.Fatalf("server %q: keyHash %q", id, srv.KeyHash)
			}
		}
	})
}
