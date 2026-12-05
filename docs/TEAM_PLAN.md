# Annadata Dhwani: full-product plan for two people

Written 5 Dec 2026. Replaces the 24-hour `TASK_DIVISION.md` for all new work. The gap list behind it is
`docs/remaining_features.md`.

**Goal:** a complete, deployed, end-to-end product.
- A farmer on a button phone lists a crop, gets advice on when and where to sell, sells through a verified and pooled auction, or stores the crop and borrows against it.
- Buyers, FPO agents, warehouses, banks and an admin each have their own working screen.
- Everything runs on a real HTTPS server with real phone calls.

**Cost rule:** everything runs on open-source software and free services. The only things that can cost money are Exotel
calls beyond the trial credit and, optionally, the Anthropic API (the advisor works without it, using fixed templates).
No domain is bought: the server gets a free DuckDNS name with a free Let's Encrypt certificate.

**Scope rule:** nothing from the original plan is cut for time. Only the items in section 9 stay out, because they need money,
licences or access we cannot get.

---

## 1. Who does what

| | **Darshan** (with Claude Code) | **Nahyan** |
|---|---|---|
| Role | All code: backend, frontend, database, voice pipeline, infrastructure as code, tests, documentation | Everything a person must do: Exotel, accounts and payments, real phones and devices, people (FPO, traders, warehouses, banks, native speakers), content review, testing and sign-off, demo assets |
| Works in | Feature branches, pull requests into `main` | The staging website, real phones, the Exotel dashboard, GitHub Issues |
| Hands over | A pull request plus "how to test" notes; a deploy to staging | Decisions, keys (privately), data files, review sheets, bug reports with steps, sign-off |

**Rules**
1. Every Darshan package ends with tests passing in CI and a deploy to **staging**. Nahyan tests it there, never on Darshan's laptop.
2. Nahyan reports problems as GitHub Issues: steps, expected result, actual result, screenshot, phone model. Label them `bug`, `content` or `exotel`.
3. Secrets (Exotel keys, API keys, server passwords) are shared privately and go into the server's `.env`. They are never committed, never pasted into chats with others, and never put in an issue.
4. A 15-minute call each day covers what was done, what is blocked, and what to hand over.
5. A package is "done" only when its **acceptance** lines are true on staging and Nahyan has ticked them.

---

## 2. Order of work

| Phase | Darshan builds | Nahyan does in parallel | Darshan effort |
|---|---|---|---|
| 0. Foundation | Safety fixes, migrations, CI, staging deploy | Free server, free DuckDNS name, accounts, key rotation | 1.5 days |
| 1. Complete the trade | Payment and pickup in the agent app, ledger, no-show, no-bid repooling, buyer history | Book FPO and trader conversations; test the trade on staging | 2 days |
| 2. Farmer voice | Status, withdraw, more crops, calling hours, prompt pipeline | Native-speaker review; Exotel live calls on staging | 2 days |
| 3. Onboarding and admin | Buyer registration, admin console, farmer import, consent withdrawal | Field data (crops, prices, deductions, collection points, roster) | 2 days |
| 4. Helper queue | Helper tab, masked bridge call, proxy listing with a confirmation call | Exotel bridge setup and tests | 1.5 days |
| 5. Problem 6.1 features | Price history, sell-or-hold advisor, shelf-life timers, Store & Borrow with warehouse and bank screens | Warehouse and bank data; review the advice wording | 4 days |
| 6. Production hardening | Installable agent app, security, backups, monitoring, end-to-end and load tests, documentation | Real-device testing, legal checklist, demo video and deck, backup laptop | 2 days |

Total Darshan effort is about 15 working days. Phases 0 and 1 come first, in that order. After that the order is a
recommendation, not a dependency, except where a package lists **Needs**.

**For a 13 December milestone:** finish phases 0–2 and the advisor and shelf-life parts of phase 5. Show the rest as built
screens with the remaining work listed.

---

## 3. Phase 0: foundation

### Darshan

**D0.1 Exposed key and secrets**
- Remove the hard-coded data.gov.in key from `fetch_samples.py`; read `DATA_GOV_KEY` from the environment.
- Add a start-up check: with `DEMO_MODE=0`, refuse to start if `JWT_SECRET` or `WEBHOOK_SECRET` is shorter than 32 characters or equals the `.env.example` value, or if `SEED_PASSWORD` is `change-me`.
- With `DEMO_MODE=0`, these return 404: `/demo`, `/demo/sample.jpg`, `POST /api/admin/clusters/{id}/simulate-farmers`, `POST /api/ops/chaos/flush-redis`.
- **Acceptance:** `git grep` finds no key; a production start with example secrets exits with a clear message; the demo routes return 404 in production mode.

