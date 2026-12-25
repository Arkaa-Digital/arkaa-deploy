# Reusable workflows

Call these workflows at job level. They run against the caller's repository
and use its token. Replace `<deploy-ref>` with a reviewed commit SHA or an
approved release tag from this repository. If the repository is private,
enable workflow access for the calling repositories in its Actions settings.

| Workflow | Behavior | Inputs and outputs |
| --- | --- | --- |
| `java-build` | Java 25, Maven dependency cache, and `verify`. Uses the Maven wrapper when present. | `working-directory` defaults to the repository root. |
| `angular-build` | Node.js 24, dependency caching, locked install, tests without watch mode, optional scripts, and a production build. When `e2e` is among the scripts and the job fails, Playwright's `test-results` (actual, expected and diff images) are kept as the `e2e-results` artifact for 3 days. | `working-directory` defaults to the repository root. `package-manager` defaults to `npm`. `extra-scripts` defaults to an empty list. |
| `image-build` | Builds and pushes `ghcr.io/<owner>/<repo>:sha-<commit>`, with the repository path lowercased. | `context` and `dockerfile` default to `.` and `Dockerfile`. Optional `image-suffix` appends `-<suffix>` to the repository name. The `image` output includes the digest. |
| `image-check` | Builds the image locally and scans it with the same HIGH/CRITICAL rule as `trivy-scan`. No registry login, no push, `contents: read` only. Use it on pull requests. | `context` and `dockerfile` default to `.` and `Dockerfile`. No outputs. |
| `trivy-scan` | Fails on HIGH or CRITICAL image vulnerabilities, including findings without a fix. | Required `image` input is a GHCR digest reference. |
| `release` | Publishes notes for an existing `vMAJOR.MINOR.PATCH` tag. Supports SemVer prereleases and build metadata. An existing release is left in place. | No inputs. Uses the caller's tag ref. |

## Platform caller

Add this workflow in the platform repository. Set `working-directory`,
`context`, and `dockerfile` if the project lives below the repository root.

```yaml
name: Build and release

on:
  pull_request:
  push:
    branches: [main]
    tags: ['v*']

permissions:
  contents: read

jobs:
  build:
    uses: Arkaa-Digital/arkaa-deploy/.github/workflows/java-build.yml@<deploy-ref>

  image:
    needs: build
    if: github.event_name == 'push'
    permissions:
      contents: read
      packages: write
    uses: Arkaa-Digital/arkaa-deploy/.github/workflows/image-build.yml@<deploy-ref>

  scan:
    needs: image
    permissions:
      contents: read
      packages: read
    uses: Arkaa-Digital/arkaa-deploy/.github/workflows/trivy-scan.yml@<deploy-ref>
    with:
      image: ${{ needs.image.outputs.image }}

  release:
    needs: scan
    if: github.ref_type == 'tag'
    permissions:
      contents: write
    uses: Arkaa-Digital/arkaa-deploy/.github/workflows/release.yml@<deploy-ref>
```

## Web caller

Use the platform example in `arkaa-web` and replace the build job with the
following. The image, scan, and release jobs use the same interface.

- `package-manager` accepts `npm` with `package-lock.json` or `pnpm` with
  `pnpm-lock.yaml`. Both paths cache dependencies using the selected lockfile
  and require `test` and `build` scripts. The pnpm path uses Corepack and the
  project's `packageManager` version.
- `extra-scripts` accepts space-separated names from `package.json`. The
  workflow runs them in the supplied order after tests and before the build.
  When the list includes `e2e`, the workflow installs Playwright browsers
  and system dependencies before running the extra scripts.

```yaml
  build:
    uses: Arkaa-Digital/arkaa-deploy/.github/workflows/angular-build.yml@<deploy-ref>
    with:
      package-manager: pnpm
      extra-scripts: lint format:check e2e
```

Each caller's Dockerfile builds or copies its own application within the build
context. The build jobs verify the application in independent workspaces.
The image must be pushed before the scan can pull it by digest. Gate releases
and deployments on the scan result. Grant the caller access to any existing
private package through that package's Actions settings.

## Image check on pull requests

`image-build` and `trivy-scan` publish and scan on pushes. To prove on a pull
request that the image builds and passes the scan, without publishing it, add:

```yaml
  image-check:
    needs: verify
    if: github.event_name == 'pull_request'
    permissions:
      contents: read
    uses: Arkaa-Digital/arkaa-deploy/.github/workflows/image-check.yml@<deploy-ref>
```

`Image check self-test` runs it on every pull request to this repository
against `tests/fixtures/image-check`.
