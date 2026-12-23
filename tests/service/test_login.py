import time
from collections import Counter
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest
import requests
from authlib.integrations.requests_client import OAuth2Session
from joserfc import jwt
from joserfc.jwk import KeySet, RSAKey
from quality_web import access, i18n
from quality_web import login as login_module

from tests.service.webapp import BASE, OIDC, build, headers, session_cookie, text_job

ISSUER = OIDC["issuer"]
KEY = RSAKey.generate_key(2048, parameters={"kid": "test", "alg": "RS256", "use": "sig"})
DISCOVERY = {
    "issuer": ISSUER,
    "authorization_endpoint": f"{ISSUER}/protocol/openid-connect/auth",
    "token_endpoint": f"{ISSUER}/protocol/openid-connect/token",
    "jwks_uri": f"{ISSUER}/protocol/openid-connect/certs",
    "end_session_endpoint": f"{ISSUER}/protocol/openid-connect/logout",
}


class FakeProvider:
    def __init__(self, monkeypatch, app):
        self.claims = {}
        login = app.extensions["quality"]["login"]
        monkeypatch.setattr(login, "fetch", self.fetch)
        monkeypatch.setattr(OAuth2Session, "fetch_token", self.fetch_token)

    def fetch(self, url):
        if url.endswith("/.well-known/openid-configuration"):
            return DISCOVERY
        return KeySet([KEY]).as_dict(private=False)

    def fetch_token(self, _url, **_kwargs):
        return {"id_token": jwt.encode({"alg": "RS256", "kid": "test"}, self.claims, KEY)}


def cookie_value(response, name):
    for header in response.headers.getlist("Set-Cookie"):
        if header.startswith(f"{name}="):
            return header.split(";", 1)[0].split("=", 1)[1], header
    return None, None


def start(client):
    response = client.get("/account/login", headers=headers())
    assert response.status_code == 302
    query = parse_qs(urlsplit(response.headers["Location"]).query)
    assert query["code_challenge_method"] == ["S256"]
    flow, _header = cookie_value(response, "__Host-quality-login")
    return flow, query["state"][0], query["nonce"][0]


def claims(flow_nonce, **changes):
    now = int(time.time())
    base = {
        "iss": ISSUER,
        "aud": OIDC["client_id"],
        "nonce": flow_nonce,
        "exp": now + 300,
        "iat": now,
        "sub": "subject-alice",
        "preferred_username": "alice",
        "groups": [],
    }
    return {**base, **changes}


def callback(client, flow, state):
    login_cookie = {"Cookie": f"__Host-quality-login={flow}"}
    return client.get(f"/account/callback?state={state}&code=c", headers=headers(**login_cookie))


@pytest.fixture
def provider(tmp_path, monkeypatch):
    app, state = build(tmp_path)
    return app, state, FakeProvider(monkeypatch, app)


def test_token_checks(provider):
    app, state, fake = provider
    client = app.test_client(use_cookies=False)
    for wrong in ({"iss": "https://evil.example"}, {"aud": "other"}, {"nonce": "other"}, {"exp": 1}, {"sub": None}):
        flow, login_state, nonce = start(client)
        fake.claims = claims(nonce, **wrong)
        assert callback(client, flow, login_state).status_code == 403
    flow, login_state, nonce = start(client)
    fake.claims = claims(nonce, groups=[OIDC["member_group"]])
    member_session, _header = cookie_value(callback(client, flow, login_state), "__Host-quality-session")
    response = client.post("/account/submit", data=text_job(), headers=headers(**session_cookie(member_session)))
    assert response.status_code == 303
    flow, login_state, nonce = start(client)
    fake.claims = claims(nonce, sub="subject-bob", preferred_username="bob", groups=[OIDC["member_group"].lstrip("/")])
    registered, _header = cookie_value(callback(client, flow, login_state), "__Host-quality-session")
    identity = app.extensions["quality"]["login"].identity(registered)
    assert identity == {"name": "bob", "subject": "subject-bob", "member": False}
    tiers = sorted(path.name[0] for path in (state / "spool").iterdir())
    assert tiers == ["0"]


def test_session_cookie(provider):
    app, _state, fake = provider
    client = app.test_client(use_cookies=False)
    flow, login_state, nonce = start(client)
    fake.claims = claims(nonce)
    response = callback(client, flow, login_state)
    value, header = cookie_value(response, "__Host-quality-session")
    assert "HttpOnly" in header and "Secure" in header and "SameSite=Lax" in header and "Path=/" in header
    assert "." not in value
    assert response.headers["Location"].endswith("/account/")


