// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

package frpspolicy

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"log/slog"
	"net"
	"net/http"
	"sync"
	"time"
)

// MaxBody bounds a request body; a NewProxy or Login content is a few hundred bytes.
const MaxBody = 64 << 10

// HealthPath answers GET with 200 while the plugin serves.
const HealthPath = "/healthz"

// rejectReason and loginRejectReason are all frpc learns about a refused proxy or login,
// userConnRejectReason all frps logs about a refused user connection.
const (
	rejectReason         = "proxy not allowed by the server's tunnel policy"
	loginRejectReason    = "login not allowed by the server's tunnel policy"
	userConnRejectReason = "connection not allowed by the server's tunnel policy"
)

// Timeouts of the plugin's HTTP server. frps calls the plugin without a timeout of its
// own and waits for it in the read loop of the client's connection (frp v0.72.0), so the
// plugin must not let a request hang.
type Timeouts struct {
	ReadHeader, Read, Write, Idle time.Duration
}

// DefaultTimeouts are the plugin's timeouts in frps' container.
var DefaultTimeouts = Timeouts{
	ReadHeader: 2 * time.Second,
	Read:       5 * time.Second,
	Write:      5 * time.Second,
	Idle:       60 * time.Second,
}

type request struct {
	Op      string          `json:"op"`
	Content json.RawMessage `json:"content"`
}

type response struct {
	Reject       bool           `json:"reject"`
	RejectReason string         `json:"reject_reason,omitempty"`
	Unchange     bool           `json:"unchange"`
	Content      map[string]any `json:"content,omitempty"`
}

// NewHandler serves frps' plugin requests for NewProxy, Login and NewUserConn at path and GET
// HealthPath. A refusal leaves the content unchanged; an admitted proxy or login comes back
// whole without the host's key (WithoutKey), a login with its run ID bound to its user
// (BoundRunID) and a host's login with the tag of its key (KeyTagMeta). An admitted user
// connection leaves its content unchanged.
func NewHandler(src *Source, path string, log *slog.Logger) http.Handler {
	return newHandler(src, path, log, time.Now)
}

func newHandler(src *Source, path string, log *slog.Logger, now func() time.Time) http.Handler {
	refusals := newRefusalLog(now)
	mux := http.NewServeMux()
	mux.HandleFunc(HealthPath, func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodGet {
			w.Header().Set("Allow", http.MethodGet)
			http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
			return
		}
		_, _ = w.Write([]byte("ok\n"))
	})
	mux.HandleFunc(path, func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodPost {
			w.Header().Set("Allow", http.MethodPost)
			http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
			return
		}
		op := r.URL.Query().Get("op")
		if op != "NewProxy" && op != "Login" && op != "NewUserConn" {
			http.Error(w, "only the ops NewProxy, Login and NewUserConn", http.StatusBadRequest)
			return
		}
		var req request
		if err := json.NewDecoder(http.MaxBytesReader(w, r.Body, MaxBody)).Decode(&req); err != nil {
			var tooLarge *http.MaxBytesError
			if errors.As(err, &tooLarge) {
				http.Error(w, "request too large", http.StatusRequestEntityTooLarge)
				return
			}
			http.Error(w, "no plugin request", http.StatusBadRequest)
			return
		}
		if req.Op != op {
			http.Error(w, "the op of the body differs from the query", http.StatusBadRequest)
			return
		}
		// The content twice: the fields the decision reads, and all of it with its numbers
		// exact for the answer, since frps decodes the answer into a fresh content.
		var content map[string]any
		dec := json.NewDecoder(bytes.NewReader(req.Content))
		dec.UseNumber()
		if dec.Decode(&content) != nil || content == nil {
			http.Error(w, "no plugin request", http.StatusBadRequest)
			return
		}
		var np NewProxy
		var login Login
		var uc UserConn
		fields := any(&np)
		switch op {
		case "Login":
			fields = &login
		case "NewUserConn":
			fields = &uc
		}
		if json.Unmarshal(req.Content, fields) != nil {
			http.Error(w, "no plugin request", http.StatusBadRequest)
			return
		}
		reason := "no policy"
		policy, err := src.Current()
		if err != nil {
			log.Error("policy unavailable, refusing everything", "err", err)
		} else {
			switch op {
			case "Login":
				reason = policy.DecideLogin(&login)
			case "NewUserConn":
				reason = policy.DecideUserConn(&uc)
			default:
				reason = policy.Decide(&np)
			}
		}
		refused := response{Reject: true, RejectReason: rejectReason, Unchange: true}
		switch op {
		case "Login":
			refused.RejectReason = loginRejectReason
		case "NewUserConn":
			refused.RejectReason = userConnRejectReason
		}
		resp := refused
		switch {
		case reason != "":
		case op == "NewUserConn":
			resp = response{Unchange: true}
		default:
			resp = response{Content: WithoutKey(content)}
		}
		if op == "Login" && !resp.Reject {
			runID, err := BoundRunID(login.User, login.RunID)
			if err != nil {
				log.Error("no run ID, refusing the login", "err", err)
				resp = refused
			} else {
				resp.Content["run_id"] = runID
				tagKey(resp.Content, policy, login.User)
			}
		}
		// Only the user and the proxy name: the request also carries the host's key, the
		// stcp secret, a group key and the run ID of the client's control.
		switch {
		case op == "Login" && !resp.Reject:
			log.Info("login admitted", "user", login.User)
		case op == "Login":
			log.Warn("login refused", "user", login.User, "reason", reason)
		case op == "NewUserConn" && !resp.Reject:
			log.Debug("user connection admitted", "user", uc.User.User, "proxy", uc.ProxyName)
		case op == "NewUserConn":
			if ok, n := refusals.allow(refusalKey{uc.User.User, uc.ProxyName, reason}); ok {
				args := []any{"user", uc.User.User, "proxy", uc.ProxyName, "reason", reason}
				if n > 0 {
					args = append(args, "suppressed", n)
				}
				log.Warn("user connection refused", args...)
			}
		case !resp.Reject:
			log.Info("proxy admitted", "user", np.User.User, "proxy", np.ProxyName)
		default:
			log.Warn("proxy refused", "user", np.User.User, "proxy", np.ProxyName, "reason", reason)
		}
		w.Header().Set("Content-Type", "application/json")
		_ = json.NewEncoder(w).Encode(resp)
	})
	return mux
}

