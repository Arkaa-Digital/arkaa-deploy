#!/usr/bin/env python3
"""Write one arkaa-runtime Helm values file per runtime of a customer manifest,
plus web/shell.values.yaml for charts/arkaa-web (image and /assets/config.json settings).

Usage: scripts/render_customer.py customers/<name>.yaml [--out DIR] [--repo-url URL] [--revision REF]
(default out: build/<name>/). Also writes an Argo CD app-of-apps: <out>/argocd/root.yaml points
at build/<name>/argocd/apps, which holds only the children (one Application per runtime, installing
charts/arkaa-runtime with that runtime's values inline), so the root never manages itself. The
Argo CD namespace, the destination cluster (by its Argo CD name) and the runtime namespace come from
the manifest's `argocd` section; no cluster URLs or credentials are written.
The manifest is validated with check_manifests.py first; an invalid manifest renders nothing.
"""
from pathlib import Path
import argparse
import re
import sys

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_manifests import ROOT, check  # noqa: E402

# Kubernetes object names (RFC 1123 label): must end with a letter or digit.
NAME = re.compile(r"^[a-z]([a-z0-9-]*[a-z0-9])?$")


def name_errors(manifest):
    return [
        f"runtimes: name {r['name']} must end with a letter or digit (used in Kubernetes object names)"
        for r in manifest["runtimes"]
        if not NAME.fullmatch(r["name"])
    ]


def values_for(manifest, runtime):
    return {
        "name": f"arkaa-{runtime['name']}",
        "customer": manifest["customer"],
        "profile": manifest["profile"],
        "image": runtime["image"],
        "modules": list(runtime["modules"]),
    }


WEB_CONFIG = ("authority", "clientId", "apiBaseUrl")


def web_values_for(manifest):
    web = manifest["web"]
    return {
        "name": "arkaa-web",
        "customer": manifest["customer"],
        "image": web["image"],
        "config": {key: web[key] for key in WEB_CONFIG},
    }


REPO_URL = "https://github.com/Arkaa-Digital/arkaa-deploy.git"
# Argo CD's name for the cluster it runs in; child Application objects must land there.
CONTROL_CLUSTER = "in-cluster"


def application(argocd, name, namespace, source, cluster=None):
    return {
        "apiVersion": "argoproj.io/v1alpha1",
        "kind": "Application",
        "metadata": {"name": name, "namespace": argocd["controlNamespace"]},
        "spec": {
            "project": "default",
            "source": source,
            "destination": {"name": cluster or argocd["destination"], "namespace": namespace},
            "syncPolicy": {"syncOptions": ["CreateNamespace=true"]},
        },
    }


def applications(manifest, repo_url, revision):
    """Root app-of-apps plus one child Application per runtime, keyed by path under <out>/argocd.

    Children live in apps/, the folder the root syncs; root.yaml sits outside it, so the root is
    never its own child and a runtime named root cannot overwrite it.
    """
    customer = manifest["customer"]
    argocd = manifest["argocd"]
    apps = {
        "root.yaml": application(
            argocd,
            f"arkaa-{customer}",
            argocd["controlNamespace"],
            {"repoURL": repo_url, "targetRevision": revision, "path": f"build/{customer}/argocd/apps"},
            cluster=CONTROL_CLUSTER,
        )
    }
    for runtime in manifest["runtimes"]:
        apps[f"apps/{runtime['name']}.yaml"] = application(
            argocd,
            f"arkaa-{customer}-{runtime['name']}",
            argocd["namespace"],
            {
                "repoURL": repo_url,
                "targetRevision": revision,
                "path": "charts/arkaa-runtime",
                "helm": {"valuesObject": values_for(manifest, runtime)},
            },
        )
    return apps


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--repo-url", default=REPO_URL)
    parser.add_argument("--revision", default="main")
    args = parser.parse_args(argv)
    try:
        manifest = yaml.safe_load(args.manifest.read_text())
    except (OSError, yaml.YAMLError) as error:
        print(f"{args.manifest}: cannot read manifest: {error}")
        return 1
    errors = check(manifest, args.manifest.name) if isinstance(manifest, dict) else ["(root): not a mapping"]
    errors = errors or name_errors(manifest)
    if errors:
        for error in errors:
            print(f"{args.manifest}: {error}")
        return 1
    out = args.out or ROOT / "build" / manifest["customer"]
    out.mkdir(parents=True, exist_ok=True)
    for runtime in manifest["runtimes"]:
        path = out / f"{runtime['name']}.values.yaml"
        path.write_text(yaml.safe_dump(values_for(manifest, runtime), sort_keys=False))
        print(f"wrote {path}")
    # A subfolder keeps the shell values apart from runtime values, whatever a runtime is named.
    path = out / "web" / "shell.values.yaml"
    path.parent.mkdir(exist_ok=True)
    path.write_text(yaml.safe_dump(web_values_for(manifest), sort_keys=False))
    print(f"wrote {path}")
    apps_dir = out / "argocd"
    (apps_dir / "apps").mkdir(parents=True, exist_ok=True)
    for file_name, app in applications(manifest, args.repo_url, args.revision).items():
        path = apps_dir / file_name
        path.write_text(yaml.safe_dump(app, sort_keys=False))
        print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
