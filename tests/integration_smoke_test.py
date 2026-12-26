"""Unit test for the register patient step of tests/integration_smoke.py (DEP-004).

Drives the step against stub pages served on localhost, so it needs Chromium (Python Playwright)
but no cluster: one shell without the Patients screen, one with it and the patient service wired,
one with it still in memory (no call to the patient service).
"""

import http.server
import json
import sys
import threading
import unittest
from pathlib import Path

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))

import integration_smoke  # noqa: E402

PATIENTS_PAGE = """<!doctype html><html><body>
<h1>Patients</h1>
<button type="button" id="open">Register patient</button>
<div role="status" id="toast"></div>
<table aria-label="Patients"><thead><tr><th>Name</th><th>UHID</th></tr></thead>
<tbody id="rows">__ROWS__</tbody></table>
<div role="dialog" aria-label="Register patient" hidden id="drawer">
  <form id="f">
    <label for="fn">First name *</label><input id="fn">
    <label for="ln">Last name</label><input id="ln">
    <label for="dob">Date of birth</label><input id="dob" type="date">
    <label for="age">Age</label><input id="age">
    <label for="vt">Village or town</label><input id="vt">
    <label for="g">Gender *</label>
    <select id="g"><option value="">Select</option><option value="MALE">Male</option></select>
    <label for="m">Primary mobile *</label><input id="m">
  </form>
  <button type="button" id="cancel">Cancel</button>
  <button type="submit" form="f">Register patient</button>
</div>
<script>
  const WIRED = __WIRED__;
  const LEAK = __LEAK__;
  const drawer = document.getElementById('drawer');
  document.getElementById('open').onclick = () => { drawer.hidden = false; };
  document.getElementById('f').onsubmit = async (e) => {
    e.preventDefault();
    const v = (id) => document.getElementById(id).value;
    if (!v('fn') || !v('g') || !/^\\d{10}$/.test(v('m')) || !v('dob')) return;
    let uhid = 'UHID-MEM';
    if (WIRED) {
      const r = await fetch('/api/v1/patients', {
        method: 'POST', body: JSON.stringify({ firstName: v('fn'), lastName: v('ln') }) });
      uhid = (await r.json()).uhid;
    }
    // The directory lists only classified records (CORE-019); LEAK draws a broken shell that lists
    // the new UNKNOWN record anyway. The in-memory stand-in lists it.
    if (!WIRED || LEAK) {
      const tr = document.createElement('tr');
      tr.innerHTML = '<td>' + v('fn') + ' ' + v('ln') + '</td><td>' + uhid + '</td>';
      document.getElementById('rows').appendChild(tr);
    }
    document.getElementById('toast').textContent = v('fn') + ' registered with UHID ' + uhid;
    drawer.hidden = true;
  };
</script></body></html>"""


def serve(screen, wired, leak=False, persist=True, audit=None, export=None):
    # audit: None (audit service not served, 404), "create" (history holds the CREATE event),
    # "empty" (history served without it), "denied" (403).
    # export: None (audit service not served, 404), "checked" (only the registered export id is
    # served), "refused" (the registered id is refused too), "open" (any export id is served).
    saved = {}
    registered = set()

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            if self.path.startswith("/api/v1/audit/records/PATIENT/p1/history"):
                codes = {None: 404, "create": 200, "empty": 200, "denied": 403}
                items = [{"action": "CREATE", "source": "SCREEN"}] if audit == "create" else []
                body = json.dumps({"items": items, "nextCursor": None}).encode()
                self.send_response(codes[audit])
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)
                return
            if self.path.startswith("/patients/") and screen:
                # Patient details (PAT-S06) read through the patient service.
                person = saved.get(self.path.rsplit("/", 1)[1])
                title = f"{person['firstName']} {person['lastName']}" if person else "Patient not found"
                body = f"<!doctype html><html><body><h1>{title}</h1></body></html>".encode()
                self.send_response(200)
            elif self.path.startswith("/patients") and screen:
                flags = {"__WIRED__": wired, "__LEAK__": leak}
                body = PATIENTS_PAGE
                for key, on in flags.items():
                    body = body.replace(key, "true" if on else "false")
                rows = "".join(
                    f"<tr><td>{p['firstName']} {p['lastName']}</td><td>UHID-1</td></tr>"
                    for p in saved.values()
                )
                body = body.replace("__ROWS__", rows if leak else "")
                body = body.encode()
                self.send_response(200)
            else:
                body = b"<!doctype html><html><body><h1>Home</h1></body></html>"
                self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(body)

        def answer(self, status, payload):
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(payload).encode())

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            if self.path == "/api/v1/audit/exports":
                if export is None:
                    return self.answer(404, {"title": "Not Found"})
                exported = "e" + str(len(registered))
                registered.add(exported)
                return self.answer(201, {"exportId": exported})
            if self.path == "/api/v1/patients/search":
                given = self.headers.get("X-Export-Id")
                ok = export == "open" or (export == "checked" and given in registered)
                if ok and self.headers.get("Idempotency-Key") and body.get("searchType") == "ALL":
                    return self.answer(200, {"items": [], "nextCursor": None})
                return self.answer(403, {"title": "Forbidden"})
            person = body
            if persist:
                saved["p1"] = person
            self.send_response(201)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"id":"p1","uhid":"UHID-1"}')

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


