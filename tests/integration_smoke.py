"""End-to-end smoke on the integration cluster (DEP-004).

Runs on the CI runner with Python Playwright (Chromium) against the shell that
scripts/kind-integration.sh serves at http://localhost:4200 from the kind cluster:
sign in on the Keycloak page as the synthetic tenant admin, choose Demo Hospital (or confirm it
is already selected),
open Organisation, add a facility with a unique code and check that its row appears.
Patient registration is checked once its screen is on arkaa-web main (WEB-007,
CORE-019); until then the run shows a CI warning and DEP-004 stays open for that step.
Usage: python tests/integration_smoke.py <output folder for the failure screenshot>
"""

import os
import re
import sys
import time
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

SHELL = os.environ.get("ARKAA_WEB", "http://localhost:4200/")
USER = os.environ.get("ARKAA_STACK_USER", "tenant-admin")
PASSWORD = os.environ.get("ARKAA_STACK_PASSWORD", "dev-only-password")
FACILITY = os.environ.get("ARKAA_SMOKE_FACILITY", "Demo Hospital")
TIMEOUT_MS = 30_000


def sign_in(page):
    page.goto(SHELL)
    expect(page).to_have_url(re.compile(r"/realms/arkaa-dev/protocol/openid-connect/auth"), timeout=TIMEOUT_MS)
    page.get_by_label(re.compile("username", re.I)).fill(USER)
    page.get_by_label("Password", exact=True).fill(PASSWORD)
    with page.expect_response(lambda r: r.url.endswith("/api/v1/me"), timeout=TIMEOUT_MS) as me:
        page.get_by_role("button", name=re.compile("sign in", re.I)).click()
    assert me.value.status == 200, f"GET /api/v1/me answered {me.value.status}"


def choose_facility(page):
    # A user with one facility goes straight in with it selected (SHL sign-in step 3); only a user
    # with several sees the "Choose a facility" page. Either way the facility name shows first.
    page.get_by_text(FACILITY, exact=True).first.wait_for(timeout=TIMEOUT_MS)
    chooser = page.get_by_role("heading", name="Choose a facility", level=1)
    if chooser.is_visible():
        page.get_by_role("button", name=FACILITY).click()
    expect(chooser).to_be_hidden(timeout=TIMEOUT_MS)


def add_facility(page):
    code = f"it{int(time.time()) % 100000}"
    name = f"Integration Clinic {code[2:]}"
    page.goto(SHELL.rstrip("/") + "/admin/organisation")
    expect(page.get_by_role("heading", name="Organisation", level=1)).to_be_visible(timeout=TIMEOUT_MS)
    page.get_by_role("button", name="Add facility").first.click()
    page.get_by_label("Facility code").fill(code)
    page.get_by_label("Facility name").fill(name)
    page.get_by_label("State code").fill("29")
    # The submit button reads "Save facility" on the first screen and "Add facility" in the
    # rebuilt drawer (WEB-028); the last matching button is the one inside the form.
    page.get_by_role("dialog").get_by_role("button", name=re.compile(r"^(Save|Add) facility$")).last.click()
    rows = page.get_by_role("table", name="Facilities").get_by_role("row", name=re.compile(name))
    expect(rows).to_be_visible(timeout=TIMEOUT_MS)
    return name


def main(out):
    out.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        step = "sign in"
        try:
            sign_in(page)
            step = "choose facility"
            choose_facility(page)
            step = "add facility"
            name = add_facility(page)
        except Exception:
            page.screenshot(path=str(out / f"failed-{step.replace(' ', '-')}.png"), full_page=True)
            print(f"Integration smoke failed at: {step}", file=sys.stderr)
            raise
        finally:
            browser.close()
    print(f"Integration smoke: signed in as {USER}, added facility {name!r}")
    # Shown as a warning on the CI run so the missing step stays visible until it is added.
    print(
        "::warning title=Integration smoke::Patient registration not checked yet: "
        "it needs CORE-019 (arkaa-platform) and WEB-007 (arkaa-web) on main; DEP-004 stays open for it"
    )


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else "build/integration"))