**D0.2 Commit and clean up**
- Commit the three pending fixes (farmer tally, countdown, login hint).
- Delete the unused `backend/app/routers/` package after moving anything still useful (check `prices.py`, `ops.py`).
- Delete or fix the four test files ignored in `backend/pytest.ini`, `frontend/src/routes/AgentVerify.tsx`, and `backend/scripts/_fix_test_patch.py`.
- **Acceptance:** `pytest` has no `--ignore` lines and passes.

**D0.3 Database migrations**
- `db/001_schema.sql` runs only on a brand-new volume. Add `db/migrations/NNN_name.sql`, a `schema_migrations` table and `backend/scripts/migrate.py` (applies pending files in order, one transaction each).
- Run it at backend start, or as a step in the deploy.
- Every schema change below is a new migration file.
- **Acceptance:** an existing dev database and an empty one both end up with the same schema.

**D0.4 Continuous integration**
- GitHub Actions on every pull request:
  - service containers `postgis/postgis:16-3.4` and `valkey/valkey:8`
  - migrations, then `pytest`, `tsc -b` and `vite build`
- **Acceptance:** a red check blocks merging into `main`. Nahyan turns on branch protection.

**D0.5 Containers and staging deploy**
- `backend/Dockerfile`: Python 3.12 slim, non-root user, uvicorn with 2 workers.
  - Check the background loops first: the job worker, scheduler and hub must run in **one** process, or use a lock. Otherwise run 1 worker.
- `frontend/Dockerfile`: build, then serve the static files with Caddy.
- `docker-compose.prod.yml`: `db`, `cache`, `api`, `web`, each with a health check, a restart policy, named volumes for `media/` and `audio/mix`, and no database port open to the internet.
- `Caddyfile`:
  - one free hostname, `<name>.duckdns.org`, with automatic HTTPS from Let's Encrypt
  - the frontend at `/`; `/api`, `/ws`, `/tel`, `/audio`, `/media` and `/health` proxied to the backend
  - WebSocket upgrade
  - security headers
- Images built for **ARM64** as well (the free Oracle server is ARM): use multi-arch base images and check that `asyncpg`, `bcrypt` and the PostGIS image install there.
- `deploy.sh`: pull, build, migrate, restart.
- CORS limited to the site's own hostname.
- **Fallback with no server:** the same `docker-compose.prod.yml` runs on Darshan's laptop behind the existing free ngrok address (`ngrok http 80 --url <static ngrok domain>`). It only works while the laptop is on, and browser visitors see ngrok's warning page once.
- **Needs:** N0.1 (server and DuckDNS name).
- **Acceptance:**
  - `https://<name>.duckdns.org/health` is green.
  - The buyer screen works over HTTPS.
  - The agent camera works on a phone, because HTTPS allows it.
  - Exotel can fetch `https://<name>.duckdns.org/audio/mix/...` (HEAD and GET return 200).

### Nahyan

**N0.1 Free server and free hostname** (no purchase)
- Sign up for **Oracle Cloud Free Tier**. A card is asked for verification only; choose the Always Free shapes so nothing is charged.
  - Pick the Mumbai or Hyderabad region if available.
  - Create an **Ampere A1** instance (Always Free, ARM) with Ubuntu 24.04 and at least 2 OCPUs and 8 GB RAM.
  - Free ARM capacity is sometimes out of stock. If so, retry later or try another free region.
- Open ports 80 and 443 in **both** the Oracle security list and the server firewall; keep 22 for SSH.
- Sign in to **DuckDNS** (free) and create a name such as `annadata.duckdns.org` pointing at the server's public IP. If the IP is not reserved, install DuckDNS's update script.
- On the server: install Docker and the compose plugin, create a non-root deploy user with SSH key login only, and give Darshan SSH access.
- If no free server can be had in time, use the laptop fallback in D0.5 until one is available.
- This server replaces ngrok: Exotel gets a fixed HTTPS address that never changes.

**N0.2 Accounts and keys**
- **data.gov.in:** create a new API key. Ask Anirudh, as the account owner, to revoke the exposed one.
- **Anthropic API (optional, paid per use):** only if the team wants AI-written advice explanations in phase 5. Set a low spending limit and send the key privately. Without it, the advisor uses fixed templates.
- **UptimeRobot** (free): monitors on `/health` and the home page, with alerts to both phones.
- **Off-site backup storage** (free): Oracle's Always Free object storage, or a Google Drive folder. Give Darshan write credentials for nightly database dumps.
- **GitHub:** protect `main` (require the CI check and one review), and add Nahyan as a collaborator if not already.

**N0.3 Decisions to make on day 1** (with Darshan)

