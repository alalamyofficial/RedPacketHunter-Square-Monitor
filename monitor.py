import hashlib
import os
import re
import sys

import requests
from playwright.sync_api import sync_playwright

SQUARE_URL = "https://www.binance.com/en/square"
KEYWORDS = re.compile(
    r"red\\s*packet|红包|redpacket|claim\\s*code|packet\\s*code|voucher|giveaway",
    re.I,
)


def collect_posts(page):
    response = page.goto(SQUARE_URL, wait_until="domcontentloaded", timeout=60000)
    print(f"Page URL: {page.url}")
    print(f"HTTP status: {response.status if response else 'no response'}")
    page.wait_for_timeout(10000)

    # Scroll to trigger lazy-loaded feed content.
    for _ in range(4):
        page.mouse.wheel(0, 1600)
        page.wait_for_timeout(2000)

    try:
        title = page.title()
    except Exception:
        title = "(unavailable)"
    body_text = (page.locator("body").inner_text(timeout=10000) or "").strip()
    print(f"Page title: {title}")
    print(f"Visible body text length: {len(body_text)}")
    print(f"Keyword present in whole page: {bool(KEYWORDS.search(body_text))}")
    if body_text:
        print("Page text preview (first 1200 chars):")
        print(body_text[:1200].replace("\\n", " | "))

    found = {}
    selectors = [
        "article",
        '[data-testid*="post"]',
        '[class*="feed"] [class*="content"]',
        '[class*="post"]',
        '[class*="article"]',
    ]

    for selector in selectors:
        try:
            locator = page.locator(selector)
            count = locator.count()
            print(f"Selector {selector!r}: {count} elements")
            for index in range(min(count, 100)):
                node = locator.nth(index)
                try:
                    post_text = (node.inner_text(timeout=1500) or "").strip()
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
                post_url = next((u for u in links if "/square/" in u), SQUARE_URL)
                key = hashlib.sha256((post_text + post_url).encode()).hexdigest()
                found[key] = {"text": post_text[:5000], "url": post_url}
        except Exception as exc:
            print(f"Selector scan warning for {selector!r}: {exc}")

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
            posts = collect_posts(page)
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
            print(f"Ingest HTTP {response.status_code}: {response.text[:500]}")
            response.raise_for_status()
            sent += 1
        except requests.RequestException as exc:
            print(f"Ingest failed: {exc}")
    print(f"Submitted: {sent}")


if __name__ == "__main__":
    main()
