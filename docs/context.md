# Context - arkaa-deploy

DEP-001 adds a local Docker Compose stack with PostgreSQL 17, Keycloak and its
seeded dev realm, MinIO, Valkey, and Mailpit. Kafka is enabled by the distributed
profile. See the [README](../README.md) for Make commands and smoke tests.

DEP-002 provides reusable build, image publishing, scanning, and tagged release
jobs. The [workflow guide](workflows.md) has caller examples for platform and
web. Caller cutover is pending in those repositories.

Next work is tracked in issues labelled `status:ready`.
