import hashlib
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

import requests
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError

SQUARE_URL = "https://www.binance.com/en/square"
DIRECT_POST_URL = "https://www.binance.com/en/square/post/396568573996391"
KEYWORDS = re.compile(
    r"red\s*packet|红包|redpacket|claim\s*code|packet\s*code|voucher|giveaway|gift\s*code|红包码|领红包",
    re.I,
)
STRONG_CHALLENGE = re.compile(
    r"let'?s confirm you are human|complete the security check before continuing|"
    r"select all .* to verify|captcha puzzle requires javascript|"
    r"verify that you are not a robot",
    re.I,
)
POST_URL = re.compile(r"https?://www\.binance\.com/(?:en|ar|zh-CN)?/?square/post/\d+", re.I)
DIAG = Path("diagnostics")
SEEN_FILE = Path("seen_posts.json")
MAX_POST_CHARS = 5000


def clean_text(value):
    return re.sub(r"\s+", " ", value or "").strip()


def post_link_from_node(node):
    try:
        links = node.locator("a[href*='/square/post/']").evaluate_all(
            "(els) => els.map(a => a.href).filter(Boolean)"
        )
        if links:
            return links[0].split("?")[0]
        href = node.evaluate("(el) => el.closest('a')?.href || ''")
        if href and "/square/post/" in href:
            return href.split("?")[0]
    except Exception:
        pass
    return None


