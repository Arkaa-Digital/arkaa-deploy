# Context - arkaa-deploy

DEP-001 adds a local Docker Compose stack with PostgreSQL 17, Keycloak and its
seeded dev realm, MinIO, Valkey, and Mailpit. Kafka is enabled by the distributed
profile. See the [README](../README.md) for Make commands and smoke tests.

DEP-002 provides reusable build, image publishing, scanning, and tagged release
jobs. The [workflow guide](workflows.md) has caller examples for platform and
web. Caller cutover is pending in those repositories.

DEP-005 adds a second package manager and optional post-test scripts to the
web build, with fixture runs for both package managers.

DEP-006 adds the public `arkaa-web` client for local shell sign-in (code flow
with PKCE S256, localhost:4200 only) and a realm settings test in CI. Tokens
carry `tenant_id` only; the audience, facility and permission claims that the
platform resource server reads are not seeded yet.

Next work is tracked in issues labelled `status:ready`.
