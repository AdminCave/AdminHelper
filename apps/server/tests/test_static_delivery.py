# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later
"""How the web UI is delivered (R-2092): cache headers per path and gzip for JS."""

import re
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.main import _HashedAssets

_NGINX = Path(__file__).resolve().parents[3] / "apps" / "gateway" / "nginx.conf"


def _frontend(tmp_path: Path) -> Path:
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "index-3f9a1c.js").write_text("console.log(1)")
    (tmp_path / "index.html").write_text("<!doctype html><title>x</title>")
    (tmp_path / "favicon.svg").write_text("<svg/>")
    return tmp_path


def test_the_spa_fallback_revalidates_index_html(test_client, monkeypatch, tmp_path):
    monkeypatch.setattr("app.main.static_dir", _frontend(tmp_path))
    for path in ("/", "/servers/42", "/index.html"):
        res = test_client.get(path)
        assert res.status_code == 200, path
        assert res.headers["cache-control"] == "no-cache", path


def test_other_static_files_keep_no_cache_header(test_client, monkeypatch, tmp_path):
    monkeypatch.setattr("app.main.static_dir", _frontend(tmp_path))
    res = test_client.get("/favicon.svg")
    assert res.status_code == 200
    assert "cache-control" not in res.headers


def test_hashed_assets_are_cached_for_a_year(tmp_path):
    root = _frontend(tmp_path)
    app = FastAPI()
    app.mount("/assets", _HashedAssets(directory=root / "assets"), name="assets")
    client = TestClient(app)
    res = client.get("/assets/index-3f9a1c.js")
    assert res.status_code == 200
    assert res.headers["cache-control"] == "public, max-age=31536000, immutable"
    assert client.get("/assets/missing.js").status_code == 404
    assert "cache-control" not in client.get("/assets/missing.js").headers


def test_the_gateway_compresses_both_javascript_types():
    m = re.search(r"^\s*gzip_types\s+([^;]+);", _NGINX.read_text(), re.MULTILINE)
    assert m, "gzip_types missing in nginx.conf"
    types = m.group(1).split()
    assert {"application/javascript", "text/javascript", "text/css", "application/json"} <= set(
        types
    )
