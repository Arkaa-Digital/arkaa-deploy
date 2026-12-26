#!/usr/bin/env python3
"""DEP-010: render_customer.py writes one values file per runtime; the chart keeps secrets out.

Run: python3 tests/chart.py   (helm lint/template run in CI when helm is on the PATH)
"""
import json
from pathlib import Path
import json
import shutil
import subprocess
import sys
import tempfile
import unittest

import yaml
from jsonschema import Draft202012Validator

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
        self.assertEqual(set(values["secrets"]), {"database", "identity", "migration", "services", "trust", "internalTls", "schemaMigration"})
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
                # The platform answers 401 on every path without a token, so an HTTP probe
                # would restart a healthy pod (DEP-004); the probes check the port instead.
                for probe in ("livenessProbe", "readinessProbe"):
                    self.assertEqual(container[probe]["tcpSocket"], {"port": "http"}, probe)
                for env in container.get("env", []):
                    self.assertNotIn("value", env, f"{env['name']} must come from a Secret reference")
                # DEP-004: the compact runtime reads its module list from a mounted manifest.
                maps = {d["metadata"]["name"]: d for d in docs if d["kind"] == "ConfigMap"}
                modules = maps[f"{values['name']}-modules"]["data"]
                self.assertEqual(modules["ARKAA_COMPACT_MANIFEST"], "/etc/arkaa/compact/customer.yaml")
                manifest = yaml.safe_load(maps[f"{values['name']}-manifest"]["data"]["customer.yaml"])
                self.assertEqual(manifest["profile"], "compact")
                self.assertEqual(manifest["runtimes"][0]["name"], "compact")
                self.assertEqual(manifest["runtimes"][0]["modules"], values["modules"])
                mounts = {m["name"]: m for m in container["volumeMounts"]}
                self.assertEqual(mounts["manifest"]["mountPath"], "/etc/arkaa/compact")
                self.assertTrue(mounts["manifest"]["readOnly"])
                annotations = deployment["spec"]["template"]["metadata"]["annotations"]
                self.assertRegex(annotations["checksum/config"], r"^[0-9a-f]{64}$")
                refs = [e["secretRef"] for e in container["envFrom"] if "secretRef" in e]
                self.assertIn({"name": "arkaa-compact-services", "optional": True}, refs)
        finally:
            shutil.rmtree(out)

    @unittest.skipUnless(shutil.which("helm"), "helm not installed")
    def test_trust_store_is_mounted_read_only_only_when_named(self):
        # DEP-004: a cluster whose identity directory uses a private CA names a Secret with the
        # trust store; without one the runtime keeps the JVM's default trust.
        out = Path(tempfile.mkdtemp())
        try:
            self.assertEqual(render(ROOT / "customers" / "demo.yaml", out).returncode, 0)
            values_file = sorted(out.glob("*.values.yaml"))[0]
            values = yaml.safe_load(values_file.read_text())

            def container(*extra):
                rendered = subprocess.run(
                    ["helm", "template", values["name"], str(CHART), "-f", str(values_file), *extra],
                    check=True, capture_output=True, text=True,
                ).stdout
                deployment = next(
                    d for d in yaml.safe_load_all(rendered) if d and d["kind"] == "Deployment"
                )
                spec = deployment["spec"]["template"]["spec"]
                return spec, spec["containers"][0]

            spec, plain = container()
            self.assertNotIn("trust", {m["name"] for m in plain["volumeMounts"]})
            spec, trusted = container("--set", "secrets.trust.name=arkaa-trust")
            mounts = {m["name"]: m for m in trusted["volumeMounts"]}
            self.assertEqual(mounts["trust"]["mountPath"], "/etc/arkaa/trust")
            self.assertTrue(mounts["trust"]["readOnly"])
            volumes = {v["name"]: v for v in spec["volumes"]}
            self.assertEqual(volumes["trust"]["secret"]["secretName"], "arkaa-trust")
        finally:
            shutil.rmtree(out)

    @unittest.skipUnless(shutil.which("helm"), "helm not installed")
    def test_internal_tls_key_store_is_mounted_read_only_only_when_named(self):
        # CORE-046: the compact runtime serves its internal routes over TLS from a named key store;
        # without one nothing is mounted or set, and a runtime with the document service refuses
        # to start instead of using plain HTTP.
        out = Path(tempfile.mkdtemp())
        try:
            self.assertEqual(render(ROOT / "customers" / "demo.yaml", out).returncode, 0)
            values_file = sorted(out.glob("*.values.yaml"))[0]
            values = yaml.safe_load(values_file.read_text())

            def pod(*extra):
                rendered = subprocess.run(
                    ["helm", "template", values["name"], str(CHART), "-f", str(values_file), *extra],
                    check=True, capture_output=True, text=True,
                ).stdout
                deployment = next(
                    d for d in yaml.safe_load_all(rendered) if d and d["kind"] == "Deployment"
                )
                spec = deployment["spec"]["template"]["spec"]
                return spec, spec["containers"][0]

            spec, plain = pod()
            self.assertNotIn("internal-tls", {m["name"] for m in plain["volumeMounts"]})
            self.assertNotIn("env", plain)
            spec, tls = pod("--set", "secrets.internalTls.name=arkaa-internal-tls")
            mounts = {m["name"]: m for m in tls["volumeMounts"]}
            self.assertEqual(mounts["internal-tls"]["mountPath"], "/etc/arkaa/internal-tls")
            self.assertTrue(mounts["internal-tls"]["readOnly"])
            volumes = {v["name"]: v for v in spec["volumes"]}
            self.assertEqual(volumes["internal-tls"]["secret"]["secretName"], "arkaa-internal-tls")
            self.assertEqual(
                volumes["internal-tls"]["secret"]["items"], [{"key": "keystore.p12", "path": "keystore.p12"}]
            )
            env = {e["name"]: e for e in tls["env"]}
            self.assertEqual(
                env["ARKAA_COMPACT_INTERNAL_TLS_KEY_STORE"]["value"], "/etc/arkaa/internal-tls/keystore.p12"
            )
            # The password comes from the services Secret, never from the chart.
            self.assertNotIn("ARKAA_COMPACT_INTERNAL_TLS_KEY_STORE_PASSWORD", env)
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


