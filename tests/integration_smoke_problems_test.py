"""Unit test for the failure detail of tests/integration_smoke.py (DEP-019).

Needs Chromium (Python Playwright) but no cluster: the pages are set inline.
"""

import sys
import unittest
from pathlib import Path

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))

import integration_smoke  # noqa: E402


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

    def test_add_facility_failure_carries_the_screen(self):
        page = self.browser.new_page()
        try:
            page.set_content(
                '<table aria-label="Facilities"><tr><td>Demo Hospital</td></tr></table>'
                '<div role="dialog" aria-label="Add facility"><p role="alert">Time zone unknown</p></div>'
            )
            rows = page.get_by_role("table", name="Facilities").get_by_role("row", name="Integration")
            with self.assertRaises(AssertionError):
                integration_smoke.expect(rows).to_be_visible(timeout=200)
            self.assertIn("alert: Time zone unknown", integration_smoke.visible_problems(page))
        finally:
            page.close()


if __name__ == "__main__":
    unittest.main()
