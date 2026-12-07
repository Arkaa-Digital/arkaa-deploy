#!/usr/bin/env python3
"""Validate customer manifests: schema first, then rules the schema cannot express.

Usage: scripts/check_manifests.py [folder]   (default: customers/)
"""
from pathlib import Path
import json
from urllib.parse import urlsplit
import re
import sys

import jsonschema
import yaml

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = json.loads((ROOT / "manifests" / "customer-manifest.schema.json").read_text())
VALIDATOR = jsonschema.Draft202012Validator(SCHEMA)
SINGLE_RUNTIME = ("compact", "edge")
# Full image reference: optional registry host[:port], at least one lowercase path
# component, then a tag, a digest, or both (OCI distribution reference grammar).
_COMPONENT = r"[a-z0-9]+(?:(?:[._]|__|-+)[a-z0-9]+)*"
_HOST = r"(?:[a-zA-Z0-9](?:[a-zA-Z0-9-]*[a-zA-Z0-9])?(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]*[a-zA-Z0-9])?)*(?::[0-9]+)?/)"
REFERENCE = re.compile(
    rf"^(?P<name>{_HOST}?{_COMPONENT}(?:/{_COMPONENT})*)"
    r"(?::(?P<tag>[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}))?"
    r"(?:@(?P<digest>sha256:[0-9a-f]{64}))?"
)


def pinned(image):
    """True when the whole reference is valid and fixed by a non-latest tag or a digest."""
    match = REFERENCE.fullmatch(image)
    if not match:
        return False
    if match.group("digest"):
        return True
    tag = match.group("tag")
    return bool(tag) and tag != "latest"


# RFC 1123 host names, or a bracketed IPv6 literal.
HOST = re.compile(r"^([A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?)(\.[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?)*$")


def url_errors(field, value):
    """Absolute URLs must parse with a valid host and a numeric port, as the shell parses them."""
    if value.startswith("/"):
        return []
    try:
        parts = urlsplit(value)
        port = parts.port  # raises ValueError on a nonnumeric or out-of-range port
    except ValueError:
        return [f"web {field} {value} has an invalid port"]
    host = parts.hostname or ""
    bracketed = parts.netloc.rsplit("@", 1)[-1].startswith("[")
    if not bracketed and not HOST.fullmatch(host):
        return [f"web {field} {value} has an invalid host"]
    if port == 0:
        return [f"web {field} {value} has an invalid port"]
    return []



def check(manifest, file_name):
    """Return a list of error messages; empty means the manifest is valid."""
    errors = [
        f"{'/'.join(str(p) for p in error.absolute_path) or '(root)'}: {error.message}"
        for error in sorted(VALIDATOR.iter_errors(manifest), key=lambda e: list(e.absolute_path))
    ]
    if errors:
        return errors

    profile = manifest["profile"]
    runtimes = manifest["runtimes"]
    if file_name != f"{manifest['customer']}.yaml":
        errors.append(f"file name must be {manifest['customer']}.yaml")
    if profile in SINGLE_RUNTIME and len(runtimes) != 1:
        errors.append(f"{profile} profile needs exactly one runtime, found {len(runtimes)}")
    if profile == "distributed":
        for runtime in runtimes:
            if len(runtime["modules"]) != 1:
                errors.append(
                    f"distributed profile runs one module per runtime; {runtime['name']} has "
                    f"{len(runtime['modules'])}"
                )

    seen = {}
    for runtime in runtimes:
        for module in runtime["modules"]:
            if module in seen:
                errors.append(f"module {module} is in more than one runtime ({seen[module]}, {runtime['name']})")
            seen.setdefault(module, runtime["name"])
        if not pinned(runtime["image"]):
            errors.append(f"runtime {runtime['name']} image {runtime['image']} is not a valid pinned reference")
    names = [runtime["name"] for runtime in runtimes]
    for name in sorted({n for n in names if names.count(n) > 1}):
        errors.append(f"runtime name {name} is used more than once")
    if not pinned(manifest["web"]["image"]):
        errors.append(f"web image {manifest['web']['image']} is not a valid pinned reference")
    for field in ("authority", "apiBaseUrl"):
        errors.extend(url_errors(field, manifest["web"][field]))
    return errors


def main(argv):
    folder = Path(argv[1]) if len(argv) > 1 else ROOT / "customers"
    files = sorted(folder.glob("*.yaml"))
    if not files:
        print(f"no manifests found in {folder}")
        return 1
    failed = False
    for path in files:
        label = path.relative_to(ROOT) if path.is_relative_to(ROOT) else path
        try:
            manifest = yaml.safe_load(path.read_text())
        except yaml.YAMLError as error:
            print(f"{label}: not valid YAML: {error}")
            failed = True
            continue
        errors = check(manifest, path.name)
        if errors:
            failed = True
            for error in errors:
                print(f"{label}: {error}")
        else:
            print(f"{label}: ok")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
