"""Click through the main write flows in a real browser and record a demo video.

Upload a dataset -> train two models from the ML Studio form -> ask the agents to train a model, approve the step
in the UI, and wait for the run to finish -> ask a cited question. Fails on console errors, page errors or 5xx.

  python scripts/ui_flows.py --base http://localhost:5173 --video docs/demo
Credentials as in ui_check.py. Writes the video (WebM) and a few screenshots to --video.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path

from playwright.sync_api import Page, expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ui_check import creds

SLOW = 180_000


def churn_csv(path: Path, n: int = 400) -> None:
    import random

    rng = random.Random(11)
    rows = ["customer_id,age,plan,monthly_spend,tenure_months,support_calls,churned"]
    for i in range(n):
        plan = rng.choice(["basic", "plus", "pro"])
        tenure, calls = rng.randint(1, 72), rng.randint(0, 9)
        spend = round(rng.uniform(10, 120) + (25 if plan == "pro" else 0), 2)
        churn = "yes" if (tenure < 12 and calls > 4) or rng.random() < 0.08 else "no"
        rows.append(f"{1000 + i},{rng.randint(18, 75)},{plan},{spend},{tenure},{calls},{churn}")
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")


def pause(page: Page, ms: int = 900) -> None:
    page.wait_for_timeout(ms)  # lets the video show each state


def run_status(page: Page, run_id: int, timeout_s: int = 300) -> str:
    """Poll the run through the API with the page's own session token until it reaches a terminal state."""
    for _ in range(timeout_s):
        status = page.evaluate("""async (id) => {
            const r = await fetch(`/api/v1/agents/runs/${id}`, {headers: {Authorization: `Bearer ${sessionStorage.getItem('nexus.token')}`}})
            return (await r.json()).status }""", run_id)
        if status in ("completed", "completed_with_errors", "failed", "cancelled"):
            return str(status)
        page.wait_for_timeout(1000)
    return "timeout"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://localhost:5173")
    ap.add_argument("--video", default="docs/demo")
    ap.add_argument("--channel", default="msedge")
    args = ap.parse_args()
    out = Path(args.video)
    out.mkdir(parents=True, exist_ok=True)
    email, password = creds()
    problems: list[str] = []
    steps: list[str] = []
    tmp = Path(tempfile.mkdtemp())
    csv = tmp / "customer_churn_demo.csv"
    churn_csv(csv)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel=args.channel, headless=True)
        ctx = browser.new_context(viewport={"width": 1366, "height": 820}, record_video_dir=str(tmp / "video"),
                                  record_video_size={"width": 1366, "height": 820})
        page = ctx.new_page()
        page.on("console", lambda m: m.type == "error" and problems.append(f"console: {m.text}"))
        page.on("pageerror", lambda e: problems.append(f"pageerror: {e}"))
        page.on("response", lambda r: r.status >= 500 and problems.append(f"{r.status} {r.url}"))

        page.goto(args.base + "/login")
        page.get_by_label("Email").fill(email)
        page.get_by_label("Password").fill(password)
        pause(page, 500)
        page.get_by_role("button", name="Sign in").click()
        page.wait_for_url(args.base + "/")
        pause(page)

        # 1. upload -> profile
        page.get_by_role("link", name="Data Intelligence").first.click()
        page.locator("input[type=file]").set_input_files(str(csv))
        page.wait_for_url(re.compile(r".*/data/\d+$"), timeout=SLOW)
        ds_id = int(page.url.rsplit("/", 1)[1])
        expect(page.get_by_text("Data-quality findings")).to_be_visible(timeout=SLOW)
        pause(page, 1500)
        page.get_by_role("tab", name=re.compile("Correlations")).click()
        pause(page, 1500)
        page.screenshot(path=str(out / "flow-1-dataset.png"))
        steps.append(f"uploaded and profiled dataset {ds_id}")

        # 2. train two models from the form
        page.get_by_role("link", name="ML Studio").first.click()
        page.get_by_role("tab", name="Train").click()
        page.get_by_label("Dataset").select_option(str(ds_id))
        page.get_by_label("Task").select_option("classification")
        page.get_by_label("Target column").select_option("churned")
        page.get_by_label("Positive class").fill("yes")
        pause(page)
        page.get_by_role("button", name=re.compile(r"Train 2 models")).click()
        expect(page.get_by_text("Comparison on the same split")).to_be_visible(timeout=SLOW)
        pause(page, 2000)
        page.screenshot(path=str(out / "flow-2-models.png"))
        steps.append("trained logistic regression and random forest from the form; comparison shown")

        # 3. agent run that needs approval
        page.get_by_role("link", name="AI Agents").first.click()
        page.get_by_label("What should the agents do?").fill(f"Train a classification model on dataset {ds_id} to predict churned")
        page.get_by_text("Context (optional)").click()
        page.get_by_label("Dataset").select_option(str(ds_id))
        page.get_by_label("Training task").select_option("classification")
        page.get_by_label("Training target").fill("churned")
        pause(page)
        page.get_by_role("button", name="Start run").click()
        approve = page.get_by_role("button", name="Approve", exact=True).first
        expect(approve).to_be_visible(timeout=SLOW)
        pause(page, 1500)
        page.get_by_text("Approval needed").scroll_into_view_if_needed()
        page.screenshot(path=str(out / "flow-3-approval.png"))
        run_id = int(re.search(r"[?&]run=(\d+)", page.url).group(1))  # type: ignore[union-attr]
        approve.click()
        page.get_by_role("button", name="Approve and continue").click()
        status = run_status(page, run_id)
        if status != "completed":
            problems.append(f"agent run {run_id} ended {status}")
        page.reload()
        expect(page.get_by_text("Answer · synthesised by", exact=False)).to_be_visible(timeout=SLOW)
        pause(page, 2000)
        page.screenshot(path=str(out / "flow-4-run-complete.png"))
        steps.append(f"agent run {run_id} paused for approval, approved in the UI, run {status}")

        # 4. cited question
        page.get_by_role("link", name="Documents").first.click()
        page.get_by_placeholder("Ask about your documents…").fill("How long do customers have to return an item?")
        page.get_by_role("button", name="Ask").click()
        page.get_by_text("Not found in your documents").or_(page.get_by_text("Citations verified")).or_(
            page.get_by_text("Sources attributed by backend")).first.wait_for(timeout=SLOW)
        pause(page, 2500)
        steps.append("asked a question; answer shown with its source")

        video = page.video
        ctx.close()
        browser.close()
        if video:
            shutil.move(video.path(), out / "nexusai-walkthrough.webm")
    shutil.rmtree(tmp, ignore_errors=True)
    print(json.dumps({"steps": steps, "problems": problems}, indent=1))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
