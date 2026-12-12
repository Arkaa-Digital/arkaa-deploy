"""Sign in to the running demo profile (DEP-014) the way the web shell does, without a browser.

Authorization code flow with PKCE for the public client arkaa-web on the Keycloak sign-in form,
then GET /api/v1/me through the shell proxy with the access token, then sign-out, after which
the refresh token must be refused. Standard library only; synthetic demo credentials.
"""

import base64
import hashlib
import html
import http.cookiejar
import json
import os
import re
import secrets
import sys
import urllib.error
import urllib.parse
import urllib.request

ISSUER = os.environ.get("ARKAA_ISSUER", "http://localhost:8080/realms/arkaa-dev")
WEB = os.environ.get("ARKAA_WEB", f"http://localhost:{os.environ.get('WEB_PORT', '4200')}")
CLIENT = "arkaa-web"
REDIRECT = "http://localhost:4200/"
USER = os.environ.get("ARKAA_STACK_USER", "tenant-admin")
PASSWORD = os.environ.get("ARKAA_STACK_PASSWORD", "dev-only-password")
TENANT = os.environ.get("ARKAA_STACK_TENANT", "Demo Tenant")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def opener(follow):
    handlers = [urllib.request.HTTPCookieProcessor(JAR)]
    if not follow:
        handlers.append(NoRedirect())
    return urllib.request.build_opener(*handlers)


class LocalhostIsSecure(http.cookiejar.DefaultCookiePolicy):
    """Browsers treat http://localhost as a secure context and send Keycloak's Secure cookies."""

    def return_ok_secure(self, cookie, request):
        host = urllib.parse.urlparse(request.get_full_url()).hostname
        return host in ("localhost", "127.0.0.1") or super().return_ok_secure(cookie, request)


JAR = http.cookiejar.CookieJar(policy=LocalhostIsSecure())


def post(url, fields, follow=True, headers=None):
    data = urllib.parse.urlencode(fields).encode()
    request = urllib.request.Request(url, data=data, headers=headers or {})
    try:
        return opener(follow).open(request, timeout=30)
    except urllib.error.HTTPError as error:
        return error


def authorize_url(state, challenge):
    return f"{ISSUER}/protocol/openid-connect/auth?" + urllib.parse.urlencode({
        "client_id": CLIENT,
        "redirect_uri": REDIRECT,
        "response_type": "code",
        "scope": "openid",
        "state": state,
        "nonce": secrets.token_urlsafe(16),
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    })


def sign_in_page():
    """The sign-in page the shell redirects to, as HTML (no sign-in)."""
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return opener(True).open(authorize_url(secrets.token_urlsafe(16), challenge), timeout=30).read().decode()


def sign_in():
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = secrets.token_urlsafe(16)
    page = opener(True).open(authorize_url(state, challenge), timeout=30).read().decode()
    match = re.search(r'<form[^>]*id="kc-form-login"[^>]*action="([^"]+)"', page) or re.search(
        r'<form[^>]*action="([^"]+)"[^>]*id="kc-form-login"', page)
    assert match, "Keycloak sign-in form not found"
    response = post(html.unescape(match.group(1)), {"username": USER, "password": PASSWORD}, follow=False)
    location = response.headers.get("Location", "")
    assert location.startswith(REDIRECT), f"sign-in did not redirect to the shell (status {response.status})"
    params = urllib.parse.parse_qs(urllib.parse.urlparse(location).query)
    assert params.get("state") == [state], "state mismatch"
    token = post(f"{ISSUER}/protocol/openid-connect/token", {
        "grant_type": "authorization_code",
        "client_id": CLIENT,
        "code": params["code"][0],
        "redirect_uri": REDIRECT,
        "code_verifier": verifier,
    })
    assert token.status == 200, f"token exchange failed with {token.status}"
    return json.load(token)


def session(access_token):
    request = urllib.request.Request(f"{WEB}/api/v1/me", headers={"Authorization": f"Bearer {access_token}"})
    response = urllib.request.urlopen(request, timeout=30)
    assert response.status == 200, f"GET /api/v1/me returned {response.status}"
    return json.load(response)


def sign_out(tokens):
    response = post(f"{ISSUER}/protocol/openid-connect/logout", {
        "client_id": CLIENT,
        "refresh_token": tokens["refresh_token"],
    })
    assert response.status in (200, 204), f"sign-out returned {response.status}"
    refreshed = post(f"{ISSUER}/protocol/openid-connect/token", {
        "grant_type": "refresh_token",
        "client_id": CLIENT,
        "refresh_token": tokens["refresh_token"],
    })
    assert refreshed.status == 400, f"refresh after sign-out returned {refreshed.status}"


def main():
    tokens = sign_in()
    me = session(tokens["access_token"])
    assert me["tenant"]["name"] == TENANT, f"unexpected tenant {me['tenant']!r}"
    sign_out(tokens)
    print(f"demo sign-in passed: {USER} on {me['tenant']['name']}, session loaded, signed out")


if __name__ == "__main__":
    try:
        main()
    except AssertionError as failure:
        print(f"demo sign-in failed: {failure}", file=sys.stderr)
        sys.exit(1)
