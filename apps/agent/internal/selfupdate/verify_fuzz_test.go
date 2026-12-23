// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

package selfupdate

import (
	"bytes"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"testing"
)

func fuzzSeed(f *testing.F, name string) []byte {
	f.Helper()
	b, err := os.ReadFile(filepath.Join("testdata", name))
	if err != nil {
		f.Fatal(err)
	}
	return b
}

// FuzzVerify: no panic for any data and signature file, and a signature that verifies belongs
// to the signed bytes: only the fixture's data passes.
func FuzzVerify(f *testing.F) {
	key := strings.TrimSpace(string(fuzzSeed(f, "test.pub")))
	signed := fuzzSeed(f, "SHA256SUMS")
	for _, sig := range []string{"SHA256SUMS.minisig", "SHA256SUMS.legacy.minisig", "SHA256SUMS.othercomment.minisig", "SHA256SUMS.wrongkey.minisig"} {
		f.Add(signed, fuzzSeed(f, sig))
	}
	f.Add([]byte(nil), []byte(nil))
	f.Fuzz(func(t *testing.T, data, sig []byte) {
		if _, err := Verify([]string{key}, data, sig); err == nil && !bytes.Equal(data, signed) {
			t.Fatalf("Verify accepted other data than the signed %q", data)
		}
	})
}

// FuzzParseSums: no panic; an accepted text names exactly the three release files, each with
// 64 lowercase hex digits.
func FuzzParseSums(f *testing.F) {
	f.Add(fuzzSeed(f, "SHA256SUMS"))
	f.Add(append(fuzzSeed(f, "SHA256SUMS"), strings.Repeat("0", 64)+"  extra\n"...))
	f.Add([]byte("zz  VERSION\n"))
	f.Add([]byte(nil))
	hexHash := regexp.MustCompile(`^[0-9a-f]{64}$`)
	f.Fuzz(func(t *testing.T, data []byte) {
		sums, err := parseSums(data)
		if err != nil {
			return
		}
		if len(sums) != 3 {
			t.Fatalf("accepted %d files: %v", len(sums), sums)
		}
		for _, name := range []string{VersionFile, AgentFile, FrpcFile} {
			if !hexHash.MatchString(sums[name]) {
				t.Fatalf("%s: hash %q", name, sums[name])
			}
		}
	})
}

// FuzzParseVersion: no panic; an accepted version is the same text again as X.Y.Z.
func FuzzParseVersion(f *testing.F) {
	for _, seed := range []string{"1.2.3", "v1.2.3", " 1.2.3 ", "dev", "1.2", "01.2.3", "1.2.3-4-gabc", "99999999999999999999.0.0", ""} {
		f.Add(seed)
	}
	f.Fuzz(func(t *testing.T, s string) {
		v, ok := ParseVersion(s)
		if !ok {
			return
		}
		if want := strings.TrimPrefix(strings.TrimSpace(s), "v"); fmt.Sprintf("%d.%d.%d", v[0], v[1], v[2]) != want {
			t.Fatalf("ParseVersion(%q) = %v", s, v)
		}
	})
}
