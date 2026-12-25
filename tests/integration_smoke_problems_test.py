"""Unit test for the failure detail of tests/integration_smoke.py (DEP-019).

Needs Chromium (Python Playwright) but no cluster: the pages are set inline.
"""

import http.server
import sys
import threading
import unittest
from pathlib import Path

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))

import integration_smoke  # noqa: E402


ORGANISATION_PAGE = """<!doctype html><html><body>
<h1>Organisation</h1>
<button type="button" id="add">Add facility</button>
<table aria-label="Facilities"><tbody id="rows"><tr><td>Demo Hospital</td></tr></tbody></table>
<div role="dialog" aria-label="Add facility" id="drawer" hidden>
  <label for="c">Facility code</label><input id="c">
  <label for="n">Facility name</label><input id="n">
  <label for="s">State code</label><input id="s">
  <label for="z">Time zone</label><input id="z">
  <p role="alert" id="err"></p>
  <button type="button" id="save">Add facility</button>
</div>
<script>
  const drawer = document.getElementById('drawer');
  document.getElementById('add').onclick = () => { drawer.hidden = false; };
  document.getElementById('save').onclick = () => {
    if ('__MODE__' === 'refused') { document.getElementById('err').textContent = 'Time zone unknown'; return; }
    if ('__MODE__' === 'ok') {
      const tr = document.createElement('tr');
      tr.innerHTML = '<td>' + document.getElementById('n').value + '</td>';
      document.getElementById('rows').appendChild(tr);
    }
    drawer.remove();
  };
</script></body></html>"""


def serve_organisation(mode):
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            body = ORGANISATION_PAGE.replace("__MODE__", mode).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(body)

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


class VisibleProblems(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.playwright = sync_playwright().start()
        cls.browser = cls.playwright.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.playwright.stop()

    def problems(self, html):
        page = self.browser.new_page()
        try:
            page.set_content(html)
            return integration_smoke.visible_problems(page)
        finally:
            page.close()

    def test_reports_open_dialog_and_alert_text(self):
        text = self.problems(
            '<div role="dialog" aria-label="Add facility"><p role="alert">'
            "Facility code   already in use</p></div>"
        )
        self.assertTrue(text.endswith("1 dialog(s) open, alert: Facility code already in use"), text)

    def test_ignores_hidden_and_empty_items(self):
        text = self.problems(
            '<div role="dialog" hidden><p role="alert">Old error</p></div>'
            '<div role="status"></div>'
        )
        self.assertTrue(text.endswith(", 0 table row(s), 0 dialog(s) open, no alert or status text"), text)

    def test_reports_page_heading_and_table_rows(self):
        text = self.problems(
            '<h1>Organisation</h1><table aria-label="Facilities">'
            "<tr><td>Demo Hospital</td></tr><tr><td>Demo Clinic</td></tr></table>"
        )
        self.assertIn("(Organisation), 2 table row(s), 0 dialog(s) open", text)

    def run_add_facility(self, mode):
        server = serve_organisation(mode)
        page = self.browser.new_page()
        saved = integration_smoke.TIMEOUT_MS
        integration_smoke.TIMEOUT_MS = 1_000
        try:
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            return integration_smoke.add_facility(page)
        finally:
            integration_smoke.TIMEOUT_MS = saved
            page.close()
            server.shutdown()
            server.server_close()

    def test_add_facility_waits_for_the_drawer_and_finds_the_row(self):
        self.assertTrue(self.run_add_facility("ok").startswith("Integration Clinic "))

    def test_add_facility_reports_a_refused_save(self):
        with self.assertRaisesRegex(AssertionError, r"not saved; .*1 dialog\(s\) open, alert: Time zone unknown"):
            self.run_add_facility("refused")

    def test_add_facility_reports_a_missing_row(self):
        with self.assertRaisesRegex(AssertionError, r"not listed; page /admin/organisation \(Organisation\), 1 table row\(s\), 0 dialog"):
            self.run_add_facility("unlisted")

if __name__ == "__main__":
    unittest.main()
