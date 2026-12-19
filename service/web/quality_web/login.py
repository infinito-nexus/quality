import base64
import hashlib
import hmac
import json
import secrets
import threading
import time
from urllib.parse import urlencode

import requests
from authlib.common.security import generate_token
from authlib.integrations.requests_client import OAuth2Session
from joserfc import jwt
from joserfc.errors import JoseError
from joserfc.jwk import KeySet

FLOW_SECONDS = 600
FLOW_KEY_LABEL = b"quality-check login flow"
HTTP_TIMEOUT = 10
DISCOVERY_RETRY_SECONDS = 30
CLOCK_LEEWAY = 30
ID_TOKEN_ALGORITHMS = ["RS256", "ES256", "PS256"]


class DiscoveryUnavailable(RuntimeError):
    pass


class Login:
    def __init__(self, settings):
        self.oidc = settings["oidc"]
        self.session_seconds = settings["limits"]["session_hours"] * 3600
        self.flow_key = hmac.new(settings["secret"], FLOW_KEY_LABEL, hashlib.sha256).digest()
        self.lock = threading.Lock()
        self.sessions = {}
        self.metadata = None
        self.discovering = threading.Lock()
        self.discovery_failure = None

    @property
    def available(self):
        return self.oidc is not None

    def fetch(self, url):
        response = requests.get(url, timeout=HTTP_TIMEOUT)
        response.raise_for_status()
        return response.json()

    def discovery(self):
        """
        Returns:
            The issuer's metadata, fetched once; at most one thread fetches at a time.

        Raises:
            DiscoveryUnavailable: A fetch is running in another thread, or the last one failed less than DISCOVERY_RETRY_SECONDS ago.
        """
        if self.metadata is not None:
            return self.metadata
        if not self.discovering.acquire(blocking=False):
            raise DiscoveryUnavailable("discovery fetch in progress")
        try:
            failure = self.discovery_failure
            if failure is not None and time.monotonic() < failure:
                raise DiscoveryUnavailable("discovery failed recently")
            try:
                self.metadata = self.fetch(f"{self.oidc['issuer']}/.well-known/openid-configuration")
            except Exception:
                self.discovery_failure = time.monotonic() + DISCOVERY_RETRY_SECONDS
                raise
            return self.metadata
        finally:
            self.discovering.release()

    def client(self):
        return OAuth2Session(
            self.oidc["client_id"],
            redirect_uri=self.oidc["redirect_uri"],
            scope="openid profile",
            code_challenge_method="S256",
            default_timeout=HTTP_TIMEOUT,
        )

    def start(self):
        """
        Returns:
            (signed flow for the short-lived login cookie, authorization URL with state, nonce and S256 challenge).
            The server keeps nothing per started login, so no number of started logins refuses the next one.
        """
        flow = {"state": generate_token(32), "nonce": generate_token(32), "verifier": generate_token(64)}
        endpoint = self.discovery()["authorization_endpoint"]
        url, _state = self.client().create_authorization_url(
            endpoint, state=flow["state"], nonce=flow["nonce"], code_verifier=flow["verifier"]
        )
        payload = base64.urlsafe_b64encode(json.dumps({**flow, "created": time.time()}).encode()).decode()
        return f"{payload}.{self.signature(payload)}", url

    def signature(self, payload):
        return hmac.new(self.flow_key, payload.encode(), hashlib.sha256).hexdigest()

    def unseal(self, sealed):
        """
        Args:
            sealed: Value of the login cookie, or None.

        Returns:
            The flow start() signed, or None when the value is missing, forged or older than FLOW_SECONDS.
        """
        payload, _dot, signature = (sealed or "").partition(".")
        if not hmac.compare_digest(signature.encode(), self.signature(payload).encode()):
            return None
        flow = json.loads(base64.urlsafe_b64decode(payload))
        return flow if flow["created"] > time.time() - FLOW_SECONDS else None

    def finish(self, sealed, state, code):
        """
        Args:
            sealed: Value of the login cookie, or None.
            state: State parameter of the callback, or None.
            code: Authorization code of the callback, or None.

        Returns:
            A new session token, or None when the flow, the state or the ID token does not check out.
        """
        flow = self.unseal(sealed)
        if flow is None or not state or not code or not secrets.compare_digest(state, flow["state"]):
            return None
        endpoint = self.discovery()["token_endpoint"]
        token = self.client().fetch_token(endpoint, code=code, code_verifier=flow["verifier"])
        claims = self.claims(token.get("id_token"), flow["nonce"])
        if claims is None or not all(isinstance(claims.get(key), str) for key in ("sub", "preferred_username")):
            return None
        groups = claims.get(self.oidc["group_claim"]) or []
        member = isinstance(groups, list) and self.oidc["member_group"] in groups
        session = secrets.token_urlsafe(32)
        record = {"name": claims["preferred_username"], "subject": claims["sub"], "member": member}
        with self.lock:
            self.sessions[session] = {**record, "created": time.time()}
        return session

    def claims(self, id_token, nonce):
        if not isinstance(id_token, str):
            return None
        registry = jwt.JWTClaimsRegistry(
            leeway=CLOCK_LEEWAY,
            iss={"essential": True, "value": self.oidc["issuer"]},
            aud={"essential": True, "value": self.oidc["client_id"]},
            nonce={"essential": True, "value": nonce},
            exp={"essential": True},
        )
        try:
            keys = KeySet.import_key_set(self.fetch(self.discovery()["jwks_uri"]))
            token = jwt.decode(id_token, keys, algorithms=ID_TOKEN_ALGORITHMS)
            registry.validate(token.claims)
        except (JoseError, ValueError, TypeError):
            return None
        return token.claims

    def sweep(self):
        cutoff = time.time() - self.session_seconds
        with self.lock:
            self.sessions = {token: session for token, session in self.sessions.items() if session["created"] >= cutoff}

    def identity(self, token):
        """
        Args:
            token: Value of the session cookie, or None.

        Returns:
            {"name", "subject", "member"} of a live session, subject being the ID token's sub claim, or None.
        """
        with self.lock:
            session = self.sessions.get(token or "")
            if session is not None and session["created"] < time.time() - self.session_seconds:
                del self.sessions[token]
                session = None
        return None if session is None else {key: session[key] for key in ("name", "subject", "member")}

    def logout(self, token):
        """
        Args:
            token: Value of the session cookie, or None.

        Returns:
            The IdP's end-session URL when its metadata is already cached, else the post-logout redirect; never fetches.
        """
        with self.lock:
            self.sessions.pop(token or "", None)
        query = urlencode({"client_id": self.oidc["client_id"], "post_logout_redirect_uri": self.oidc["logout_redirect"]})
        endpoint = (self.metadata or {}).get("end_session_endpoint")
        return f"{endpoint}?{query}" if endpoint else self.oidc["logout_redirect"]
