# RedPacketHunter-Square-Monitor

A best-effort monitor for publicly visible Binance Square posts. It scans the public page with Playwright and forwards keyword matches to the RedPacket Hunter Cloudflare Worker.

## Limitations
- This is browser-based monitoring, not an official Binance Square feed API.
- Binance may change its page, require login, rate-limit, or block automation. Posts can be missed and alerts are not guaranteed.
- It only sends manual-claim alerts. It never claims packets.
- GitHub scheduled runs are best-effort and may be delayed.

## Required GitHub Actions secrets
Add these in **Settings → Secrets and variables → Actions → New repository secret**:
- `WORKER_INGEST_URL`: the secure ingestion endpoint URL on your Cloudflare Worker.
- `WORKER_INGEST_SECRET`: a long random secret shared with that Worker.

Do not commit tokens, passwords, or secrets.

## Schedule
The workflow is configured for every 5 minutes and can also be started manually from **Actions → Binance Square Monitor → Run workflow**.
