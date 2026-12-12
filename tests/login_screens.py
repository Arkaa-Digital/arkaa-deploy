"""Screenshots of the Arkaa sign-in pages at phone, tablet and desktop width (DEP-016).

Runs on the CI runner against the running demo (Python Playwright with Chromium): opens the shell
at http://localhost:4200, follows the redirect to the sign-in page and saves one image per width,
plus the forgot-password page. Fails when a page scrolls sideways or the title is not "Arkaa".
Usage: python tests/login_screens.py <output folder>
"""

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

WIDTHS = {"phone": (360, 780), "tablet": (768, 1024), "desktop": (1440, 900)}
SHELL = "http://localhost:4200/"


def check(page, label):
    assert page.title() == "Arkaa", f"{label}: title {page.title()!r}"
    overflow = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    assert overflow <= 0, f"{label}: page scrolls sideways by {overflow}px"


def main(out):
    out.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        for name, (width, height) in WIDTHS.items():
            page = browser.new_page(viewport={"width": width, "height": height})
            page.goto(SHELL)
            try:
                page.wait_for_url("**/protocol/openid-connect/auth**", timeout=15000)
            except Exception:  # the shell shows its own sign-in card first: continue from there
                page.get_by_role("button", name="Sign in with hospital account").click()
                page.wait_for_url("**/protocol/openid-connect/auth**")
            page.wait_for_load_state("networkidle")
            check(page, f"sign-in {name}")
            page.screenshot(path=out / f"sign-in-{width}.png", full_page=True)
            page.get_by_role("link", name="Forgot password?").click()
            page.wait_for_load_state("networkidle")
            check(page, f"forgot password {name}")
            page.screenshot(path=out / f"forgot-password-{width}.png", full_page=True)
            page.close()
        browser.close()
    print(f"login screens saved in {out}: " + ", ".join(sorted(p.name for p in out.glob("*.png"))))


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else "login-screens"))
