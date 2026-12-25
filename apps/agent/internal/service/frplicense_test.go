// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

package service

import (
	"bytes"
	"os"
	"testing"
)

func TestFrpcLicenseIsTheTextOfThirdParty(t *testing.T) {
	want, err := os.ReadFile("../../../../third_party/frp/LICENSE")
	if err != nil {
		t.Fatal(err)
	}
	if len(want) == 0 || !bytes.Equal(frpcLicense, want) {
		t.Errorf("%s (%d bytes) differs from third_party/frp/LICENSE (%d bytes)", frpcLicenseName, len(frpcLicense), len(want))
	}
}
