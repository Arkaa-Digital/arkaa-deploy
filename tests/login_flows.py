"""Running-stack checks for the Arkaa sign-in pages (DEP-016): one PASS/FAIL line per check.

Runs in the login-check container (compose/dev.yml, profile "check") in the network of the compact
service, like the demo health check: the login server is http://localhost:8080, Mailpit is
http://mailpit:8025. It creates three synthetic users through the admin API, checks
  - the sign-in, forgot-password, reset, update-password, error and sign-out pages are branded,
  - 5 wrong passwords lock the account and the page says so in plain words,
  - "Forgot password" sends a branded e-mail to Mailpit whose link opens the branded reset page,
  - a temporary password leads to the branded update-password page and the password rules apply,
and deletes the users again. Exit status 1 when a check fails.
"""

import html
import json
import os
import re
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

import demo_signin
import login_branding
from demo_check import Report

BASE = demo_signin.ISSUER.rsplit("/realms/", 1)[0]
REALM = demo_signin.ISSUER.rsplit("/", 1)[1]
ADMIN = (os.environ.get("KC_BOOTSTRAP_ADMIN_USERNAME", "admin"), os.environ.get("KC_BOOTSTRAP_ADMIN_PASSWORD", ""))
MAILPIT = os.environ.get("ARKAA_MAILPIT", "http://mailpit:8025")
RUN = secrets.token_hex(3)
LOCKED = "locked for 15 minutes"


def admin_token():
    response = demo_signin.post(f"{BASE}/realms/master/protocol/openid-connect/token", {
        "grant_type": "password", "client_id": "admin-cli", "username": ADMIN[0], "password": ADMIN[1]})
    assert response.status == 200, f"admin sign-in returned {response.status}"
    return json.load(response)["access_token"]


