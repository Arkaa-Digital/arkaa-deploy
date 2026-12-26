"""End-to-end smoke on the integration cluster (DEP-004).

Runs on the CI runner with Python Playwright (Chromium) against the shell that
scripts/kind-integration.sh serves at http://localhost:4200 from the kind cluster:
sign in on the Keycloak page as the synthetic tenant admin, choose Demo Hospital (or confirm it
is already selected),
open Organisation, add a facility with a unique code and check that its row appears, then
open Patients, register a patient with a unique mobile, read it back on Patient details and
check that it is not listed before classification (CORE-019 disclosure rules), then read its
history from the audit service and find its CREATE event (DEP-018). Facilities (tenant admin)
and patients (registrar) are each exported once: an All matching export registered with the audit
service serves a list page with its export id, and an unknown export id is refused (DEP-020).
When the Patients screen is not on arkaa-web main yet (WEB-007), or registers without calling
the patient service (CORE-019), the run shows a CI warning and DEP-004 stays open for that step.
Usage: python tests/integration_smoke.py <output folder for the failure screenshot>
"""

import json
import os
import re
import sys
import string
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import TimeoutError as PlaywrightTimeout
from playwright.sync_api import expect, sync_playwright

SHELL = os.environ.get("ARKAA_WEB", "http://localhost:4200/")
USER = os.environ.get("ARKAA_STACK_USER", "tenant-admin")
PASSWORD = os.environ.get("ARKAA_STACK_PASSWORD", "dev-only-password")
# Patients are registered by front office; the tenant admin has no patient permissions
# (least privilege), so the registration step signs in as this user in its own browser context.
REGISTRAR = os.environ.get("ARKAA_SMOKE_REGISTRAR", "front-office")
FACILITY = os.environ.get("ARKAA_SMOKE_FACILITY", "Demo Hospital")
TIMEOUT_MS = 30_000
PATIENT_API = re.compile(r"^/api/v1/patients/?$")


@dataclass
class Registered:
    name: str
    wired: bool  # the screen called POST /api/v1/patients (CORE-019), not its in-memory stand-in
    history: bool | None = None  # CREATE event read back; None while the audit service is not served
    export: bool | None = None  # export page served under its export id; None while audit is not served


# Statuses meaning the audit history is not served (or not relayed) yet, not that it is wrong.
HISTORY_NOT_SERVED = {404, 502, 503, 504}
SCOPE_HEADERS = ("authorization", "x-tenant-id", "x-facility-id")


def patient_history(page, base, request, patient_id, wait_ms=TIMEOUT_MS):
    """DEP-018: reads the registered patient's history as the registrar (record VIEW grant, no audit
    log permission) with the shell's own token and scope headers. Polls until the CREATE event is
    relayed. Returns None while the audit service is not served; fails on a refusal or a history
    that never shows the CREATE event."""
    sent = request.all_headers()
    headers = {k: v for k, v in sent.items() if k.lower() in SCOPE_HEADERS}
    url = f"{base}/api/v1/audit/records/PATIENT/{patient_id}/history"
    deadline = time.monotonic() + wait_ms / 1000
    served = False
    while True:
        answer = page.request.get(url, headers=headers)
        if answer.status not in HISTORY_NOT_SERVED:
            assert answer.status == 200, f"GET patient history answered {answer.status}"
            served = True
            actions = [item.get("action") for item in answer.json().get("items", [])]
            if "CREATE" in actions:
                return True
        if time.monotonic() >= deadline:
            assert not served, f"patient history has no CREATE event (actions {actions})"
            return None
        time.sleep(0.5)


def export_page(page, base, request, entity, module, read):
    """DEP-020: registers an All matching export of `entity` with the audit service as the signed-in
    user (the shell's own token and scope headers), then reads one list page through `read(headers)`
    with that export id: the serving service checks the id with the audit service using its own
    service credential and answers 200. The same page with an unknown export id is refused with 403
    and no rows (fail closed). Returns None while the audit service is not served, else the served
    export id with the ids of the records the page returned, and the refused export id, which
    tests/export_records.py compares with what the service recorded."""
    sent = request.all_headers()
    headers = {k: v for k, v in sent.items() if k.lower() in SCOPE_HEADERS}
    registration = page.request.post(
        f"{base}/api/v1/audit/exports",
        headers=headers,
        data={
            "screenId": f"integration-smoke-{entity.lower()}",
            "moduleCode": module,
            "entityType": entity,
            "scope": "ALL_MATCHING",
            "filters": {},
            "expectedRowCount": 1,
            "format": "CSV",
        },
    )
    if registration.status in HISTORY_NOT_SERVED:
        return None
    assert registration.status == 201, f"{entity} export registration answered {registration.status}"
    export_id = registration.json().get("exportId")
    assert export_id, f"{entity} export registration returned no export id"
    served = read({**headers, "x-export-id": export_id})
    assert served.status == 200, f"{entity} export page answered {served.status}"
    items = served.json().get("items")
    assert isinstance(items, list), f"{entity} export page carried no items list"
    returned = sorted(str(item["id"]) for item in items)
    unknown = str(uuid.uuid4())
    refused = read({**headers, "x-export-id": unknown})
    assert refused.status == 403, f"{entity} page with an unknown export id answered {refused.status}"
    assert "items" not in refused.text(), f"{entity} page with an unknown export id carried rows"
    return {"served": export_id, "ids": returned, "refused": unknown}


