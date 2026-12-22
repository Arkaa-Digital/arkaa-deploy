"""Check the reusable workflow contracts and exercise release validation."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[1]


def workflow(name):
    path = ROOT / ".github" / "workflows" / f"{name}.yml"
    return yaml.load(path.read_text(), Loader=yaml.BaseLoader)


class WorkflowTests(unittest.TestCase):
    def test_public_workflows(self):
        docs = (ROOT / "docs/workflows.md").read_text()
        for name in ("java-build", "angular-build", "image-build", "image-check", "trivy-scan", "release"):
            with self.subTest(name=name):
                self.assertIn("workflow_call", workflow(name)["on"])
                self.assertIn(f"/{name}.yml@", docs)

    def test_runtime_versions(self):
        for name, version in (("java", "25"), ("node", "24")):
            job = "java-build" if name == "java" else "angular-build"
            steps = workflow(job)["jobs"]["build"]["steps"]
            setup = next(step for step in steps if f"actions/setup-{name}@" in step.get("uses", ""))
            self.assertEqual(setup["with"][f"{name}-version"], version)

    def test_angular_build_inputs(self):
        inputs = workflow("angular-build")["on"]["workflow_call"]["inputs"]
        self.assertEqual(inputs["package-manager"]["default"], "npm")
        self.assertEqual(inputs["extra-scripts"]["default"], "")
        docs = (ROOT / "docs/workflows.md").read_text()
        self.assertIn("package-manager: pnpm", docs)
        self.assertIn("extra-scripts: lint format:check e2e", docs)

    def test_image_handoff(self):
        image = workflow("image-build")
        self.assertIn("image", image["on"]["workflow_call"]["outputs"])
        self.assertEqual(image["jobs"]["build"]["permissions"]["packages"], "write")
        scan = workflow("trivy-scan")
        self.assertEqual(scan["on"]["workflow_call"]["inputs"]["image"]["required"], "true")
        self.assertEqual(scan["jobs"]["scan"]["permissions"]["packages"], "read")
        steps = scan["jobs"]["scan"]["steps"]
        trivy = next(step for step in steps if "trivy-action@" in step.get("uses", ""))
        self.assertEqual(trivy["with"]["exit-code"], "1")

    def test_kind_install_of_the_rendered_app_of_apps(self):
        """DEP-003: the rendered demo app-of-apps and charts are applied to a kind cluster in CI."""
        job = workflow("workflow-checks")["jobs"]["kind-install"]
        self.assertEqual(job["permissions"], {"contents": "read"})
        run = "\n".join(step.get("run", "") for step in job["steps"])
        self.assertIn("kind/releases/download/v0.29.0/kind-linux-amd64", run)
        self.assertIn("sha256sum --check", run)
        self.assertIn("bash scripts/kind-install.sh", run)
        script = (ROOT / "scripts" / "kind-install.sh").read_text()
        self.assertIn("argo-cd/v3.1.9/manifests/crds/application-crd.yaml", script)
        self.assertIn("sha256sum --check", script)
        self.assertIn("--dry-run=server", script)
        self.assertNotIn("kind: Secret", script)

    def test_image_check_never_publishes(self):
        check = workflow("image-check")
        inputs = check["on"]["workflow_call"]["inputs"]
        self.assertEqual(inputs["context"]["default"], ".")
        self.assertEqual(inputs["dockerfile"]["default"], "Dockerfile")
        job = check["jobs"]["check"]
        self.assertEqual(job["permissions"], {"contents": "read"})
        steps = job["steps"]
        self.assertFalse([s for s in steps if "login-action@" in s.get("uses", "")])
        build = next(s for s in steps if "build-push-action@" in s.get("uses", ""))
        self.assertEqual(build["with"]["push"], "false")
        self.assertEqual(build["with"]["load"], "true")
        trivy = next(s for s in steps if "trivy-action@" in s.get("uses", ""))
        self.assertEqual(trivy["with"]["image-ref"], build["with"]["tags"])
        self.assertEqual(trivy["with"]["severity"], "HIGH,CRITICAL")
        self.assertEqual(trivy["with"]["exit-code"], "1")
        for step in steps:
            if "uses" in step:
                with self.subTest(uses=step["uses"]):
                    self.assertRegex(step["uses"], r"@[0-9a-f]{40}$")

    def test_image_check_self_test(self):
        jobs = workflow("image-check-self-test")["jobs"]
        self.assertEqual(jobs["check"]["uses"], "./.github/workflows/image-check.yml")
        dockerfile = ROOT / jobs["check"]["with"]["dockerfile"]
        self.assertTrue(dockerfile.is_file())

    def test_semver_release(self):
        script = workflow("release")["jobs"]["release"]["steps"][0]["run"]
        with tempfile.TemporaryDirectory() as directory:
            gh = Path(directory) / "gh"
            gh.write_text('#!/bin/bash\n[[ "$1 $2" == "release create" ]] || exit 1\nprintf "%s\\n" "$@"\n')
            gh.chmod(0o755)
            env = {**os.environ, "PATH": f'{directory}:{os.environ["PATH"]}', "GITHUB_REF_TYPE": "tag"}
            for tag, prerelease in (("v1.2.3", False), ("v1.2.3-rc.1+build.5", True)):
                with self.subTest(tag=tag):
                    result = subprocess.run(["bash", "-e", "-c", script], check=True,
                                            env={**env, "GITHUB_REF_NAME": tag}, capture_output=True, text=True)
                    self.assertIn("--verify-tag", result.stdout)
                    self.assertEqual("--prerelease" in result.stdout, prerelease)
            for ref_type, tag in (("branch", "v1.2.3"), ("tag", "v01.2.3"), ("tag", "v1.2.3-01"),
                                  ("tag", "v1.2"), ("tag", "v1.2.3+")):
                with self.subTest(ref_type=ref_type, tag=tag):
                    result = subprocess.run(["bash", "-e", "-c", script], capture_output=True,
                                            env={**env, "GITHUB_REF_TYPE": ref_type, "GITHUB_REF_NAME": tag})
                    self.assertNotEqual(result.returncode, 0)
                    self.assertEqual(result.stdout, b"")


if __name__ == "__main__":
    unittest.main()
