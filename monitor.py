import hashlib
import json
import os
import re
import sys
import time
from urllib.parse import urljoin, urlparse

import requests
from playwright.sync_api import sync_playwright

SQUARE_URL = "https://www.binance.com/en/square"
KEYWORDS = re.compile(r"red\\s*packet|红包|redpacket|claim\\s*code|packet\\s*code|voucher|giveaway", re.I)
CODE = re.compile(r"\\b(?:claim\\s*code|red\\s*packet\\s*code|code)\\s*[:：\\-]?\\s*([A-Z0-9_-]{4,32})\\b", re.I)
URL = re.compile(r"https?://[^\\s<>\\]]+", re.I)


def collect_posts(page):
    page.goto(SQUARE_URL, wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(9000)
    for _ in range(3):
        page.mouse.wheel(0, 1800)
        page.wait_for_timeout(1800)

    found = {}
    # Square's markup changes; inspect multiple likely content containers.
    selectors = ["article", '[data-testid*="post"]', '[class*="feed"] [class*="content"]',
                 '[class*="post"]', '[class*="article"]']
    for selector in selectors:
        try:
            nodes = page.locator(selector).all()
            for node in nodes[:100]:
                text = (node.inner_text(timeout=1500) or "").strip()
                if len(text) < 20 or not KEYWORDS.search(text):
                    continue
                links = node.locator("a[href]").evaluate_all(
                    "(els) => els.map(a => a.href).filter(Boolean)"
                )
                post_url = next((u for u in links if "/square/" in u), SQUARE_URL)
                found[hashlib.sha256((text + post_url).encode()).hexdigest()] = {
                    "text": text[:5000], "url": post_url
                }
        except Exception:
            continue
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
                headers={"Authorization": f"Bearer {secret}", "Content-Type": "application/json"},
                json={"platform": "BINANCE SQUARE", "text": post["text"], "url": post["url"],
                      "source": "square-public-page"},
                timeout=20,
            )
            print(f"Ingest HTTP {response.status_code}")
            response.raise_for_status()
            sent += 1
        except requests.RequestException as exc:
            print(f"Ingest failed: {exc}")
    print(f"Submitted: {sent}")


if __name__ == "__main__":
    main()
