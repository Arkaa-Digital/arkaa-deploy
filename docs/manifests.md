# Customer manifests

Each customer has one file, `customers/<customer>.yaml`. It says which deployment
profile the customer runs, which rollout ring it is in, and which images and
modules make up each runtime. Helm charts (DEP-003) and Argo CD read their values
from this file. A release is a version bump in the file; a rollback is a revert.

| Field | Meaning |
| --- | --- |
| `customer` | Customer code, lowercase; must match the file name |
| `profile` | `compact`, `standard-saas`, `distributed` or `edge` (guide section 8.4) |
| `ring` | Rollout ring: `internal`, then `pilot`, then `general` (guide section 17.1) |
| `web.image` | Shell image, pinned to a version tag or a `sha256` digest |
| `runtimes[]` | `name`, pinned `image`, and the module codes packed into that runtime |

Rules checked on every pull request (`scripts/check_manifests.py`):

- The file matches `manifests/customer-manifest.schema.json`; unknown keys fail.
- `compact` and `edge` have exactly one runtime.
- `distributed` runs one module per runtime.
- A module is in only one runtime, and runtime names are unique.
- Images are complete, valid references (registry, lowercase repository path) pinned by a tag other than `latest`, a `sha256` digest, or both.

Check locally:

```sh
python3 -m venv .venv && .venv/bin/pip install PyYAML==6.0.3 jsonschema==4.25.1
.venv/bin/python tests/manifests.py
.venv/bin/python scripts/check_manifests.py
```

`customers/demo.yaml` is a synthetic compact customer for demos and tests.

## Rendering runtimes (DEP-010)

`scripts/render_customer.py customers/<name>.yaml [--out DIR]` validates the manifest
with the same checks as `scripts/check_manifests.py`; an invalid manifest exits non-zero
and writes nothing. A valid one gets one `<runtime>.values.yaml` per runtime (default
folder `build/<customer>/`, ignored by git) with `name`, `customer`, `profile`, the pinned
`image` and the `modules` list. Install a runtime with
`helm template arkaa-compact charts/arkaa-runtime -f build/demo/compact.values.yaml`.

## Web shell (DEP-013)

`web` in the manifest names the shell image and its runtime settings `authority` (OIDC issuer),
`clientId` (public client) and `apiBaseUrl`; all four are required. `apiBaseUrl` follows the
shell start-up rule: it ends in `/` and is a path such as `/api/` (never `//host`) or an https URL
without credentials, query or fragment. `render_customer.py` writes
`web/shell.values.yaml` (a subfolder, so a runtime named `web` keeps its own file) for `charts/arkaa-web` (Deployment, Service, ConfigMap): the settings become
`/assets/config.json`, mounted over the file in the image, so one image serves every customer
without a rebuild. Install with
`helm template arkaa-web charts/arkaa-web -f build/demo/web/shell.values.yaml`.

## Argo CD app-of-apps (DEP-011)

The same command writes `<out>/argocd/`: `root.yaml` (Application `arkaa-<customer>`, which
syncs the folder `build/<customer>/argocd/apps`) and, in `apps/`, one `<runtime>.yaml` per runtime
(the root sits outside the folder it syncs, so it never manages itself) (Application
`arkaa-<customer>-<runtime>`, chart `charts/arkaa-runtime`, that runtime's values inline as
`helm.valuesObject`). The required `argocd` section of the manifest names where they go:
`controlNamespace` (where Argo CD reads Applications, usually `argocd`), `destination` (a cluster
by its Argo CD name, `in-cluster` for the cluster Argo CD runs in) and `namespace` (where the
runtimes are installed). The root always targets `controlNamespace` on `in-cluster` (the cluster Argo CD runs in, where
it reads the child Applications); the children target `destination` and `namespace`; no cluster
URL or credential is written. `--repo-url` and `--revision` (defaults: this repository, `main`) name the Git source the
rendered folder is published to; `build/` is ignored here, so the release step commits it to that
source. Apply once with `kubectl apply -n <controlNamespace> -f build/<customer>/argocd/root.yaml`.

