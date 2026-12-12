"""Unit test for tests/demo_check.py (DEP-015) against a stub shell; no Docker needed."""

import contextlib
import http.server
import io
import json
import os
import sys
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))


BRANDED = (
    '<html><head><title>Arkaa</title>'
    '<link href="/resources/x/login/arkaa/css/arkaa.css" rel="stylesheet" /></head>'
    '<body><img class="arkaa-logo" src="/resources/x/login/arkaa/img/arkaa-logo.webp" alt="Arkaa">'
    '<h1>Sign in</h1><form id="kc-form-login"></form></body></html>'
)
DEFAULT_THEME = (
    '<html><head><title>Sign in to arkaa-dev</title></head>'
    '<body><div id="kc-header-wrapper">Keycloak</div></body></html>'
)


class Shell(http.server.BaseHTTPRequestHandler):
    sign_in_page = BRANDED
    forbidden = set()
    broken = set()
    posts = []
    scopes = []
    permissions = b'["CFG.SETTINGS.VIEW"]'

    def log_message(self, *args):
        pass

    def reply(self, status, body=b"", kind="application/json"):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def record_scope(self):
        Shell.scopes.append((self.path, self.headers.get("X-Tenant-Id"), self.headers.get("X-Facility-Id")))

    def do_POST(self):
        # Mirrors the workflow service (CORE-016): an empty definition upload is rejected with 422
        # before anything is stored; a key is required.
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"null")
        Shell.posts.append((self.path, self.headers.get("Idempotency-Key"), body))
        if not self.headers.get("Authorization"):
            return self.reply(401)
        self.record_scope()
        if self.path in Shell.forbidden:
            return self.reply(403)
        if self.path == "/api/auth/v1/me/facility" and isinstance(body, dict) and body.get("facilityId"):
            return self.reply(200, b'{"facilityToken":"f"}')
        if self.path == "/api/workflow/v1/pipelines" and self.headers.get("Idempotency-Key") and body == {}:
            return self.reply(422, b'{"code":"HUB-PIPELINE-INVALID"}')
        return self.reply(404)

    def do_GET(self):
        if self.path == "/":
            return self.reply(200, b"<html><body></body></html>", "text/html")
        if self.path == "/assets/config.json":
            return self.reply(200, json.dumps({"authority": "http://localhost:8080/realms/arkaa-dev"}).encode())
        if not self.headers.get("Authorization"):
            return self.reply(401)
        self.record_scope()
        if self.path in Shell.forbidden:
            return self.reply(403)
        if self.path in Shell.broken:
            return self.reply(500)
        if self.path == "/api/auth/v1/me/permissions":
            # Mirrors the auth service (CORE-007): the signed selection travels in X-Facility-Token.
            if self.headers.get("X-Facility-Token") != "f":
                return self.reply(401)
            return self.reply(200, Shell.permissions)
        if self.path == "/api/workflow/v1/pipelines":
            return self.reply(405)  # the workflow service has no list endpoint
        return self.reply(200, b"{}")


class DemoCheckTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Shell)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        os.environ["ARKAA_WEB"] = f"http://127.0.0.1:{cls.server.server_port}"
        import demo_check
        cls.check = demo_check
        demo_check.demo_signin.sign_in = lambda: {"access_token": "t", "refresh_token": "r"}
        demo_check.demo_signin.sign_out = lambda tokens: None
        demo_check.demo_signin.sign_in_page = lambda: Shell.sign_in_page

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def setUp(self):
        Shell.forbidden = set()
        Shell.broken = set()
        Shell.posts = []
        Shell.scopes = []
        Shell.permissions = b'["CFG.SETTINGS.VIEW"]'
        Shell.sign_in_page = BRANDED

    def run_check(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = self.check.main()
        return code, out.getvalue().splitlines()

    def test_all_checks_pass_with_one_line_each(self):
        Shell.forbidden = set()
        code, lines = self.run_check()
        self.assertEqual(code, 0, lines)
        names = ["Web shell", "Runtime configuration", "API refuses anonymous calls", "Sign-in page branded",
                 "Sign-in as tenant-admin",
                 *[api[0] for api in self.check.SCREEN_APIS], "Sign-out"]
        self.assertEqual([line.split(":")[0][5:] for line in lines[:-1]], names)
        self.assertTrue(all(line.startswith("PASS ") for line in lines[:-1]), lines)
        self.assertEqual(lines[-1], "demo check passed")

    def test_required_api_failure_fails_and_optional_one_warns(self):
        Shell.forbidden = {"/api/v1/me", "/api/organisation/v1/facilities"}
        code, lines = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("FAIL Session: AssertionError: GET /api/v1/me returned 403, expected 200", lines)
        self.assertIn(
            "WARN Facilities: GET /api/organisation/v1/facilities returned 403; "
            "not served by the compact build yet (CORE-021), the screen shows sample data",
            lines,
        )
        self.assertEqual(lines[-1], "demo check failed: 1 check(s)")

    def test_optional_api_error_warns_with_the_status_not_the_compact_note(self):
        Shell.broken = {"/api/organisation/v1/facilities"}
        code, lines = self.run_check()
        self.assertEqual(code, 0, lines)
        self.assertIn(
            "WARN Facilities: AssertionError: GET /api/organisation/v1/facilities returned 500, expected 200",
            lines,
        )
        self.assertFalse(any("CORE-021" in line for line in lines), lines)

    def test_workflow_probe_uploads_an_empty_definition_and_expects_rejection(self):
        code, lines = self.run_check()
        self.assertEqual(code, 0, lines)
        self.assertIn("PASS Workflow pipelines: POST /api/workflow/v1/pipelines 422", lines)
        self.assertIn(("/api/workflow/v1/pipelines", "demo-check", {}), Shell.posts)

    def test_screen_apis_send_the_demo_tenant_and_facility_like_the_shell(self):
        # The platform contract requires X-Tenant-Id and X-Facility-Id on every screen API;
        # without them a served API answers 400 and the probe would warn for the wrong reason.
        code, lines = self.run_check()
        self.assertEqual(code, 0, lines)
        paths = {api[2] for api in self.check.SCREEN_APIS} | {"/api/auth/v1/me/permissions"}
        scoped = [scope for scope in Shell.scopes if scope[0] in paths]
        self.assertEqual(len(scoped), len(self.check.SCREEN_APIS) + 1, Shell.scopes)
        for path, tenant, facility in scoped:
            self.assertEqual(tenant, "00000000-0000-4000-8000-000000000001", path)
            self.assertEqual(facility, "0190a000-0000-7000-8000-000000000001", path)

    def test_settings_indicators_and_facility_selection_are_probed(self):
        code, lines = self.run_check()
        self.assertEqual(code, 0, lines)
        self.assertIn("PASS Settings: GET /api/configuration/v1/settings?module=BIL 200", lines)
        self.assertIn("PASS Global indicators: GET /api/configuration/v1/global-indicators?module=APT 200", lines)
        self.assertIn(
            "PASS Facility selection: POST /api/auth/v1/me/facility 200, "
            "GET /api/auth/v1/me/permissions 200 (1 permission)",
            lines,
        )
        self.assertIn(
            ("/api/auth/v1/me/facility", "demo-check", {"facilityId": "0190a000-0000-7000-8000-000000000001"}),
            Shell.posts,
        )

    def test_facility_selection_warns_when_permissions_are_unavailable(self):
        # The shell builds its menu from the permissions read with the signed selection, so a
        # successful selection alone must not pass.
        Shell.broken = {"/api/auth/v1/me/permissions"}
        code, lines = self.run_check()
        self.assertEqual(code, 0, lines)
        self.assertIn(
            "WARN Facility selection: AssertionError: GET /api/auth/v1/me/permissions returned 500, expected 200",
            lines,
        )

    def test_facility_selection_warns_when_permissions_are_not_a_list_of_codes(self):
        Shell.permissions = b'{"codes": []}'
        code, lines = self.run_check()
        self.assertEqual(code, 0, lines)
        self.assertIn(
            "WARN Facility selection: AssertionError: GET /api/auth/v1/me/permissions: "
            "expected a list of permission codes",
            lines,
        )

    def test_unassigned_facility_selection_warns_without_failing(self):
        Shell.forbidden = {"/api/auth/v1/me/facility"}
        code, lines = self.run_check()
        self.assertEqual(code, 0, lines)
        self.assertTrue(any(line.startswith("WARN Facility selection: POST /api/auth/v1/me/facility returned 403")
                            for line in lines), lines)

    def test_workflow_probe_warns_when_the_service_is_not_served(self):
        Shell.forbidden = {"/api/workflow/v1/pipelines"}
        code, lines = self.run_check()
        self.assertEqual(code, 0, lines)
        self.assertIn(
            "WARN Workflow pipelines: POST /api/workflow/v1/pipelines returned 403; "
            "not served by the compact build yet (CORE-021), the screen shows sample data",
            lines,
        )

    def test_sign_in_page_with_the_default_theme_fails_with_a_reset_hint(self):
        Shell.sign_in_page = DEFAULT_THEME
        code, lines = self.run_check()
        self.assertEqual(code, 1)
        line = next(line for line in lines if line.startswith("FAIL Sign-in page branded"))
        self.assertIn("page title is 'Sign in to arkaa-dev', expected 'Arkaa'", line)
        self.assertIn("page shows 'keycloak'", line)
        self.assertIn("run demo reset, then demo up", line)
        self.assertEqual(lines[-1], "demo check failed: 1 check(s)")


if __name__ == "__main__":
    unittest.main()
