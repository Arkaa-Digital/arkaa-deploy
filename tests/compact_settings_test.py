"""Unit test for scripts/compact_settings.py (DEP-020): the named settings the integration stack
hands the compact runtime, including the service credential of every service that checks an
export id with the audit service."""

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/compact_settings.py"
TENANT = "00000000-0000-4000-8000-000000000001"
DIRECTORY = "https://keycloak-directory.arkaa-demo.svc:8443"
SECRETS = {
    "ARKAA_DIRECTORY_SECRET": "d" * 48,
    "ARKAA_FACILITY_KEY": "a2V5",
    "ARKAA_PATIENT_SERVICE_SECRET": "p" * 64,
    "ARKAA_ORGANISATION_SERVICE_SECRET": "o" * 64,
    "ARKAA_AUTH_SERVICE_SECRET": "u" * 64,
}


def run(directory=DIRECTORY, **overrides):
    env = {"PATH": os.environ.get("PATH", ""), **SECRETS, **overrides}
    return subprocess.run(
        [sys.executable, "-I", str(SCRIPT), directory],
        env={k: v for k, v in env.items() if v is not None},
        capture_output=True,
        text=True,
    )


class CompactSettings(unittest.TestCase):
    def settings(self, **overrides):
        answer = run(**overrides)
        self.assertEqual(answer.returncode, 0, answer.stderr)
        return json.loads(answer.stdout)["arkaa"]

    def test_each_checking_service_gets_its_own_client_and_secret(self):
        settings = self.settings()
        for service, secret in (
            ("patient", "ARKAA_PATIENT_SERVICE_SECRET"),
            ("organisation", "ARKAA_ORGANISATION_SERVICE_SECRET"),
            ("auth", "ARKAA_AUTH_SERVICE_SECRET"),
        ):
            credential = settings[service]["service-credentials"]
            self.assertEqual(credential["client-id"], f"arkaa-{service}-service", service)
            self.assertEqual(credential["secret"], SECRETS[secret], service)
            # HTTPS only: the platform refuses any other token endpoint (CORE-045).
            self.assertEqual(
                credential["token-endpoint"],
                f"{DIRECTORY}/realms/arkaa-dev/protocol/openid-connect/token",
                service,
            )

    def test_no_service_gets_another_services_secret(self):
        settings = self.settings()
        for service in ("patient", "organisation", "auth"):
            text = json.dumps(settings[service])
            for other in ("patient", "organisation", "auth"):
                if other != service:
                    self.assertNotIn(SECRETS[f"ARKAA_{other.upper()}_SERVICE_SECRET"], text, service)

    def test_the_auth_service_keeps_its_directory_settings(self):
        auth = self.settings()["auth"]
        self.assertEqual(auth["facility-key"], SECRETS["ARKAA_FACILITY_KEY"])
        realm = auth["identity"]["realms"][TENANT]
        self.assertEqual(realm["accounts"], f"{DIRECTORY}/admin/realms/arkaa-dev/users/")
        self.assertEqual(realm["client-id"], "arkaa-directory")
        self.assertEqual(realm["client-secret"], SECRETS["ARKAA_DIRECTORY_SECRET"])

    def test_the_audit_service_relays_the_demo_tenant_without_any_service_secret(self):
        audit = self.settings()["audit"]
        self.assertEqual(
            audit["producers"],
            "organisation_service,patient_service,auth_service,workflow_service,configuration_service",
        )
        self.assertEqual(list(audit["identity"]["realms"]), [TENANT])
        self.assertNotIn("service-credentials", audit)
        text = json.dumps(audit)
        for service in ("PATIENT", "ORGANISATION", "AUTH"):
            self.assertNotIn(SECRETS[f"ARKAA_{service}_SERVICE_SECRET"], text)

    def test_a_missing_secret_stops_the_stack(self):
        answer = run(ARKAA_ORGANISATION_SERVICE_SECRET="")
        self.assertNotEqual(answer.returncode, 0)
        self.assertIn("ARKAA_ORGANISATION_SERVICE_SECRET", answer.stderr)
        self.assertEqual(answer.stdout, "")

    def test_a_plain_http_directory_is_refused(self):
        answer = run(directory="http://keycloak:8080")
        self.assertNotEqual(answer.returncode, 0)
        self.assertEqual(answer.stdout, "")

    def test_secrets_never_travel_on_the_command_line(self):
        text = (ROOT / "scripts/kind-integration.sh").read_text()
        self.assertIn("scripts/compact_settings.py", text)
        self.assertNotIn("DOCUMENTSERVICE", text)


if __name__ == "__main__":
    unittest.main()
