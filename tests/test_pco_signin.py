import base64
import hashlib
import io
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from bridgework import app, layout, planning_center as pc


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_requests_stay_read_only_and_sign_in_only_posts_to_the_token_address():
    c = pc.Client(opener=lambda r: None, oauth={"access_token": "A", "expires_at": time.time() + 7200})
    with pytest.raises(pc.WriteRefused):
        c._send(urllib.request.Request(pc.API + "/plans", method="POST", data=b"x"))
    seen = []

    def opener(req):
        seen.append((req.get_method(), req.full_url, urllib.parse.parse_qs(req.data.decode())))
        return _Resp(json.dumps({"access_token": "A", "refresh_token": "R", "expires_in": 7200}).encode())
    tok = pc.exchange_code("code1", "http://localhost:8760/pco/callback", "v" * 50, opener)
    assert seen[0][0] == "POST" and seen[0][1] == pc.OAUTH_TOKEN
    assert seen[0][2]["grant_type"] == ["authorization_code"] and seen[0][2]["code"] == ["code1"]
    assert seen[0][2]["client_id"] == [pc.CLIENT_ID] and seen[0][2]["code_verifier"] == ["v" * 50]
    assert "client_secret" not in seen[0][2]                     # a public app: no secret, PKCE instead
    assert tok["access_token"] == "A" and tok["expires_at"] > time.time() + 7000


def test_an_expired_sign_in_is_refreshed_by_itself(monkeypatch):
    saved = []
    monkeypatch.setattr(pc, "save_oauth", saved.append)
    posts = []

    def token_post(fields, opener=None):
        posts.append(fields)
        return {"access_token": "NEW", "refresh_token": "R2", "expires_at": time.time() + 7200}
    monkeypatch.setattr(pc, "_token_post", token_post)
    got = []

    def opener(req):
        got.append(req.headers["Authorization"])
        return _Resp(b'{"data": []}')
    old = {"access_token": "OLD", "refresh_token": "R1", "expires_at": time.time() - 5, "name": "Test User"}
    c = pc.Client(opener=opener, oauth=old)
    c.get("/service_types")
    assert posts[0]["grant_type"] == "refresh_token" and posts[0]["refresh_token"] == "R1"
    assert posts[0]["client_id"] == pc.CLIENT_ID and "client_secret" not in posts[0]
    assert got == ["Bearer NEW"] and saved[0]["name"] == "Test User" and saved[0]["refresh_token"] == "R2"


def test_sign_in_through_the_app(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    root = tmp_path / "Tracks"
    (root / "Library").mkdir(parents=True)
    (root / "Services").mkdir()
    layout.write_settings(root, {"pco_client_id": "abcdefgh1234", "pco_client_secret": "s3cret", "gap": 2})
    saved, exchanged, forgot = {}, {}, []
    monkeypatch.setattr(pc, "save_oauth", lambda t: saved.update(t))
    monkeypatch.setattr(pc, "forget_old_token", lambda: forgot.append(1))

    def exchange(code, redirect, verifier, opener=None):
        exchanged.update(code=code, redirect=redirect, verifier=verifier)
        return {"access_token": "A", "refresh_token": "R", "expires_at": time.time() + 7200}
    monkeypatch.setattr(pc, "exchange_code", exchange)
    monkeypatch.setattr(pc.Client, "me", lambda self: {"name": "Test User", "person_id": "9", "org": "Test Church"})
    server = ThreadingHTTPServer(("127.0.0.1", 0), app.make_handler({"root": root}))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None
    opener = urllib.request.build_opener(NoRedirect)

    def get(path):
        try:
            r = opener.open(f"http://127.0.0.1:{port}{path}")
            return r.status, r.headers.get("Location"), r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.headers.get("Location"), e.read().decode()
    try:
        code, loc, _ = get("/pco/login")
        assert code == 302 and loc.startswith(pc.OAUTH_AUTHORIZE)
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(loc).query))
        assert q["client_id"] == pc.CLIENT_ID and q["redirect_uri"] == f"http://localhost:{port}/pco/callback"
        assert q["scope"] == "services" and q["state"] and q["code_challenge_method"] == "S256"
        code, _, page = get("/pco/callback?state=wrong&code=x")
        assert code == 200 and "didn't finish" in page and not saved
        code, loc, _ = get(f"/pco/callback?state={q['state']}&code=c0de")
        assert code == 302 and loc == f"http://127.0.0.1:{port}/#settings/profile"
        assert saved["access_token"] == "A" and saved["name"] == "Test User" and saved["org"] == "Test Church"
        # the verifier sent with the code is the one whose SHA-256 went to Planning Center
        v = exchanged["verifier"]
        assert base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).decode().rstrip("=") == q["code_challenge"]
        assert exchanged["code"] == "c0de" and exchanged["redirect"] == q["redirect_uri"]
        # the old app's Client ID and Secret leave the shared Config; other settings stay
        cfg = layout.read_settings(root)
        assert "pco_client_secret" not in cfg and "pco_client_id" not in cfg and cfg["gap"] == 2
        assert forgot == [1]
        assert app.load_config()["person"] == "Test User"        # no name was typed yet
        code, _, page = get(f"/pco/callback?state={q['state']}&code=again")   # a state is used once
        assert "didn't finish" in page
    finally:
        server.shutdown()


def test_pkce_pair_follows_rfc_7636():
    v, c = pc.pkce_pair()
    assert 43 <= len(v) <= 128 and all(ch.isalnum() or ch in "-._~" for ch in v)
    assert c == base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).decode().rstrip("=")
    assert pc.pkce_pair()[0] != v                                 # a new one every sign-in


def test_no_sign_in_means_not_signed_in(monkeypatch):
    monkeypatch.setattr(pc, "load_oauth", lambda: None)
    with pytest.raises(pc.NotSignedIn):
        pc.Client(opener=lambda r: None)