// Refused user connections log once per refusalWindow and key: a visitor whose tunnel left
// the policy retries every connection until frpc reconnects (R-1861).
const (
	refusalWindow = time.Minute
	refusalKeys   = 4096
)

type refusalKey struct{ user, proxy, reason string }

type refusalEntry struct {
	until      time.Time
	suppressed int
}

type refusalLog struct {
	mu      sync.Mutex
	now     func() time.Time
	entries map[refusalKey]*refusalEntry
}

func newRefusalLog(now func() time.Time) *refusalLog {
	return &refusalLog{now: now, entries: map[refusalKey]*refusalEntry{}}
}

// allow reports whether a refusal under k is logged now and, if so, how many under k were
// suppressed since the last one logged. With refusalKeys keys in their window it logs
// every refusal of a new key: the bound keeps the memory, not the warnings, small.
func (l *refusalLog) allow(k refusalKey) (bool, int) {
	l.mu.Lock()
	defer l.mu.Unlock()
	t := l.now()
	e, ok := l.entries[k]
	if ok && t.Before(e.until) {
		e.suppressed++
		return false, 0
	}
	if !ok && len(l.entries) >= refusalKeys {
		for key, old := range l.entries {
			if !t.Before(old.until) {
				delete(l.entries, key)
			}
		}
		if len(l.entries) >= refusalKeys {
			return true, 0
		}
	}
	n := 0
	if ok {
		n = e.suppressed
	}
	l.entries[k] = &refusalEntry{until: t.Add(refusalWindow)}
	return true, n
}

// tagKey sets KeyTagMeta in the metas of an admitted login's content to the tag of the host's
// key, and takes it out of a login that is no host's: only the plugin sets it.
func tagKey(content map[string]any, policy *Policy, user string) {
	metas, _ := content["metas"].(map[string]any)
	srv, isHost := policy.Servers[user]
	if !isHost {
		delete(metas, KeyTagMeta)
		return
	}
	if metas == nil {
		metas = map[string]any{}
		content["metas"] = metas
	}
	metas[KeyTagMeta] = KeyTag(srv.KeyHash)
}

// CheckListen accepts only an address on a loopback IP: frps reaches the plugin in its
// own container, nothing else needs to.
func CheckListen(addr string) error {
	host, _, err := net.SplitHostPort(addr)
	if err != nil {
		return err
	}
	ip := net.ParseIP(host)
	if ip == nil || !ip.IsLoopback() {
		return fmt.Errorf("listen address %q is no loopback IP", addr)
	}
	return nil
}

// Serve serves h on ln with the timeouts until ctx ends, then shuts down.
func Serve(ctx context.Context, ln net.Listener, h http.Handler, t Timeouts) error {
	srv := &http.Server{
		Handler:           h,
		ReadHeaderTimeout: t.ReadHeader,
		ReadTimeout:       t.Read,
		WriteTimeout:      t.Write,
		IdleTimeout:       t.Idle,
		MaxHeaderBytes:    16 << 10,
	}
	done := make(chan error, 1)
	go func() { done <- srv.Serve(ln) }()
	select {
	case err := <-done:
		return err
	case <-ctx.Done():
	}
	shutdown, cancel := context.WithTimeout(context.Background(), 2*time.Second)
	defer cancel()
	if err := srv.Shutdown(shutdown); err != nil {
		return err
	}
	if err := <-done; !errors.Is(err, http.ErrServerClosed) {
		return err
	}
	return nil
}