APPLICATION_SCHEMA = json.loads(
    (ROOT / "tests" / "fixtures" / "argocd" / "application.schema.json").read_text()
)


def assert_application(case, doc):
    """Validates a rendered Argo CD Application against the schema subset of its CRD."""
    errors = [e.message for e in Draft202012Validator(APPLICATION_SCHEMA).iter_errors(doc)]
    case.assertEqual(errors, [], doc)


class AppOfApps(unittest.TestCase):
    """DEP-011: one root Application and one child per runtime, rendered from every manifest."""

    def setUp(self):
        self.out = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.out)

    def test_every_manifest_renders_a_root_and_one_child_per_runtime(self):
        manifests = sorted((ROOT / "customers").glob("*.yaml"))
        self.assertTrue(manifests)
        for path in manifests:
            with self.subTest(manifest=path.name):
                out = self.out / path.stem
                result = render(path, out)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                manifest = yaml.safe_load(path.read_text())
                customer = manifest["customer"]
                apps = out / "argocd"
                root = yaml.safe_load((apps / "root.yaml").read_text())
                assert_application(self, root)
                self.assertEqual(root["metadata"]["name"], f"arkaa-{customer}")
                self.assertEqual(root["spec"]["source"]["path"], f"build/{customer}/argocd/apps")
                self.assertEqual(sorted(p.name for p in apps.iterdir()), ["apps", "root.yaml"])
                children = sorted(p.name for p in (apps / "apps").iterdir())
                self.assertEqual(children, sorted(f"{r['name']}.yaml" for r in manifest["runtimes"]))
                for runtime in manifest["runtimes"]:
                    child = yaml.safe_load((apps / "apps" / f"{runtime['name']}.yaml").read_text())
                    assert_application(self, child)
                    self.assertEqual(child["metadata"]["name"], f"arkaa-{customer}-{runtime['name']}")
                    self.assertEqual(child["spec"]["source"]["path"], "charts/arkaa-runtime")
                    self.assertEqual(
                        child["spec"]["destination"],
                        {"name": manifest["argocd"]["destination"], "namespace": manifest["argocd"]["namespace"]},
                    )
                    self.assertEqual(child["metadata"]["namespace"], manifest["argocd"]["controlNamespace"])
                    values = yaml.safe_load((out / f"{runtime['name']}.values.yaml").read_text())
                    self.assertEqual(child["spec"]["source"]["helm"]["valuesObject"], values)

    def test_no_cluster_urls_or_credentials_in_the_output(self):
        self.assertEqual(render(ROOT / "customers" / "demo.yaml", self.out).returncode, 0)
        for path in (self.out / "argocd").rglob("*.yaml"):
            doc = yaml.safe_load(path.read_text())
            with self.subTest(app=path.name):
                self.assertNotIn("server", doc["spec"]["destination"])
                self.assertNotRegex(path.read_text(), r"https?://(?!github\.com/)")
                self.assertNotRegex(path.read_text().lower(), r"password|token|secret\s*:")

    def test_root_folder_holds_only_children_even_for_a_runtime_named_root(self):
        result = render(ROOT / "tests" / "fixtures" / "render" / "rootcase.yaml", self.out)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        root = yaml.safe_load((self.out / "argocd" / "root.yaml").read_text())
        child = yaml.safe_load((self.out / "argocd" / "apps" / "root.yaml").read_text())
        for doc in (root, child):
            assert_application(self, doc)
        self.assertEqual(root["metadata"]["name"], "arkaa-rootcase")
        self.assertEqual(child["metadata"]["name"], "arkaa-rootcase-root")
        self.assertEqual(child["spec"]["source"]["path"], "charts/arkaa-runtime")

    def test_schema_rejects_an_unknown_or_missing_field(self):
        self.assertEqual(render(ROOT / "customers" / "demo.yaml", self.out).returncode, 0)
        root = yaml.safe_load((self.out / "argocd" / "root.yaml").read_text())
        validator = Draft202012Validator(APPLICATION_SCHEMA)
        typo = {**root, "spec": {**root["spec"], "destinaton": root["spec"]["destination"]}}
        self.assertTrue(list(validator.iter_errors(typo)))
        missing = {**root, "spec": {k: v for k, v in root["spec"].items() if k != "source"}}
        self.assertTrue(list(validator.iter_errors(missing)))

    def test_second_destination_and_namespace_come_from_the_manifest(self):
        manifest = yaml.safe_load((ROOT / "customers" / "demo.yaml").read_text())
        manifest["argocd"] = {"controlNamespace": "gitops", "destination": "site-b", "namespace": "hms-b"}
        folder = Path(tempfile.mkdtemp())
        try:
            path = folder / "demo.yaml"
            path.write_text(yaml.safe_dump(manifest))
            result = render(path, self.out)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        finally:
            shutil.rmtree(folder)
        root = yaml.safe_load((self.out / "argocd" / "root.yaml").read_text())
        child = yaml.safe_load((self.out / "argocd" / "apps" / "compact.yaml").read_text())
        for doc in (root, child):
            assert_application(self, doc)
            self.assertEqual(doc["metadata"]["namespace"], "gitops")
        # The root writes child Applications where Argo CD reads them: its own cluster. A remote
        # workload cluster changes only the child destinations.
        self.assertEqual(root["spec"]["destination"], {"name": "in-cluster", "namespace": "gitops"})
        self.assertEqual(child["spec"]["destination"]["name"], "site-b")
        self.assertEqual(child["spec"]["destination"]["namespace"], "hms-b")

    def test_manifest_without_argocd_section_renders_nothing(self):
        manifest = yaml.safe_load((ROOT / "customers" / "demo.yaml").read_text())
        del manifest["argocd"]
        folder = Path(tempfile.mkdtemp())
        try:
            path = folder / "demo.yaml"
            path.write_text(yaml.safe_dump(manifest))
            result = render(path, self.out)
        finally:
            shutil.rmtree(folder)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("argocd", result.stdout)
        self.assertEqual(list(self.out.iterdir()), [])

    def test_invalid_manifest_renders_no_applications(self):
        result = render(ROOT / "tests" / "fixtures" / "render" / "broken.yaml", self.out)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.out / "argocd").exists())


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


