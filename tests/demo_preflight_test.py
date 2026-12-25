"""Behaviour of the demo pre-flight checks (DEP-015): a clear message before a long build fails.

Runs scripts/demo.sh (and scripts/demo.ps1 where PowerShell is installed) against a stub
docker command, so no Docker daemon is needed. The stub hands "compose ... config" to the real
docker compose, so the ports come from the same configuration as the start.
"""

import os
from pathlib import Path
import shutil
import socket
import stat
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
REAL_DOCKER = shutil.which("docker") or ""


def compose_available():
    if not REAL_DOCKER:
        return False
    return subprocess.run([REAL_DOCKER, "compose", "version"], capture_output=True).returncode == 0
PORT_VARS = ("POSTGRES_PORT", "KEYCLOAK_PORT", "MINIO_API_PORT", "MINIO_CONSOLE_PORT",
             "VALKEY_PORT", "SMTP_PORT", "MAILPIT_PORT", "COMPACT_PORT", "WEB_PORT")

STUB = """#!/bin/sh
echo "$*" >> "$STUB_LOG"
case "$1" in
  info) exit "${STUB_INFO_EXIT:-0}" ;;
esac
case "$*" in
  *" config"|*" config "*) exec "$STUB_REAL_DOCKER" "$@" ;;
  *" build"|*" build "*)
    builds=$(($(cat "$STUB_LOG.builds" 2>/dev/null || echo 0) + 1))
    echo "$builds" > "$STUB_LOG.builds"
    [ "$builds" -gt "${STUB_BUILD_FAILS:-0}" ] || { echo "failed to solve: 429 Too Many Requests" >&2; exit 1; } ;;
  *" ps -q"*) [ -n "$STUB_RUNNING" ] && echo 0123456789ab ;;
esac
exit 0
"""


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Preflight:
    def __init__(self, runner):
        self.runner = runner

    def run(self, info_exit=0, running=False, busy=None, env_file_line=None, build_fails=0):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "scripts").mkdir()
            for name in ("demo.sh", "demo.ps1", "env-secrets.sh"):
                shutil.copy(ROOT / "scripts" / name, tmp / "scripts" / name)
            shutil.copy(ROOT / ".env.example", tmp / ".env.example")
            shutil.copytree(ROOT / "compose", tmp / "compose")
            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            docker = bin_dir / "docker"
            docker.write_text(STUB)
            docker.chmod(docker.stat().st_mode | stat.S_IEXEC)
            log = tmp / "docker.log"
            log.touch()
            env = dict(os.environ, PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
                       STUB_LOG=str(log), STUB_INFO_EXIT=str(info_exit), STUB_REAL_DOCKER=REAL_DOCKER,
                       STUB_RUNNING="1" if running else "", STUB_BUILD_FAILS=str(build_fails),
                       DEMO_BUILD_RETRY_DELAY="0")
            for var in PORT_VARS:
                env[var] = str(free_port())
            listener = None
            if busy:
                listener = socket.socket()
                listener.bind(("127.0.0.1", 0))
                listener.listen()
                env[busy] = str(listener.getsockname()[1])
            if env_file_line:
                # The value comes only from .env, in a form compose accepts: quotes, a comment.
                var = env_file_line.split("=")[0]
                line = env_file_line.replace("{port}", env.pop(var))
                (tmp / ".env").write_text((tmp / ".env.example").read_text() + line + "\n")
            try:
                result = subprocess.run(self.runner(tmp), env=env, capture_output=True, text=True, timeout=120)
            finally:
                if listener:
                    listener.close()
            return result, log.read_text(), env


