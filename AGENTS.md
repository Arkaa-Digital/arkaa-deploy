# AGENTS.md - rules for Claude, Codex and humans (same file in every Arkaa repo)

Read this file and docs/context.md before anything else. Do not load the whole guide; open only what your issue links.

## What this repo is
See README.md (one paragraph) and docs/context.md (current state, updated by every story).

## How you pick work
1. Work only on the GitHub issue you were given, or the top issue labelled `status:ready` + your lane (`lane:claude` or `lane:codex`) in THIS repo.
2. Move it to `status:in-progress` and assign yourself (comment "taken by <agent> <date>").
3. One issue = one branch `story/<ID>-<short-slug>` = one pull request. Keep the diff under ~400 lines; if bigger, split and say so in the issue.

## How you build
- Tests first from the acceptance criteria. A story is done when CI is green, not when it compiles.
- Follow conventions in arkaa-docs/conventions (layout, naming, API, events, database). Hexagonal layout; domain has no framework imports.
- Contract first: change contracts/openapi.yaml or asyncapi.yaml before code. Never break a published contract.
- Database: Flyway, forward-only, schema = <name>service, tables per the data dictionary, audit columns always.
- No secrets in code. No personal data in logs, fixtures or prompts (use synthetic data).

## When you are stuck (never guess on clinical, financial or security rules)
- Write the question in the issue, add label `status:blocked` + `needs-human`, stop, and pick the next ready issue.
- Two red CI runs with the same cause: stop, paste the error in the issue, label `status:blocked`.

## Finishing
- PR title `<ID> <title>`, body uses the PR template, links the issue (`Closes #n`).
- Update docs/context.md (max 1 page: what exists now, what is next).
- Append 5 lines to arkaa-docs/ops/agent-log.md via PR comment summary: story, result, PR, time, open questions.
- Label PR `auto-merge-ok` only if the issue does not carry `needs-human`.

## Never
- Edit another repo, CI config, AGENTS.md, released migrations or contracts unless the issue says so.
- Merge your own PR without the other agent's review. Force-push to main. Disable tests.
