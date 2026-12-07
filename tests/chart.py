#!/usr/bin/env python3
"""DEP-010: render_customer.py writes one values file per runtime; the chart keeps secrets out.

Run: python3 tests/chart.py   (helm lint/template run in CI when helm is on the PATH)
"""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[1]
RENDER = ROOT / "scripts" / "render_customer.py"
CHART = ROOT / "charts" / "arkaa-runtime"


def render(manifest, out):
    return subprocess.run(
        [sys.executable, str(RENDER), str(manifest), "--out", str(out)],
        capture_output=True, text=True,
    )


class RenderCustomer(unittest.TestCase):
    def setUp(self):
        self.out = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.out)

    def test_writes_one_values_file_per_runtime_with_pinned_image(self):
        result = render(ROOT / "customers" / "demo.yaml", self.out)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        manifest = yaml.safe_load((ROOT / "customers" / "demo.yaml").read_text())
        files = sorted(p.name for p in self.out.glob("*.yaml"))
        self.assertEqual(files, sorted(f"{r['name']}.values.yaml" for r in manifest["runtimes"]))
        for runtime in manifest["runtimes"]:
            values = yaml.safe_load((self.out / f"{runtime['name']}.values.yaml").read_text())
            self.assertEqual(values["image"], runtime["image"])
            self.assertEqual(values["modules"], runtime["modules"])
            self.assertEqual(values["profile"], manifest["profile"])
            self.assertEqual(values["customer"], manifest["customer"])

    def test_invalid_manifest_exits_non_zero_and_renders_nothing(self):
        bad = ROOT / "tests" / "fixtures" / "render" / "broken.yaml"
        result = render(bad, self.out)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(list(self.out.iterdir()), [])

    def test_runtime_name_ending_in_hyphen_renders_nothing(self):
        folder = Path(tempfile.mkdtemp())
        try:
            manifest = yaml.safe_load((ROOT / "customers" / "demo.yaml").read_text())
            manifest["runtimes"][0]["name"] = "compact-"
            path = folder / "demo.yaml"
            path.write_text(yaml.safe_dump(manifest))
            result = render(path, self.out)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("compact-", result.stdout)
            self.assertEqual(list(self.out.iterdir()), [])
        finally:
            shutil.rmtree(folder)


class ChartSource(unittest.TestCase):
    def test_no_secret_objects_or_inline_credentials(self):
        for path in (CHART / "templates").glob("*"):
            text = path.read_text()
            with self.subTest(template=path.name):
                self.assertNotIn("kind: Secret", text)
                self.assertNotRegex(text.lower(), r"password\s*:")
        values = yaml.safe_load((CHART / "values.yaml").read_text())
        self.assertEqual(set(values["secrets"]), {"database", "identity", "migration"})
        for ref in values["secrets"].values():
            self.assertEqual(set(ref), {"name"})

    @unittest.skipUnless(shutil.which("helm"), "helm not installed")
    def test_helm_renders_pinned_image_and_no_secret_values(self):
        out = Path(tempfile.mkdtemp())
        try:
            self.assertEqual(render(ROOT / "customers" / "demo.yaml", out).returncode, 0)
            for values_file in sorted(out.glob("*.values.yaml")):
                values = yaml.safe_load(values_file.read_text())
                subprocess.run(["helm", "lint", str(CHART), "-f", str(values_file)], check=True)
                rendered = subprocess.run(
                    ["helm", "template", values["name"], str(CHART), "-f", str(values_file)],
                    check=True, capture_output=True, text=True,
                ).stdout
                docs = [d for d in yaml.safe_load_all(rendered) if d]
                kinds = {d["kind"] for d in docs}
                self.assertEqual(kinds, {"Deployment", "Service", "ServiceAccount", "ConfigMap"})
                deployment = next(d for d in docs if d["kind"] == "Deployment")
                container = deployment["spec"]["template"]["spec"]["containers"][0]
                self.assertEqual(container["image"], values["image"])
                self.assertTrue(container["securityContext"]["readOnlyRootFilesystem"])
                for env in container.get("env", []):
                    self.assertNotIn("value", env, f"{env['name']} must come from a Secret reference")
        finally:
            shutil.rmtree(out)


