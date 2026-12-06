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
        for name in ("java-build", "angular-build", "image-build", "trivy-scan", "release"):
            with self.subTest(name=name):
                self.assertIn("workflow_call", workflow(name)["on"])
                self.assertIn(f"/{name}.yml@", docs)

    def test_runner_version(self):
        for path in (ROOT / ".github/workflows").iterdir():
            if path.suffix not in (".yml", ".yaml"):
                continue
            for name, job in yaml.load(path.read_text(), Loader=yaml.BaseLoader)["jobs"].items():
                if "uses" not in job:
                    with self.subTest(workflow=path.name, job=name):
                        self.assertEqual(job["runs-on"], "ubuntu-24.04")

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