| Decision | Recommendation |
|---|---|
| Hosting | One free Oracle server with a free DuckDNS name and Caddy (N0.1); laptop plus ngrok only as a fallback |
| Exotel | A paid plan with KYC if the trial has expired, otherwise a new trial timed for the milestone (see N2.1) |
| Languages | Kannada, Hindi and English; Marathi only if a native reviewer is available |
| Districts and crops | Mandya and Mysuru first; crops from the FPO conversation (N3.1) |
| Warehouse and bank partners | Seeded, clearly labelled sample partners, unless a real one agrees to a pilot |

---

## 4. Phase 1: complete the trade

### Darshan

**D1.1 Agent app restructure** (`frontend/src/routes/AgentApp.tsx`)
- Split the 1,149-line file into components under `components/agent/`.
- Four tabs: **Verify** (as now), **Deals** (D1.2, D1.3), **Helper** (phase 4) and **History**.
- Unread badges driven by WebSocket events (`deal.created`, `deal.updated`, `task.created`).
- **Acceptance:** an agent sees a new deal within 2 s, without refreshing.

**D1.2 Payment confirmation in the agent app**
- On the Deals tab, deals in `PAYMENT_REPORTED` show the buyer's payment reference and a "Money received" button. It calls the existing `POST /api/agent/deals/{id}/payment-confirmed`, after a confirmation dialog.
- **Acceptance:** the buyer screen moves to PAID live.

**D1.3 Pickup with weighing**
- `GET /api/agent/deals/{id}`: lots as "Lot n", with the farmer's first name and village (never the phone), agreed quantity and ask.
- `POST /api/agent/deals/{id}/pickup`, body `{weights:[{listing_id, actual_qtl}]}`:
  - allowed only when the deal is `PAID`, otherwise `409 NOT_PAID`
  - each weight is between 0 and 110 % of the listed quantity
  - weight > 0 → listing `SOLD` with `actual_qtl`; weight 0 → listing excluded (back to `ACTIVE` and repooled)
  - recompute the deal's quantity, gross value and 1.5 % platform fee from the actual weights
  - deal → `PICKED_UP`
  - write ledger rows `PLATFORM_FEE` and `FPO_VERIFICATION_FEE` (₹50, from a setting); one transaction
  - emit `deal.updated` with the final quantity and amount
- Screen: a weight field per lot, a running total, and a "Record pickup" button that is disabled until the deal is PAID.
- **Acceptance:**
  - pickup before PAID is refused
  - weights change the final amount on the buyer screen
  - ledger rows exist once and are not duplicated on a retry (idempotent)

**D1.4 Buyer no-show and strikes**
- `POST /api/agent/deals/{id}/no-show`, body `{reason}`, allowed after `pickup_by` (demo mode: any time):
  - deal → `CANCELLED`; ledger rows → `VOID`
  - buyer `strikes + 1`; at 3 strikes the buyer is `SUSPENDED`, which blocks login and bidding
  - listings → `ACTIVE`; the cluster goes back to `BIDDING` with a fresh window (best bid cleared)
- A daily check flags deals still `CONFIRMED` one day after `pickup_by` on the agent's Deals tab. It does not cancel them automatically.
- **Acceptance:** three no-shows suspend a buyer; the farmers' grain is offered again.

**D1.5 After no bid; listing expiry**
- When a cluster becomes `NO_BID`, move its active listings into the current joinable cluster for the same collection point and crop. They can then pool with new lots, and the old cluster stays as history.
- A sweeper (every 10 minutes) sets listings past `expires_at` (7 days) to `EXPIRED`, recomputes their cluster, and expires `PENDING_CONFIRM` proxy listings older than 48 hours.
- `has_live_listing` already ignores `EXPIRED`, so the farmer can list the crop again.
- **Acceptance:** after NO_BID the lots appear in an OPEN or READY cluster; an expired lot disappears from the buyer board, and the farmer can relist.

**D1.6 Disputes** (minimal)
- `POST /api/agent/deals/{id}/dispute` with a note → `DISPUTED`.
- The admin console (D3.2) resolves it to `PICKED_UP` or `CANCELLED`.