class RegisterPatientStep(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.playwright = sync_playwright().start()
        cls.browser = cls.playwright.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.playwright.stop()

    def run_step(self, screen, wired, **kw):
        server = serve(screen, wired, **kw)
        page = self.browser.new_page()
        try:
            shell = f"http://127.0.0.1:{server.server_address[1]}/"
            return integration_smoke.register_patient(page, shell, wait_ms=2_000)
        finally:
            page.close()
            server.shutdown()
            server.server_close()

    def test_no_patients_screen_is_reported_not_failed(self):
        self.assertIsNone(self.run_step(screen=False, wired=False))

    def test_registers_through_the_patient_service(self):
        result = self.run_step(screen=True, wired=True)
        self.assertRegex(result.name, r"^Smoke [A-Z][a-z]{4}$")
        self.assertTrue(result.wired)

    def test_new_record_listed_before_classification_fails(self):
        with self.assertRaisesRegex(AssertionError, "before classification"):
            self.run_step(screen=True, wired=True, leak=True)

    def test_record_not_readable_after_registration_fails(self):
        with self.assertRaises(AssertionError):
            self.run_step(screen=True, wired=True, persist=False)

    def test_reads_the_create_event_in_the_patient_history(self):
        self.assertTrue(self.run_step(screen=True, wired=True, audit="create").history)

    def test_history_not_served_yet_is_reported_not_failed(self):
        self.assertIsNone(self.run_step(screen=True, wired=True).history)

    def test_history_without_the_create_event_fails(self):
        with self.assertRaisesRegex(AssertionError, "CREATE"):
            self.run_step(screen=True, wired=True, audit="empty")

    def test_history_refused_to_the_registrar_fails(self):
        with self.assertRaisesRegex(AssertionError, "403"):
            self.run_step(screen=True, wired=True, audit="denied")

    def test_exports_patients_under_the_registered_export_id(self):
        self.assertTrue(self.run_step(screen=True, wired=True, export="checked").export)

    def test_export_not_served_yet_is_reported_not_failed(self):
        self.assertIsNone(self.run_step(screen=True, wired=True).export)

    def test_registered_export_refused_fails(self):
        with self.assertRaisesRegex(AssertionError, "PATIENT export page answered 403"):
            self.run_step(screen=True, wired=True, export="refused")

    def test_unknown_export_id_served_fails(self):
        with self.assertRaisesRegex(AssertionError, "unknown export id answered 200"):
            self.run_step(screen=True, wired=True, export="open")

    def test_screen_still_in_memory_is_flagged(self):
        result = self.run_step(screen=True, wired=False)
        self.assertFalse(result.wired)

    def test_unique_mobile_is_ten_digits(self):
        self.assertRegex(integration_smoke.unique_mobile(), r"^9\d{9}$")


if __name__ == "__main__":
    unittest.main()
