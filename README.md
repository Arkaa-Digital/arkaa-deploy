# arkaa-deploy

Docker Compose dev stack, reusable CI workflows, Helm charts, customer manifests.

Customer manifests live in `customers/`; see [docs/manifests.md](docs/manifests.md).

## Local development

Install Docker with the Compose v2 plugin and GNU Make, then run `make up`
(for the demo alone, Make is not needed: see Local demo).
On first use Make copies `.env.example` to `.env`. Startup waits for every enabled service
to become healthy. The first run builds MinIO Community Edition from a pinned
upstream commit. Edit `.env` to change host ports or dummy credentials.

| Service | Default host endpoint |
| --- | --- |
| PostgreSQL 17 | `localhost:5432`, database `arkaa` |
| Keycloak | [Admin console](http://localhost:8080/admin/) and [realm discovery](http://localhost:8080/realms/arkaa-dev/.well-known/openid-configuration) |
| MinIO | `http://localhost:9000` API, [console](http://localhost:9001/) |
| Valkey | `redis://localhost:6379` |
| Mailpit | `localhost:1025` SMTP, [inbox](http://localhost:8025/) |
| Kafka (distributed) | `localhost:29092` from the host, `kafka:9092` on the Compose network |

Run `COMPOSE_PROFILES=distributed make up` to include Kafka. For host applications
using Kafka, set `ARKAA_PROFILE=distributed` and `KAFKA_BOOTSTRAP=localhost:29092`.
Use the configured host port if you override it. The MinIO console uses
`S3_ACCESS_KEY` and `S3_SECRET_KEY`. Create the bucket named by `S3_BUCKET` before
using it from a local application.

Keycloak imports `arkaa-dev` on first startup. Its `test-tenant` group supplies
tenant ID `00000000-0000-4000-8000-000000000001`. Each seeded username matches
its realm role, for example `doctor`, `tenant-admin`, or `patient`. Web shell access tokens also carry
`facility_id` and a `permissions` map, which the platform services require: only `tenant-admin`
(every administration permission built so far, tenant-wide: organisation, users and roles, settings,
masters, number series, workflows, security, audit log and exports) and `front-office` (patient
permissions including export, Demo Hospital; no audit log)
have them, through the `demo-hospital-*` subgroups, matching the demo seed. All seeded users
have the dummy password `dev-only-password` (imported as a stored hash, so it predates the password
rules below). The public `arkaa-dev` client accepts
password grants for local token tests. The admin console uses the separate
`KC_BOOTSTRAP_ADMIN_*` account defined in `.env`.

### Sign-in pages and security defaults (DEP-016)

Every sign-in page is Arkaa-branded: `compose/keycloak/themes/arkaa` holds the login pages (sign in,
forgot password, reset and update password, one-time code, locked account, error, sign-out) and the
e-mail frame. Compose mounts it read-only and the realm selects it (`loginTheme`, `emailTheme`). The
browser tab always reads "Arkaa"; colours are the approved WEB-024 tokens and Inter is bundled.

Realm defaults, adjustable later from Settings:

| Setting | Default |
|---|---|
| Password | at least 10 characters, letters and digits, not the username |
| Lockout | 15 minutes after 5 failed attempts, page says so |
| Reset link | valid 30 minutes |
| Session idle timeout | 30 minutes (same as the shell) |
| Remember me | off |

Password reset e-mails go to Mailpit (http://localhost:8025). Keycloak imports the realm only on first
start, so a demo started before DEP-016 keeps the old pages: run `reset` once, then `up`
(`status` says so when it finds the old sign-in page).

Audit records live in monthly partitions that the runtime role cannot create.
After the platform has migrated `audit_service`, run `make audit-partitions` to
create the current month and the next 12 with the database owner credentials
from `.env`. The step is safe to repeat. `bash tests/audit-partitions.sh` checks it
against any PostgreSQL server reachable through the `PG*` variables.

The public `arkaa-web` client serves the web shell at `http://localhost:4200`.
It allows only the authorization code flow with PKCE `S256` and redirects only to
that address. Run `make up`, start the shell, and sign in as any seeded user. An
existing stack imports the client only after `make reset`, because Keycloak skips
a realm that already exists. `python3 tests/realm.py` checks these client settings.

`make down` stops both profiles and preserves volumes. **`make reset` deletes
all stack volumes**, including database, realm, email, object, cache, and Kafka data.
Run `make up` again to start with fresh data and reimport the realm.

Run `bash tests/dev-stack-smoke.sh` with Bash, curl, and Python 3 to verify both
profiles, seeded user tokens, and cleanup. Stop the regular stack first or configure
different host ports in `.env`. The test deletes volumes belonging to its own project.

Owning squad: alpha. See [CONTRIBUTING.md](CONTRIBUTING.md).

## Local demo (only Docker and Git)

Runs the dev stack plus the platform compact app and the web shell on a laptop. Everything builds
inside containers: no local PostgreSQL, JDK, Node.js, Maven or Make. Synthetic data only.

Prerequisites: Docker Desktop (on Windows with the WSL 2 engine) and Git. Nothing else.

1. Clone the three repositories side by side:

   ```
   git clone https://github.com/Arkaa-Digital/arkaa-deploy.git
   git clone https://github.com/Arkaa-Digital/arkaa-platform.git
   git clone https://github.com/Arkaa-Digital/arkaa-web.git
   cd arkaa-deploy
   ```

2. Start the demo. The first run builds the images: about 5 minutes in CI, 10 to 20 minutes on a
   laptop with an empty Docker cache.

   | | Windows (PowerShell) | Mac / Linux |
   | --- | --- | --- |
   | Start | `.\scripts\demo.ps1 up` | `./scripts/demo.sh up` |
   | Check | `.\scripts\demo.ps1 status` | `./scripts/demo.sh status` |
   | Stop, keep data | `.\scripts\demo.ps1 down` | `./scripts/demo.sh down` |
   | Delete data | `.\scripts\demo.ps1 reset` | `./scripts/demo.sh reset` |

   With Make installed, `make demo`, `make demo-check`, `make demo-down` and `make demo-reset` do
   the same. If PowerShell refuses the script, run it once as
   `powershell -ExecutionPolicy Bypass -File .\scripts\demo.ps1 up`.

   Before building, `up` checks that Docker is running and that the demo ports (5432, 8080, 8081,
   9000, 9001, 6379, 1025, 8025, 4200) are free. If one is taken, it names the port and the `.env`
   setting to change, for example `POSTGRES_PORT=15432`, and stops without building.

3. Open http://localhost:4200 and sign in with password `dev-only-password` as `tenant-admin`
   (administration and workflows, under the gear icon) or `front-office` (Patients). The other realm
   users sign in but have no workspace yet.

`up` then loads the synthetic demo data in `compose/demo/seed.sql`: tenant `Demo Tenant`, two
facilities (`Demo Hospital`, `Demo Clinic`) and their number series. It seeds each table only when the
platform build ships it, keeps existing rows, and runs again after `reset`. Users and roles come from
the Keycloak realm above (`tenant-admin`, `doctor`, `front-office`, ...).

`status` prints one PASS/FAIL line per container, then checks from a container on the demo network:
the shell and its runtime configuration, an anonymous API call is refused, the sign-in page carries the
Arkaa title, logo and no server name, sign-in as the demo user
(code flow with PKCE), `GET /api/v1/me` and the screen APIs (facility selection and the permissions read with it, organisation,
settings, global indicators, workflow pipelines, each with the demo tenant and Demo Hospital in
`X-Tenant-Id` and `X-Facility-Id` as the shell sends them), and sign-out. Screen APIs print WARN
instead of FAIL while the compact build does not serve them (403 or 404; CORE-021 assembles the
auth, organisation, configuration and workflow services into compact); until then those screens show
sample data. Any other error status on a screen API is printed as is.
Exit status 1 on any FAIL.

`tests/demo-smoke.sh` brings the profile up and runs the sign-in test (`tests/demo_signin.py`). The
`Demo stack` workflow runs it and `scripts/demo.sh status` twice a day (01:17 and 12:47 UTC) and on demand from the latest
main of the three repositories, plus the arkaa-web browser test `pnpm e2e:stack` when the web
revision has it. Its `windows-checkout` job clones with `core.autocrlf=true`, as Git for Windows
does by default, and builds both demo images from those clones.

Troubleshooting

- A port is busy: set `WEB_PORT`, `COMPACT_PORT` or `KEYCLOAK_PORT` in `.env`. Sign-in expects
  Keycloak on 8080 and the shell on 4200, so change those two only together with the realm.
- Sign-in loops back to the sign-in page: run `reset`, then `up`, so Keycloak re-imports the realm
  with the demo user.
- The checkouts are elsewhere: set `PLATFORM_SRC` and `WEB_SRC` in `.env` (paths relative to
  `compose/`).
- `The image build failed (attempt 1 of 3)`: a download site such as `repo.maven.apache.org`
  answered `429 Too Many Requests`. `up` waits a minute and tries again, up to three times, and
  keeps the steps that already finished. If all three fail, wait a few minutes and run `up` again.
- On Windows the platform build stops with `./mvnw: not found`: the clone has CRLF line endings.
  Update arkaa-platform (`git pull`) and run `up` again.

## Licence

Copyright Arkaa Digital. All rights reserved. See [LICENSE](LICENSE); public visibility grants no right to use this code.