def admin(method, path, token, body=None):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(f"{BASE}/admin/realms/{REALM}{path}", data=data, method=method, headers={
        "Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, response.headers, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.headers, error.read()


def create_user(token, name, password=None, temporary=False):
    body = {"username": f"{name}-{RUN}", "enabled": True, "email": f"{name}-{RUN}@example.test",
            "emailVerified": True, "firstName": "Check", "lastName": name}
    if password:
        body["credentials"] = [{"type": "password", "value": password, "temporary": temporary}]
    status, headers, payload = admin("POST", "/users", token, body)
    assert status == 201, f"creating {body['username']} returned {status}: {payload[:200]!r}"
    return body["username"], headers["Location"].rsplit("/", 1)[1]


def fetch(url):
    try:
        response = demo_signin.opener(True).open(url, timeout=30)
        return response.status, response.read().decode()
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode()


def form_action(page, form_id):
    match = re.search(rf'<form[^>]*id="{form_id}"[^>]*action="([^"]+)"', page) or re.search(
        rf'<form[^>]*action="([^"]+)"[^>]*id="{form_id}"', page)
    assert match, f"form {form_id} not found"
    return html.unescape(match.group(1))


def submit(page, form_id, fields):
    """Posts a form like a browser: follows redirects inside the login server, stops at the shell."""
    response = demo_signin.post(form_action(page, form_id), fields, follow=False)
    status, location = response.status, response.headers.get("Location", "")
    body = response.read().decode(errors="replace")
    while location and not location.startswith(demo_signin.REDIRECT):
        status, body = fetch(urllib.parse.urljoin(BASE, location))
        location = ""
    return status, location, body


def assert_branded(page, what):
    errors = login_branding.branding_errors(page)
    assert not errors, f"{what}: " + "; ".join(errors)


def text(page):
    return login_branding.visible_text(page)


def main():
    report = Report()
    token = report.check("Admin sign-in", lambda: admin_token() and "admin API reachable")
    if not token:
        print("login check failed: admin API not reachable", flush=True)
        return 1
    token = admin_token()
    created = []

    def user(*args, **kwargs):
        name, user_id = create_user(token, *args, **kwargs)
        created.append(user_id)
        return name, user_id

    try:
        def sign_in_page():
            page = demo_signin.sign_in_page()
            assert_branded(page, "sign-in page")
            heading = re.search(r"<h1[^>]*>(.*?)</h1>", page, re.S)
            assert heading and text(heading.group(1)) == "Sign in", "heading 'Sign in' missing"
            assert 'name="rememberMe"' not in page, "remember me is offered"
            return "title 'Arkaa', logo, no server name, no remember me"

        def lockout():
            name, user_id = user("lockout", "Lockout-check-2026")
            page = demo_signin.sign_in_page()
            for attempt in range(5):
                status, location, page = submit(page, "kc-form-login", {"username": name, "password": "wrong-password-1"})
                assert status == 200 and not location, f"attempt {attempt + 1} returned {status}"
                time.sleep(1.2)
            for _ in range(20):  # failures are counted in the background
                _, _, body = admin("GET", f"/attack-detection/brute-force/users/{user_id}", token)
                if json.loads(body).get("disabled"):
                    break
                time.sleep(0.5)
            else:
                raise AssertionError("account not locked after 5 failed attempts")
            status, location, page = submit(page, "kc-form-login", {"username": name, "password": "Lockout-check-2026"})
            assert not location, "a locked account signed in with the right password"
            assert LOCKED in text(page), "the page does not say the account is locked"
            assert_branded(page, "locked page")
            return f"locked after 5 failures; page says '{LOCKED}'"

        def forgot_password():
            name, _ = user("reset", "Reset-check-2026")
            status, page = fetch(demo_signin.authorize_url("s", "x" * 43))
            link = re.search(r'href="([^"]*/login-actions/reset-credentials[^"]*)"', page)
            assert link, "'Forgot password?' link missing"
            status, page = fetch(urllib.parse.urljoin(BASE, html.unescape(link.group(1))))
            assert status == 200, f"forgot-password page returned {status}"
            assert_branded(page, "forgot-password page")
            status, location, page = submit(page, "kc-reset-password-form", {"username": name})
            assert "e-mail with a link" in text(page), "no confirmation that the e-mail was sent"
            message = mail_to(f"{name}@example.test")
            assert message["Subject"] == "Reset your Arkaa password", f"subject {message['Subject']!r}"
            assert "#bc5b00" in message["HTML"] and "Arkaa" in message["HTML"], "e-mail is not branded"
            for name_ in login_branding.SERVER_NAMES:
                assert name_ not in login_branding.visible_text(message["HTML"]).lower(), f"e-mail shows {name_!r}"
            reset = re.search(r"https?://\S+/login-actions/action-token\S+", message["Text"])
            assert reset, "reset link missing in the e-mail"
            status, page = fetch(reset.group(0).replace("&amp;", "&"))
            assert status == 200, f"reset link returned {status}"
            assert_branded(page, "reset page")
            assert "kc-passwd-update-form" in page, "reset link did not open the new-password form"
            return "branded e-mail in Mailpit; its link opens the branded reset page"

        def temporary_password():
            name, _ = user("temporary", "Temporary-2026", temporary=True)
            page = demo_signin.sign_in_page()
            status, location, page = submit(page, "kc-form-login", {"username": name, "password": "Temporary-2026"})
            assert not location and "kc-passwd-update-form" in page, (
                f"update-password page not shown (status {status}, title {login_branding.page_title(page)!r})")
            assert_branded(page, "update-password page")
            status, location, page = submit(page, "kc-passwd-update-form", {
                "password-new": "short1", "password-confirm": "short1"})
            assert "Use at least 10 characters" in text(page), "minimum length not enforced"
            status, location, page = submit(page, "kc-passwd-update-form", {
                "password-new": "onlyletterspassword", "password-confirm": "onlyletterspassword"})
            assert "Use at least 1 digit" in text(page), "digit rule not enforced"
            return "branded update-password page; length and digit rules enforced"

        def error_page():
            status, page = fetch(f"{demo_signin.ISSUER}/protocol/openid-connect/auth?client_id=unknown-{RUN}"
                                 "&response_type=code&redirect_uri=http%3A%2F%2Flocalhost%3A4200%2F")
            assert status == 400, f"unknown client returned {status}"
            assert_branded(page, "error page")
            return "branded"

        def signed_out_page():
            status, page = fetch(f"{demo_signin.ISSUER}/protocol/openid-connect/logout")
            assert status == 200, f"sign-out page returned {status}"
            assert_branded(page, "sign-out page")
            return "branded"

        report.check("Sign-in page", sign_in_page)
        report.check("Lockout after 5 failed attempts", lockout)
        report.check("Forgot password e-mail and reset page", forgot_password)
        report.check("Temporary password and password rules", temporary_password)
        report.check("Error page", error_page)
        report.check("Sign-out page", signed_out_page)
    finally:
        for user_id in created:
            admin("DELETE", f"/users/{user_id}", token)

    print("login check " + ("passed" if report.failed == 0 else f"failed: {report.failed} check(s)"), flush=True)
    return 1 if report.failed else 0


def mail_to(address):
    query = urllib.parse.urlencode({"query": f"to:{address}"})
    for _ in range(30):
        with urllib.request.urlopen(f"{MAILPIT}/api/v1/search?{query}", timeout=30) as response:
            messages = json.load(response).get("messages", [])
        if messages:
            with urllib.request.urlopen(f"{MAILPIT}/api/v1/message/{messages[0]['ID']}", timeout=30) as response:
                return json.load(response)
        time.sleep(1)
    raise AssertionError(f"no e-mail to {address} in Mailpit")


if __name__ == "__main__":
    sys.exit(main())
