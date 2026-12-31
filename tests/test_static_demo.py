"""Playwright check for the static GitHub Pages demo (docs/demo/).

Serves docs/ with python's http.server and drives the recorded-replay console:
no server, no API key. Fails on any console error.

Run:  python3 tests/test_static_demo.py
"""
from __future__ import annotations

import functools
import http.server
import os
import socketserver
import sys
import threading

from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DOCS = os.path.join(ROOT, "docs")
PORT = int(os.environ.get("STATIC_DEMO_PORT", "8795"))
BASE = f"http://127.0.0.1:{PORT}/demo/"


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):  # noqa: D401
        pass


def main() -> int:
    handler = functools.partial(QuietHandler, directory=DOCS)
    socketserver.TCPServer.allow_reuse_address = True
    httpd = socketserver.TCPServer(("127.0.0.1", PORT), handler)
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    errors: list[str] = []
    checks: list[str] = []

    def check(cond, label):
        checks.append(("PASS " if cond else "FAIL ") + label)
        if not cond:
            errors.append("assert: " + label)

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": 1380, "height": 900})
            page.on("console", lambda m: errors.append(f"console.{m.type}: {m.text}") if m.type == "error" else None)
            page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
            page.goto(BASE, wait_until="networkidle")
            page.wait_for_timeout(400)
            check("ShiftVoice" in page.title(), "page title")
            check("REPLAY" in page.inner_text("#modePill"), "mode pill shows replay")

            page.click("#chips button:first-child")
            page.wait_for_selector(".answer .bubble", timeout=8000)
            check("42 Nm" in page.inner_text(".answer .bubble"), "floor answer (recorded replay)")
            check("WI-51-07" in page.inner_text(".answer .cite"), "grounded citations shown")

            page.click("#chips button:nth-child(4)")
            page.wait_for_timeout(500)
            check("Refused" in page.locator("#dialogue .abstain").last.inner_text(), "worker question refused")
            page.click("#chips button:nth-child(5)")
            page.wait_for_timeout(500)
            check("I do not know" in page.locator("#dialogue .abstain").last.inner_text(), "out-of-corpus abstains")

            page.click('#nav button[data-v="lens"]')
            page.click("#useSample")
            page.wait_for_selector("#preview:not([hidden])", timeout=5000)
            page.click("#extractBtn")
            page.wait_for_selector("#lensOut table.etable", timeout=8000)
            page.wait_for_timeout(200)
            check("lane a" in page.inner_text("#laneBadge").lower(), "clean sample → lane A")
            out = page.inner_text("#lensOut")
            check("AL-412" in out and "ST51-R2" in out and "26K14" in out, "fields extracted")

            page.click("#draftFromLens")
            page.wait_for_function("document.querySelector('#lgAsset').textContent === 'ST51-R2'", timeout=8000)
            check(not page.is_disabled("#approve"), "approve enabled for lane A")
            page.click("#approve")
            page.wait_for_selector("#logMsg .okbox", timeout=8000)
            check("Posted as WO-" in page.inner_text("#logMsg .okbox"), "lane A posted")

            page.click('#nav button[data-v="lens"]')
            page.click('.chipbtn[data-sample="low"]')
            page.wait_for_timeout(200)
            page.click("#extractBtn")
            page.wait_for_function("document.querySelector('#laneBadge').textContent.includes('lane B')", timeout=8000)
            page.click("#draftFromLens")
            page.wait_for_function("document.querySelector('#lanePill').textContent.startsWith('lane B')", timeout=8000)
            check(page.is_disabled("#approve") and not page.is_disabled("#engineerApprove"), "lane B blocks one-press")
            page.click("#engineerApprove")
            page.wait_for_selector("#logMsg .okbox", timeout=8000)
            check("lane b" in page.inner_text("#logMsg .okbox").lower(), "lane B posted after engineer")

            page.click('#nav button[data-v="lens"]')
            page.click('.chipbtn[data-sample="conflict"]')
            page.wait_for_timeout(200)
            page.click("#extractBtn")
            page.wait_for_function("document.querySelector('#laneBadge').textContent.includes('lane C')", timeout=8000)
            check("instruction_conflict" in page.inner_text("#gateOut"), "38 Nm conflict = lane C")
            page.click("#draftFromLens")
            page.wait_for_function("document.querySelector('#lanePill').textContent.startsWith('lane C')", timeout=8000)
            check(page.is_disabled("#approve") and page.is_disabled("#engineerApprove"), "lane C has no post button")

            page.click('#nav button[data-v="gov"]')
            page.click("#gask")
            page.wait_for_selector("#gout .abstain", timeout=8000)
            check("Refused" in page.inner_text("#gout"), "governance refusal")

            browser.close()

        for line in checks:
            print(line)
        print("console/page errors:", len(errors))
        for e in errors:
            print("  ", e)
        return 0 if not errors else 1
    finally:
        httpd.shutdown()


if __name__ == "__main__":
    sys.exit(main())
