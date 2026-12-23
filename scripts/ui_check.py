"""Drive the running app in a real browser (local Edge/Chrome via Playwright): sign in, visit every page,
record console errors and failed requests, and save screenshots (desktop + mobile).

  python scripts/ui_check.py --base http://localhost:5173 --out docs/screenshots
Credentials: NEXUS_DEMO_EMAIL / NEXUS_DEMO_PASSWORD or var/demo_credentials.txt (written by seed_demo.py).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

REPO = Path(__file__).resolve().parents[1]
PAGES = [("overview", "/"), ("data", "/data"), ("documents", "/documents"), ("ml", "/ml"), ("agents", "/agents"),
         ("reports", "/reports"), ("about", "/about"), ("profile", "/profile")]
# Detail views from the seeded demo workspace (desktop only); the newest agent run and a live question follow.
DETAILS = [("data-workspace", "/data/1"), ("ml-model", "/ml?model=2")]
QUESTION = "What is the maximum nightly hotel rate in London?"


def creds() -> tuple[str, str]:
    if os.environ.get("NEXUS_DEMO_PASSWORD"):
        return os.environ.get("NEXUS_DEMO_EMAIL", "demo.analyst@nexus.example"), os.environ["NEXUS_DEMO_PASSWORD"]
    kv = dict(line.split("=", 1) for line in (REPO / "var" / "demo_credentials.txt").read_text().splitlines() if "=" in line)
    return kv["email"], kv["password"]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://localhost:5173")
    ap.add_argument("--out", default=str(REPO / "docs" / "screenshots"))
    ap.add_argument("--channel", default="msedge")
    ap.add_argument("--only", default="")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    email, password = creds()
    problems: list[str] = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel=args.channel, headless=True)
        for label, viewport in (("desktop", {"width": 1440, "height": 900}), ("mobile", {"width": 390, "height": 844})):
            ctx = browser.new_context(viewport=viewport, device_scale_factor=1)
            page = ctx.new_page()
            page.on("console", lambda m, label=label: m.type == "error" and problems.append(f"[{label}] console: {m.text}"))
            page.on("pageerror", lambda e, label=label: problems.append(f"[{label}] pageerror: {e}"))
            page.on("response", lambda r, label=label: r.status >= 500 and problems.append(f"[{label}] {r.status} {r.url}"))
            page.goto(args.base + "/login")
            if label == "desktop":
                page.screenshot(path=str(out / "login-desktop.png"))
            page.get_by_label("Email").fill(email)
            page.get_by_label("Password").fill(password)
            page.get_by_role("button", name="Sign in").click()
            page.wait_for_url(args.base + "/", timeout=15000)
            for name, path in PAGES:
                if args.only and name not in args.only.split(","):
                    continue
                page.goto(args.base + path)
                page.wait_for_load_state("networkidle")
                page.wait_for_timeout(600)
                page.screenshot(path=str(out / f"{name}-{label}.png"), full_page=label == "desktop")
            if label == "desktop" and not args.only:
                for name, path in DETAILS:
                    page.goto(args.base + path)
                    page.wait_for_load_state("networkidle")
                    page.wait_for_timeout(800)
                    page.screenshot(path=str(out / f"{name}-desktop.png"), full_page=True)
                page.goto(args.base + "/agents")  # newest run in the history list
                page.wait_for_load_state("networkidle")
                page.get_by_role("heading", name="Run history").locator("xpath=following::button[1]").click()
                page.wait_for_load_state("networkidle")
                page.wait_for_timeout(800)
                page.screenshot(path=str(out / "agents-run-desktop.png"), full_page=True)
                page.goto(args.base + "/documents")
                page.wait_for_load_state("networkidle")
                page.get_by_placeholder("Ask about your documents…").fill(QUESTION)
                page.get_by_role("button", name="Ask").click()
                page.get_by_text("Not found in your documents").or_(page.get_by_text("Citations verified")).or_(
                    page.get_by_text("Sources attributed by backend")).first.wait_for(timeout=180000)
                page.wait_for_timeout(400)
                page.screenshot(path=str(out / "documents-answer-desktop.png"), full_page=True)
            ctx.close()
        browser.close()
    print(json.dumps({"screenshots": sorted(p.name for p in out.glob("*.png")), "problems": problems}, indent=1))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
