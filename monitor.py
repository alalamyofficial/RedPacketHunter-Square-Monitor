import hashlib
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import requests
from playwright.sync_api import sync_playwright

SQUARE_URL = "https://www.binance.com/en/square"
DIRECT_POST_URL = "https://www.binance.com/en/square/post/396568573996391"
KEYWORDS = re.compile(
    r"red\s*packet|红包|redpacket|claim\s*code|packet\s*code|voucher|giveaway|gift\s*code",
    re.I,
)
CHALLENGE_HINTS = re.compile(
    r"let'?s confirm you are human|complete the security check|verify you are human|captcha|security verification",
    re.I,
)
DIAG = Path("diagnostics")


def save_diagnostics(page, status, body_text, challenge):
    DIAG.mkdir(exist_ok=True)
    try:
        page.screenshot(path=str(DIAG / "square-page.png"), full_page=True)
    except Exception as exc:
        print(f"Screenshot warning: {exc}")
    try:
        (DIAG / "square-page.html").write_text(page.content(), encoding="utf-8")
    except Exception as exc:
        print(f"HTML capture warning: {exc}")
    report = {
        "checked_at_utc": datetime.now(timezone.utc).isoformat(),
        "page_url": page.url,
        "http_status": status,
        "page_title": page.title(),
        "body_text_length": len(body_text),
        "challenge_detected": challenge,
        "keyword_detected": bool(KEYWORDS.search(body_text)),
        "body_text_preview": body_text[:5000],
    }
    (DIAG / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def collect_posts(page, target_url):
    response = page.goto(target_url, wait_until="domcontentloaded", timeout=60000)
    status = response.status if response else None
    print(f"Page URL: {page.url}")
    print(f"HTTP status: {status if status is not None else 'no response'}")
    page.wait_for_timeout(7000)

    title = page.title()
    body_text = (page.locator("body").inner_text(timeout=10000) or "").strip()
    challenge = bool(CHALLENGE_HINTS.search(title + "\n" + body_text))
    save_diagnostics(page, status, body_text, challenge)

    print(f"Page title: {title}")
    print(f"Visible body text length: {len(body_text)}")
    print(f"Security challenge detected: {challenge}")
    print(f"Keyword present in visible page: {bool(KEYWORDS.search(body_text))}")
    print(f"Diagnostic files saved under: {DIAG}")

    # Do not attempt to solve or evade a site challenge. Preserve evidence for review.
    if challenge:
        print("ACCESS_BLOCKED: Binance presented a security verification page.")
        return []

    found = {}
    selectors = [
        "article",
        '[data-testid*="post"]',
        '[data-testid*="feed"]',
        '[class*="feed"] [class*="content"]',
        '[class*="post"]',
        '[class*="article"]',
        'a[href*="/square/post/"]',
    ]

    # A direct post page is inspected once; the homepage is scanned with normal scrolling.
    scroll_steps = 12 if target_url == SQUARE_URL else 1
    for step in range(scroll_steps):
        for selector in selectors:
            try:
                locator = page.locator(selector)
                count = min(locator.count(), 150)
                if step == 0:
                    print(f"Selector {selector!r}: {locator.count()} elements")
                for index in range(count):
                    node = locator.nth(index)
                    try:
                        post_text = (node.inner_text(timeout=1200) or "").strip()
                    except Exception:
                        continue
                    if len(post_text) < 20 or not KEYWORDS.search(post_text):
                        continue
                    try:
                        links = node.locator("a[href]").evaluate_all(
                            "(els) => els.map(a => a.href).filter(Boolean)"
                        )
                    except Exception:
                        links = []
                    post_url = next(
                        (u for u in links if "/square/post/" in u), None
                    )
                    if not post_url and node.evaluate("(el) => el.tagName") == "A":
                        try:
                            post_url = node.evaluate("(el) => el.href")
                        except Exception:
                            pass
                    if not post_url:
                        post_url = SQUARE_URL
                    key = hashlib.sha256(
                        (post_text + post_url).encode("utf-8")
                    ).hexdigest()
                    found[key] = {"text": post_text[:5000], "url": post_url}
            except Exception as exc:
                print(f"Selector scan warning for {selector!r}: {exc}")
        page.mouse.wheel(0, 1400)
        page.wait_for_timeout(1200)

    return list(found.values())


def main():
    ingest = os.environ.get("WORKER_INGEST_URL", "").strip()
    secret = os.environ.get("WORKER_INGEST_SECRET", "").strip()
    if not ingest or not secret:
        print("Missing WORKER_INGEST_URL or WORKER_INGEST_SECRET", file=sys.stderr)
        sys.exit(2)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(locale="en-US")
        try:
            direct_posts = collect_posts(page, DIRECT_POST_URL)
            print(f"Direct-post page matches: {len(direct_posts)}")
            home_posts = collect_posts(page, SQUARE_URL)
            print(f"Homepage matches: {len(home_posts)}")
            combined = { (p["text"], p["url"]): p for p in direct_posts + home_posts }
            posts = list(combined.values())
        finally:
            browser.close()

    print(f"Keyword-matching posts found: {len(posts)}")
    sent = 0
    for post in posts:
        try:
            response = requests.post(
                ingest,
                headers={
                    "Authorization": f"Bearer {secret}",
                    "Content-Type": "application/json",
                },
                json={
                    "platform": "BINANCE SQUARE",
                    "text": post["text"],
                    "url": post["url"],
                    "source": "square-public-page",
                },
                timeout=20,
            )
            print(f"Ingest HTTP {response.status_code}: {response.text[:300]}")
            response.raise_for_status()
            sent += 1
        except requests.RequestException as exc:
            print(f"Ingest failed: {exc}")
    print(f"Submitted: {sent}")


if __name__ == "__main__":
    main()
