"""Static checks for the seeded development realm."""

import copy
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REALM = Path(__file__).resolve().parents[1] / "compose/keycloak/arkaa-dev-realm.json"
SEED = Path(__file__).resolve().parents[1] / "compose/demo/seed.sql"
WEB_ORIGIN = "http://localhost:4200"


PLATFORM_AUDIENCE = "arkaa-platform"  # arkaa.security.audience in arkaa-platform


def web_client_errors(realm):
    clients = [client for client in realm["clients"] if client["clientId"] == "arkaa-web"]
    if len(clients) != 1:
        return ["expected exactly one arkaa-web client"]
    client = clients[0]
    attributes = client.get("attributes", {})
    errors = []
    expected = {
        "enabled": True,
        "publicClient": True,
        "standardFlowEnabled": True,
        "implicitFlowEnabled": False,
        "directAccessGrantsEnabled": False,
        "serviceAccountsEnabled": False,
    }
    for key, value in expected.items():
        if client.get(key) is not value:
            errors.append(f"{key} must be {value}")
    if client.get("secret"):
        errors.append("a public client must not carry a secret")
    if attributes.get("pkce.code.challenge.method") != "S256":
        errors.append("PKCE S256 is required")
    if attributes.get("oauth2.device.authorization.grant.enabled", "false") != "false":
        errors.append("device grant must be off")
    allowed_redirects = {WEB_ORIGIN, f"{WEB_ORIGIN}/*"}
    if set(client.get("redirectUris", [])) - allowed_redirects or not client.get("redirectUris"):
        errors.append(f"redirect URIs must be limited to {sorted(allowed_redirects)}")
    if client.get("webOrigins") != [WEB_ORIGIN]:
        errors.append(f"web origins must be [{WEB_ORIGIN}]")
    logout = attributes.get("post.logout.redirect.uris", "")
    if not logout or set(logout.split("##")) - allowed_redirects:
        errors.append("post-logout redirects must be limited to the local shell")
    dev = next(c for c in realm["clients"] if c["clientId"] == "arkaa-dev")
    mappers = {m["name"]: m for m in client.get("protocolMappers", [])}
    for mapper in dev.get("protocolMappers", []):
        if mappers.get(mapper["name"], {}).get("config") != mapper["config"]:
            errors.append(f"missing claim mapper {mapper['name']}")
    audience = [m for m in client.get("protocolMappers", []) if m.get("protocolMapper") == "oidc-audience-mapper"]
    if [m.get("config", {}).get("included.custom.audience") for m in audience] != [PLATFORM_AUDIENCE] or (
        audience[0]["config"].get("access.token.claim") != "true"
    ):
        errors.append(f"access tokens must carry the platform audience {PLATFORM_AUDIENCE}")
    return errors


# CORE-045: one client per calling service; organisation and auth check export ids (DEP-020).
SERVICE_CLIENTS = ("arkaa-patient-service", "arkaa-organisation-service", "arkaa-auth-service")
SERVICE_TOKEN_SECONDS = 300  # arkaa-platform ServiceTokens.MAX_LIFETIME
SECRET_PLACEHOLDER = re.compile(r"^\$\{[A-Z][A-Z0-9_]*\}$")


def service_client_errors(client):
    """A calling service's client: confidential, client credentials only, short tokens, no context."""
    errors = []
    expected = {
        "enabled": True,
        "publicClient": False,
        "serviceAccountsEnabled": True,
        "standardFlowEnabled": False,
        "implicitFlowEnabled": False,
        "directAccessGrantsEnabled": False,
        "fullScopeAllowed": False,
    }
    for key, value in expected.items():
        if client.get(key) is not value:
            errors.append(f"{key} must be {value}")
    if not SECRET_PLACEHOLDER.match(client.get("secret", "")):
        errors.append("the secret must come from the secret settings, not the realm file")
    lifespan = client.get("attributes", {}).get("access.token.lifespan", "")
    if not lifespan.isdigit() or not 0 < int(lifespan) <= SERVICE_TOKEN_SECONDS:
        errors.append(f"service tokens must live at most {SERVICE_TOKEN_SECONDS} seconds")
    mappers = client.get("protocolMappers", [])
    if [m.get("protocolMapper") for m in mappers] != ["oidc-audience-mapper"] or (
        mappers[0].get("config", {}).get("included.custom.audience") != PLATFORM_AUDIENCE
    ):
        errors.append("service tokens carry only the platform audience, no tenant or user claims")
    return errors


