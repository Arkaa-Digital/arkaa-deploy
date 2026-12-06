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
DEP-009 adds the customer manifest schema, a synthetic `customers/demo.yaml`,
and a checker run on every pull request; see [manifests](manifests.md).
DEP-003 builds the Helm charts and Argo CD skeleton on top of it.

Next work is tracked in issues labelled `status:ready`.
