"""Static checks for the Arkaa sign-in theme and the realm security defaults (DEP-016).

Standard library only. The running-stack checks (title, lockout, reset e-mail, update-password
page, screenshots) are in tests/login_flows.py and run in the Demo stack workflow.
"""

import base64
import hashlib
import hmac
import json
import re
import unittest
from pathlib import Path

import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import login_branding  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
THEME = ROOT / "compose/keycloak/themes/arkaa"
REALM = json.loads((ROOT / "compose/keycloak/arkaa-dev-realm.json").read_text())
CSS = (THEME / "login/resources/css/arkaa.css").read_text()
DEMO_PASSWORD = b"dev-only-password"


def properties(path):
    values = {}
    for line in path.read_text().splitlines():
        if line.strip() and not line.lstrip().startswith("#"):
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip()
    return values


def css_tokens():
    root = re.search(r":root\s*\{(.*?)\n\}", CSS, re.S).group(1)
    return {name: value.lower() for name, value in re.findall(r"(--arkaa-[a-z-]+):\s*(#[0-9a-fA-F]{6})\s*;", root)}


def luminance(colour):
    def channel(value):
        value /= 255
        return value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4
    r, g, b = (int(colour[i:i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def contrast(foreground, background):
    light, dark = sorted((luminance(foreground), luminance(background)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


# (text, background) pairs the pages use; WCAG 2.2 AA asks 4.5:1 for normal-size text.
TEXT_PAIRS = [
    ("--arkaa-text", "--arkaa-background"),
    ("--arkaa-text-muted", "--arkaa-background"),
    ("--arkaa-text-muted", "--arkaa-beige"),
    ("--arkaa-brand", "--arkaa-background"),
    ("--arkaa-brand", "--arkaa-beige"),
    ("--arkaa-primary", "--arkaa-background"),
    ("--arkaa-primary-contrast", "--arkaa-primary"),
    ("--arkaa-primary-contrast", "--arkaa-primary-dark"),
    ("--arkaa-error", "--arkaa-error-soft"),
    ("--arkaa-success", "--arkaa-success-soft"),
    ("--arkaa-warning", "--arkaa-warning-soft"),
    ("--arkaa-info", "--arkaa-info-soft"),
]


class ThemeTest(unittest.TestCase):
    def test_realm_uses_the_arkaa_themes_and_name(self):
        self.assertEqual(REALM["loginTheme"], "arkaa")
        self.assertEqual(REALM["emailTheme"], "arkaa")
        self.assertEqual(REALM["displayName"], "Arkaa")
        self.assertEqual(REALM["displayNameHtml"], "Arkaa")

    def test_compose_mounts_the_theme_read_only(self):
        compose = (ROOT / "compose/dev.yml").read_text()
        self.assertIn("- ./keycloak/themes/arkaa:/opt/keycloak/themes/arkaa:ro", compose)

    def test_every_page_title_is_arkaa(self):
        template = (THEME / "login/template.ftl").read_text()
        self.assertEqual(re.findall(r"<title>(.*?)</title>", template), ['${msg("arkaaPageTitle")}'])
        messages = properties(THEME / "login/messages/messages_en.properties")
        self.assertEqual(messages["arkaaPageTitle"], "Arkaa")
        self.assertEqual(messages["loginTitle"], "Arkaa")

    def test_pages_carry_the_logo_and_only_the_arkaa_stylesheet(self):
        template = (THEME / "login/template.ftl").read_text()
        self.assertIn('${url.resourcesPath}/img/arkaa-logo.webp', template)
        self.assertTrue((THEME / "login/resources/img/arkaa-logo.webp").stat().st_size > 1000)
        login = properties(THEME / "login/theme.properties")
        self.assertEqual(login["styles"], "css/arkaa.css")
        self.assertEqual(login["darkMode"], "false")
        self.assertEqual(properties(THEME / "email/theme.properties")["parent"], "base")

    def test_no_server_name_or_powered_by_anywhere_a_user_reads(self):
        for path in THEME.rglob("*"):
            if path.suffix in (".ftl", ".properties", ".css", ".svg"):
                text = path.read_text()
                text = re.sub(r"<#--.*?-->", "", text, flags=re.S)
                text = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
                text = text.replace("parent=keycloak.v2", "").replace("import=common/keycloak", "")
                for name in login_branding.SERVER_NAMES:
                    self.assertNotIn(name, text.lower(), f"{path.relative_to(ROOT)} mentions {name!r}")

    def test_inter_font_is_bundled_with_its_licence(self):
        self.assertIn("Inter Variable", CSS)
        self.assertIn("../fonts/inter-latin-wght-normal.woff2", CSS)
        self.assertTrue((THEME / "login/resources/fonts/inter-latin-wght-normal.woff2").read_bytes().startswith(b"wOF2"))
        self.assertIn("SIL Open Font License", (THEME / "login/resources/fonts/OFL.txt").read_text())

    def test_colours_are_the_approved_tokens(self):
        tokens = css_tokens()
        self.assertEqual(tokens["--arkaa-primary"], "#bc5b00")
        self.assertEqual(tokens["--arkaa-beige"], "#f7f2ea")
        self.assertEqual(tokens["--arkaa-background"], "#ffffff")

    def test_text_colours_meet_wcag_aa_contrast(self):
        tokens = css_tokens()
        for foreground, background in TEXT_PAIRS:
            ratio = contrast(tokens[foreground], tokens[background])
            self.assertGreaterEqual(ratio, 4.5, f"{foreground} on {background}: {ratio:.2f}")

    def test_layout_has_phone_and_tablet_breakpoint(self):
        self.assertIn('name="viewport" content="width=device-width, initial-scale=1"',
                      (THEME / "login/template.ftl").read_text())
        self.assertIn("@media (min-width: 768px)", CSS)
        self.assertRegex(CSS, r"\.arkaa-card \{[^}]*max-width: 400px")

    def test_lockout_message_says_so_in_plain_words(self):
        message = properties(THEME / "login/messages/messages_en.properties")["accountTemporarilyDisabledMessage"]
        self.assertIn("locked for 15 minutes", message)

    def test_reset_e_mail_is_branded(self):
        frame = (THEME / "email/html/template.ftl").read_text()
        self.assertIn("#bc5b00", frame)
        self.assertIn("<title>Arkaa</title>", frame)
        messages = properties(THEME / "email/messages/messages_en.properties")
        self.assertEqual(messages["passwordResetSubject"], "Reset your Arkaa password")


class SecurityDefaultsTest(unittest.TestCase):
    def test_password_policy(self):
        rules = REALM["passwordPolicy"].split(" and ")
        self.assertEqual(rules, ["length(10)", "digits(1)", "regexPattern(.*[A-Za-z].*)", "notUsername(undefined)"])
        letters = re.compile(r".*[A-Za-z].*")
        self.assertTrue(letters.fullmatch("2026arkaa99"))
        self.assertFalse(letters.fullmatch("2026123456"))

    def test_lockout_for_15_minutes_after_5_failures(self):
        self.assertIs(REALM["bruteForceProtected"], True)
        self.assertIs(REALM["permanentLockout"], False)
        self.assertEqual(REALM["failureFactor"], 5)
        self.assertEqual(REALM["waitIncrementSeconds"], 900)
        self.assertEqual(REALM["maxFailureWaitSeconds"], 900)
        self.assertEqual(REALM["maxTemporaryLockouts"], 0)
        # No extra short lock for fast retries: the only lock is the 15-minute one the page announces.
        self.assertEqual(REALM["quickLoginCheckMilliSeconds"], 0)

    def test_reset_link_session_and_remember_me(self):
        self.assertEqual(REALM["actionTokenGeneratedByUserLifespan"], 30 * 60)
        self.assertEqual(REALM["ssoSessionIdleTimeout"], 30 * 60)
        self.assertIs(REALM["rememberMe"], False)
        self.assertIs(REALM["resetPasswordAllowed"], True)
        self.assertIs(REALM["registrationAllowed"], False)

    def test_reset_e_mails_go_to_mailpit(self):
        smtp = REALM["smtpServer"]
        self.assertEqual((smtp["host"], smtp["port"]), ("mailpit", "1025"))
        self.assertEqual(smtp["fromDisplayName"], "Arkaa")
        self.assertTrue(smtp["from"].endswith(".test"))

    def test_demo_users_keep_the_documented_password_as_stored_hashes(self):
        # The realm import checks plain passwords against the policy; the demo users keep their
        # documented password, so it is imported as a PBKDF2 hash. Every new or changed password
        # must meet the policy.
        for user in REALM["users"]:
            (credential,) = user["credentials"]
            self.assertNotIn("value", credential, user["username"])
            data = json.loads(credential["credentialData"])
            secret = json.loads(credential["secretData"])
            self.assertEqual(data["algorithm"], "pbkdf2-sha512")
            digest = hashlib.pbkdf2_hmac("sha512", DEMO_PASSWORD, base64.b64decode(secret["salt"]),
                                         data["hashIterations"], 64)
            self.assertTrue(hmac.compare_digest(digest, base64.b64decode(secret["value"])), user["username"])


if __name__ == "__main__":
    unittest.main()
