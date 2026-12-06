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