def save_diagnostics(page, target_url, status, body_text, challenge, posts, errors):
    DIAG.mkdir(exist_ok=True)
    try:
        page.screenshot(path=str(DIAG / "square-page.png"), full_page=True)
    except Exception as exc:
        errors.append(f"screenshot: {exc}")
    try:
        (DIAG / "square-page.html").write_text(page.content(), encoding="utf-8")
    except Exception as exc:
        errors.append(f"html: {exc}")
    report = {
        "checked_at_utc": datetime.now(timezone.utc).isoformat(),
        "target_url": target_url,
        "final_url": page.url,
        "http_status": status,
        "page_title": page.title(),
        "body_text_length": len(body_text),
        "challenge_detected": challenge,
        "keyword_detected": bool(KEYWORDS.search(body_text)),
        "matched_posts": len(posts),
        "browser_errors": errors[:50],
        "body_text_preview": body_text[:5000],
    }
    (DIAG / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def collect_posts(page, target_url):
    errors = []
    response = None
    try:
        response = page.goto(target_url, wait_until="domcontentloaded", timeout=45000)
    except PlaywrightTimeoutError:
        errors.append("navigation timed out; inspecting rendered page")
    except Exception as exc:
        errors.append(f"navigation: {type(exc).__name__}: {exc}")

    status = response.status if response else None
    try:
        page.wait_for_timeout(5000)
        page.locator("body").wait_for(state="visible", timeout=10000)
    except Exception as exc:
        errors.append(f"body wait: {exc}")

    try:
        title = page.title()
        body_text = (page.locator("body").inner_text(timeout=8000) or "").strip()
    except Exception as exc:
        title, body_text = "", ""
        errors.append(f"body read: {exc}")

    challenge = bool(STRONG_CHALLENGE.search(title + "\n" + body_text))
    if challenge and os.environ.get("SQUARE_MANUAL_CHALLENGE", "").strip() == "1":
        wait_seconds = max(30, min(int(os.environ.get("SQUARE_CHALLENGE_WAIT_SECONDS", "240")), 900))
        print(f"MANUAL_CHALLENGE: solve verification in the opened browser; waiting up to {wait_seconds}s")
        deadline = time.monotonic() + wait_seconds
        while challenge and time.monotonic() < deadline:
            page.wait_for_timeout(2000)
            try:
                title = page.title()
                body_text = (page.locator("body").inner_text(timeout=5000) or "").strip()
            except Exception as exc:
                errors.append(f"challenge recheck: {type(exc).__name__}: {exc}")
                continue
            challenge = bool(STRONG_CHALLENGE.search(title + "\n" + body_text))
        print("MANUAL_CHALLENGE_CLEARED: continuing" if not challenge else "MANUAL_CHALLENGE_TIMEOUT: verification remains")
    found = {}

    # Preserve the direct post URL even if the page renders content outside common feed selectors.
    if "/square/post/" in target_url and len(body_text) >= 20 and KEYWORDS.search(body_text) and not challenge:
        key = hashlib.sha256((body_text + target_url).encode("utf-8")).hexdigest()
        found[key] = {"text": body_text[:MAX_POST_CHARS], "url": target_url}

    if not challenge:
        selectors = [
            "article",
            '[data-testid*="post"]',
            '[data-testid*="feed"]',
            '[class*="feed"] [class*="content"]',
            '[class*="post"]',
            '[class*="article"]',
            'a[href*="/square/post/"]',
        ]
        scroll_steps = 10 if target_url == SQUARE_URL else 1
        for step in range(scroll_steps):
            for selector in selectors:
                try:
                    locator = page.locator(selector)
                    count = min(locator.count(), 120)
                    for index in range(count):
                        node = locator.nth(index)
                        try:
                            text = clean_text(node.inner_text(timeout=900))
                        except Exception:
                            continue
                        if len(text) < 20 or not KEYWORDS.search(text):
                            continue
                        url = post_link_from_node(node) or (
                            target_url if "/square/post/" in target_url else SQUARE_URL
                        )
                        key = hashlib.sha256((text + url).encode("utf-8")).hexdigest()
                        found[key] = {"text": text[:MAX_POST_CHARS], "url": url}
                except Exception as exc:
                    errors.append(f"selector {selector}: {type(exc).__name__}: {exc}")
            if scroll_steps > 1:
                try:
                    page.mouse.wheel(0, 1300)
                    page.wait_for_timeout(900)
                except Exception as exc:
                    errors.append(f"scroll: {exc}")

    by_url = {}
    for item in found.values():
        url = item["url"].split("?")[0]
        if not POST_URL.fullmatch(url):
            continue
        if url not in by_url or len(item["text"]) > len(by_url[url]["text"]):
            by_url[url] = {"text": item["text"], "url": url}
    posts = list(by_url.values())
    save_diagnostics(page, target_url, status, body_text, challenge, posts, errors)
    print(json.dumps({
        "target": target_url,
        "final_url": page.url,
        "http_status": status,
        "title": title,
        "challenge": challenge,
        "body_chars": len(body_text),
        "matches": len(posts),
        "errors": errors[:10],
    }, ensure_ascii=False))
    return posts, challenge


def send_to_worker(session, ingest, secret, post):
    payload = {
        "platform": "BINANCE SQUARE",
        "text": post["text"],
        "url": post["url"],
        "source": "square-public-page",
    }
    headers = {
        "Authorization": f"Bearer {secret}",
        "Content-Type": "application/json",
    }
    last_error = None
    for attempt in range(3):
        try:
            response = session.post(ingest, headers=headers, json=payload, timeout=20)
            if response.status_code in (408, 429, 500, 502, 503, 504):
                raise requests.HTTPError(f"retryable HTTP {response.status_code}: {response.text[:200]}")
            response.raise_for_status()
            return True, response.status_code
        except requests.RequestException as exc:
            last_error = str(exc)
            if attempt < 2:
                time.sleep(2 ** attempt)
    return False, last_error


def load_seen():
    try:
        data = json.loads(SEEN_FILE.read_text(encoding="utf-8"))
        return set(data if isinstance(data, list) else [])
    except (OSError, json.JSONDecodeError):
        return set()


def save_seen(seen):
    SEEN_FILE.write_text(json.dumps(sorted(seen), ensure_ascii=False, indent=2), encoding="utf-8")


def main():
    ingest = os.environ.get("WORKER_INGEST_URL", "").strip()
    secret = os.environ.get("WORKER_INGEST_SECRET", "").strip()
    if not ingest or not secret:
        print("CONFIG_ERROR: missing WORKER_INGEST_URL or WORKER_INGEST_SECRET", file=sys.stderr)
        return 2
    parsed = urlparse(ingest)
    if parsed.scheme != "https" or not parsed.netloc:
        print("CONFIG_ERROR: WORKER_INGEST_URL must be a valid HTTPS URL", file=sys.stderr)
        return 2

    manual_mode = os.environ.get("SQUARE_MANUAL_CHALLENGE", "").strip() == "1"
    interval = max(30, min(int(os.environ.get("SQUARE_SCAN_INTERVAL_SECONDS", "90")), 3600))
    seen = load_seen()
    browser_errors = []
    with sync_playwright() as p:
        if manual_mode:
            profile_dir = Path(os.environ.get("SQUARE_BROWSER_PROFILE", "browser-profile"))
            profile_dir.mkdir(parents=True, exist_ok=True)
            context = p.chromium.launch_persistent_context(
                user_data_dir=str(profile_dir), channel="chrome", headless=False,
                locale="en-US", viewport={"width": 1365, "height": 900},
                service_workers="allow",
            )
            print("BROWSER_MODE: installed Google Chrome; persistent profile")
        else:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(locale="en-US", viewport={"width": 1365, "height": 900})
        page = context.pages[0] if context.pages else context.new_page()
        page.on("pageerror", lambda exc: browser_errors.append(f"pageerror: {exc}"))
        page.on("console", lambda msg: browser_errors.append(f"console: {msg.text}") if msg.type == "error" else None)
        cycle = 0
        try:
            print(f"CONTINUOUS_SCAN: every {interval}s")
            while True:
                cycle += 1
                cycle_posts = {}
                challenge_targets = []
                for target in (SQUARE_URL, DIRECT_POST_URL):
                    posts, challenge = collect_posts(page, target)
                    if challenge:
                        challenge_targets.append(target)
                    for post in posts:
                        cycle_posts[post["url"]] = post

                fresh = [post for url, post in cycle_posts.items() if url not in seen]
                sent = failed = 0
                with requests.Session() as session:
                    for post in fresh:
                        ok, result = send_to_worker(session, ingest, secret, post)
                        if ok:
                            sent += 1
                            seen.add(post["url"])
                            print(f"INGEST_OK status={result} url={post['url']}")
                        else:
                            failed += 1
                            print(f"INGEST_FAILED error={result} url={post['url']}")
                save_seen(seen)
                print(json.dumps({
                    "cycle": cycle, "found": len(cycle_posts), "new": len(fresh),
                    "sent": sent, "failed": failed, "challenge_targets": challenge_targets,
                    "next_scan_seconds": interval,
                    "finished_at_utc": datetime.now(timezone.utc).isoformat(),
                }, ensure_ascii=False))
                if browser_errors:
                    DIAG.mkdir(exist_ok=True)
                    (DIAG / "browser-errors.json").write_text(
                        json.dumps(browser_errors[-100:], ensure_ascii=False, indent=2), encoding="utf-8"
                    )
                page.wait_for_timeout(interval * 1000)
        except KeyboardInterrupt:
            print("STOPPED: user requested shutdown")
        finally:
            context.close()
            if not manual_mode:
                browser.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