def export_patients(page, base, request):
    """One page of the facility patient search under an export id (PAT.PATIENT.EXPORT)."""
    return export_page(
        page,
        base,
        request,
        "PATIENT",
        "PAT",
        lambda headers: page.request.post(
            f"{base}/api/v1/patients/search",
            headers={**headers, "idempotency-key": str(uuid.uuid4())},
            data={"searchType": "ALL", "limit": 1},
        ),
    )


def export_users(page, base, request):
    """One page of the tenant's user directory under an export id (IAM.USER.EXPORT, CORE-050)."""
    return export_page(
        page,
        base,
        request,
        "USER",
        "IAM",
        lambda headers: page.request.get(f"{base}/api/v1/identity/users?size=1", headers=headers),
    )


def export_facilities(page, base, request):
    """One page of the facility list under an export id (TEN.ORG.EXPORT)."""
    return export_page(
        page,
        base,
        request,
        "FACILITY",
        "TEN",
        lambda headers: page.request.get(f"{base}/api/organisation/v1/facilities", headers=headers),
    )


def unique_mobile():
    # 10 digits starting with 9 (a valid Indian mobile), unique per run so the duplicate check passes.
    return "9" + f"{time.time_ns() // 1000 % 10**9:09d}"


def unique_surname():
    n, letters = time.time_ns() // 1000, ""
    for _ in range(5):
        n, r = divmod(n, 26)
        letters += string.ascii_lowercase[r]
    return letters.title()


def sign_in(page, user=None):
    page.goto(SHELL)
    expect(page).to_have_url(re.compile(r"/realms/arkaa-dev/protocol/openid-connect/auth"), timeout=TIMEOUT_MS)
    page.get_by_label(re.compile("username", re.I)).fill(user or USER)
    page.get_by_label("Password", exact=True).fill(PASSWORD)
    with page.expect_response(lambda r: r.url.endswith("/api/v1/me"), timeout=TIMEOUT_MS) as me:
        page.get_by_role("button", name=re.compile("sign in", re.I)).click()
    assert me.value.status == 200, f"GET /api/v1/me answered {me.value.status}"


def open_in_app(page, path):
    """Navigates inside the signed-in shell. A full page load would sign in again through the
    identity provider, which returns to the home page and drops the session's facility."""
    page.evaluate(
        "path => { history.pushState(null, '', path); dispatchEvent(new PopStateEvent('popstate')); }",
        "/" + path.lstrip("/"),
    )


def choose_facility(page):
    # A user with one facility goes straight in with it selected (SHL sign-in step 3); only a user
    # with several sees the "Choose a facility" page. Either way the facility name shows first.
    page.get_by_text(FACILITY, exact=True).first.wait_for(timeout=TIMEOUT_MS)
    chooser = page.get_by_role("heading", name="Choose a facility", level=1)
    if chooser.is_visible():
        page.get_by_role("button", name=FACILITY).click()
    expect(chooser).to_be_hidden(timeout=TIMEOUT_MS)


def add_facility(page):
    code = f"IT{int(time.time()) % 100000}"
    name = f"Integration Clinic {code[2:]}"
    open_in_app(page, "/admin/organisation")
    expect(page.get_by_role("heading", name="Organisation", level=1)).to_be_visible(timeout=TIMEOUT_MS)
    page.get_by_role("button", name="Add facility").first.click()
    page.get_by_label("Facility code").fill(code)
    page.get_by_label("Facility name").fill(name)
    page.get_by_label("State code").fill("29")
    # The live organisation service needs an upper-case code and a known time zone.
    page.get_by_role("dialog").get_by_label("Time zone").fill("Asia/Kolkata")
    # The submit button reads "Save facility" on the first screen and "Add facility" in the
    # rebuilt drawer (WEB-028); the last matching button is the one inside the form.
    page.get_by_role("dialog").get_by_role("button", name=re.compile(r"^(Save|Add) facility$")).last.click()
    # The drawer closes only after the save succeeds; an open drawer is a refused save.
    try:
        expect(page.get_by_role("dialog")).to_have_count(0, timeout=TIMEOUT_MS)
    except AssertionError as refused:
        raise AssertionError(f"{name!r} not saved; {visible_problems(page)}") from refused
    rows = page.get_by_role("table", name="Facilities").get_by_role("row", name=re.compile(name))
    try:
        expect(rows).to_be_visible(timeout=TIMEOUT_MS)
    except AssertionError as missing:
        raise AssertionError(f"{name!r} not listed; {visible_problems(page)}") from missing
    return name


