"""Checks for the nightly demo alert (DEP-015): a failing nightly demo run opens one issue,
later failures comment on it, and the next passing run closes it."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/nightly-demo-alert.sh"
FAKE_GH = """#!/bin/bash
args="$*"
printf '%s\\n' "${args//$'\\n'/ }" >> "$GH_LOG"
prefix="api repos/Arkaa-Digital/arkaa-deploy/issues?state=open&per_page=100&page="
if [[ "$1 $2" == "$prefix"* ]]; then
  page="${2##*page=}"
  if (( page < ${OPEN_PAGE:-1} )); then
    printf 'count 100\n'
  elif (( page == ${OPEN_PAGE:-1} )) && [[ -n "$OPEN_ISSUE" ]]; then
    printf 'count 7\n%s\n' "$OPEN_ISSUE"
  else
    printf 'count 0\n'
  fi
fi
"""


def run_alert(conclusion, open_issue="", open_page=1):
    with tempfile.TemporaryDirectory() as directory:
        gh = Path(directory) / "gh"
        gh.write_text(FAKE_GH)
        gh.chmod(0o755)
        log = Path(directory) / "log"
        log.touch()
        env = {**os.environ, "PATH": f'{directory}:{os.environ["PATH"]}', "GH_LOG": str(log),
               "OPEN_ISSUE": open_issue, "OPEN_PAGE": str(open_page), "REPO": "Arkaa-Digital/arkaa-deploy", "CONCLUSION": conclusion,
               "RUN_URL": "https://github.com/Arkaa-Digital/arkaa-deploy/actions/runs/1", "HEAD_SHA": "abc123"}
        subprocess.run(["bash", str(SCRIPT)], check=True, env=env, capture_output=True, text=True)
        return log.read_text().splitlines()


class NightlyDemoAlertTests(unittest.TestCase):
    def test_first_failure_opens_one_issue_with_the_run_link(self):
        calls = run_alert("failure")
        created = [c for c in calls if "-X POST repos/Arkaa-Digital/arkaa-deploy/issues " in c + " "]
        self.assertEqual(len(created), 1)
        self.assertIn("title=Nightly demo run failing", created[0])
        self.assertIn("actions/runs/1", created[0])

    def test_repeated_failure_comments_on_the_open_issue(self):
        calls = run_alert("timed_out", open_issue="41")
        self.assertTrue(any("issues/41/comments" in c and "actions/runs/1" in c for c in calls))
        self.assertFalse(any("-X POST repos/Arkaa-Digital/arkaa-deploy/issues " in c + " " for c in calls))

    def test_passing_run_closes_the_open_issue(self):
        calls = run_alert("success", open_issue="41")
        self.assertTrue(any("issues/41/comments" in c and "Passing again" in c for c in calls))
        self.assertTrue(any("-X PATCH repos/Arkaa-Digital/arkaa-deploy/issues/41" in c and "state=closed" in c
                            for c in calls))

    def test_alert_on_a_later_page_is_found(self):
        calls = run_alert("failure", open_issue="141", open_page=3)
        self.assertTrue(any("issues/141/comments" in c for c in calls))
        self.assertFalse(any("-X POST repos/Arkaa-Digital/arkaa-deploy/issues " in c + " " for c in calls))
        self.assertTrue(any("page=3" in c for c in calls))
        calls = run_alert("success", open_issue="141", open_page=3)
        self.assertTrue(any("-X PATCH repos/Arkaa-Digital/arkaa-deploy/issues/141" in c for c in calls))

    def test_passing_run_without_an_issue_changes_nothing(self):
        calls = run_alert("success")
        self.assertFalse([c for c in calls if "-X" in c])

    def test_cancelled_run_changes_nothing(self):
        self.assertFalse([c for c in run_alert("cancelled", open_issue="41") if "-X" in c])

    def test_demo_stack_has_two_daily_slots_far_apart(self):
        # Scheduled runs have started up to 15 hours late; a second slot keeps a fresh proof each day.
        flow = yaml.load((ROOT / ".github/workflows/demo-stack.yml").read_text(), Loader=yaml.BaseLoader)
        crons = [entry["cron"] for entry in flow["on"]["schedule"]]
        self.assertEqual(len(crons), 2)
        minutes = []
        for cron in crons:
            minute, hour, *rest = cron.split()
            self.assertEqual(rest, ["*", "*", "*"], cron)
            self.assertNotIn(minute, ("0", "30"), "busy minute")
            minutes.append(int(hour) * 60 + int(minute))
        gap = abs(minutes[0] - minutes[1])
        self.assertGreaterEqual(min(gap, 24 * 60 - gap), 8 * 60)

    def test_workflow_follows_only_the_scheduled_demo_run(self):
        path = ROOT / ".github/workflows/demo-nightly-alert.yml"
        flow = yaml.load(path.read_text(), Loader=yaml.BaseLoader)
        self.assertEqual(flow["on"]["workflow_run"]["workflows"], ["Demo stack"])
        self.assertEqual(flow["on"]["workflow_run"]["types"], ["completed"])
        job = flow["jobs"]["alert"]
        self.assertIn("github.event.workflow_run.event == 'schedule'", job["if"])
        self.assertEqual(job["permissions"], {"contents": "read", "issues": "write"})
        step = job["steps"][-1]
        self.assertIn("scripts/nightly-demo-alert.sh", step["run"])
        # Event values reach the script only through env, never inline in the shell text.
        self.assertNotIn("${{", step["run"])


if __name__ == "__main__":
    unittest.main()