def test_login_state_bound(provider):
    app, _state, fake = provider
    client = app.test_client(use_cookies=False)
    first_flow, _first_state, _nonce = start(client)
    _second_flow, second_state, nonce = start(client)
    fake.claims = claims(nonce)
    assert callback(client, first_flow, second_state).status_code == 403
    assert client.get(f"/account/callback?state={second_state}&code=c", headers=headers()).status_code == 403


def signed_in_logout(client, fake):
    flow, login_state, nonce = start(client)
    fake.claims = claims(nonce)
    session, _header = cookie_value(callback(client, flow, login_state), "__Host-quality-session")
    return session, client.get("/account/logout", headers=headers(**session_cookie(session)))


def test_logout(provider):
    app, _state, fake = provider
    client = app.test_client(use_cookies=False)
    session, response = signed_in_logout(client, fake)
    assert response.status_code == 302
    location = urlsplit(response.headers["Location"])
    assert f"{location.scheme}://{location.netloc}{location.path}" == DISCOVERY["end_session_endpoint"]
    assert parse_qs(location.query)["client_id"] == [OIDC["client_id"]]
    after = client.post("/account/submit", data=text_job(), headers=headers(**session_cookie(session)))
    assert after.status_code == 403


def test_login_off_without_oidc(tmp_path):
    app, _state = build(tmp_path, oidc=None)
    client = app.test_client(use_cookies=False)
    assert client.get("/account/login", headers=headers()).status_code == 404
    assert "Log in" not in client.get("/", headers=headers()).get_data(as_text=True)


def test_login_start_limited_per_address(tmp_path, monkeypatch):
    rates = {**BASE["rate_limits"], "login_per_ip_hour": 2}
    app, _state = build(tmp_path, rate_limits=rates)
    FakeProvider(monkeypatch, app)
    client = app.test_client(use_cookies=False)
    statuses = [client.get("/account/login", headers=headers()).status_code for _ in range(3)]
    assert statuses == [302, 302, 429]
    assert client.get("/account/login", headers=headers(address="203.0.113.8")).status_code == 302


def test_ten_thousand_waiting_logins_refuse_no_further_sign_in(provider):
    app, _state, fake = provider
    login = app.extensions["quality"]["login"]
    for _ in range(10000):
        login.start()
    client = app.test_client(use_cookies=False)
    flow, login_state, nonce = start(client)
    fake.claims = claims(nonce)
    assert callback(client, flow, login_state).status_code == 302


def test_login_flow_older_than_its_lifetime_is_refused(provider, monkeypatch):
    app, _state, fake = provider
    client = app.test_client(use_cookies=False)
    flow, login_state, nonce = start(client)
    fake.claims = claims(nonce)
    later = time.time() + login_module.FLOW_SECONDS + 1
    monkeypatch.setattr(login_module, "time", SimpleNamespace(time=lambda: later))
    assert callback(client, flow, login_state).status_code == 403


def test_login_flow_with_a_forged_signature_is_refused(provider):
    app, _state, fake = provider
    client = app.test_client(use_cookies=False)
    flow, login_state, nonce = start(client)
    fake.claims = claims(nonce)
    payload, _dot, signature = flow.partition(".")
    assert callback(client, f"{payload}.{'0' * len(signature)}", login_state).status_code == 403
    assert callback(client, flow, login_state).status_code == 302


def test_registered_quota_follows_the_subject_across_a_renamed_account(tmp_path, monkeypatch):
    rates = {**BASE["rate_limits"], "registered_per_user_hour": 1}
    app, _state = build(tmp_path, rate_limits=rates)
    fake = FakeProvider(monkeypatch, app)
    client = app.test_client(use_cookies=False)
    statuses = []
    for name in ("carol", "carol-renamed"):
        flow, login_state, nonce = start(client)
        fake.claims = claims(nonce, sub="subject-carol", preferred_username=name)
        session, _header = cookie_value(callback(client, flow, login_state), "__Host-quality-session")
        response = client.post("/account/submit", data=text_job(), headers=headers(**session_cookie(session)))
        statuses.append(response.status_code)
    assert statuses == [303, 429]


class Unscannable(Counter):
    def items(self):
        raise AssertionError("the limiter walked every bucket")

    def __iter__(self):
        raise AssertionError("the limiter walked every bucket")


def test_logins_from_many_addresses_count_without_walking_every_bucket(tmp_path, monkeypatch):
    rates = {**BASE["rate_limits"], "login_per_ip_hour": 1}
    app, _state = build(tmp_path, rate_limits=rates)
    FakeProvider(monkeypatch, app)
    monkeypatch.setattr(access, "time", SimpleNamespace(time=lambda: 7200.5, strftime=time.strftime, gmtime=time.gmtime))
    client = app.test_client(use_cookies=False)
    assert client.get("/healthz", headers=headers()).status_code == 200
    limiter = app.extensions["quality"]["limiter"]
    limiter.counts = Unscannable(limiter.counts)
    addresses = [f"203.0.113.{n}" for n in range(10, 20)] + ["203.0.113.10"]
    statuses = [client.get("/account/login", headers=headers(address=address)).status_code for address in addresses]
    assert statuses == [302] * 10 + [429]


