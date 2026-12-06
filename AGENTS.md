# AGENTS.md - working rules for every contributor (same file in every Arkaa repo)

Read this file and docs/context.md first. The binding standards are in Arkaa-Digital/arkaa-docs `docs/standards/` (00 principles, 01 frontend, 02 backend, 03 database) with agreed deviations in ADR-026, ADR-027 and ADR-028. A change that breaks a standard is rejected. Open only the specs your issue links.

## What this repo is
See README.md and docs/context.md (current state, updated by every story).

## Teams
- `squad:alpha`: web (arkaa-web), docs, operations, deploy.
- `squad:beta`: Java platform (arkaa-platform, module template).
- Two-key rule: a PR merges only when CI is green and a reviewer from the OTHER squad has reviewed it with no blocking findings ("Review (squad alpha):" / "Review (squad beta):").

## How you pick work
1. Take the lowest-ID issue in your squad labelled `status:ready`, without `needs-human` or `hold:design`, with no open PR and no branch commit in the last 60 minutes.
2. Label it `status:in-progress` (labels only, no claim comments).
3. One issue = one branch `feature/<ID>-<slug>` (or `fix/<ID>-<slug>`) = one pull request. Keep the diff under ~400 lines; split if bigger.

## How you build
- Tests first from the acceptance criteria. Done = CI green and Definition of Done in standards/00 §6 met.
- Commits and squash titles use Conventional Commits with the story ID: `feat(<scope>): <ID> <summary>`.
- Contract first: change the OpenAPI/AsyncAPI contract before code; never break a published contract.
- Database: Flyway, forward-only, schema `<name>_service`, migrations `V<yyyyMMddHHmm>__<verb>_<object>.sql`, mandatory columns and RLS per standards/03.
- Frontend: plug-in model per ADR-027; inside, the layout and rules of standards/01. Screens labelled `hold:design` wait for the approved design.
- No secrets in code. No personal data in code, fixtures, logs or examples (synthetic data only).
- Neutral engineering language everywhere; commit identity "Arkaa Engineering <engineering@arkaadigital.com>".

## When you are stuck (never guess clinical, financial or security rules)
- Write the question with a recommended answer in the issue, add `status:blocked` + `needs-human`, then take the next ready issue.
- Two red CI runs with the same cause: paste the error in the issue, label `status:blocked`.

## Finishing
- PR title `feat(<scope>): <ID> <title>`, body links the issue (`Closes Arkaa-Digital/<repo>#<n>`) and lists 2-5 demo steps.
- Update docs/context.md (max one page: what exists now, what is next).
- `approval:pramod` PRs are never merged by contributors.

## Never
- Edit another repo or released contracts unless the issue says so.
- Merge your own PR. Force-push to main. Disable or skip tests.
