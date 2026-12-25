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

    def test_web_shell_is_the_demo_build(self):
        # WEB-032: only the demo image is built with ARKAA_BUILD=demo, which carries the /kit gallery.
        build = service("web")["build"]
        self.assertEqual(build["context"], "${WEB_SRC:-../../arkaa-web}")
        self.assertEqual(build["args"], {"ARKAA_BUILD": "demo"})
        for path in ROOT.glob("charts/**/*.yaml"):
            self.assertNotIn("ARKAA_BUILD", path.read_text(), path)

    def test_ports_bind_to_localhost_only(self):
        for name in ("compact", "web"):
            for port in service(name).get("ports", []):
                self.assertTrue(port.startswith("127.0.0.1:"), f"{name}: {port}")

    def test_make_targets(self):
        for target in ("demo:", "demo-down:", "demo-reset:"):
            self.assertIn(f"\n{target}", MAKEFILE)
        # make demo runs the same steps as scripts/demo.sh up (pre-flight, build retry, seed data).
        self.assertIn("\tbash scripts/demo.sh up\n", MAKEFILE)
        script = (ROOT / "scripts/demo.sh").read_text()
        self.assertIn("--profile demo", script)
        self.assertIn("http://localhost:${port:-4200}", script)
        self.assertIn("tenant-admin", script)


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


    def test_demo_needs_only_docker_on_windows_mac_and_linux(self):
        sh = (ROOT / "scripts/demo.sh").read_text()
        ps = (ROOT / "scripts/demo.ps1").read_text()
        for command in ("up", "down", "reset", "status"):
            self.assertIn(f"  {command})", sh)
            self.assertIn(f"'{command}'", ps)
        for script in (sh, ps):
            self.assertIn("--wait-timeout", script)
            self.assertIn("demo-check", script)
            self.assertIn("--volumes", script)
        self.assertIn("\ndemo-check:", MAKEFILE)

    def test_health_check_runs_in_a_container_on_the_compact_network(self):
        check = service("demo-check")
        self.assertEqual(check["profiles"], ["check"])
        self.assertEqual(check["network_mode"], "service:compact")
        self.assertEqual(check["environment"]["ARKAA_WEB"], "http://web:8080")
        self.assertIn("../tests:/checks:ro", check["volumes"])
        self.assertNotIn(":latest", check["image"])

    def test_seed_data_is_synthetic_and_loaded_after_every_start(self):
        seed = service("demo-seed")
        self.assertEqual(seed["profiles"], ["seed"])
        self.assertIn("./demo/seed.sql:/seed/seed.sql:ro", seed["volumes"])
        self.assertEqual(seed["depends_on"]["postgres"]["condition"], "service_healthy")
        sql = (ROOT / "compose/demo/seed.sql").read_text()
        self.assertIn("ON_ERROR_STOP", sql)
        self.assertEqual(sql.count("INSERT INTO"), sql.count("ON CONFLICT DO NOTHING"))
        self.assertEqual(sql.count("INSERT INTO"), sql.count("to_regclass("))
        self.assertIn(DEMO_USER, sql)
        for script in ((ROOT / "scripts/demo.sh").read_text(), (ROOT / "scripts/demo.ps1").read_text()):
            self.assertIn("demo-seed", script)
            self.assertLess(script.index("--wait-timeout"), script.index("demo-seed"))

    def test_windows_status_prints_container_lines_and_fails_on_an_unhealthy_container(self):
        ps = (ROOT / "scripts/demo.ps1").read_text()
        body = ps[ps.index("function Test-Containers"):ps.index("switch ($Command)")]
        self.assertNotIn("Write-Output", body)
        self.assertIn('Write-Host "PASS container', body)
        self.assertIn('Write-Host "FAIL container', body)
        self.assertIn("return -not $failed", body)
        self.assertIn("$ErrorActionPreference = 'Continue'", body)

    def test_printed_url_follows_web_port_from_env_file(self):
        self.assertIn("^WEB_PORT=", (ROOT / "scripts/demo.sh").read_text())
        self.assertIn("^WEB_PORT=", (ROOT / "scripts/demo.ps1").read_text())

    def test_ci_runs_nightly_with_the_health_check(self):
        flow = yaml.load((ROOT / ".github/workflows/demo-stack.yml").read_text(), Loader=yaml.BaseLoader)
        self.assertIn("schedule", flow["on"])
        run = " ".join(s.get("run", "") for s in flow["jobs"]["demo"]["steps"])
        self.assertIn("scripts/demo.sh status", run)

    def test_ci_builds_the_images_from_a_windows_style_checkout(self):
        # Git for Windows defaults to core.autocrlf=true: the images must still build from such clones.
        flow = yaml.load((ROOT / ".github/workflows/demo-stack.yml").read_text(), Loader=yaml.BaseLoader)
        steps = flow["jobs"]["windows-checkout"]["steps"]
        autocrlf = next(i for i, s in enumerate(steps) if "core.autocrlf true" in s.get("run", ""))
        checkouts = [i for i, s in enumerate(steps) if s.get("uses", "").startswith("actions/checkout@")]
        repos = {steps[i].get("with", {}).get("repository", "Arkaa-Digital/arkaa-deploy") for i in checkouts}
        self.assertEqual(repos, {"Arkaa-Digital/arkaa-deploy", "Arkaa-Digital/arkaa-platform", "Arkaa-Digital/arkaa-web"})
        self.assertTrue(all(autocrlf < i for i in checkouts))
        run = " ".join(s.get("run", "") for s in steps)
        self.assertIn("build compact web", run)

    def test_ci_runs_the_windows_script_against_the_same_demo(self):
        flow = yaml.load((ROOT / ".github/workflows/demo-stack.yml").read_text(), Loader=yaml.BaseLoader)
        steps = flow["jobs"]["demo"]["steps"]
        runs = [s.get("run", "") for s in steps]
        ps = [r for r in runs if "scripts/demo.ps1" in r]
        self.assertTrue(ps, "demo.ps1 is never executed in CI")
        script = " ".join(ps)
        self.assertIn("pwsh -NoProfile -File scripts/demo.ps1 up", script)
        self.assertIn("pwsh -NoProfile -File scripts/demo.ps1 status", script)
        # Runs after the bash health check and before the demo is removed.
        self.assertLess(runs.index(next(r for r in runs if "scripts/demo.sh status" in r)), runs.index(ps[0]))
        self.assertLess(runs.index(ps[-1]), runs.index(next(r for r in runs if "demo-reset" in r)))


if __name__ == "__main__":
    unittest.main()