WEB_CHART = ROOT / "charts" / "arkaa-web"


class WebDeployment(unittest.TestCase):
    """DEP-013: the web shell image with /assets/config.json from the customer manifest."""

    def setUp(self):
        self.out = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.out)

    def test_writes_web_values_with_runtime_config_from_the_manifest(self):
        result = render(ROOT / "customers" / "demo.yaml", self.out)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        manifest = yaml.safe_load((ROOT / "customers" / "demo.yaml").read_text())
        values = yaml.safe_load((self.out / "web" / "shell.values.yaml").read_text())
        self.assertEqual(values["name"], "arkaa-web")
        self.assertEqual(values["image"], manifest["web"]["image"])
        self.assertEqual(
            values["config"],
            {k: manifest["web"][k] for k in ("authority", "clientId", "apiBaseUrl")},
        )

    def test_runtime_named_web_keeps_its_own_values_file(self):
        result = render(ROOT / "tests" / "fixtures" / "render" / "webcase.yaml", self.out)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        runtime = yaml.safe_load((self.out / "web.values.yaml").read_text())
        shell = yaml.safe_load((self.out / "web" / "shell.values.yaml").read_text())
        self.assertEqual(runtime["name"], "arkaa-web")
        self.assertEqual(runtime["modules"], ["TEN"])
        self.assertEqual(shell["image"], "ghcr.io/arkaa-digital/arkaa-web:0.1.0")
        self.assertIn("config", shell)

    def test_manifest_without_web_settings_renders_nothing(self):
        folder = Path(tempfile.mkdtemp())
        try:
            manifest = yaml.safe_load((ROOT / "customers" / "demo.yaml").read_text())
            del manifest["web"]["authority"]
            path = folder / "demo.yaml"
            path.write_text(yaml.safe_dump(manifest))
            result = render(path, self.out)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("authority", result.stdout)
            self.assertEqual(list(self.out.iterdir()), [])
        finally:
            shutil.rmtree(folder)

    def test_api_base_the_shell_would_refuse_renders_nothing(self):
        """Same rule as the shell start-up check: ends in '/', a path (not //host) or https URL."""
        manifest = yaml.safe_load((ROOT / "customers" / "demo.yaml").read_text())
        for bad in ("/api", "//api.example.test/", "https://api.example.test",
                    "https://user:pw@api.example.test/", "/api/?x=1/", "api/"):
            with self.subTest(apiBaseUrl=bad):
                folder = Path(tempfile.mkdtemp())
                out = Path(tempfile.mkdtemp())
                try:
                    manifest["web"]["apiBaseUrl"] = bad
                    path = folder / "demo.yaml"
                    path.write_text(yaml.safe_dump(manifest))
                    result = render(path, out)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("apiBaseUrl", result.stdout + result.stderr)
                    self.assertEqual(list(out.iterdir()), [])
                finally:
                    shutil.rmtree(folder)
                    shutil.rmtree(out)
        for good in ("/", "/api/", "https://api.example.test/v1/"):
            with self.subTest(apiBaseUrl=good):
                folder = Path(tempfile.mkdtemp())
                out = Path(tempfile.mkdtemp())
                try:
                    manifest["web"]["apiBaseUrl"] = good
                    path = folder / "demo.yaml"
                    path.write_text(yaml.safe_dump(manifest))
                    self.assertEqual(render(path, out).returncode, 0)
                finally:
                    shutil.rmtree(folder)
                    shutil.rmtree(out)

    @unittest.skipUnless(shutil.which("helm"), "helm not installed")
    def test_helm_mounts_config_json_and_hardens_the_pod(self):
        self.assertEqual(render(ROOT / "customers" / "demo.yaml", self.out).returncode, 0)
        values_file = self.out / "web" / "shell.values.yaml"
        values = yaml.safe_load(values_file.read_text())
        subprocess.run(["helm", "lint", str(WEB_CHART), "-f", str(values_file)], check=True)
        rendered = subprocess.run(
            ["helm", "template", "arkaa-web", str(WEB_CHART), "-f", str(values_file)],
            check=True, capture_output=True, text=True,
        ).stdout
        docs = [d for d in yaml.safe_load_all(rendered) if d]
        self.assertEqual({d["kind"] for d in docs}, {"Deployment", "Service", "ConfigMap"})
        config = next(d for d in docs if d["kind"] == "ConfigMap")
        self.assertEqual(json.loads(config["data"]["config.json"]), values["config"])
        pod = next(d for d in docs if d["kind"] == "Deployment")["spec"]["template"]["spec"]
        container = pod["containers"][0]
        self.assertEqual(container["image"], values["image"])
        self.assertTrue(pod["securityContext"]["runAsNonRoot"])
        self.assertTrue(container["securityContext"]["readOnlyRootFilesystem"])
        self.assertIn("limits", container["resources"])
        self.assertIn("readinessProbe", container)
        mount = next(m for m in container["volumeMounts"] if m["name"] == "config")
        self.assertEqual(mount["mountPath"], "/usr/share/nginx/html/assets/config.json")
        self.assertEqual(mount["subPath"], "config.json")


