"""Fotografiert die laufende Seite. Wird von ``demo_house.py`` gestartet, braucht Playwright."""

import json
from pathlib import Path
import sys
import time

from playwright.sync_api import sync_playwright

job = json.loads(Path(sys.argv[1]).read_text())
base = job["base"]
tokens = {
    "access_token": job["token"],
    "token_type": "Bearer",
    "expires_in": 1800,
    "hassUrl": base,
    "clientId": f"{base}/",
    "expires": int(time.time() * 1000) + 1_800_000,
    "refresh_token": "",
}
with sync_playwright() as p:
    browser = p.chromium.launch()
    for name, (path, dark, height) in job["shots"].items():
        page = browser.new_page(
            viewport={"width": 1280, "height": height},
            color_scheme="dark" if dark else "light",
            locale="de-DE",
        )
        page.add_init_script(
            f"localStorage.setItem('hassTokens', {json.dumps(json.dumps(tokens))});"
            "localStorage.setItem('selectedLanguage', '\"de\"');"
        )
        page.goto(f"{base}/hausbuch{path}")
        page.wait_for_timeout(8000)
        # Rückfrage von Home Assistant zur neuen Portnummer
        if (ok := page.get_by_role("button", name="Bestätigen")).count():
            ok.first.click()
            page.wait_for_timeout(1500)
        # Den Hinweis „kurz nach dem Start gelesen“ gibt es nur in dieser Wegwerf-Instanz.
        page.locator(".strip").evaluate_all("all => all.forEach(x => x.remove())")
        target = Path(job["out"]) / f"{name}.png"
        page.screenshot(path=target)
        print(name, page.title())
        page.close()
    browser.close()
