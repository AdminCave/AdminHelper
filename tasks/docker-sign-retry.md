<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# docker-sign-retry — Task-Ledger
Status: erledigt · Branch: feature/docker-sign-retry · Review: am Ende
Spec: Roadmap R-1902
Heavy: none — nur der Schritt „Sign the image (keyless)“ von `docker.yml`, kein Stack-, Gateway-, PKI- oder Install-Pfad; `docker.yml` läuft nicht auf einem PR, der Test fährt den Schritt mit einem cosign-Stub, den echten Beweis liefert der erste `main`-Lauf nach dem Merge
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

## Entscheidungen
- Kevin 2026-11-30 R-1902: diktiert („löse das problem“) nach dem roten Docker-Lauf auf `main` @8f1d8a607.
- Session 2026-11-30: Der Retry umfasst `cosign sign` und `cosign verify` je für sich (dieselbe Klasse Ausfall: Token-Dienst, TUF-Root, Registry), vier Versuche mit 30/60/90 s Pause wie die Paket-Installation in `scripts/release/signing-tools.Dockerfile`; ein gescheitertes `verify` signiert nicht neu. Der Job `latest` bleibt ohne Retry (Nicht-Ziel: er läuft selten, die Doku nennt schon den Rerun).

### T1 — R-1902: Signieren und Prüfen überstehen einen kurzen Ausfall des Token-Dienstes  [x]
Komponente: server · Dateien: .github/workflows/docker.yml, apps/server/tests/test_ci_workflow.py, docs/developer/cicd.html, docs/en/developer/cicd.html, changelog.d/docker-sign-retry.md
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @b803e29de 2026-11-30T18:45:15+01:00
Review: am Ende (Branch-Review)
Änderung: Der Schritt `docker.yml:124` („Sign the image (keyless)“) ruft `cosign sign` (`:133`) und `cosign verify` (`:134`) über eine kleine Shell-Funktion mit bis zu vier Versuchen und 30/60/90 s Pause auf und meldet jeden Fehlversuch im Log; nach dem vierten scheitert der Schritt wie heute. Neue Tests in `test_ci_workflow.py` fahren den echten `run:`-Block des Schritts mit einem cosign- und sleep-Stub auf `PATH`: ein 503 beim ersten `sign`, danach Erfolg → Exit 0 (rot auf HEAD, der Beweis); `sign` scheitert immer → Exit ≠ 0 nach vier Versuchen, `verify` nie gerufen; `verify` scheitert einmal → Exit 0 ohne zweites `sign`.
Beweis: main@8f1d8a607, Docker-Run 46471415281 Versuch 1: `monitoring` und `ca-issuer` rot im Schritt „Sign the image (keyless)“ mit `identity token request to provider github-actions failed with status 503 Service Unavailable`, Versuch 2 grün; cosign v3.1.4 (Default von cosign-installer v4.1.3) wiederholt in `pkg/providers/github/github.go:76-105` nur Transportfehler, einen HTTP-Status ≠ 200 gibt es sofort zurück. Der rote Test wird vor dem Fix dreimal identisch rot gezeigt.
Dedup-Key: bug:ci:docker.yml:sign-keyless
HEAD: 105362c7d
Semantik: docs/developer/cicd.html:600 — „<code>docker.yml</code> signiert jeden gepushten Image-Digest <em>schlüssellos</em> mit cosign (GitHub-OIDC, kein privater Schlüssel) […]; <code>docker.yml</code> prüft sie gleich nach dem Signieren gegen die Identität des eigenen Laufs.“
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_ci_workflow.py
Doku: docs/developer/cicd.html + docs/en/developer/cicd.html (Absatz „Container-Images“: Wiederholung bei kurzem Ausfall des Token-Dienstes) · changelog.d/docker-sign-retry.md

### T2 — R-1902: der zweite Test des Signierschritts wartet nicht auf die Pausen  [x]
Komponente: server · Dateien: apps/server/tests/test_release_images.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped @230c0d9e5 2026-11-30T18:53:04+01:00
Review: am Ende (Branch-Review)
Änderung: Die Abschlussprüfung fand `test_release_images.py:324` (`test_the_push_fails_when_its_signature_does_not_verify`) rot auf 73933539f: der Test fährt denselben Schritt ohne sleep-Stub, der Retry aus T1 ruft das echte `sleep 30` und `_run_step` (`:158`, `timeout=30`) bricht ab. `_stubs` (`:279`) legt einen sleep-Stub dazu, der nur ins Aufruf-Log schreibt; der Test erwartet ein `sign` und vier `verify` mit 30/60/90 s Pause dazwischen.
Beweis: Abschlussprüfung docker-sign-retry @73933539f: `tests/test_release_images.py` 1 failed, 44 passed (TimeoutExpired); mit `docker.yml` von origin/main grün.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_release_images.py tests/test_ci_workflow.py
Doku: keine (nur Test)
