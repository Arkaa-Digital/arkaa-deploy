"""Check customer manifests against the schema and the deployment rules."""
import copy
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import check_manifests  # noqa: E402


def demo():
    return yaml.safe_load((ROOT / "customers" / "demo.yaml").read_text())


def errors_for(manifest, file_name="demo.yaml"):
    return check_manifests.check(manifest, file_name)


class ManifestTests(unittest.TestCase):
    def assert_rejected(self, manifest, fragment, file_name="demo.yaml"):
        errors = errors_for(manifest, file_name)
        self.assertTrue(errors, "manifest was accepted")
        self.assertTrue(any(fragment in error for error in errors), errors)

    def test_demo_manifest_is_valid(self):
        self.assertEqual(errors_for(demo()), [])

    def test_every_customer_file_passes_the_command(self):
        result = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "check_manifests.py")],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("customers/demo.yaml: ok", result.stdout)

    def test_command_fails_on_an_invalid_file(self):
        with tempfile.TemporaryDirectory() as folder:
            bad = demo()
            del bad["profile"]
            (Path(folder) / "demo.yaml").write_text(yaml.safe_dump(bad))
            result = subprocess.run(
                [sys.executable, str(ROOT / "scripts" / "check_manifests.py"), folder],
                capture_output=True, text=True, check=False,
            )
        self.assertEqual(result.returncode, 1)
        self.assertIn("'profile' is a required property", result.stdout)

    def test_unknown_key_is_rejected(self):
        manifest = demo()
        manifest["replicas"] = 3
        self.assert_rejected(manifest, "Additional properties are not allowed")

    def test_unknown_profile_is_rejected(self):
        manifest = demo()
        manifest["profile"] = "hybrid"
        self.assert_rejected(manifest, "'hybrid' is not one of")

    def test_compact_and_edge_have_one_runtime(self):
        for profile in ("compact", "edge"):
            with self.subTest(profile=profile):
                manifest = demo()
                manifest["profile"] = profile
                extra = copy.deepcopy(manifest["runtimes"][0])
                extra["name"] = "second"
                manifest["runtimes"][0]["modules"].remove("HUB")
                extra["modules"] = ["HUB"]
                manifest["runtimes"].append(extra)
                self.assert_rejected(manifest, f"{profile} profile needs exactly one runtime")

    def test_module_in_two_runtimes_is_rejected(self):
        manifest = demo()
        manifest["profile"] = "standard-saas"
        extra = copy.deepcopy(manifest["runtimes"][0])
        extra["name"] = "clinical"
        extra["modules"] = ["PAT"]
        manifest["runtimes"].append(extra)
        self.assert_rejected(manifest, "module PAT is in more than one runtime")

    def test_distributed_runs_one_module_per_runtime(self):
        manifest = demo()
        manifest["profile"] = "distributed"
        self.assert_rejected(manifest, "distributed profile runs one module per runtime")

    def test_images_must_be_pinned(self):
        for image in (
            "ghcr.io/arkaa-digital/arkaa-platform:latest",
            "ghcr.io/arkaa-digital/arkaa-platform",
        ):
            with self.subTest(image=image):
                manifest = demo()
                manifest["runtimes"][0]["image"] = image
                self.assert_rejected(manifest, "is not a valid pinned reference")
        manifest = demo()
        manifest["web"]["image"] = "ghcr.io/arkaa-digital/arkaa-web:latest"
        self.assert_rejected(manifest, "web image")

    def test_web_authority_follows_the_shell_start_up_rule(self):
        """The shell refuses an issuer with credentials, a query or a fragment (DEP-013)."""
        for bad in ("http://user:pw@localhost:8080/realms/arkaa-dev",
                    "https://id.example.test/realms/arkaa?x=1",
                    "https://id.example.test/realms/arkaa#top",
                    "ftp://id.example.test/realms/arkaa",
                    "https:///realms/arkaa"):
            with self.subTest(authority=bad):
                manifest = demo()
                manifest["web"]["authority"] = bad
                self.assert_rejected(manifest, "authority")
        for good in ("http://localhost:8080/realms/arkaa-dev",
                     "https://id.example.test/realms/arkaa"):
            with self.subTest(authority=good):
                manifest = demo()
                manifest["web"]["authority"] = good
                self.assertEqual(errors_for(manifest), [])

    def test_absolute_urls_need_a_valid_host_and_numeric_port(self):
        """Values the shell cannot parse at start-up are rejected during validation."""
        cases = (
            ("authority", "http://localhost:80a/realms/arkaa-dev", "port"),
            ("authority", "http://localhost:99999/realms/arkaa-dev", "port"),
            ("authority", "http://localhost:0/realms/arkaa-dev", "port"),
            ("authority", "https://id..example.test/realms/arkaa", "host"),
            ("authority", "https://-id.example.test/realms/arkaa", "host"),
            ("authority", "https://id_example.test/realms/arkaa", "host"),
            ("apiBaseUrl", "https://api.example.test:8x/", "port"),
            ("apiBaseUrl", "https://api..example.test/", "host"),
        )
        for field, bad, fragment in cases:
            with self.subTest(**{field: bad}):
                manifest = demo()
                manifest["web"][field] = bad
                self.assert_rejected(manifest, fragment)
        for field, good in (("authority", "http://localhost:8080/realms/arkaa-dev"),
                            ("authority", "https://[::1]:8443/realms/arkaa"),
                            ("apiBaseUrl", "https://api.example.test:8443/v1/"),
                            ("apiBaseUrl", "/api/")):
            with self.subTest(**{field: good}):
                manifest = demo()
                manifest["web"][field] = good
                self.assertEqual(errors_for(manifest), [])

    def test_malformed_references_are_rejected(self):
        digest = "sha256:" + "a" * 64
        for image in (
            ":1.0.0",
            "@" + digest,
            "ghcr.io/:1.0.0",
            "ghcr.io/Arkaa-Digital/arkaa-platform:1.0.0",
            "ghcr.io//arkaa-platform:1.0.0",
            "ghcr.io/arkaa digital/arkaa-platform:1.0.0",
            "ghcr.io/arkaa-digital/arkaa-platform:-1.0",
            "ghcr.io/arkaa-digital/arkaa-platform:1.0.0:2",
            "ghcr.io/arkaa-digital/arkaa-platform@sha256:abc",
            "ghcr.io/arkaa-digital/arkaa-platform@md5:" + "a" * 32,
            "ghcr.io/arkaa-digital/arkaa-platform@" + digest + ":1.0.0",
            "ghcr.io/arkaa-digital/arkaa-platform:1.0.0\n",
            "ghcr.io/arkaa-digital/arkaa-platform:1.0.0 ",
            " ghcr.io/arkaa-digital/arkaa-platform:1.0.0",
            "ghcr.io/arkaa-digital/arkaa-platform@" + digest + "\n",
        ):
            with self.subTest(image=image):
                manifest = demo()
                manifest["runtimes"][0]["image"] = image
                self.assert_rejected(manifest, "is not a valid pinned reference")

    def test_valid_reference_forms_are_accepted(self):
        digest = "sha256:" + "b" * 64
        for image in (
            "ghcr.io/arkaa-digital/arkaa-platform:0.1.0",
            "registry.local:5000/arkaa/platform_core:2026.12.06",
            "arkaa-platform:1.0.0",
            "ghcr.io/arkaa-digital/arkaa-platform:0.1.0@" + digest,
        ):
            with self.subTest(image=image):
                manifest = demo()
                manifest["runtimes"][0]["image"] = image
                self.assertEqual(errors_for(manifest), [])

    def test_digest_pinned_image_is_accepted(self):
        manifest = demo()
        manifest["runtimes"][0]["image"] = "ghcr.io/arkaa-digital/arkaa-platform@sha256:" + "a" * 64
        self.assertEqual(errors_for(manifest), [])

    def test_runtime_names_are_unique(self):
        manifest = demo()
        manifest["profile"] = "standard-saas"
        extra = copy.deepcopy(manifest["runtimes"][0])
        manifest["runtimes"][0]["modules"].remove("HUB")
        extra["modules"] = ["HUB"]
        manifest["runtimes"].append(extra)
        self.assert_rejected(manifest, "runtime name compact is used more than once")

    def test_file_name_matches_customer_code(self):
        self.assert_rejected(demo(), "file name must be demo.yaml", file_name="other.yaml")


if __name__ == "__main__":
    unittest.main()
