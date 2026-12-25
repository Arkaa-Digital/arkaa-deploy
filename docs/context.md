# Context - arkaa-deploy

DEP-001 adds a local Docker Compose stack with PostgreSQL 17, Keycloak and its
seeded dev realm, MinIO, Valkey, and Mailpit. Kafka is enabled by the distributed
profile. See the [README](../README.md) for Make commands and smoke tests.

DEP-002 provides reusable build, image publishing, scanning, and tagged release
jobs. The [workflow guide](workflows.md) has caller examples for platform and
web. Caller cutover is pending in those repositories.

DEP-005 adds a second package manager and optional post-test scripts to the
web build, with fixture runs for both package managers.

DEP-008 adds `image-check`, which builds and scans an image on pull requests
without publishing it, with a self-test against a minimal fixture image.
DEP-007 adds `scripts/create-audit-partitions.sh`, which creates audit
partitions 12 months ahead with the migration credentials and refuses a role
without DDL rights. Locally it runs as `make audit-partitions`. In clusters,
the runtime chart runs it monthly when `auditPartitions.enabled` is true (DEP-012;
off by default, enable it in the runtime that runs migrations; credentials from the
Secret `secrets.migration`, default `arkaa-migration-db`). The chart keeps a copy of
the script in `charts/arkaa-runtime/files/`, checked equal by `tests/chart.py`. This is the production path, so the platform scheduler can be
turned off (CORE-025).
DEP-006 adds the public `arkaa-web` client for local shell sign-in (code flow
with PKCE S256, localhost:4200 only) and a realm settings test in CI. Tokens
carry `tenant_id` and the `arkaa-platform` audience; the facility and permission claims that the
platform resource server reads are not seeded yet.

DEP-009 adds the customer manifest schema, a synthetic `customers/demo.yaml`,
and a checker run on every pull request; see [manifests](manifests.md).
DEP-010 adds `charts/arkaa-runtime` (Deployment, Service, ServiceAccount, module
ConfigMap; non-root, read-only root filesystem, resource limits, TCP liveness and
readiness probes on the HTTP port) and `scripts/render_customer.py`, which validates a manifest and writes one
values file per runtime. Database and identity settings come only from existing
Secrets referenced by name. CI lints and templates the chart for `customers/demo.yaml`.
DEP-011 adds the Argo CD app-of-apps: `render_customer.py` also writes a root
Application to `build/<customer>/argocd/root.yaml` and one child per runtime to
`build/<customer>/argocd/apps/`, validated against an Application schema subset; the Argo CD
namespace, destination cluster name and runtime namespace come from the manifest's `argocd`
section; see
[manifests](manifests.md). DEP-003 adds `scripts/kind-install.sh` and the `kind-install` CI job:
the demo manifest is rendered, the pinned Argo CD Application CRD (v3.1.9, sha256-checked) is
installed on a kind cluster, the root and child Applications are applied, and every object the
runtime and web charts render passes a server-side dry run in the runtime namespace. Argo CD
itself, the sync and running pods (database, identity Secrets) are not part of this check.

DEP-013 adds `charts/arkaa-web`: the shell image with `/assets/config.json` from the
manifest's `web` settings (`authority`, `clientId`, `apiBaseUrl`); see [manifests](manifests.md).

DEP-015 adds `scripts/demo.sh` and `scripts/demo.ps1` (`up`, `down`, `reset`, `status`), so the demo
needs only Docker and Git, the `demo-check` container behind `status` and the nightly demo run, and
the `demo-seed` step that loads `compose/demo/seed.sql` (synthetic tenant, facilities, number series).
The `Demo nightly alert` workflow (`scripts/nightly-demo-alert.sh`) opens one "Nightly demo run
failing" issue when the scheduled run fails, comments on it while it keeps failing and closes it on the
next passing run. The scheduled run has two daily slots (01:17 and 12:47 UTC) because scheduled
runs have started up to 15 hours late. The demo check probes facility selection and permissions,
organisation, settings, global indicators and pipelines with the demo tenant and Demo Hospital scope
headers the contract requires. The workflow service has no
pipeline list, so its probe uploads an empty definition and expects the 422 rejection (nothing is
stored). `up` (and `make demo`, which calls it) builds the images before it
starts them and tries the build up to three times, a minute apart, because download sites such as
Maven Central sometimes answer `429 Too Many Requests` on a first build.

DEP-016 adds the Arkaa sign-in theme (`compose/keycloak/themes/arkaa`, login pages and e-mails) and the
realm security defaults (password rules, 15-minute lockout after 5 failures, 30-minute reset link and
idle timeout, no remember me, reset e-mails to Mailpit); see ADR-029 in arkaa-docs. `demo status` checks
the sign-in page title; the Demo stack workflow also runs `tests/login_flows.py` (lockout, reset e-mail,
update-password page) and keeps screenshots at 360, 768 and 1440 px. No chart deploys the login server
yet: the chart work (DEP-003) mounts the same theme folder.

Next work is tracked in issues labelled `status:ready`.

DEP-004 adds `scripts/kind-integration.sh up|down` and `tests/integration_smoke.py`, run by the
Integration workflow: the runtime and web charts on a kind cluster, Keycloak reached by one
address from the browser and the pods, the service migrations applied from the platform checkout
(the compact runtime does not run them itself yet), then sign-in, facility choice and adding a
facility in the browser. The runtime chart probes its HTTP port, because the platform answers
401 on every path without a token. The smoke then signs in again as `front-office` (in its own
browser context; `ARKAA_SMOKE_REGISTRAR` overrides it), because the tenant admin has no patient
permissions, and opens Patients and registers a patient with a
unique mobile: POST /api/v1/patients answers 2xx with the id and UHID, the record reads back on
Patient details, and it is not listed in the directory, because CORE-019 gives a new record
UNKNOWN disclosure status until it is classified. While the Patients
screen is not on arkaa-web main (WEB-007), or still registers in memory without the patient
service (CORE-019), the run passes with a warning. `tests/integration_smoke_test.py` checks the
step against stub pages before the cluster starts.

DEP-017 gives the demo `tenant-admin` every administration permission built so far (users and roles,
settings, masters, number series, workflows, identity settings) in the realm and the demo seed, so
each built screen can be opened in the demo; `front-office` keeps the patient permissions only.
Apply it to an existing demo with `reset`.
DEP-018 adds the audit log (`AUD.LOG.VIEW`, `AUD.LOG.EXPORT`) and the administration export codes
(`TEN.ORG.EXPORT`, `IAM.USER.EXPORT`, `CFG.SETTINGS.EXPORT`, `CFG.NUM.EXPORT`, `MDM.MASTER.EXPORT`,
`HUB.S03.EXPORT`) to `tenant-admin`, and `PAT.PATIENT.EXPORT` to `front-office`, which gets no audit
log permission. The integration smoke reads the smoke patient's history as the registrar (record
VIEW grant) and expects its CREATE event; while the audit service is not served it warns instead.
The tenant administrator's grant list sits on the `tenant-admin` user, not on its group: Keycloak keeps
a group attribute in 255 characters and refuses the realm import above that (`tests/realm.py` checks it).
