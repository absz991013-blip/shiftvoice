"""Playwright smoke test for the ShiftVoice 2.0 console (replay mode, no API key).

Starts the Flask server on a local port, drives Chromium through every view and
fails on any console error. Screenshots land in proof/ui/.

Run:  python3 tests/test_ui_smoke.py
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
import urllib.request

from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OUT = os.path.join(ROOT, "proof", "ui")
PORT = int(os.environ.get("SMOKE_PORT", "8791"))
BASE = f"http://127.0.0.1:{PORT}"


def wait_for_server(timeout=15):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(BASE + "/api/health", timeout=1) as r:
                if r.status == 200:
                    return True
        except Exception:
            time.sleep(0.3)
    return False


def main() -> int:
    os.makedirs(OUT, exist_ok=True)
    state_dir = tempfile.mkdtemp(prefix="sv2_state_")
    env = dict(os.environ)
    env.update({"PORT": str(PORT), "SHIFTVOICE_MODE": "replay", "SHIFTVOICE_STATE_DIR": state_dir})
    env.pop("NEBIUS_API_KEY", None)
    proc = subprocess.Popen([sys.executable, "-m", "server.app"], cwd=ROOT, env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    errors: list[str] = []
    checks: list[str] = []

    def check(cond, label):
        if cond:
            checks.append("PASS " + label)
        else:
            checks.append("FAIL " + label)
            errors.append("assert: " + label)

    try:
        if not wait_for_server():
            print("server did not start")
            print(proc.stdout.read() if proc.stdout else "")
            return 1

        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": 1380, "height": 900})
            page.on("console", lambda m: errors.append(f"console.{m.type}: {m.text}") if m.type == "error" else None)
            page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
            page.goto(BASE + "/", wait_until="networkidle")
            page.wait_for_timeout(500)

            check("ShiftVoice" in page.title(), "page title")
            mode = page.inner_text("#modePill")
            check("REPLAY" in mode, "mode pill shows replay")
            page.screenshot(path=os.path.join(OUT, "01_floor_empty.png"), full_page=True)

            # ---- Floor: grounded answer ----
            page.click("#chips button:first-child")
            page.wait_for_selector(".answer .bubble", timeout=8000)
            ans = page.inner_text(".answer .bubble")
            check("42 Nm" in ans, "floor answer generated (replay sample)")
            cite = page.inner_text(".answer .cite")
            check("WI-51-07" in cite and "DE-118" in cite, "floor answer cites WI-51-07 and DE-118")
            page.screenshot(path=os.path.join(OUT, "02_floor_answer.png"), full_page=True)

            # ---- Floor: worker refusal ----
            page.click("#chips button:nth-child(4)")
            page.wait_for_timeout(700)
            last = page.locator("#dialogue .abstain").last.inner_text()
            check("Refused" in last and "SCHEMA_REFUSAL" in last, "worker question refused at schema")
            # ---- Floor: abstention ----
            page.click("#chips button:nth-child(5)")
            page.wait_for_timeout(700)
            last = page.locator("#dialogue .abstain").last.inner_text()
            check("I do not know" in last and "abstention logged" in last, "out-of-corpus question abstains")
            page.screenshot(path=os.path.join(OUT, "03_floor_refusal_abstain.png"), full_page=True)

            # ---- Field Lens: clean sample -> lane A ----
            page.click('#nav button[data-v="lens"]')
            page.click("#useSample")
            page.wait_for_selector("#preview:not([hidden])", timeout=5000)
            page.click("#extractBtn")
            page.wait_for_selector("#lensOut table.etable", timeout=8000)
            page.wait_for_timeout(200)
            badge = page.inner_text("#laneBadge").lower()
            check("lane a" in badge, "clean sample routes to lane A")
            out_txt = page.inner_text("#lensOut")
            check("AL-412" in out_txt and "ST51-R2" in out_txt and "26K14" in out_txt, "fields extracted (AL-412, ST51-R2, 26K14)")
            check("replay" in out_txt.lower(), "replay mode labelled in result")
            page.screenshot(path=os.path.join(OUT, "04_lens_clean.png"), full_page=True)

            # ---- Log write-back: draft + approve lane A ----
            page.click("#draftFromLens")
            page.wait_for_function("document.querySelector('#lgAsset').textContent === 'ST51-R2'", timeout=8000)
            check(page.inner_text("#lanePill").lower().startswith("lane a"), "draft lane pill A")
            check(not page.is_disabled("#approve"), "approve enabled for lane A")
            page.screenshot(path=os.path.join(OUT, "05_log_draft_a.png"), full_page=True)
            page.click("#approve")
            page.wait_for_selector("#logMsg .okbox", timeout=8000)
            ok_txt = page.inner_text("#logMsg .okbox")
            check("Posted as WO-" in ok_txt, "lane A approved and posted")
            page.screenshot(path=os.path.join(OUT, "06_log_posted.png"), full_page=True)

            # ---- Field Lens: low-confidence sample -> lane B ----
            page.click('#nav button[data-v="lens"]')
            page.click('.chipbtn[data-sample="low"]')
            page.wait_for_timeout(300)
            page.click("#extractBtn")
            page.wait_for_function("document.querySelector('#laneBadge').textContent.includes('lane B')", timeout=8000)
            check(True, "low-confidence sample routes to lane B")
            page.screenshot(path=os.path.join(OUT, "07_lens_low_b.png"), full_page=True)
            page.click("#draftFromLens")
            page.wait_for_function("document.querySelector('#lanePill').textContent.startsWith('lane B')", timeout=8000)
            check(page.is_disabled("#approve") and not page.is_disabled("#engineerApprove"), "lane B blocks one-press approve, offers engineer approve")
            page.click("#engineerApprove")
            page.wait_for_selector("#logMsg .okbox", timeout=8000)
            check("lane b" in page.inner_text("#logMsg .okbox").lower(), "lane B posted only after engineer approval")
            page.screenshot(path=os.path.join(OUT, "08_log_b_engineer.png"), full_page=True)

            # ---- Field Lens: 38 Nm conflict -> lane C ----
            page.click('#nav button[data-v="lens"]')
            page.click('.chipbtn[data-sample="conflict"]')
            page.wait_for_timeout(300)
            page.click("#extractBtn")
            page.wait_for_function("document.querySelector('#laneBadge').textContent.includes('lane C')", timeout=8000)
            gate_txt = page.inner_text("#gateOut")
            check("instruction_conflict" in gate_txt and "DE-118" in gate_txt, "38 Nm conflict recognised against WI-51-07 / DE-118")
            page.screenshot(path=os.path.join(OUT, "09_lens_conflict_c.png"), full_page=True)
            page.click("#draftFromLens")
            page.wait_for_function("document.querySelector('#lanePill').textContent.startsWith('lane C')", timeout=8000)
            check(page.is_disabled("#approve") and page.is_disabled("#engineerApprove"), "lane C has no post button")
            check("lane c" in page.inner_text("#logMsg").lower(), "lane C blocked with deviation notice")
            page.screenshot(path=os.path.join(OUT, "10_log_c_blocked.png"), full_page=True)

            # ---- Guided repair state machine ----
            page.click('#nav button[data-v="repair"]')
            for cb in page.locator("#node input[type=checkbox]").all():
                cb.check()
            page.click("#go")
            page.wait_for_selector('#node [data-go="n3"]', timeout=5000)
            page.click('#node [data-go="n3"]')
            page.fill("#mv", "19.4")
            page.click("#mgo")
            page.wait_for_selector('#node [data-go="n9"]', timeout=5000)
            page.click('#node [data-go="n9"]')
            page.wait_for_selector('#node [data-go="n10"]', timeout=5000)
            page.click('#node [data-go="n10"]')
            page.wait_for_timeout(300)
            check("n10" in page.inner_text("#nodeid").lower(), "guided repair reaches close node n10")
            page.screenshot(path=os.path.join(OUT, "11_guided_repair.png"), full_page=True)

            # ---- Governance ----
            page.click('#nav button[data-v="gov"]')
            page.click("#gask")
            page.wait_for_selector("#gout .abstain", timeout=8000)
            check("Refused" in page.inner_text("#gout"), "governance ask shows schema refusal")
            page.screenshot(path=os.path.join(OUT, "12_governance.png"), full_page=True)

            browser.close()

        for line in checks:
            print(line)
        print("console/page errors:", len(errors))
        for e in errors:
            print("  ", e)
        return 0 if not errors else 1
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
        print("screenshots:", OUT)


if __name__ == "__main__":
    sys.exit(main())