class SchemaMigrationJob(unittest.TestCase):
    """DEP-022: the runtime image migrates its schemas in a hook Job before the runtime starts."""

    def test_off_by_default_and_login_referenced_by_name(self):
        values = yaml.safe_load((CHART / "values.yaml").read_text())
        self.assertEqual(values["migrations"]["enabled"], False)
        self.assertEqual(set(values["secrets"]["schemaMigration"]), {"name"})
        self.assertNotEqual(values["secrets"]["schemaMigration"]["name"], values["secrets"]["services"]["name"])

    @unittest.skipUnless(shutil.which("helm"), "helm not installed")
    def test_enabled_renders_a_hook_job_with_the_runtime_image_and_manifest(self):
        image = "ghcr.io/arkaa-digital/arkaa-platform:0.1.0"
        values = ["--set", f"image={image}", "--set", "name=arkaa-compact",
                  "--set", "profile=compact", "--set-json", 'modules=["AUD","TEN","PAT"]']

        def docs(*extra):
            rendered = subprocess.run(
                ["helm", "template", "arkaa-compact", str(CHART), *values, *extra],
                check=True, capture_output=True, text=True,
            ).stdout
            return [d for d in yaml.safe_load_all(rendered) if d]

        self.assertNotIn("Job", {d["kind"] for d in docs()})
        rendered = docs("--set", "migrations.enabled=true")
        jobs = [d for d in rendered if d["kind"] == "Job"]
        self.assertEqual(len(jobs), 1)
        job = jobs[0]
        hooks = job["metadata"]["annotations"]
        self.assertEqual(hooks["helm.sh/hook"], "pre-install,pre-upgrade")
        self.assertEqual(job["spec"]["backoffLimit"], 0)
        pod = job["spec"]["template"]["spec"]
        self.assertTrue(pod["securityContext"]["runAsNonRoot"])
        self.assertFalse(pod["automountServiceAccountToken"])
        container = pod["containers"][0]
        self.assertEqual(container["image"], image)
        env = {e["name"]: e["value"] for e in container["env"]}
        self.assertEqual(env["ARKAA_COMPACT_MIGRATE"], "true")
        # The migration login comes only from its own Secret; no service Secret is loaded.
        self.assertEqual(container["envFrom"], [{"secretRef": {"name": "arkaa-schema-migration"}}])
        self.assertTrue(container["securityContext"]["readOnlyRootFilesystem"])
        self.assertIn("limits", container["resources"])
        # The Job reads the same manifest as the runtime, from a hook ConfigMap created before it.
        maps = {d["metadata"]["name"]: d for d in rendered if d["kind"] == "ConfigMap"}
        hook_map = maps["arkaa-compact-migration-manifest"]
        self.assertEqual(hook_map["metadata"]["annotations"]["helm.sh/hook"], "pre-install,pre-upgrade")
        self.assertLess(int(hook_map["metadata"]["annotations"]["helm.sh/hook-weight"]),
                        int(hooks["helm.sh/hook-weight"]))
        self.assertEqual(hook_map["data"], maps["arkaa-compact-manifest"]["data"])
        manifest = yaml.safe_load(hook_map["data"]["customer.yaml"])
        self.assertEqual(manifest["runtimes"][0]["modules"], ["AUD", "TEN", "PAT"])

    @unittest.skipUnless(shutil.which("helm"), "helm not installed")
    def test_no_job_outside_the_compact_profile(self):
        rendered = subprocess.run(
            ["helm", "template", "arkaa-x", str(CHART), "--set", "image=ghcr.io/arkaa-digital/arkaa-platform:0.1.0",
             "--set", "name=arkaa-x", "--set", "profile=distributed", "--set", "migrations.enabled=true"],
            check=True, capture_output=True, text=True,
        ).stdout
        self.assertNotIn("Job", {d["kind"] for d in yaml.safe_load_all(rendered) if d})


if __name__ == "__main__":
    unittest.main(verbosity=2)
