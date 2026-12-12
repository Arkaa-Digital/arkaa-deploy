"""Health check for the running demo (DEP-015): one PASS/FAIL line per check.

Runs inside the demo-check container (compose/dev.yml, profile "check"), which shares the network
of the compact service, so the laptop needs only Docker. The shell is reached as http://web:8080
and the issuer as http://localhost:8080 (compact-issuer). Synthetic demo credentials only.
Exit status 1 when a required check fails; screen API checks that are not required yet print WARN.
"""

import json
import os
import sys
import urllib.error
import urllib.request

os.environ.setdefault("ARKAA_WEB", "http://web:8080")
import demo_signin  # noqa: E402  (reads ARKAA_WEB at import)
import login_branding  # noqa: E402

WEB = demo_signin.WEB

# Demo seed scope (compose/demo/seed.sql, realm tenant_id attribute): the platform contract requires
# X-Tenant-Id and X-Facility-Id on every screen API, as the shell sends them, so the probes send the
# demo tenant and Demo Hospital. Without them a served API answers 400 instead of its real status.
DEMO_TENANT = "00000000-0000-4000-8000-000000000001"
DEMO_FACILITY = "0190a000-0000-7000-8000-000000000001"
SCOPE = {"X-Tenant-Id": DEMO_TENANT, "X-Facility-Id": DEMO_FACILITY}

# Screen APIs the demo shows: (name, method, path, body, expected status, required).
# required=False while the compact build does not serve them yet (CORE-021 assembles the services
# into compact); until then those screens use sample data. The workflow service has no list
# endpoint, so its probe uploads an empty definition, which is rejected (422) before anything is
# stored. Facility selection only signs a short-lived claim for this session; nothing is stored. Its
# probe then reads the effective permissions with that signed selection, as the shell does to build
# its menu (FOLLOW_UPS).
SCREEN_APIS = [
    ("Session", "GET", "/api/v1/me", None, 200, True),
    ("Facility selection", "POST", "/api/auth/v1/me/facility", {"facilityId": DEMO_FACILITY}, 200, False),
    ("Organisation profile", "GET", "/api/organisation/v1/profile", None, 200, False),
    ("Facilities", "GET", "/api/organisation/v1/facilities", None, 200, False),
    ("Settings", "GET", "/api/configuration/v1/settings?module=BIL", None, 200, False),
    ("Global indicators", "GET", "/api/configuration/v1/global-indicators?module=APT", None, 200, False),
    ("Workflow pipelines", "POST", "/api/workflow/v1/pipelines", {}, 422, False),
]


def get(path, token=None):
    return call("GET", path, token)


def call(method, path, token=None, body=None, scope=None):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    headers.update(scope or {})
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers.update({"Content-Type": "application/json", "Idempotency-Key": "demo-check"})
    request = urllib.request.Request(f"{WEB}{path}", data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, b""


def facility_permissions(token, selection):
    """Shell sign-in step 3, second call: permissions for the signed facility selection."""
    path = "/api/auth/v1/me/permissions"
    facility_token = json.loads(selection or b"null")
    facility_token = facility_token.get("facilityToken") if isinstance(facility_token, dict) else None
    assert isinstance(facility_token, str) and facility_token, "facility selection: facilityToken missing"
    status, body = call("GET", path, token, scope={**SCOPE, "X-Facility-Token": facility_token})
    expect(status, 200, path)
    codes = json.loads(body or b"null")
    assert isinstance(codes, list) and all(isinstance(code, str) for code in codes), (
        f"GET {path}: expected a list of permission codes"
    )
    return f"GET {path} 200 ({len(codes)} permission{'' if len(codes) == 1 else 's'})"


# Screen APIs whose response feeds a second call the shell makes; the probe makes it too.
FOLLOW_UPS = {"/api/auth/v1/me/facility": facility_permissions}


class Report:
    def __init__(self):
        self.failed = 0

    def line(self, outcome, name, detail=""):
        print(f"{outcome:4} {name}" + (f": {detail}" if detail else ""), flush=True)

    def check(self, name, action, required=True):
        try:
            detail = action()
        except Exception as error:  # every failure becomes one report line
            detail = str(error) if isinstance(error, Pending) else f"{type(error).__name__}: {error}"
            self.line("FAIL" if required else "WARN", name, detail)
            if required:
                self.failed += 1
            return None
        self.line("PASS", name, detail if isinstance(detail, str) else "")
        return detail


PENDING = "not served by the compact build yet (CORE-021), the screen shows sample data"
# Statuses the compact build answers for a service it does not include; anything else is a real error.
NOT_SERVED = (403, 404)


class Pending(Exception):
    """A screen API the compact build does not serve yet; reported as WARN without a stack name."""


def expect(status, wanted, path, method="GET"):
    assert status == wanted, f"{method} {path} returned {status}, expected {wanted}"


def main():
    report = Report()

    def shell():
        status, body = get("/")
        expect(status, 200, "/")
        assert b"<body" in body, "shell page has no body"
        return "web shell served"

    def config():
        status, body = get("/assets/config.json")
        expect(status, 200, "/assets/config.json")
        authority = json.loads(body)["authority"]
        assert authority == demo_signin.ISSUER, f"authority {authority}"
        return authority

    def anonymous():
        status, _ = get("/api/v1/me")
        expect(status, 401, "/api/v1/me without a token")
        return "anonymous call refused"

    def sign_in_page():
        page = demo_signin.sign_in_page()
        errors = login_branding.branding_errors(page)
        if errors and login_branding.page_title(page) not in (None, login_branding.TITLE):
            errors.append(login_branding.RESET_HINT)
        assert not errors, "; ".join(errors)
        return f"title {login_branding.TITLE!r}, Arkaa logo, no server name"

    report.check("Web shell", shell)
    report.check("Runtime configuration", config)
    report.check("API refuses anonymous calls", anonymous)
    report.check("Sign-in page branded", sign_in_page)
    tokens = report.check(f"Sign-in as {demo_signin.USER}", demo_signin.sign_in)
    if tokens:
        for name, method, path, body, wanted, required in SCREEN_APIS:
            def screen(method=method, path=path, body=body, wanted=wanted, required=required):
                status, reply = call(method, path, tokens["access_token"], body, SCOPE)
                if not required and status in NOT_SERVED:
                    raise Pending(f"{method} {path} returned {status}; {PENDING}")
                expect(status, wanted, path, method)
                follow_up = FOLLOW_UPS.get(path)
                then = f", {follow_up(tokens['access_token'], reply)}" if follow_up else ""
                return f"{method} {path} {wanted}{then}"
            report.check(name, screen, required)
        report.check("Sign-out", lambda: demo_signin.sign_out(tokens) or "refresh token refused afterwards")

    print("demo check " + ("passed" if report.failed == 0 else f"failed: {report.failed} check(s)"), flush=True)
    return 1 if report.failed else 0


if __name__ == "__main__":
    sys.exit(main())
