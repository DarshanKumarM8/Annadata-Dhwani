# Load and failure-injection run

Run 2026-12-12 14:00 UTC on Windows AMD64, one API worker, local Postgres and Valkey containers.
Command: `python scripts/load_test.py --chaos` (from `backend/`). Figures from a laptop say nothing exact about the server.

| Check | Result | Measured |
|---|---|---|
| 50 concurrent calls, 1 s think time | pass | 450 prompts answered in 12 s, p95 33 ms, max 49 ms (target p95 < 150), 50 listings, 0 errors (round trip seen by the phone; the simultaneous commit is the next line) |
| 50 commits to one (pickup point, crop) at once | pass | 1 cluster(s), total_qtl 475 against a sum of 475; slowest commit answered in 1323 ms |
| 20 buyers x 5 bids | pass | 100 requests in 4.1 s: 20 accepted, 80 too low, 0 server errors; 1 LEADING, prices strictly increasing: True |
| 30 dashboards at 20 events/s | pass | 30 clients, 200 events: 30 received every seq in order |
| 200 call jobs, concurrency 5 | pass | 200/200 DONE in 42 s, most calls at once: 5 |
| call dropped at each state, then redialled | pass | resumed at CROP, QTY, QTY_CONFIRM, PRICE, FINAL |
| backend killed mid-call | pass | resumed at PRICE, 0 s after the restart |
| cache (Valkey) stopped for 10 s | pass | during: /health redis='down' after 4.1 s, key press -> ConnectionClosedError; redial accepted 273 s after it came back, then exactly 1 listing |
| Postgres restarted | pass | recovered 1.8 s after the restart began, slowest request 1.1 s, answers seen [401, 500] |
| dashboard offline, then reconnects with since | pass | 50/50 missed events replayed once, in order |

Covered by the automated tests instead (`pytest`): Valkey flushed mid-call, duplicate webhooks, key bounce (`test_reliability.py`),
call window and clock (`test_callwindow.py`), missing audio (`test_static_audio.py`), price ingestion (`test_price_ingestion.py`).