TENANT_ADMIN_PERMISSIONS = (
    "TEN.ORG.VIEW",
    "TEN.FACILITY.MANAGE",
    "TEN.PROFILE.EDIT",
    "TEN.S03.VIEW",
    "TEN.S04.VIEW",
    "IAM.USER.VIEW",
    "IAM.USER.CREATE",
    "IAM.USER.EDIT",
    "IAM.ROLE.VIEW",
    "IAM.ROLE.EDIT",
    "CFG.SETTINGS.VIEW",
    "CFG.SETTINGS.EDIT",
    "CFG.NUM.VIEW",
    "CFG.NUM.EDIT",
    "MDM.MASTER.VIEW",
    "MDM.MASTER.EDIT",
    "HUB.WORKFLOW.VIEW",
    "HUB.EDITOR.EDIT",
    "HUB.PIPELINE.PUBLISH",
    "HUB.PIPELINE.RUN",
    "HUB.S03.VIEW",
    "HUB.S04.VIEW",
    "ADMIN.IDENTITY.READ",
    "ADMIN.IDENTITY.MANAGE",
    "AUD.LOG.VIEW",
    "AUD.LOG.EXPORT",
    "TEN.ORG.EXPORT",
    "IAM.USER.EXPORT",
    "CFG.SETTINGS.EXPORT",
    "CFG.NUM.EXPORT",
    "MDM.MASTER.EXPORT",
    "HUB.S03.EXPORT",
)

# Front office registers, reads and exports patients; it holds no audit log permission (DEP-018).
FRONT_OFFICE_PERMISSIONS = (
    "PAT.PATIENT.READ",
    "PAT.PATIENT.CREATE",
    "PAT.PATIENT.EDIT",
    "PAT.CARD.PRINT",
    "PAT.PATIENT.EXPORT",
)


def seed_grants(role):
    """Permission codes the demo seed grants a role, read from its explicit IN list."""
    text = SEED.read_text()
    match = re.search(r"r\.code = '%s'\s+AND p\.code IN \(([^)]*)\)" % role, text)
    if not match:
        return None
    return tuple(re.findall(r"'([A-Z0-9_.]+)'", match.group(1)))


class SeedTest(unittest.TestCase):
    def test_seed_grants_the_realm_lists_by_name(self):
        self.assertEqual(sorted(seed_grants("TENANT_ADMIN")), sorted(TENANT_ADMIN_PERMISSIONS))
        self.assertEqual(
            sorted(seed_grants("FRONT_OFFICE")), sorted(FRONT_OFFICE_PERMISSIONS)
        )
        self.assertFalse([c for c in FRONT_OFFICE_PERMISSIONS if c.startswith("AUD.")])
        # No pattern grant: a permission added later reaches nobody until it is listed.
        self.assertNotIn("NOT LIKE", SEED.read_text())