def visible_problems(page):
    """What the screen showed when a step failed: open dialogs and visible alert or status text."""
    dialogs = page.get_by_role("dialog")
    open_dialogs = [dialogs.nth(i) for i in range(dialogs.count()) if dialogs.nth(i).is_visible()]
    texts = []
    for role in ("alert", "status"):
        found = page.get_by_role(role)
        for i in range(found.count()):
            item = found.nth(i)
            text = " ".join(item.inner_text().split()) if item.is_visible() else ""
            if text:
                texts.append(f"{role}: {text[:300]}")
    shown = "; ".join(texts) if texts else "no alert or status text"
    heading = page.get_by_role("heading", level=1)
    title = heading.first.inner_text().strip() if heading.count() else "no page heading"
    tables = page.get_by_role("table")
    rows = sum(tables.nth(i).get_by_role("row").count() for i in range(tables.count()))
    return (
        f"page {urlparse(page.url).path or '/'} ({title}), {rows} table row(s), "
        f"{len(open_dialogs)} dialog(s) open, {shown}"
    )


def register_patient(page, shell=SHELL, wait_ms=TIMEOUT_MS):
    """PAT-S01: register a patient. Returns None when the Patients screen is not deployed yet,
    or the user lacks PAT.PATIENT.READ (the route then does not match and the shell shows no heading).

    With the patient service wired (CORE-019) the check is: POST /api/v1/patients answers 2xx with
    the new id and UHID, the record reads back on Patient details (an authorised path), and it is
    not listed in the directory, because a new record has UNKNOWN disclosure status until it is
    classified. The in-memory stand-in (before CORE-019) is only checked for the confirmation."""
    base = shell.rstrip("/")
    page.goto(base + "/patients")
    try:
        page.get_by_role("heading", name="Patients", level=1).wait_for(timeout=wait_ms)
    except PlaywrightTimeout:
        return None
    calls = []
    page.on(
        "response",
        lambda r: calls.append(r)
        if r.request.method == "POST" and PATIENT_API.match(urlparse(r.url).path)
        else None,
    )
    first, last = "Smoke", unique_surname()
    name = f"{first} {last}"
    page.get_by_role("button", name="Register patient").first.click()
    # Fields by accessible name prefix: a required marker may or may not be part of the name.
    form = page.get_by_role("dialog", name="Register patient")
    form.wait_for(state="visible", timeout=wait_ms)

    def field(role, label):
        return form.get_by_role(role, name=re.compile(rf"^{label}\b")).first

    field("textbox", "First name").fill(first)
    field("textbox", "Last name").fill(last)
    # The live drawer saves the date of birth, not an age (WEB-029).
    field("textbox", "Date of birth").fill("1986-01-15")
    field("combobox", "Gender").select_option(label="Male")
    field("textbox", "Primary mobile").fill(unique_mobile())
    form.get_by_role("button", name="Register patient").click()
    expect(page.get_by_text(re.compile(rf"^{first} registered with UHID \S+"))).to_be_visible(
        timeout=wait_ms
    )
    if not calls:
        return Registered(name=name, wired=False)

    assert len(calls) == 1, f"expected one POST /api/v1/patients, saw {len(calls)}"
    answer = calls[0]
    assert 200 <= answer.status < 300, f"POST /api/v1/patients answered {answer.status}"
    created = answer.json()
    assert created.get("id") and created.get("uhid"), f"registration answer lacks id or UHID: {created}"

    page.goto(f"{base}/patients/{created['id']}")
    expect(page.get_by_text(name).first).to_be_visible(timeout=wait_ms)
    assert not page.get_by_text("Patient not found").is_visible(), "registered patient not found"

    page.goto(base + "/patients")
    table = page.get_by_role("table", name="Patients")
    expect(table).to_be_visible(timeout=wait_ms)
    page.wait_for_load_state("networkidle")
    listed = table.get_by_role("row", name=re.compile(name)).count()
    assert listed == 0, f"{name!r} is listed in the directory before classification"
    history = patient_history(page, base, answer.request, created["id"], wait_ms)
    exported = export_patients(page, base, answer.request)
    return Registered(name=name, wired=True, history=history, export=exported)