@unittest.skipUnless(compose_available(), "docker compose is not installed")
class DemoShPreflightTest(unittest.TestCase):
    preflight = Preflight(lambda tmp: ["bash", str(tmp / "scripts/demo.sh"), "up"])

    def started(self, log):
        return any(" up -d " in line for line in log.splitlines())

    def test_up_stops_with_a_clear_message_when_docker_is_not_running(self):
        result, log, _ = self.preflight.run(info_exit=1)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("Docker is not running", result.stderr)
        self.assertFalse(self.started(log))

    def test_up_names_a_busy_port_and_the_env_setting_to_change(self):
        result, log, env = self.preflight.run(busy="WEB_PORT")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn(f"Port {env['WEB_PORT']} (web) is already in use", result.stderr)
        self.assertIn("WEB_PORT=", result.stderr)
        self.assertFalse(self.started(log))

    def test_up_reads_a_quoted_port_from_the_env_file_like_compose(self):
        for line in ('WEB_PORT="{port}"', "WEB_PORT={port} # local clash"):
            with self.subTest(line=line):
                result, log, env = self.preflight.run(busy="WEB_PORT", env_file_line=line)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn("is already in use", result.stderr)
                self.assertIn("WEB_PORT=", result.stderr)
                self.assertFalse(self.started(log))

    def test_up_starts_the_demo_when_docker_runs_and_ports_are_free(self):
        result, log, _ = self.preflight.run()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(self.started(log))

    def builds(self, log):
        return [line for line in log.splitlines() if line.endswith(" build")]

    def test_up_builds_the_images_before_it_starts_the_demo(self):
        result, log, _ = self.preflight.run()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(self.builds(log)), 1)
        lines = log.splitlines()
        build = next(i for i, line in enumerate(lines) if line.endswith(" build"))
        start = next(i for i, line in enumerate(lines) if " up -d " in line)
        self.assertLess(build, start)

    def test_up_tries_the_build_again_when_a_download_site_refuses(self):
        result, log, _ = self.preflight.run(build_fails=2)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(self.builds(log)), 3)
        self.assertIn("attempt 1 of 3", result.stderr)
        self.assertIn("attempt 2 of 3", result.stderr)
        self.assertTrue(self.started(log))

    def test_up_retries_when_the_failed_build_writes_to_stderr(self):
        # The stub prints the download error on stderr before it exits nonzero, as docker does.
        result, log, _ = self.preflight.run(build_fails=1)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(self.builds(log)), 2)
        self.assertIn("429 Too Many Requests", result.stdout + result.stderr)
        self.assertIn("attempt 1 of 3", result.stderr)
        self.assertTrue(self.started(log))

    def test_up_stops_with_a_clear_message_after_three_failed_builds(self):
        result, log, _ = self.preflight.run(build_fails=5)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(len(self.builds(log)), 3)
        self.assertIn("did not build after 3 attempts", result.stderr)
        self.assertFalse(self.started(log))

    def test_up_again_on_a_running_demo_skips_the_port_check(self):
        result, log, _ = self.preflight.run(running=True, busy="POSTGRES_PORT")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(self.started(log))


@unittest.skipUnless(shutil.which("pwsh"), "PowerShell is not installed")
class DemoPs1PreflightTest(DemoShPreflightTest):
    preflight = Preflight(lambda tmp: ["pwsh", "-NoProfile", "-File", str(tmp / "scripts/demo.ps1"), "up"])


class PowerShellStderrTest(unittest.TestCase):
    def test_docker_stderr_cannot_stop_the_script(self):
        # Windows PowerShell 5.1 turns redirected native stderr into errors; 'Stop' would end the script.
        script = (ROOT / "scripts" / "demo.ps1").read_text()
        body = script.split("function Invoke-Compose", 1)[1].split("\n}", 1)[0]
        self.assertIn("$ErrorActionPreference = 'Continue'", body)
        self.assertIn("2>&1", body)


class PreflightPortListTest(unittest.TestCase):
    def test_both_scripts_check_every_published_demo_port(self):
        for name in ("demo.sh", "demo.ps1"):
            script = (ROOT / "scripts" / name).read_text()
            for var in PORT_VARS:
                self.assertIn(var, script, f"{name}: {var}")


if __name__ == "__main__":
    unittest.main()