class AuditPartitionsJob(unittest.TestCase):
    """DEP-012: the monthly audit-partition CronJob lives in the runtime chart, off by default."""

    def test_chart_carries_the_same_script_as_scripts(self):
        self.assertEqual(
            (CHART / "files" / "create-audit-partitions.sh").read_bytes(),
            (ROOT / "scripts" / "create-audit-partitions.sh").read_bytes(),
        )
        self.assertFalse((ROOT / "k8s" / "audit-partitions-cronjob.yaml").exists())

    def test_off_by_default_and_secret_referenced_by_name(self):
        values = yaml.safe_load((CHART / "values.yaml").read_text())
        self.assertEqual(values["auditPartitions"]["enabled"], False)
        self.assertEqual(set(values["secrets"]["migration"]), {"name"})

    @unittest.skipUnless(shutil.which("helm"), "helm not installed")
    def test_enabled_renders_one_cronjob_disabled_renders_none(self):
        values = ["--set", "image=ghcr.io/arkaa-digital/arkaa-platform:0.1.0", "--set", "name=arkaa-compact"]

        def kinds(*extra):
            rendered = subprocess.run(
                ["helm", "template", "arkaa-compact", str(CHART), *values, *extra],
                check=True, capture_output=True, text=True,
            ).stdout
            return [d for d in yaml.safe_load_all(rendered) if d]

        self.assertNotIn("CronJob", {d["kind"] for d in kinds()})
        docs = kinds("--set", "auditPartitions.enabled=true")
        jobs = [d for d in docs if d["kind"] == "CronJob"]
        self.assertEqual(len(jobs), 1)
        job = jobs[0]
        self.assertEqual(job["spec"]["schedule"], "17 1 1 * *")
        self.assertEqual(job["spec"]["concurrencyPolicy"], "Forbid")
        pod = job["spec"]["jobTemplate"]["spec"]["template"]["spec"]
        self.assertTrue(pod["securityContext"]["runAsNonRoot"])
        container = pod["containers"][0]
        self.assertEqual(container["envFrom"], [{"secretRef": {"name": "arkaa-migration-db"}}])
        self.assertTrue(container["securityContext"]["readOnlyRootFilesystem"])
        self.assertIn("limits", container["resources"])
        script = next(d for d in docs if d["kind"] == "ConfigMap" and d["metadata"]["name"].endswith("-audit-partitions"))
        self.assertEqual(
            script["data"]["create-audit-partitions.sh"],
            (ROOT / "scripts" / "create-audit-partitions.sh").read_text(),
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
