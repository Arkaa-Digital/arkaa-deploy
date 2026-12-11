#!/usr/bin/env bash
# DEP-015: report the nightly demo run as one issue. A failing run opens the issue (or comments on
# the open one); the next passing run comments and closes it. Cancelled or skipped runs change nothing.
# Env: REPO (owner/name), CONCLUSION, RUN_URL, HEAD_SHA. Needs gh with issues: write.
set -euo pipefail

title="Nightly demo run failing"
open=$(gh api "repos/$REPO/issues?state=open&per_page=100" \
  --jq ".[] | select(.pull_request == null and .title == \"$title\") | .number" | head -n 1)

case "$CONCLUSION" in
  success)
    if [[ -n "$open" ]]; then
      gh api -X POST "repos/$REPO/issues/$open/comments" -f body="Passing again: $RUN_URL" > /dev/null
      gh api -X PATCH "repos/$REPO/issues/$open" -f state=closed > /dev/null
      echo "Closed issue #$open"
    fi
    ;;
  failure | timed_out)
    if [[ -n "$open" ]]; then
      gh api -X POST "repos/$REPO/issues/$open/comments" \
        -f body="Failed again ($CONCLUSION) on ${HEAD_SHA:0:7}: $RUN_URL" > /dev/null
      echo "Commented on issue #$open"
    else
      body="The nightly demo run (latest main of arkaa-platform, arkaa-web and arkaa-deploy) ended with $CONCLUSION.

Run: $RUN_URL

The \`Show service logs on failure\` step has the last 200 lines from each container. This issue closes itself on the next passing nightly run."
      gh api -X POST "repos/$REPO/issues" -f title="$title" -f body="$body" > /dev/null
      echo "Opened the nightly demo issue"
    fi
    ;;
  *)
    echo "Run ended with $CONCLUSION; nothing to report"
    ;;
esac
