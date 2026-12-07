# arkaa-deploy

Docker Compose dev stack, reusable CI workflows, Helm charts, customer manifests.

Customer manifests live in `customers/`; see [docs/manifests.md](docs/manifests.md).

## Local development

Install Docker with the Compose v2 plugin and GNU Make, then run `make up`.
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
its realm role, for example `doctor`, `tenant-admin`, or `patient`. All seeded users
have the dummy password `dev-only-password`. The public `arkaa-dev` client accepts
password grants for local token tests. The admin console uses the separate
`KC_BOOTSTRAP_ADMIN_*` account defined in `.env`.

Audit records live in monthly partitions that the runtime role cannot create.
After the platform has migrated `auditservice`, run `make audit-partitions` to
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

## Licence

Copyright Arkaa Digital. All rights reserved. See [LICENSE](LICENSE); public visibility grants no right to use this code.