The chart never contains credentials. It expects two Secrets in the namespace,
named by `secrets.database.name` (default `arkaa-database`) and
`secrets.identity.name` (default `arkaa-identity`), and loads them with `envFrom`.
A runtime with profile `compact` also loads `secrets.services.name` (default
`arkaa-compact-services`): one database account per hosted service
(`ARKAA_COMPACT_SERVICES_<SERVICE>_URL`, `_USERNAME`, `_PASSWORD` for `AUDIT`, `AUTH`,
`ORGANISATION`, `CONFIGURATION`, `WORKFLOW` and `PATIENT`), the facility token signing key of
the auth service (`ARKAA_AUTH_FACILITY_KEY`, 32 bytes in Base64) and the patient identifier keys
(`ARKAA_PATIENT_KEY_VERSION`, `ARKAA_PATIENT_ENCRYPTION_KEY`, `ARKAA_PATIENT_SEARCH_KEY`, 32 bytes
each in Base64). The runtime does not start without the settings of every service its modules
need. The chart renders the module list as the compact manifest and mounts it read-only.
The auth service reads each tenant's account directory over HTTPS (`arkaa.auth.identity`,
passed as `SPRING_APPLICATION_JSON` in that Secret). When the directory uses a private CA, name a
Secret holding the trust store in `secrets.trust.name`; it is mounted read-only at
`/etc/arkaa/trust` and selected with `JAVA_TOOL_OPTIONS`. Left empty, the JVM's default trust stays.
Calls between services are HTTPS-only (CORE-046). A compact runtime that hosts the document
service needs a key store for its internal routes, issued by a throw-away CA for 127.0.0.1: name a
Secret holding `keystore.p12` in `secrets.internalTls.name`; it is mounted read-only at
`/etc/arkaa/internal-tls` and its password is `ARKAA_COMPACT_INTERNAL_TLS_KEY_STORE_PASSWORD` in
the services Secret. Without it that runtime refuses to start. In a distributed runtime the
document service's facility template listener runs only with its own database account for the
`document_service_reference` role (`ARKAA_DOCUMENT_FACILITY_TEMPLATE_CONSUMER_DATASOURCE_URL`,
`_USERNAME`, `_PASSWORD`); the patient service finds the document service through
`ARKAA_PATIENT_DOCUMENT_SERVICE_URL` (an `https://` address).
Settings the compact runtime hands to one service only (`arkaa.<service>.*`) must be named
properties, so they travel as `SPRING_APPLICATION_JSON` in the services Secret; plain
environment variables do not reach a hosted service. The patient, organisation and auth services
check every export id with the audit service (CORE-049) using their own service credential
(`arkaa.<service>.service-credentials.token-endpoint`, an `https://` token endpoint whose tokens
carry the issuer the services check, `client-id` `arkaa-<service>-service`, `secret`); the audit
service relays captured record changes for the tenants named in `arkaa.audit.identity.realms`
from the schemas in `arkaa.audit.producers`, and reads actor names with the same read-only
directory client (view-users) as the auth service. Without a credential, the internal TLS key store or
the audit module, every export id is refused (fail closed). The integration stack builds these
with `scripts/compact_settings.py` (secrets from the environment only).
Schemas (CORE-051): the database administrator runs the platform's
`config/provision-service-schemas.sql`, then the runtime image migrates the schema of every
service in its manifest with `ARKAA_COMPACT_MIGRATE=true` (it serves nothing and exits non-zero on
a failure), each as that schema's owner role through a migration login
(`ARKAA_COMPACT_MIGRATION_URL`, `_USERNAME`, `_PASSWORD`; a member of each `<schema>_owner` role
and never a service's own login; the URL carries no user, password or options parameters), and
the administrator runs the provisioning again to grant the application roles their new tables.
With `migrations.enabled=true` (off by default) the runtime chart runs the migration as a Helm
pre-install and pre-upgrade Job with the runtime image (compact profile only): the migration login
comes only from the Secret named in `secrets.schemaMigration.name` (default
`arkaa-schema-migration`), never from a service's Secret, and a failed Job stops the release. The
integration stack (`scripts/kind-integration.sh`) provisions, installs with the Job, and provisions
again.
DEP-003 will point one Argo CD application per runtime at this chart and these
values files.
