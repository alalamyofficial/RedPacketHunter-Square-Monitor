# RedPacketHunter Square Monitor

Advanced best-effort monitor for publicly visible Binance Square content. It checks the configured direct post URL and the public Square feed, extracts keyword matches, and forwards them to the RedPacket Hunter Cloudflare Worker for Telegram alerting.

## What it does
- Checks a known direct Square post URL, then the public Square homepage.
- Scans rendered post/feed containers and normal post links.
- Matches English and Chinese red-packet / giveaway terms.
- Normalizes text and deduplicates matches within each run.
- Retries transient Worker ingestion failures (429/5xx/timeouts).
- Writes page HTML, screenshot, structured report, browser errors, and run summary as a GitHub Actions artifact.
- Manual claim alerts only. No automatic claiming.

## What it cannot guarantee
- This is not an official Binance Square read API.
- GitHub scheduled workflows are best-effort and may start late.
- Binance may serve different content, require sign-in, rate-limit, or present a security challenge to automated sessions.
- A challenge is recorded as an access state; the monitor does not solve or evade it.
- Selector changes or lazy-loaded content can cause missed posts. Validate against real run artifacts.

## Required GitHub Actions secrets
In **Settings → Secrets and variables → Actions**, configure:
- `WORKER_INGEST_URL`: HTTPS Worker endpoint ending in `/ingest/square`.
- `WORKER_INGEST_SECRET`: same private value as Cloudflare Worker secret `WORKER_INGEST_SECRET`.

Never commit tokens or secrets.

## Run
Open **Actions → Binance Square Monitor → Run workflow**. Scheduled runs are configured every five minutes. Inspect the uploaded diagnostics artifact after each run:
- `report.json`: per-target access and extraction state.
- `square-page.html` / `square-page.png`: last inspected page.
- `browser-errors.json`: browser-side errors, if any.
- `run-summary.json`: matches, successful ingestion, failures, and challenge targets.

## Status interpretation
- `matches > 0`: keyword candidates were extracted; check Telegram for alerts.
- `matches = 0` with `challenge_targets`: the automated session received a security challenge.
- `matches = 0` without a challenge: no matching visible posts were extracted; this does not prove there were no relevant posts on Square.
- `failed > 0`: Worker ingestion failed after retries.