class WebClientTest(unittest.TestCase):
    def setUp(self):
        self.realm = json.loads(REALM.read_text())

    def client(self, realm):
        return next(c for c in realm["clients"] if c["clientId"] == "arkaa-web")

    def test_seeded_web_client_is_public_with_pkce(self):
        self.assertEqual(web_client_errors(self.realm), [])

    def assert_rejected(self, change, message):
        realm = copy.deepcopy(self.realm)
        change(self.client(realm))
        self.assertTrue(any(message in error for error in web_client_errors(realm)), message)

    def test_rejects_confidential_client(self):
        self.assert_rejected(lambda c: c.update(publicClient=False), "publicClient")
        self.assert_rejected(lambda c: c.update(secret="x"), "secret")

    def test_rejects_missing_pkce(self):
        self.assert_rejected(lambda c: c["attributes"].pop("pkce.code.challenge.method"), "PKCE")
        self.assert_rejected(
            lambda c: c["attributes"].update({"pkce.code.challenge.method": "plain"}), "PKCE"
        )

    def test_rejects_password_and_implicit_grants(self):
        self.assert_rejected(lambda c: c.update(directAccessGrantsEnabled=True), "directAccess")
        self.assert_rejected(lambda c: c.update(implicitFlowEnabled=True), "implicitFlow")

    def test_rejects_wide_redirects_and_origins(self):
        self.assert_rejected(lambda c: c["redirectUris"].append("*"), "redirect URIs")
        self.assert_rejected(
            lambda c: c["redirectUris"].append("http://localhost:4201/*"), "redirect URIs"
        )
        self.assert_rejected(lambda c: c.update(webOrigins=["+"]), "web origins")
        self.assert_rejected(
            lambda c: c["attributes"].update({"post.logout.redirect.uris": "+"}), "post-logout"
        )

    def test_keeps_the_tenant_claim_mapper(self):
        self.assert_rejected(lambda c: c.update(protocolMappers=[]), "tenant_id")

    def test_requires_the_platform_audience(self):
        without = lambda c: c.update(
            protocolMappers=[m for m in c["protocolMappers"] if m["protocolMapper"] != "oidc-audience-mapper"]
        )
        self.assert_rejected(without, "platform audience")

        def wrong(c):
            for m in c["protocolMappers"]:
                if m["protocolMapper"] == "oidc-audience-mapper":
                    m["config"]["included.custom.audience"] = "other"
        self.assert_rejected(wrong, "platform audience")

    def test_web_tokens_carry_the_facility_and_permission_claims(self):
        # The platform resource servers read facility_id and the permissions map from the access
        # token (KeycloakClaims); without them every organisation and patient call is refused.
        mappers = {m["name"]: m["config"] for m in self.client(self.realm)["protocolMappers"]}
        self.assertEqual(mappers["facility_id"]["jsonType.label"], "String")
        self.assertEqual(mappers["permissions"]["jsonType.label"], "JSON")
        for name in ("facility_id", "permissions"):
            self.assertEqual(mappers[name]["user.attribute"], name)
            self.assertEqual(mappers[name]["access.token.claim"], "true")
            self.assertEqual(mappers[name]["id.token.claim"], "false")

    def test_grants_follow_the_demo_seed_and_least_privilege(self):
        # The tenant administrator reaches every administration screen built so far (organisation,
        # users and roles, settings, masters, number series, workflows, security); front office
        # keeps the patient permissions only, export included; the audit log is the administrator's. Keep this list equal to compose/demo/seed.sql.
        groups = {
            f"/test-tenant/{g['name']}": g["attributes"]
            for g in self.realm["groups"][0].get("subGroups", [])
        }
        expected = {
            "tenant-admin": {code: "TENANT" for code in TENANT_ADMIN_PERMISSIONS},
            "front-office": {code: "FACILITY" for code in FRONT_OFFICE_PERMISSIONS},
        }
        for user in self.realm["users"]:
            granted = [groups[g] for g in user.get("groups", []) if g in groups]
            own = user.get("attributes", {}).get("permissions")
            if user["username"] not in expected:
                self.assertEqual(granted, [], f"{user['username']} must carry no permissions")
                self.assertIsNone(own, f"{user['username']} must carry no permissions")
                continue
            self.assertEqual(len(granted), 1, user["username"])
            self.assertEqual(granted[0]["facility_id"], ["0190a000-0000-7000-8000-000000000001"])
            # The token mapper reads the user's own attribute before the group's; a grant list
            # longer than a group attribute can hold lives on the user (see the limit test below).
            source = own if own is not None else granted[0].get("permissions")
            self.assertEqual(json.loads(source[0]), expected[user["username"]])

    def test_group_attributes_fit_the_identity_store(self):
        # Keycloak stores a group attribute value in 255 characters and refuses the whole realm
        # import when one is longer, so the stack does not start.
        for group in self.realm["groups"][0].get("subGroups", []):
            for name, values in group.get("attributes", {}).items():
                for value in values:
                    self.assertLessEqual(len(value), 255, f"{group['name']}.{name}")

    def test_requires_exactly_one_web_client(self):
        realm = copy.deepcopy(self.realm)
        realm["clients"] = [c for c in realm["clients"] if c["clientId"] != "arkaa-web"]
        self.assertEqual(web_client_errors(realm), ["expected exactly one arkaa-web client"])