**D1.7 Buyer history and statements**
- Buyer page tabs: **Market** (today's screen), **My bids**, **My deals**. My deals has a timeline per deal (CONFIRMED → PAYMENT_REPORTED → PAID → PICKED_UP) and a printable statement: lots, weights, amount, platform fee, FPO payee.
- **Acceptance:** a finished deal prints a correct one-page statement.

**Tests:** pytest for every rule above (pickup before payment, weight bounds, ledger written once, three strikes, NO_BID repool, expiry).

### Nahyan
- **N1.1** Run the whole trade on staging as buyer and agent on two devices; file issues.
- **N1.2** Book one call or visit with an FPO (for N3.1) and three short trader calls for N3.2.

---

## 5. Phase 2: farmer voice

### Darshan

**D2.1 Status and withdraw by keypad**
- New `MAIN` menu: "1 new listing, 2 hear the status of your listings, 3 withdraw a listing, 0 helper".
  - Phase 5 adds "4 market advice" and "5 store and borrow".
- `STATUS`: for each live listing, read crop, quantity and status:
  - waiting for buyers
  - buyer found at ₹P, waiting for your answer
  - sold, X quintals at ₹P
  - expired
- `WITHDRAW_PICK` (1–3 chooses the listing), then `WITHDRAW_CONFIRM`:
  - 1 → `WITHDRAWN`, recompute the cluster
  - refused with an explanation if the cluster is `BIDDING`, `CONFIRMING` or `DEAL`
- Add the new states to `contracts/states.md`, the new clip ids to `contracts/clip_ids.txt`, and English text to `prompts.yaml`.
- **Acceptance:** engine table tests for every key, timeout and invalid key in the new states.

**D2.2 Top 10 crops for the region, and "9 for more"**
- **Ranking built from data, not typed in:**
  - `scripts/build_crop_ranking.py` loads up to 3 years of **mandi arrivals** per district and month (Agmarknet arrival quantities on data.gov.in) and the **district crop-area statistics** (the government's area, production and yield data on data.gov.in).
  - Score per district, month and crop = share of arrivals in that month (weight 0.7) + share of district crop area (weight 0.3). Keep the top 10 in `crop_calendar` with their rank and a `source` note.
  - Re-run monthly from the scheduler. If a source has no data for a district, use the other one alone and say so in the admin console.
- **Personal order:** in the call, the farmer's own crops from past listings come first, then the district's ranking for this month.
- **Keypad:** `CROP` reads 3 crops per page; 9 goes to the next page, up to 4 pages (10 crops plus "0 helper"). The last page says "press 0 for a helper if your crop is not listed".
- Add every ranked crop to `crops` with its Agmarknet name, keypad bounds and MSP (from N3.1), as a migration, and generate its name clip in each language.
- **Acceptance:**
  - Mandya and Mysuru each have a 10-crop ranking with a source per month.
  - A farmer who listed maize before hears maize first.
  - Every one of the 10 crops can be chosen by keypad.

**D2.3 Calling hours and production retries**
- Settings `CALL_WINDOW=08:00-20:00` (IST) and `DEMO_MODE` off. Jobs due outside the window move to the next opening.
- The confirmation deadline for a bid offer is extended by the time spent outside the window.
- Production backoff is 2, 10 and 30 minutes.
- **Acceptance:** a job created at 21:00 runs at 08:00; demo mode ignores the window.

**D2.4 Prompt review pipeline**
- `scripts/prompts_export.py`: writes a CSV with id, English, Kannada, Hindi, where it is used, and reviewed.
- `scripts/prompts_import.py`: reads Nahyan's corrected CSV back into `prompts.yaml`, then regenerates only the changed clips.
- `scripts/import_recordings.py`: if a human records clips, converts any WAV, MP3 or M4A into the 8 kHz mono 16-bit format with loudness normalisation, named by clip id.
- **Acceptance:** a round trip changes only the edited clips.

**D2.5 Exotel fixes** (from N2.1 findings)
- Fix whatever the applet-by-applet log shows, for example the reply format after the Passthru step, or the step numbering.
- Point all URLs at `https://<name>.duckdns.org`.

### Nahyan

**N2.1 Exotel live calls** (all Exotel work is Nahyan's)
1. Check the account: is the trial still active, how much balance is left, and what the KYC status is. Decide trial vs paid with Darshan.
2. In App Bazaar, rebuild or edit the `annadata-ivr` flow so every Gather and Passthru URL points to `https://<name>.duckdns.org/tel/exotel/<WEBHOOK_SECRET>/...`. Darshan supplies the exact URLs from `python backend/scripts/exotel_check.py`.
3. Set the missed-call number's webhook. Whitelist the test phones (trial).
4. Reproduce "the call ends after a key press". Open the call in Exotel's call log and screenshot each applet's result (which branch it took, and the HTTP code from our server). Darshan reads our side with `python backend/scripts/exotel_trace.py`.
5. Once fixed, run and record this matrix, five times each, in `docs/exotel_setup.md`:

| Test | Pass |
|---|---|
| Missed call → callback → complete listing | Listing visible on the buyer screen within 90 s of the missed call |
| Wrong keys and a forgotten `#` | Re-prompt, then the correct value stored |
| Hang up mid-call, missed-call again | "Welcome back" at the same step |
| Offer call: accept (1, 1) and reject (2) | Correct tally on the buyer screen |
| Key 8 repeat, key 0 helper | Prompt repeats; helper ticket appears |
| Missed call from a prepaid SIM on 2 operators | Balance unchanged (screenshot before and after) |

6. Ask Exotel in writing:
   - per-minute rates (for the unit economics)
   - whether automated service calls need a 140 or 1600 series number or registration (TRAI)
   - whether trial credit can be extended

**N2.2 Native-speaker review**
- Get the CSV from D2.4. Have a native Kannada speaker and a native Hindi speaker correct every line.
- Mark `reviewed` only for lines a native speaker approved.
- Then listen to the regenerated clips **on a button phone over a real call**. Note any word that is hard to understand, and send the sheet back.
- Repeat for each new batch of prompts in phases 2, 4 and 5.

---

## 6. Phase 3: onboarding and administration

### Darshan

**D3.1 Admin accounts**
- Migration: an `admins` table (email, bcrypt password, name) and `POST /api/auth/admin/login` issuing the `admin` role.
- Remove the special-case `admin@demo.test` buyer row.
- Lockout after 5 failed logins (as for buyers).

**D3.2 Admin console** (`/admin`)

| Section | What it does |
|---|---|
| Buyers | List with status and strikes; approve, suspend and reinstate (resets strikes); view licence number |
| Farmers | Search by village or name; full phone visible to admin only; block or unblock; consent status; delete on request (D3.4) |
| Farmer import | Upload CSV `phone,name,village,lat,lon,fpo_name`; preview with errors per row; apply |
| FPOs and collection points | Create and edit; pick location on a Leaflet map; payee details |
| Agents | Create with a temporary PIN; reset PIN; deactivate |
| Crops and rules | Crops, bounds, MSP, shelf life (phase 5); deduction rules per district; crop calendar |
| Prices | Last ingestion time per district and crop; "refresh now"; manual price entry with source note |
| Deals and ledger | All deals with filters; disputes to resolve; ledger due and paid totals; CSV export |
| System | Health, call budget used today, queue depth, Exotel mode, recent errors |

- **Acceptance:** every action writes an audit row (new `audit_log` table: who, what, when, before, after).

**D3.3 Farmer import rules** (`POST /api/admin/farmers/import`)
- Normalise phone numbers to E.164.
- Each farmer must be within 5 km of one of their FPO's collection points (nearest wins); otherwise the row is rejected with the distance.
- Upsert by phone. If the name changed for an existing phone, reset language and consent (the number may have a new owner).
- **Acceptance:** a 200-row file with 5 bad rows imports 195 and reports the 5.

**D3.3a Farmer ID and exact location**
- Migration on `farmers`:
  - `farmer_id_no` (optional, unique when present), `farmer_id_type` (`AGRISTACK`, `FRUITS` or `OTHER`)
  - `id_verified_by` (agent), `id_verified_at`, `id_verification` (`UNVERIFIED`, `SEEN_BY_AGENT`, `VERIFIED_ONLINE`)
  - `location_source` (`ROSTER_VILLAGE` or `AGENT_GPS`), `location_accuracy_m`
- The CSV import accepts an optional `farmer_id_no` column, with a format check only (digits and length).
- **Agent app, "Farmers" screen** (members of the agent's FPO only, phone masked):
  - "I have seen the farmer's ID card": the agent types the last 4 digits, and they must match the stored number. Sets `SEEN_BY_AGENT`.
  - "Record farm location": GPS from the phone (accuracy ≤ 50 m) replaces the village centre, with `location_source = AGENT_GPS`. A move of more than 5 km from the collection point is refused, the same rule as the import.
- **Official lookup, built but switched off:** a `farmer_registry` adapter with `verify(id_no)` and `fetch(id_no)` (name, village, land plots), behind `FARMER_REGISTRY_ENABLED=0`.
  - It is turned on only if N3.4 gets approved access. It must use the farmer's consent step (OTP) that the access terms require.
  - Until then, no screen says "verified online".
- Buyers never see any of this; they see only "FPO-verified member".
- **Acceptance:** an agent can mark an ID as seen and record a farm location; a wrong last 4 digits is refused; the registry switch off means no outside call is ever made.

**D3.4 Consent withdrawal and deletion**
- Admin action: anonymise the farmer (name "Deleted farmer", phone replaced by a one-way hash), set `BLOCKED`, withdraw live listings.
- Keep trade records with no personal data; log the request in `consent_log`.
- **Acceptance:** after deletion, no screen or API shows the name or phone.

**D3.5 Buyer self-registration** (`/register`)
- Form: organisation, email, password (minimum 10 characters), phone, licence or GST number.
- Creates a `PENDING` buyer. Login tells a pending buyer "awaiting approval".
- No emails are sent; there is no mail service in scope. The admin sees new registrations at the top of the Buyers list.

**D3.6 Privacy and terms pages**
- Static pages linked in the footer, with text from N5.1.

### Nahyan

**N3.1 FPO field data** (in person or by phone, with sources written down)
- Collection points: name, GPS coordinates taken on site, and which FPO.
- Deductions per district: transport ₹ per quintal, handling ₹ per quintal, other %.
- Crops the members grow: names, local names, typical lot sizes, realistic price bounds, harvest months.
- Shelf life and storage per crop: days safe in a house, in a warehouse, and in cold storage; storage cost per quintal per month.
- Mandis farmers actually sell at, with coordinates (from Google Maps). Agmarknet market names must match exactly as the feed spells them.
- Send everything as one spreadsheet. Darshan turns it into migrations.

**N3.2 Trader interviews** (3 or more): would they pay 1.5 %? What minimum lot size do they need? How do they pay today? Write short notes.

**N3.3 Test roster:** a CSV of 10–20 real people who agreed to be test farmers (team, family, friends), with their village coordinates, for the import test.

**N3.4 Request official farmer-registry access**
- Write to the Karnataka Department of Agriculture (and the AgriStack contact it names) asking how an FPO-led platform can verify a farmer's ID with consent: **AgriStack Farmer Registry** or Karnataka's **FRUITS** database.
- Ask: whether a private platform or a partner FPO can get access, what the consent method is (for example, an Aadhaar OTP), what data is returned (name, village, land plots and their locations), the sandbox or test process, and the time it takes.
- Record the reply in `docs/registry_access.md`. Until access is granted in writing, the product says "FPO-verified member", never "government-verified".

**N3.5 Check the crop ranking:** compare the top-10 lists from D2.2 with what the FPO says members actually grow each season, and report any crop that is missing or ranked oddly.

---

## 7. Phase 4: helper queue

### Darshan

**D4.1 Helper tab in the agent app**
- Open tickets for the agent's FPO: village, first name, reason, waiting time. Never the phone.
- Buttons: **Claim**, **Call**, **Enter listing for farmer**, **Resolve** (with a reason).
- Live updates via `task.created`.

**D4.2 Masked bridge call**
- `exotel.bridge(agent_phone, farmer_phone)` uses Exotel's two-number connect, so both phones show the platform number.
- The existing `/bridge` endpoint returns the 2-digit code once and starts the call (`mode: "exotel"`). With the simulator it stays `"simulated"`, with a banner.
- **Needs:** N4.1.

**D4.3 Proxy listing with farmer confirmation**
- `POST /api/agent/triage/{id}/proxy-listing` with `{crop_code, qty_qtl, ask_price}` → listing `PENDING_CONFIRM`, source `AGENT_PROXY`, not counted in the cluster, plus a `PROXY_CONFIRM` call job.
- New engine flow `PROXY_READBACK`: reads back crop, quantity and price; 1 → `ACTIVE` and join the cluster; 2 → `WITHDRAWN` and flag the ticket for review. New clips go through the D2.4 pipeline.
- Expires after 48 hours (D1.5 sweeper).
- **Acceptance:**
  - a rejected proxy listing never appears to buyers
  - a confirmed one does
  - the agent cannot set a price the farmer did not hear

**D4.4 Tests:** three failed calls → one ticket; the code is shown once; a second bridge returns `409 CODE_USED`; after 24 hours `409 CODE_EXPIRED`.

### Nahyan
- **N4.1** Enable two-number calls on Exotel. Test a bridge between two team phones and confirm both see only the ExoPhone number (screenshots).
- **N4.2** Act as an agent and a farmer through the whole helper flow on staging, five times.

---

## 8. Phase 5: Problem 6.1 features

### Darshan

**D5.1 Price history and daily ingestion**
- A scheduler job runs at 10:30 and 14:30 IST: ingest every market for every district and crop, keep all rows (`mandi_prices` already has `market`), recompute floors.
  - Retry on failure; alarm in `/health` if prices are older than 2 days.
- Migration: a `mandis` table (name as spelled by Agmarknet, district, lat, lon) from N3.1.
- Backfill: check whether a data.gov.in dataset gives past dates. If yes, a script loads 90 days. If not, history starts accumulating from day 1, and the advisor says "based on N days of data".
- **Acceptance:** two scheduled runs a day; the admin Prices page shows freshness per crop.

**D5.2 Sell-or-hold advisor**

Calculations are plain code. The language model only explains and never invents a number.

- `services/advisor.py` → `advise(farmer_id or collection_point_id, crop, qty)` returns:

```json
{"options":[{"kind":"SELL_HERE","net_per_qtl":3430},
            {"kind":"SELL_AT","mandi":"Mysuru","distance_km":42,"net_per_qtl":3512},
            {"kind":"HOLD","days":21,"expected_net_per_qtl":3650,"range":[3480,3790],
             "storage_cost":45,"interest_cost":20}],
 "recommendation":"HOLD","confidence":"MEDIUM","basis":"DISTRICT_7D","data_days":34,
 "reason_codes":["RISING_TREND","LONG_SHELF_LIFE"]}
```

- **Rules:**
  - Net price at another mandi = modal − transport (₹/qtl/km × distance, from deduction rules) − handling − market fee.
  - Trend = a robust slope over the last 30 days. The range comes from the 10th and 90th percentile of the residuals, scaled to the holding period.
  - HOLD only if expected gain − storage − interest − shrinkage is greater than half the width of the range, **and** the shelf life covers the period.
  - Confidence: LOW if fewer than 10 days of data or basis `STATE_7D`; HIGH only with 25+ days and `DISTRICT_FRESH`.
- **Agent layer** (only after reading the `claude-api` skill): an endpoint `POST /api/advice/explain` calls Claude with tools that return the numbers above (prices, trend, storage options, credit offer).
  - It writes a short explanation for the agent, buyer and admin screens, with model id and cost logged.
  - If the API fails, a fixed template is shown instead.
- **Keypad:** `MAIN` key 4 "market advice": crop choice, then spoken from clips (crop, today's price here, best other mandi and its net price, trend word, recommendation, range, "this is a forecast; you decide").
  - Then "1 list now, 2 hear store and borrow, 9 repeat". The farmer's key press is the decision.
- **Screens:** an advice card on the cluster detail (buyer and agent) and on the admin Prices page.
- **Acceptance:**
  - every advice shows its range and basis
  - unit tests cover rising, flat, falling and thin-data cases
  - the language model output never contains a number that the tool results did not contain (test)

**D5.3 Shelf-life timers**
- Migration: `crops.shelf_life_days`, `crops.storage_cost_qtl_month`, `clusters.urgency` (0–1), `clusters.urgency_level` (LOW / MEDIUM / HIGH / CRITICAL).
- SQL function `refresh_urgency()`: urgency = age of the oldest active lot ÷ shelf life. The scheduler calls it every 15 minutes, and emits `cluster.updated` when the level changes.
- Effects:
  - The bidding window shrinks with urgency: full window at LOW, 50 % at HIGH, 25 % at CRITICAL, never under 10 minutes.
  - Buyer board sorts by urgency, with a coloured badge.
  - The agent gets a task at HIGH.
  - At CRITICAL the advisor never recommends HOLD.
- **Acceptance:** with the clock moved forward, a perishable cluster moves through the levels, and its bidding window and badge follow.

**D5.4 Store & Borrow**
- **Tables** (migration):
  - `warehouses`: id, name, operator, location, capacity_qtl, rate_qtl_month, accredited flag, contact
  - `storage_lots`: id, listing or cluster, warehouse, qty_qtl, grade, receipt_no, deposited_at, status (`BOOKED`, `DEPOSITED`, `RELEASED`, `SOLD`)
  - `lenders`: id, name, ltv_pct, rate_pct_year, max_days
  - `loans`: id, storage_lot, lender, principal, rate, status (`REQUESTED`, `OFFERED`, `ACCEPTED`, `DISBURSED`, `REPAID`, `CLOSED`, `DECLINED`), due date
  - `ledger` entries `LOAN_REPAYMENT` and `STORAGE_FEE`
- **New roles and logins:** `warehouse` (operator) and `lender` (bank officer), created in the admin console.
- **Flow:**
  1. Farmer presses 5 in `MAIN`, or the agent chooses "store" for a verified lot. A storage lot is `BOOKED` at the nearest warehouse with space.
  2. The warehouse portal (`/warehouse`) records the deposit: weight, grade, receipt number → `DEPOSITED`.
  3. The bank portal (`/lender`) sees deposited lots with grade, verification photo and today's value. It makes an offer of up to LTV % of value at its rate → `OFFERED`.
  4. Outbound call `LOAN_OFFER`: "The bank offers ₹X at Y % per year against your stored grain. 1 accept, 2 decline", with a two-step confirm like bid offers. Accept → `ACCEPTED`.
  5. The bank pays outside the platform and marks `DISBURSED`.
  6. Later the stored lot is sold through the normal auction, with the warehouse as the collection point. At pickup the ledger records the loan repayment and storage fee first, and the remainder is due to the farmer.
- The platform never holds money: it records and coordinates. The sample warehouse and bank are labelled "sample partner" until a real one signs up.
- **Acceptance:** the full path (store, receipt, offer, accept by keypad, disburse, sell, repay) works on staging, with correct ledger totals.

**D5.5 Clips for phase 5** go through the D2.4 pipeline: advice words, trend words, the loan offer.

### Nahyan
- **N5.1** Collect, with sources:
  - 2–3 real warehouses near the pilot area (prefer WDRA-registered), with capacity and rates
  - pledge-loan terms from 1–2 banks (loan-to-value, interest, maximum period)
  - any bank or warehouse willing to be named in a pilot
- **N5.2** Review the advice wording with a farmer or FPO person: is "hold for 3 weeks, expected ₹X, could be between ₹Y and ₹Z" understood on a call?
- **N5.3** Act as the warehouse operator and the bank officer on staging; test the whole Store & Borrow path on a real phone.

---

## 9. Phase 6: production hardening

### Darshan

| ID | Build | Acceptance |
|---|---|---|
| D6.1 | Installable agent app: wire `vite-plugin-pwa` (manifest, icons, offline shell); queue a verification taken offline and send it when the network returns | Installs on Android; an offline capture uploads later |
| D6.2 | Security: rate limit on login and bid endpoints, security headers, secure cookie or token storage review, dependency audit in CI, phone masking check on every new endpoint (automated JSON test extended) | Test suite includes an authorisation matrix for every endpoint and role |
| D6.3 | Backups: nightly `pg_dump` plus the `media/` folder to off-site storage, keep 14 days; `restore.sh` and a restore drill | A restore on a fresh server brings back yesterday's data |
| D6.4 | Monitoring: structured JSON logs, request ids, `/health` with price age, queue depth, budget and last Exotel error; ops page gets live `call.state` events | The ops page shows calls change state live |
| D6.5 | Tests: Playwright end-to-end (buyer, agent, admin, warehouse, lender, simulator call to deal); Locust load per plan section 13.3; failure-injection script per section 13.4 | All pass in CI or in a documented manual run with results saved |
| D6.6 | Documentation: README for a new developer, `docs/RUNBOOK.md` (deploy, restore, rotate keys, switch to the simulator if Exotel fails), API reference from OpenAPI, updated demo script | Nahyan can redeploy from the runbook alone |

### Nahyan

| ID | Task |
|---|---|
| N6.1 | Real-device testing: a low-cost Android phone on mobile data (agent app: install, camera, GPS, offline capture); a button phone for every voice flow; a laptop for buyer and admin. File issues |
| N6.2 | Legal checklist, not legal advice: privacy notice and terms text (DPDP: what is stored, why, how to withdraw); notes on Karnataka APMC licensing and TRAI rules for automated calls; send the text to Darshan for D3.6 |
| N6.3 | Final acceptance run of section 10 on production, twice in a row, signed off |
| N6.4 | Demo assets: updated deck (Problem 6.1 framing, built vs planned), a 3-minute recorded demo video on production, a printed fallback sheet, and a backup laptop prepared with `docs/backup_laptop.md` |

---

## 10. Final acceptance checklist (production)

- [ ] A missed call from a real button phone gives a callback and a listing on the buyer screen within 90 s.
- [ ] A dropped call resumes at the same step.
- [ ] Price below the floor: warning, and both raise and keep stored correctly.
- [ ] Status and withdraw work by keypad.
- [ ] The crop menu offers the region's top 10 crops for the month, the farmer's own crops first.
- [ ] An agent can mark a farmer's ID as seen and record the farm's GPS location.
- [ ] A cluster reaches READY; the agent verifies with a live photo on site; a capture from far away is refused.
- [ ] Two buyers cannot both lead; a retried bid is not duplicated.
- [ ] Farmers accept and reject on real phones; the deal forms only at or above the buyer's minimum.
- [ ] Buyer reports payment; agent confirms; pickup with weights; ledger and statement correct.
- [ ] No-show gives a strike; three strikes suspend.
- [ ] No bid, then the lots repool; old lots expire after 7 days.
- [ ] Three failed calls create one helper ticket; the masked bridge works; a proxy listing needs the farmer's key press.
- [ ] Market advice by keypad states its range and basis; the farmer decides.
- [ ] Perishable clusters escalate in urgency; bidding windows shorten.
- [ ] Store & Borrow from booking to repayment works with correct ledger totals.
- [ ] Buyer registration, admin approval, farmer import and farmer deletion work.
- [ ] No farmer phone number in any buyer, agent, warehouse or lender response.
- [ ] Redis flushed during a call: the call still completes.
- [ ] Nightly backup restored once successfully.
- [ ] Kannada and Hindi prompts are all native-reviewed and tested on a real call.

---

## 11. Kept out, and why

Escrow or payouts by the platform (needs a payment aggregator licence), SMS receipts (DLT registration), AgriStack and
ONDC/e-NAM sync (no access), speech recognition for crop entry (unreliable at 8 kHz), H3 hexagons, per-farmer counter-bids and
per-taluk numbers (cost and complexity without benefit). The e-NWR warehouse receipt registry is a roadmap item for Store &
Borrow. A commercial launch needs legal advice on APMC licensing, TRAI rules and DPDP consent first (N6.2 only prepares the
questions).