def test_failed_discovery_is_not_refetched_while_the_negative_cache_holds(tmp_path, monkeypatch):
    app, _state = build(tmp_path)
    login = app.extensions["quality"]["login"]
    fetches = []

    def stalled(url):
        fetches.append(url)
        raise OSError("issuer stalled")

    monkeypatch.setattr(login, "fetch", stalled)
    client = app.test_client(use_cookies=False)
    for _ in range(5):
        with pytest.raises((OSError, login_module.DiscoveryUnavailable)):
            login.discovery()
        client.get("/account/logout", headers=headers())
    assert len(fetches) == 1


def test_logout_right_after_a_restart_reaches_the_end_session_endpoint_without_a_fetch(tmp_path, monkeypatch):
    app, _state = build(tmp_path)
    fetches = []
    monkeypatch.setattr(app.extensions["quality"]["login"], "fetch", fetches.append)
    lost_session = session_cookie("token-from-before-the-restart")
    for sent in (headers(**lost_session), headers()):
        response = app.test_client(use_cookies=False).get("/account/logout", headers=sent)
        endpoint, _question, query = response.headers["Location"].partition("?")
        assert (response.status_code, endpoint) == (302, OIDC["end_session_endpoint"])
        assert parse_qs(query) == {"client_id": [OIDC["client_id"]], "post_logout_redirect_uri": [OIDC["logout_redirect"]]}
    assert fetches == []


def test_a_configuration_without_the_end_session_endpoint_stops_the_start(tmp_path):
    incomplete = {key: value for key, value in OIDC.items() if key != "end_session_endpoint"}
    with pytest.raises(SystemExit, match="oidc.end_session_endpoint"):
        build(tmp_path, oidc=incomplete)


def with_rates(tmp_path, monkeypatch, **rates):
    app, _state = build(tmp_path, rate_limits={**BASE["rate_limits"], **rates})
    return app, app.test_client(use_cookies=False), FakeProvider(monkeypatch, app)


def cleared(response):
    _value, header = cookie_value(response, "__Host-quality-session")
    return header is not None and "Expires=Thu, 01 Jan 1970" in header


def test_used_up_logouts_leave_the_sign_ins_of_the_address(tmp_path, monkeypatch):
    app, client, _fake = with_rates(tmp_path, monkeypatch, login_per_ip_hour=1, logout_per_ip_hour=2)
    logouts = [client.get("/account/logout", headers=headers()) for _ in range(3)]
    assert [response.status_code for response in logouts] == [302, 302, 429]
    assert client.get("/account/logout", headers=headers(address="203.0.113.8")).status_code == 302
    assert client.get("/account/login", headers=headers()).status_code == 302
    assert client.get("/account/login", headers=headers()).status_code == 429


@pytest.mark.parametrize("place", ["image", "iframe", "script", "empty"])
def test_a_foreign_page_uses_up_no_hourly_limit(tmp_path, monkeypatch, place):
    _app, client, _fake = with_rates(tmp_path, monkeypatch, login_per_ip_hour=1, logout_per_ip_hour=1)
    for path in ("/account/login", "/account/logout"):
        embedded = [client.get(path, headers=headers(**{"Sec-Fetch-Dest": place})).status_code for _ in range(3)]
        assert embedded == [403, 403, 403]
        assert client.get(path, headers=headers(**{"Sec-Fetch-Dest": "document"})).status_code == 302


def test_a_logout_over_the_limit_clears_the_cookie_and_says_what_is_left_to_do(tmp_path, monkeypatch):
    _app, client, _fake = with_rates(tmp_path, monkeypatch, logout_per_ip_hour=0)
    response = client.get("/account/logout", headers=headers(**session_cookie("token-from-before-the-restart")))
    assert response.status_code == 429
    assert cleared(response)
    assert i18n.SOURCE["logout.limited"] in response.get_data(as_text=True)


def test_a_signed_in_person_is_logged_out_everywhere_whatever_their_address_used_up(tmp_path, monkeypatch):
    app, client, fake = with_rates(tmp_path, monkeypatch, login_per_ip_hour=1, logout_per_ip_hour=0)
    _session, response = signed_in_logout(client, fake)
    assert response.status_code == 302
    assert response.headers["Location"].startswith(OIDC["end_session_endpoint"])
    assert cleared(response)
    assert app.extensions["quality"]["login"].sessions == {}


