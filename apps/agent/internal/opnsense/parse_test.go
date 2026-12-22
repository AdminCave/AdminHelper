// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

package opnsense

import (
	"encoding/json"
	"testing"
)

func TestServiceNameAddsOnlyARealInstanceID(t *testing.T) {
	cases := []struct {
		raw  string
		want string
	}{
		{`"1"`, "openvpn[1]"},
		{`2`, "openvpn[2]"},
		{`null`, "openvpn"},
		{`""`, "openvpn"},
		{`"  "`, "openvpn"},
		{`{}`, "openvpn"},
	}
	for _, c := range cases {
		var raw json.RawMessage
		if c.raw != "" {
			raw = json.RawMessage(c.raw)
		}
		if got := serviceName("openvpn", raw); got != c.want {
			t.Errorf("serviceName(openvpn, %s) = %q, want %q", c.raw, got, c.want)
		}
	}
	if got := serviceName("openvpn", nil); got != "openvpn" {
		t.Errorf("serviceName(openvpn, nil) = %q, want openvpn", got)
	}
}
