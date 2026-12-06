#!/usr/bin/env python3
"""Write one arkaa-runtime Helm values file per runtime of a customer manifest.

Usage: scripts/render_customer.py customers/<name>.yaml [--out DIR]   (default: build/<name>/)
The manifest is validated with check_manifests.py first; an invalid manifest renders nothing.
"""
from pathlib import Path
import argparse
import sys

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_manifests import ROOT, check  # noqa: E402


def values_for(manifest, runtime):
    return {
        "name": f"arkaa-{runtime['name']}",
        "customer": manifest["customer"],
        "profile": manifest["profile"],
        "image": runtime["image"],
        "modules": list(runtime["modules"]),
    }


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    try:
        manifest = yaml.safe_load(args.manifest.read_text())
    except (OSError, yaml.YAMLError) as error:
        print(f"{args.manifest}: cannot read manifest: {error}")
        return 1
    errors = check(manifest, args.manifest.name) if isinstance(manifest, dict) else ["(root): not a mapping"]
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
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
