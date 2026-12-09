// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

package frpc

import (
	"os"
	"strings"
	"testing"
)

// FuzzServerConfig holds checkServerConfig and withFrpsTLSName to what their comments promise
// for any text: no panic; a text that passes has only lines of the generator's form; the
// rewrite adds the one serverName line and nothing else. In the PR-CI it runs over the seeds
// as an ordinary test.
func FuzzServerConfig(f *testing.F) {
	fixture, err := os.ReadFile("testdata/server_frpc.toml")
	if err != nil {
		f.Fatal(err)
	}
	for _, seed := range [][]byte{fixture, tunnelToml, twoTunnelsToml, bundleToml, withToken("t"),
		[]byte("serverAddr = \"192.0.2.4\"\n" + rootTLS + "\n[[proxies]]\nname = \"ssh\"\n"), []byte("{{"), nil} {
		f.Add(seed)
	}
	const name = `serverName = "` + frpsTLSName + `"`
	f.Fuzz(func(t *testing.T, in []byte) {
		if checkServerConfig(in) != nil {
			return
		}
		for _, raw := range strings.Split(string(in), "\n") {
			line := strings.Trim(raw, " ")
			if line != "" && line != "[transport.tls]" && line != "[[proxies]]" && !strings.Contains(line, " = ") {
				t.Fatalf("accepted a line of no generator form: %q", raw)
			}
		}
		out := string(withFrpsTLSName(in))
		switch {
		case out == string(in):
		case strings.Replace(out, "\n"+name, "", 1) == string(in):
		case strings.TrimPrefix(out, "transport.tls."+name+"\n") == string(in):
		default:
			t.Fatalf("rewrite changed more than the serverName line:\nin  %q\nout %q", in, out)
		}
	})
}
