"""Static checks for the local demo profile (DEP-014): make demo on a laptop."""

import json
from pathlib import Path
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[1]
COMPOSE = yaml.safe_load((ROOT / "compose/dev.yml").read_text())
REALM = json.loads((ROOT / "compose/keycloak/arkaa-dev-realm.json").read_text())
MAKEFILE = (ROOT / "Makefile").read_text()
DEMO_USER = "0190a000-0000-7000-8000-0000000000d1"
ISSUER = "http://localhost:8080/realms/arkaa-dev"


def service(name):
    return COMPOSE["services"][name]


class DemoProfileTest(unittest.TestCase):
    def test_demo_services_run_only_in_the_demo_profile(self):
        for name in ("compact", "compact-issuer", "web"):
            self.assertEqual(service(name).get("profiles"), ["demo"], name)

    def test_start_order_waits_for_healthy_dependencies(self):
        compact = service("compact")["depends_on"]
        self.assertEqual(compact["postgres"]["condition"], "service_healthy")
        self.assertEqual(compact["keycloak"]["condition"], "service_healthy")
        self.assertEqual(service("web")["depends_on"]["compact"]["condition"], "service_healthy")
        for name in ("compact", "web"):
            self.assertIn("healthcheck", service(name), name)

    def test_platform_reaches_the_browser_issuer_inside_its_network(self):
        env = service("compact")["environment"]
        self.assertEqual(env["SPRING_SECURITY_OAUTH2_RESOURCESERVER_JWT_ISSUER_URI"], ISSUER)
        self.assertEqual(env["SERVER_PORT"], "8081")
        sidecar = service("compact-issuer")
        self.assertEqual(sidecar["network_mode"], "service:compact")
        self.assertIn("TCP-LISTEN:8080", " ".join(sidecar["command"]))
        self.assertIn("TCP:keycloak:8080", " ".join(sidecar["command"]))

    def test_demo_user_is_the_session_preview_user(self):
        env = service("compact")["environment"]
        self.assertEqual(env["ARKAA_SESSION_PREVIEW_USER"], DEMO_USER)
        admin = next(u for u in REALM["users"] if u["username"] == "tenant-admin")
        self.assertEqual(admin.get("id"), DEMO_USER)
        self.assertIn("/test-tenant", admin["groups"])

    def test_web_shell_is_served_on_4200_with_the_api_proxy(self):
        web = service("web")
        self.assertIn("127.0.0.1:${WEB_PORT:-4200}:8080", web["ports"])
        conf = (ROOT / "compose/demo/nginx.conf").read_text()
        self.assertIn("location /api/", conf)
        self.assertIn("proxy_pass http://compact:8081", conf)
        config = json.loads((ROOT / "compose/demo/config.json").read_text())
        self.assertEqual(config, {"authority": ISSUER, "clientId": "arkaa-web", "apiBaseUrl": "/api/"})

    def test_ports_bind_to_localhost_only(self):
        for name in ("compact", "web"):
            for port in service(name).get("ports", []):
                self.assertTrue(port.startswith("127.0.0.1:"), f"{name}: {port}")

    def test_make_targets(self):
        for target in ("demo:", "demo-down:", "demo-reset:"):
            self.assertIn(f"\n{target}", MAKEFILE)
        self.assertIn("--profile demo", MAKEFILE)
        self.assertIn("http://localhost:4200", MAKEFILE)
        self.assertIn("tenant-admin", MAKEFILE)


    def test_ci_starts_the_demo_and_signs_in(self):
        flow = yaml.load((ROOT / ".github/workflows/demo-stack.yml").read_text(), Loader=yaml.BaseLoader)
        steps = flow["jobs"]["demo"]["steps"]
        repos = {s["with"].get("repository") for s in steps if "actions/checkout@" in s.get("uses", "")}
        self.assertEqual(repos, {None, "Arkaa-Digital/arkaa-platform", "Arkaa-Digital/arkaa-web"})
        run = " ".join(s.get("run", "") for s in steps)
        self.assertIn("tests/demo-smoke.sh", run)
        self.assertIn("make demo-reset", run)
        smoke = (ROOT / "tests/demo-smoke.sh").read_text()
        self.assertIn("tests/demo_signin.py", smoke)

    def test_signin_check_uses_the_browser_client_with_pkce(self):
        script = (ROOT / "tests/demo_signin.py").read_text()
        self.assertIn('"arkaa-web"', script)
        self.assertIn("code_challenge_method", script)
        self.assertIn("/api/v1/me", script)
        self.assertIn("/protocol/openid-connect/logout", script)
        self.assertNotIn('"grant_type": "password"', script)


if __name__ == "__main__":
    unittest.main()
