"""Named settings of the compact runtime on the integration stack (DEP-004, DEP-020).

The compact runtime hands each hosted service only the arkaa.<service>.* properties it reads from
named property sources, so these travel as SPRING_APPLICATION_JSON in the services Secret:
- auth: facility token key and the account directory of the demo tenant (CORE-007);
- patient, organisation, auth: the service credential each one checks export ids with
  (CORE-045, CORE-049): its own confidential client, its own secret, HTTPS token endpoint;
- audit: the tenant it relays captured record changes for (CORE-048) from the producer schemas
  the integration stack migrates, and the same read-only directory for actor names.

Usage: python3 scripts/compact_settings.py <https directory front>
Secrets come from the environment only, never from the command line: ARKAA_DIRECTORY_SECRET,
ARKAA_FACILITY_KEY, ARKAA_PATIENT_SERVICE_SECRET, ARKAA_ORGANISATION_SERVICE_SECRET,
ARKAA_AUTH_SERVICE_SECRET. A missing value or a plain HTTP front prints nothing and exits 1.
"""

import json
import os
import sys
from urllib.parse import urlparse

REALM = "arkaa-dev"
# The synthetic demo tenant of compose/demo/seed.sql and its audit actor.
TENANT = "00000000-0000-4000-8000-000000000001"
ACTOR = "0190a000-0000-7000-8000-0000000000a0"
SERVICES = ("patient", "organisation", "auth")
# Service schemas migrated with the change capture (platform ServiceMigrations) in the compact runtime.
PRODUCERS = (
    "organisation_service",
    "patient_service",
    "auth_service",
    "workflow_service",
    "configuration_service",
)


def required(name):
    value = os.environ.get(name, "")
    if not value:
        raise ValueError(f"{name} is not set")
    return value


def settings(front):
    address = urlparse(front)
    if address.scheme != "https" or not address.hostname or address.path not in ("", "/"):
        raise ValueError("The directory front must be an https:// address without a path")
    front = front.rstrip("/")
    token = f"{front}/realms/{REALM}/protocol/openid-connect/token"
    arkaa = {
        service: {
            "service-credentials": {
                "token-endpoint": token,
                "client-id": f"arkaa-{service}-service",
                "secret": required(f"ARKAA_{service.upper()}_SERVICE_SECRET"),
            }
        }
        for service in SERVICES
    }
    # One read-only directory client (view-users) for both readers of account names.
    identity = {
        "actor": ACTOR,
        "realms": {
            TENANT: {
                "accounts": f"{front}/admin/realms/{REALM}/users/",
                "token": token,
                "client-id": "arkaa-directory",
                "client-secret": required("ARKAA_DIRECTORY_SECRET"),
            }
        },
    }
    arkaa["auth"]["facility-key"] = required("ARKAA_FACILITY_KEY")
    arkaa["auth"]["identity"] = identity
    # One comma-separated value: the audit service reads it with @Value, not as an indexed list.
    arkaa["audit"] = {"producers": ",".join(PRODUCERS), "identity": identity}
    return {"arkaa": arkaa}


def main(argv):
    if len(argv) != 2:
        print(__doc__.strip().splitlines()[0], file=sys.stderr)
        return 2
    try:
        print(json.dumps(settings(argv[1])))
    except ValueError as missing:
        print(f"compact_settings: {missing}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
