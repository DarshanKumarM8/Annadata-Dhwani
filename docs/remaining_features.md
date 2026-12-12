# Annadata Dhwani: what is not built yet (as of 5 Dec 2026)

Target: an almost complete end-to-end product by **13 December 2026**.

Compared `FINAL_IMPLEMENTATION_PLAN.md`, `TASK_DIVISION.md` and `docs/` against the code on `main` plus the uncommitted fixes.
This is a reading of the code, not a test of each gap. Sizes are rough estimates: S = under half a day, M = about a day,
L = two days or more.

## A. The trade loop stops short (needed for "end to end")

| # | Missing | State today | Source | Size |
|---|---|---|---|---|
| A1 | Payment confirmation on the FPO agent screen | API exists; only the `/demo` board has a button | Plan 7.8 | S |
| A2 | Pickup: weighed quintals per lot, deal `PICKED_UP`, listings `SOLD`, amounts recalculated | Not built | Plan 6.3, 7.8 | M |
| A3 | Ledger (money owed per party, agent ₹50 payout) | Table exists, nothing writes it | Plan 2.2 #33, 7.8 | S |
| A4 | Buyer no-show: cancel deal, strike, reopen bidding; 3 strikes suspends | Not built | Plan 6.3, E7 | M |
| A5 | What happens after `NO_BID`: expire or repool listings | Nothing follows; lots stay active, so the farmer likely cannot relist that crop | Plan O2 | M |
| A6 | Keypad: hear listing status, withdraw a listing | Menu only offers "new listing" or "helper" | Plan 5.4 | M |
| A7 | Expiry sweepers (old listings, unconfirmed entries) | Only call sessions and stuck jobs are swept | Plan 5.4, 7.9 | S |

## B. Onboarding and administration

| # | Missing | State today | Source | Size |
|---|---|---|---|---|
| B1 | Buyer self-registration with licence number | Not built (login already blocks unapproved buyers) | Plan 6.1 | M |
| B2 | Admin screen: approve or suspend buyers | Not built | Plan 6.4 | M |
| B3 | Farmer roster CSV import with location checks | Only the `add_farmer.py` command | Plan 6.4, G1 | M |
| B4 | Manage FPOs, agents, collection points, deduction rules | Seed scripts only | implied | M |

## C. Helper queue (triage)

| # | Missing | State today | Source | Size |
|---|---|---|---|---|
| C1 | Helper queue tab in the agent app | Tickets are created; claim and bridge APIs exist; no screen | Plan 7.9 | M |
| C2 | Agent enters a listing for a farmer, farmer confirms on an automatic call | Not built | Plan 7.9, F5 | L |
| C3 | Real masked call between helper and farmer | Simulated | Plan 6.5, cut line | M |

## D. Voice and telephony

| # | Missing | State today | Source | Size |
|---|---|---|---|---|
| D1 | Real phone call working end to end | Adapter built and tested with mocks; Exotel flow ended after a keypress; this copy has no Exotel keys | Cut line 6 | M, needs the Exotel dashboard |
| D2 | Native-speaker review of Kannada and Hindi prompts | 97 of 110 prompts are marked `reviewed: false` | Plan T1, A2 | M, needs a person |
| D3 | "9 for more crops"; more crops and districts | 3 crops, Mandya and Mysuru | Plan 5.4 | M |
| D4 | Calling hours; retry timing for production | Not built | Plan E4 | S |
| D5 | Seasonal crop shortlist from 3 years of mandi arrivals | Static table | Plan 2.2 #12 | M |
| D6 | Bhashini voices; Marathi | edge-tts only; Marathi cut | Plan 7.3 | M each, needs access |
| D7 | Asterisk and softphone path | Cut (stretch) | Plan 2.2 #5 | L, optional |

## E. Problem 6.1 extensions (described in the new hackathon submission, not built)

| # | Missing | Size |
|---|---|---|
| E1 | "Sell now or hold" agent: nearby mandi comparison, 30-day trend, range and data basis | L |
| E2 | Shelf-life timers that raise a lot's urgency and shorten bidding | M |
| E3 | Store & Borrow: warehouse receipt and bank credit offer (partners would be simulated) | L |
| E4 | Warehouse and bank roles and screens | L, part of E3 |

## F. Production readiness

| # | Missing | State today | Source | Size |
|---|---|---|---|---|
| F1 | Remove the hardcoded API key and rotate it | `fetch_samples.py` appears to contain one, in a public repo | found in review | S, urgent |
| F2 | Real secrets and passwords; switch off demo-only tools (`/demo`, simulate-farmers, flush-Redis) | Example values in use | Plan 8 | S |
| F3 | Deployment with HTTPS (containers, hosting, backups, CI) | Nothing; runs on one laptop | Plan roadmap day 11 | L |
| F4 | Installable agent app (PWA), tested on a real Android phone | Plugin installed, not wired | Plan 7.8 | M |
| F5 | Daily price ingestion | Loads only when the table is empty; data here is 22 days old | Plan 7.4 | S |
| F6 | Live call states on the ops page | Page polls; no `call.state` events | Plan 6.6 | S |
| F7 | Load, failure-injection and browser end-to-end tests | Unit and integration tests only (157) | Plan 13 | M |
| F8 | Clean-up: unused `backend/app/routers/`, 4 ignored test files, unused `AgentVerify.tsx` | Present | D8 notes | S |
| F9 | Consent withdrawal and data deletion | Not built | Plan L2 | S |
| F10 | Updated demo video, deck, backup laptop run | Docs describe the old setup | Plan 10 | M |

## G. Recommend leaving out (money, approvals or poor fit)

Escrow, IMPS or e-RUPI payouts; DLT SMS receipts; AgriStack; ONDC or e-NAM sync; speech recognition for crop entry;
H3 hexagons; per-farmer counter-bids; geo-DID numbers per taluk. Reasons are in section 2 of the implementation plan.
State-law licensing and TRAI rules need legal advice before any real trade.

## Suggested priority for 13 December

1. **Must:** F1, F2, A1–A5, B1, B2, F3, F5
2. **Should:** E1, E2, A6, B3, C1, D1, D2, F4
3. **If time remains:** E3, C2, B4, A7, D3, D4, F6–F10

## Phase 6 (launch readiness), 12 December 2026

The tables above are from 5 December and are largely built since. Phase 6 code is in. Still open:

| What | Why it matters | Who |
|---|---|---|
| Install the agent app on a real Android phone; offline capture there | Only tested in a desktop browser | Nahyan (N6.1) |
| Set up `rclone` and `BACKUP_REMOTE`, and the backup cron, on the server | Backups stay on the server until then | Nahyan |
| Deploy to the real server and repeat the load run there | Figures so far are from a laptop | Nahyan, then Darshan |
| Privacy, terms and consent text | Legal review | Nahyan (N6.2) |
| Login token is kept in `localStorage` (12 h) | A script injection could read it; the content security policy limits that. A cookie with CSRF protection is the stronger option | later |
| `react-router` 6 has a published advisory | Fixed only in version 7, a breaking upgrade | later |
| A call cut during a cache outage can stay "busy" up to 5 minutes | Farmer has to redial later | later |
| Kannada and Hindi audio for new menus; review of wording | Calls beep for those prompts | ffmpeg, then a speaker |
| The browser run is not part of CI | Run `scripts/e2e.py` by hand before a release | later |