def register_as_front_office(browser, out):
    """Signs in as the registrar in a fresh context and registers a patient. Returns None, as
    register_patient does, when the registrar cannot sign in or reach a facility yet. On a failure
    the registrar's own page is kept (screenshot and accessibility snapshot), not the admin's."""
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    try:
        page = context.new_page()
        try:
            sign_in(page, REGISTRAR)
            choose_facility(page)
        except (PlaywrightTimeout, AssertionError) as missing:
            print(f"Integration smoke: {REGISTRAR} could not sign in to a facility: {missing}")
            return None
        try:
            return register_patient(page)
        except Exception:
            page.screenshot(path=str(out / "failed-register-patient-front-office.png"), full_page=True)
            print(page.locator("body").aria_snapshot(), file=sys.stderr)
            raise
    finally:
        context.close()


def record_exports(out, exports):
    """Writes the export ids of this run for tests/export_records.py (ids only, no row data)."""
    done = {entity: ids for entity, ids in exports.items() if ids}
    if done:
        (out / "exports.json").write_text(
            json.dumps(
                {
                    "served": {
                        entity: {"exportId": ids["served"], "ids": ids["ids"]}
                        for entity, ids in done.items()
                    },
                    "refused": {entity: ids["refused"] for entity, ids in done.items()},
                }
            )
        )


def main(out):
    out.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        listed = []
        page.on(
            "request",
            lambda r: listed.append(r)
            if r.method == "GET" and urlparse(r.url).path == "/api/organisation/v1/facilities"
            else None,
        )
        step = "sign in"
        facilities_exported = None
        users_exported = None
        try:
            sign_in(page)
            step = "choose facility"
            choose_facility(page)
            step = "add facility"
            name = add_facility(page)
            step = "export facilities"
            assert listed, "the Organisation screen did not read GET /api/organisation/v1/facilities"
            facilities_exported = export_facilities(page, SHELL.rstrip("/"), listed[-1])
            step = "export users"
            users_exported = export_users(page, SHELL.rstrip("/"), listed[-1])
            step = "register patient"
            patient = register_as_front_office(browser, out)
        except Exception:
            page.screenshot(path=str(out / f"failed-{step.replace(' ', '-')}.png"), full_page=True)
            print(f"Integration smoke failed at: {step}", file=sys.stderr)
            try:
                print(f"Screen at failure: {visible_problems(page)}", file=sys.stderr)
            except Exception as unreadable:  # keep the step's own failure on top
                print(f"Screen at failure: not readable ({unreadable})", file=sys.stderr)
            raise
        finally:
            browser.close()
    print(f"Integration smoke: signed in as {USER}, added facility {name!r}")
    record_exports(
        out,
        {
            "FACILITY": facilities_exported,
            "USER": users_exported,
            "PATIENT": patient and patient.export,
        },
    )
    if facilities_exported is None:
        print(
            "::warning title=Integration smoke::Facility export not checked yet: the audit service "
            "is not served in this runtime; DEP-020 stays open"
        )
    else:
        print("Integration smoke: exported facilities under an export id; an unknown id was refused")
    if users_exported is not None:
        print("Integration smoke: exported users under an export id; an unknown id was refused")
    # Shown as a warning on the CI run so the missing part stays visible until it is on main.
    if patient is None:
        print(
            "::warning title=Integration smoke::Patient registration not checked yet: the Patients "
            f"screen is not open to {REGISTRAR} (no facility, or PAT.PATIENT.READ not granted); "
            "DEP-004 stays open for it"
        )
    elif not patient.wired:
        print(
            f"::warning title=Integration smoke::Registered {patient.name!r} on the Patients screen, "
            "but it did not call the patient service (CORE-019, arkaa-platform); DEP-004 stays open"
        )
    else:
        print(f"Integration smoke: registered patient {patient.name!r} through the patient service")
        if patient.history is None:
            print(
                "::warning title=Integration smoke::Patient history not checked yet: the audit "
                "service is not served in this runtime (CORE-048, arkaa-platform); DEP-018 stays open"
            )
        else:
            print("Integration smoke: read the patient's CREATE event from the audit history")
        if patient.export is None:
            print(
                "::warning title=Integration smoke::Patient export not checked yet: the audit "
                "service is not served in this runtime; DEP-020 stays open"
            )
        else:
            print("Integration smoke: exported patients under an export id; an unknown id was refused")


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else "build/integration"))
