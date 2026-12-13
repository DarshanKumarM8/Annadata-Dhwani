# End-to-end browser run

Run 2026-12-13 07:52 UTC on Windows, command `python scripts/e2e.py` (from `backend/`).
Simulator phone and headless browser; no real Exotel call, no real camera or Android device (those are Nahyan's N6.1).

| Step | Result | Detail |
|---|---|---|
| farmer lists a crop from the phone simulator | pass | 25 quintals at Rs 3600.00 listed by keypad |
| agent app is installable | pass | manifest with 192 and 512 icons, service worker active |
| agent verifies without a network | pass | saved offline, page reopened offline, uploaded by itself when the network returned |
| buyer bids | pass | Rs 3800 bid is leading |
| farmer's phone rings and accepts; a deal is made | pass | deal at Rs 3800.00, CONFIRMED |
| buyer sees the deal | pass | 0.4 s |
| admin signs in | pass | 0.6 s |
| a second farmer lists a crop | pass | 4.0 s |
| a lot is booked into storage | pass | 1.1 s |
| warehouse records the deposit | pass | 1.5 s |
| lender offers a loan against it | pass | 1.5 s |
| ops page shows call state live | pass | a call's state appeared on the ops page while it was live |
| FPO manager screen | pass | admin created a manager; the manager signed in and opened the tabs, and saved a crop menu |
| buyer map | pass | warehouse distance, a watch, district and state totals, and the place filter |
| a crop that is not in the menu reaches the agent | pass | pressed 0, spoke into a fake microphone, the agent claimed the ticket and played it |
| no uncaught errors in any page | pass | 0.0 s |
