"""Bildschirmfotos aller Ansichten: python3 tests/frontend/shots.py <zielordner> [filter]"""

import functools
import http.server
from pathlib import Path
import sys
import threading

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "shots")
FILTER = sys.argv[2] if len(sys.argv) > 2 else ""


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def serve():
    server = http.server.ThreadingHTTPServer(
        ("127.0.0.1", 0), functools.partial(Quiet, directory=str(ROOT))
    )
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_port}/tests/frontend/preview.html"


VIEWS = {
    "home": "case=small",
    "home-big": "case=big",
    "chapter": "path=/chapter/ch-licht",
    "chapter-big": "case=big&path=/chapter/ch-x0",
    "rest": "path=/chapter/ch-rest",
    "object": "path=/object/automation.flur_licht",
    "deep": "path=/object/automation.alles_aus",
    "automations": "path=/automations",
    "helpers": "path=/helpers",
    "energy": "path=/energy",
    "emergency": "path=/emergency",
    "yaml": "path=/yaml",
    "rooms": "path=/rooms/flur",
    "lookup": "case=big&path=/lookup",
    "parts": "path=/parts",
    "part": "path=/object/integration:zha",
    "part-app": "path=/object/app:mosquitto",
    "findings": "path=/findings",
    "changes": "path=/changes",
    "questions": "path=/questions",
    "search": "path=/search/licht",
    "print": "path=/print",
    "empty": "case=empty",
    "running": "case=running",
    "error": "case=error",
    "conn": "case=conn",
    "rerun": "case=rerun",
    "failed": "case=failed",
    "incomplete": "case=incomplete",
    "gone": "path=/nix",
    "full": "case=full",
    "texts": "path=/texts",
    "first": "case=first&path=/changes",
}
SIZES = {
    "tablet": (1280, 800, "side=256"),
    "tablet-dark": (1280, 800, "side=256&dark=1"),
    "phone": (390, 844, ""),
    "phone-dark": (390, 844, "dark=1"),
}

if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    base = serve()
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for size, (w, h, extra) in SIZES.items():
            for name, query in VIEWS.items():
                label = f"{name}-{size}"
                if FILTER not in label:
                    continue
                page = browser.new_page(viewport={"width": w, "height": h}, device_scale_factor=1)
                page.on("pageerror", lambda e, n=label: print(n, "FEHLER", e))
                page.on(
                    "console", lambda m, n=label: m.type == "error" and print(n, "KONSOLE", m.text)
                )
                page.goto(f"{base}?{query}&{extra}")
                page.wait_for_timeout(700)
                page.screenshot(path=OUT / f"{label}.png")
                # ganze Länge: Fenster so hoch wie der Inhalt
                full = page.evaluate(
                    "()=>window.panel.shadowRoot.querySelector('.wrap').scrollHeight"
                )
                wide = page.evaluate(
                    "()=>{const p=window.panel;return p.scrollWidth-p.clientWidth}"
                )
                if wide > 0:
                    print(label, "zu breit um", wide)
                page.set_viewport_size({"width": w, "height": min(6000, max(h, full + 10))})
                page.wait_for_timeout(500)
                page.screenshot(path=OUT / f"{label}-full.png")
                page.close()
        browser.close()