def test_a_stalled_token_exchange_gives_up_after_the_http_timeout(tmp_path, monkeypatch):
    app, _state = build(tmp_path)
    deadlines = []

    def stalled(_session, _method, _url, **kwargs):
        deadlines.append(kwargs.get("timeout"))
        raise requests.Timeout("issuer stalled")

    monkeypatch.setattr(requests.Session, "request", stalled)
    with pytest.raises(requests.Timeout):
        app.extensions["quality"]["login"].client().fetch_token("https://idp.invalid/token", code="c", code_verifier="v")
    assert deadlines == [login_module.HTTP_TIMEOUT]


def sign_in(client, fake, **changes):
    flow, login_state, nonce = start(client)
    fake.claims = claims(nonce, **changes)
    return callback(client, flow, login_state)


def test_login_flow_is_single_use(provider):
    app, _state, fake = provider
    client = app.test_client(use_cookies=False)
    flow, login_state, nonce = start(client)
    fake.claims = claims(nonce)
    assert callback(client, flow, login_state).status_code == 302
    assert callback(client, flow, login_state).status_code == 403
    assert len(app.extensions["quality"]["login"].sessions) == 1


@pytest.mark.parametrize("limit", ["sessions_per_subject", "sessions_total"])
def test_a_new_sign_in_takes_the_place_of_the_session_the_browser_had(provider, limit):
    app, _state, fake = provider
    login = app.extensions["quality"]["login"]
    setattr(login, limit, 2)
    client = app.test_client(use_cookies=False)
    other, _header = cookie_value(sign_in(client, fake), "__Host-quality-session")
    replaced, _header = cookie_value(sign_in(client, fake), "__Host-quality-session")
    flow, login_state, nonce = start(client)
    fake.claims = claims(nonce)
    cookies = {"Cookie": f"__Host-quality-login={flow}; __Host-quality-session={replaced}"}
    response = client.get(f"/account/callback?state={login_state}&code=c", headers=headers(**cookies))
    assert response.status_code == 302
    assert set(login.sessions) == {other, cookie_value(response, "__Host-quality-session")[0]}


def test_failed_callback_consumes_the_flow(provider):
    app, _state, fake = provider
    client = app.test_client(use_cookies=False)
    flow, login_state, nonce = start(client)
    fake.claims = claims(nonce)
    assert callback(client, flow, "wrong-state").status_code == 403
    assert callback(client, flow, login_state).status_code == 403
    assert app.extensions["quality"]["login"].sessions == {}


def test_sessions_per_subject_are_capped_and_the_oldest_is_evicted(tmp_path, monkeypatch):
    app, _state = build(tmp_path)
    cap = app.extensions["quality"]["settings"]["limits"]["sessions_per_subject"]
    fake = FakeProvider(monkeypatch, app)
    client = app.test_client(use_cookies=False)
    tokens = []
    for _ in range(cap + 3):
        token, _header = cookie_value(sign_in(client, fake), "__Host-quality-session")
        tokens.append(token)
    login = app.extensions["quality"]["login"]
    assert sorted(login.sessions) == sorted(tokens[-cap:])
    assert login.identity(tokens[0]) is None
    sign_in(client, fake, sub="subject-bob", preferred_username="bob")
    assert len([s for s in login.sessions.values() if s["subject"] == "subject-alice"]) == cap


def test_session_table_refuses_new_logins_when_full(tmp_path, monkeypatch):
    app, _state = build(tmp_path)
    app.extensions["quality"]["login"].sessions_total = 2
    fake = FakeProvider(monkeypatch, app)
    client = app.test_client(use_cookies=False)
    for name in ("a", "b"):
        assert sign_in(client, fake, sub=f"subject-{name}", preferred_username=name).status_code == 302
    refused = sign_in(client, fake, sub="subject-c", preferred_username="c")
    assert refused.status_code == 503
    assert len(app.extensions["quality"]["login"].sessions) == 2


def test_sweep_runs_once_per_interval(tmp_path):
    app, _state = build(tmp_path)
    login = app.extensions["quality"]["login"]
    client = app.test_client(use_cookies=False)
    assert client.get("/healthz", headers=headers()).status_code == 200
    login.sessions["token-old"] = {"name": "o", "subject": "o", "member": False, "created": time.time() - 9 * 3600}
    assert client.get("/healthz", headers=headers()).status_code == 200
    assert "token-old" in login.sessions
    login.swept = 0.0
    assert client.get("/healthz", headers=headers()).status_code == 200
    assert "token-old" not in login.sessions
