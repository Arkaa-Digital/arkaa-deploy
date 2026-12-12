"""What every Arkaa sign-in page must show (DEP-016), checked on the HTML the login server returns.

Standard library only, so the demo health check (demo.sh / demo.ps1 status) can use it in its
container. The page title is "Arkaa", the Arkaa logo and stylesheet are loaded, and no server
product name or "Powered by" line is visible to the user.
"""

import html
import re

TITLE = "Arkaa"
# Names of the bundled login server and its default theme that must never be shown to a user.
SERVER_NAMES = ("keycloak", "red hat", "patternfly", "powered by")
RESET_HINT = "an older demo keeps its old sign-in settings: run demo reset, then demo up"


def page_title(page):
    match = re.search(r"<title[^>]*>(.*?)</title>", page, re.S | re.I)
    return html.unescape(match.group(1)).strip() if match else None


def visible_text(page):
    """Text a person can read on the page: no scripts, styles, tags or attribute values."""
    text = re.sub(r"<(script|style)\b.*?</\1\s*>", " ", page, flags=re.S | re.I)
    text = re.sub(r"<!--.*?-->", " ", text, flags=re.S)
    text = re.sub(r"<[^>]+>", " ", text)
    return " ".join(html.unescape(text).split())


def branding_errors(page):
    errors = []
    title = page_title(page)
    if title != TITLE:
        errors.append(f"page title is {title!r}, expected {TITLE!r}")
    if not re.search(r'<img[^>]+src="[^"]*/login/arkaa/img/arkaa-logo\.webp"', page):
        errors.append("Arkaa logo missing")
    if not re.search(r'<link[^>]+href="[^"]*/login/arkaa/css/arkaa\.css"', page):
        errors.append("Arkaa stylesheet missing")
    shown = visible_text(page).lower()
    for name in SERVER_NAMES:
        if name in shown:
            errors.append(f"page shows {name!r}")
    return errors