class ServiceClientTest(unittest.TestCase):
    def setUp(self):
        self.realm = json.loads(REALM.read_text())

    def client(self, realm, client_id="arkaa-patient-service"):
        return next(c for c in realm["clients"] if c["clientId"] == client_id)

    def test_each_calling_service_has_one_confidential_client(self):
        for client_id in SERVICE_CLIENTS:
            matching = [c for c in self.realm["clients"] if c["clientId"] == client_id]
            self.assertEqual(len(matching), 1, client_id)
            self.assertEqual(service_client_errors(matching[0]), [], client_id)

    def test_the_secret_is_set_by_the_stack(self):
        secret = self.client(self.realm)["secret"][2:-1]
        compose = (REALM.parents[1] / "dev.yml").read_text()
        self.assertIn(f"{secret}: ${{{secret}:?", compose)
        # The compact runtime gets the same secret, only from the settings.
        self.assertIn(f"ARKAA_PATIENT_DOCUMENTSERVICE_CLIENTSECRET: ${{{secret}:?", compose)
        self.assertIn("ARKAA_PATIENT_DOCUMENTSERVICE_CLIENTID: arkaa-patient-service", compose)
        # The example ships no working credential.
        example = (REALM.parents[2] / ".env.example").read_text()
        self.assertRegex(example, rf"(?m)^{secret}=$")

    def test_every_service_client_secret_comes_only_from_the_settings(self):
        root = REALM.parents[2]
        compose = (REALM.parents[1] / "dev.yml").read_text()
        example = (root / ".env.example").read_text()
        generator = (root / "scripts/env-secrets.sh").read_text()
        windows = (root / "scripts/demo.ps1").read_text()
        for client_id in SERVICE_CLIENTS:
            secret = self.client(self.realm, client_id)["secret"]
            self.assertRegex(secret, SECRET_PLACEHOLDER, client_id)
            name = secret[2:-1]
            self.assertIn(f"{name}: ${{{name}:?", compose, client_id)
            self.assertRegex(example, rf"(?m)^{name}=$", client_id)
            self.assertRegex(generator, rf"(?m)^for name in .*\b{name}\b", client_id)
            self.assertIn(f"'{name}'", windows, client_id)

    def test_each_stack_generates_its_own_secret(self):
        root = REALM.parents[2]
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "scripts").mkdir()
            shutil.copy(root / "scripts/env-secrets.sh", tmp / "scripts/env-secrets.sh")
            shutil.copy(root / ".env.example", tmp / ".env.example")
            run = lambda: subprocess.run(["bash", str(tmp / "scripts/env-secrets.sh")], check=True)
            value = lambda: re.search(r"(?m)^ARKAA_PATIENT_SERVICE_SECRET=(.*)$", (tmp / ".env").read_text()).group(1)
            run()
            first = value()
            self.assertRegex(first, r"^[0-9a-f]{64}$")
            run()
            self.assertEqual(value(), first, "a set secret is kept")
            (tmp / ".env").unlink()
            run()
            self.assertNotEqual(value(), first, "every stack gets its own value")
            (tmp / ".env").write_text("DB_USER=arkaa\nARKAA_PATIENT_SERVICE_SECRET=from-the-store\n")
            run()
            self.assertEqual(value(), "from-the-store")
            self.assertIn("DB_USER=arkaa", (tmp / ".env").read_text())
            self.assertEqual((tmp / ".env").stat().st_mode & 0o777, 0o600)
            (tmp / ".env").write_text("ARKAA_PATIENT_SERVICE_SECRET=arkaa-dev-patient-service-secret\n")
            run()
            self.assertRegex(value(), r"^[0-9a-f]{64}$", "the old published sample is replaced")

    def assert_rejected(self, change, message):
        realm = copy.deepcopy(self.realm)
        change(self.client(realm))
        self.assertTrue(any(message in e for e in service_client_errors(self.client(realm))), message)

    def test_rejects_a_written_secret_and_user_flows(self):
        self.assert_rejected(lambda c: c.update(secret="written-in-the-file"), "secret")
        self.assert_rejected(lambda c: c.update(publicClient=True), "publicClient")
        self.assert_rejected(lambda c: c.update(standardFlowEnabled=True), "standardFlow")
        self.assert_rejected(lambda c: c.update(directAccessGrantsEnabled=True), "directAccess")
        self.assert_rejected(lambda c: c.update(fullScopeAllowed=True), "fullScope")

    def test_rejects_long_tokens_and_context_claims(self):
        self.assert_rejected(lambda c: c["attributes"].update({"access.token.lifespan": "301"}), "300")
        self.assert_rejected(lambda c: c["attributes"].pop("access.token.lifespan"), "300")
        web = self.client(self.realm, "arkaa-web")
        tenant = next(m for m in web["protocolMappers"] if m["name"] == "tenant_id")
        self.assert_rejected(lambda c: c["protocolMappers"].append(tenant), "no tenant")
        self.assert_rejected(lambda c: c.update(protocolMappers=[]), "platform audience")


if __name__ == "__main__":
    unittest.main()
