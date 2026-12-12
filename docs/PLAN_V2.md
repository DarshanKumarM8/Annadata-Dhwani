# Annadata Dhwani: plan v2 (from working product to something a business would run)

For Darshan and Nahyan. Written 12 December 2026, after phases 0 to 6 were finished and merged into `main`.

The next hackathon judges the product as a business, not as a prototype. Every number we say must have a source, every
claim must be shown working, and every risk must have an answer. This plan does three things:

1. Fixes the telephony blocker (Exotel) and puts Bhashini where it helps.
2. Answers the seven open problems raised by Darshan.
3. Gives Nahyan his work, including the parts of the first plan that are still open.

---

## 1. Two facts to agree on first

**Bhashini does not replace Exotel.** They do different jobs:

| Layer | Does what | Today | After this plan |
|---|---|---|---|
| Telephony | Owns the phone number, catches the missed call, calls the farmer back, plays audio, reads key presses | Exotel (balance is negative) | A paid telephony account (section 2) |
| Voice | Turns our prompt text into Kannada, Hindi and English audio; can turn speech into text | Edge TTS, generated in advance | Bhashini for the audio; Bhashini speech-to-text only for one narrow case (section 3) |

**Much of the research list is already built.** Do not plan these again:

| Suggested | Already in the code |
|---|---|
| Daily live mandi prices from data.gov.in | Yes (D5.1), with a stale-price alarm in `/health` |
| Admin approval of buyers (licence check), FPO rosters | Yes (D3.2, D3.3) |
| Turn off demo mode in production | Yes: the server refuses to start with demo secrets |
| Retries, repeat key, crop menu of 10 with "9 for more" | Yes (D2.2, D2.3) |
| Hosting | Planned on a free Oracle server with HTTPS (Caddy). Moving to Render, Neon, Upstash and Vercel would split one working stack into four paid or limited services for no gain. Keep the plan. |
| Photos in S3 or Cloudinary | Not needed: photos are on a server volume and in the nightly off-site backup (D6.3) |

---

## 2. Telephony: what to do about Exotel

**The problem.** The Exotel account was left running after the last hackathon and the balance is now negative. A trial
account can only call numbers verified in advance (whitelisted), so real farmers could never use it anyway.

**Do not open a new account just to get another free trial.** It probably breaks Exotel's terms, the negative balance stays
owed under the old account, and a trial is whitelist-only, which judges looking for a real product will see through.

**Our code makes the provider swappable.** `TELEPHONY_PROVIDER=sim|exotel` already chooses the carrier; a second carrier is one
new adapter file (about 1 to 2 days of Darshan's work, with tests). The simulator stays as the permanent fallback for demos.

**Decision steps (Nahyan, start today):**

| Step | What | Done when |
|---|---|---|
| T1 | Ask Exotel support in writing: settle the negative balance, the price of the smallest paid plan, whether they have a startup or student offer, and how long number KYC takes | Written answer with prices |
| T2 | In parallel, ask one pay-as-you-go provider (for example Plivo) the same questions: Indian number rental, KYC documents and time, per-minute price, inbound missed calls rejected free for the caller, keypad (DTMF) support, outbound calls to DND numbers for a transactional service | Written answer with prices |
| T3 | Put both in a table with the total for a 2-month pilot (one number, about 1,000 call minutes) | Darshan and Nahyan pick one |
| T4 | Buy, finish KYC, get the number | Number works for a missed call |

Prices quoted by Gemini (₹9,999 for Exotel's smallest plan, ₹200 a month and ₹0.38 a minute for Plivo) are **unverified**; use
only what the providers confirm in writing.

**Recommendation:** if Exotel's paid plan fits the budget, stay on Exotel. Our Exotel adapter is finished and was tested on
real phones, so the only work is setting up the flow again. Switch only if Exotel is clearly too expensive or slow.

**Rules to check before calling real farmers (part of Nahyan's legal checklist N6.2):** automated outbound calls need the
farmer's consent (we record it in the call), a transactional purpose, and SMS needs DLT registration of the sender and templates.

---

## 3. Bhashini: where it belongs

**Rule: Bhashini never sits in the middle of a live call for anything the call depends on.** If Bhashini is slow or down, a
farmer must still finish the call with the keypad. This keeps the reliability we proved in the load and failure tests.

| Use | How | Risk | Priority |
|---|---|---|---|
| **B1. Prompt audio** | Generate every clip in `backend/prompts.yaml` with Bhashini TTS **in advance**, save as 8 kHz mono WAV, have a native speaker approve each one. Calls play saved files, as now | None at call time | Must do |
| **B2. Numbers and names spoken in calls** | Quantities, prices and crop names are already pre-recorded clips; regenerate them with the same Bhashini voice so the call sounds like one speaker | None | Must do |
| **B3. Crop not in the menu** | See problem 4 below: the farmer speaks the crop name, the recording goes to the helper queue, Bhashini speech-to-text **suggests** the crop to the agent, the agent confirms | Low: the suggestion is checked by a person and confirmed by the farmer | Should do |
| B4. Full voice input (speak quantity, price) | Not doing it. Digits on a keypad are exact; speech in a rice mill is not. Say this to judges as a design choice | High | No |

**Bhashini licence:** confirm in writing what the approval allows (pilot only, or commercial use once we charge the 1.5 % fee).

---

## 4. Darshan's seven problems, with answers

### P1. Venture-grade, not a prototype

What judges will test, and what we show:

| Question | Our answer, with evidence |
|---|---|
| Does it work? | Live missed call on a button phone, deal made, shown end to end. Automated browser run (`docs/test_results/phase6_e2e.md`) |
| Does it hold up? | Load and failure results (`docs/test_results/phase6_load.md`), repeated on the real server |
| Who pays, how much, does it cover costs? | Unit economics sheet: call cost per listing and per deal (from the real provider price), server cost (zero), our 1.5 % fee, agent fee. **New, Nahyan (N7.4)** |
| Is it legal? | Consent recorded in the call, data deletion on request, buyer licence check, DPDP privacy notice, APMC and TRAI notes (N6.2) |
| Will farmers and buyers use it? | Notes from the FPO and traders (N3.1, N3.2), ideally a letter of interest from one FPO (N7.5) |
| What happens when things fail? | Runbook (`docs/RUNBOOK.md`), backups and restore drill, simulator fallback |

### P2. Bhashini's role

Answered in section 3: audio in advance, and a checked suggestion for unlisted crops. Never a live dependency.

### P3. FPO portal is too narrow

Today an FPO has only **field agents** (verify, deals, helper queue). A real FPO also needs a **manager** who runs the
business. New role `fpo_manager`, new screen `/fpo` (**D7.1 to D7.4, Darshan**):

| Screen | What it does |
|---|---|
| Members | The FPO's own farmer roster: add, import, correct village and collection point, consent status |
| Collection points and agents | Add or move points (with map), add agents, reset PINs, all for this FPO only (today only the platform admin can) |
| Stock and pipeline | What is listed, pooling, in auction, sold, in storage, per point and crop |
| Settlement | Money per deal: what the buyer paid the FPO, each farmer's share by weighed quantity, mark each farmer paid, export for the bank (the ledger table exists, this shows it) |
| Demand | Buyer requirements near this FPO (problem 7), so the FPO can tell members what to bring |
| Reports | Monthly volume, farmer earnings against mandi price, fees: what an FPO board asks for |

### P4. Top-N crops, and crops not in the menu

**Already built:** the menu lists up to 10 crops for the caller's district and month, the farmer's own recent crops first,
3 per page with "9 for more". Key **0** already sends the farmer to the helper queue.

**Add (D7.5, Darshan):**
- Let the FPO manager set the menu for their district and season (the automatic ranking is the default).
- **Crop not listed:** on the crop menu, "press 0 if your crop is not here". The call says "say the name of your crop after
  the beep" and records 3 seconds. That creates a helper ticket with the recording. Bhashini speech-to-text (B3) suggests a
  crop; the agent hears the recording, picks the crop, and makes a proxy listing; the farmer gets the existing confirmation
  call and must press 1. **Speech only ever creates a suggestion for a person; nothing is decided by speech alone.**
- If the same unlisted crop keeps coming from one district, it is added to that district's menu.

### P5. Buyers far away, and a better map

The reach is limited by **where FPOs are signed up**, not by the map: a buyer in Bengaluru can only see tomatoes in Hindupur if
an FPO in Hindupur uses us. The map work (**D7.6, Darshan**) makes far-away supply easy to find once it exists:

- Filters: crop, grade, quantity range, ready date, state and district search.
- Zoom levels: state totals, then district totals, then clusters, then cluster details. Markers group automatically when zoomed
  out (Leaflet marker clustering, free).
- District outlines from open boundary data, shaded by available quantity of the chosen crop.
- Distance and a rough transport cost from the buyer's warehouse to each cluster, so a buyer arranging their own truck can
  compare.
- "Watch" a crop and region: the buyer is told when a matching cluster opens for bidding.

### P6. Farmer location that is legal and noise-proof

**We do not need to track the caller.** We need to know which collection point a farmer brings grain to. Answer judges with
these layers, all legal, none relying on speech:

| Layer | How | Strength |
|---|---|---|
| 1. FPO membership | The FPO registers its members with village and collection point (built, with location checks) | Main source; the FPO knows its members |
| 2. PIN code by keypad | A new caller types their 6-digit postal PIN code. India Post's open PIN code directory (data.gov.in) gives district and nearby post offices; we offer the nearest collection points by keypad | Exact digits, works in a noisy mill (**D7.7, Darshan**) |
| 3. Agent confirms at the yard | The agent's phone GPS is checked at verification (built, 500 m rule); the agent marks the farmer's location as seen (built) | Physical proof |
| 4. Telecom circle from the number | The number series tells only the state circle | Only a sanity check |

**What we cannot do:** get a caller's live location from the phone network. Telecom operators give that only to authorised
government agencies. Saying this clearly is a strength in front of judges.

**Farmer ID (AgriStack):** keep it switched off (`FARMER_REGISTRY_ENABLED=0`). It needs official access; Nahyan's request
(N3.4) stays open as a future step, not a dependency.

### P7. Farmers do not trust that a buyer will come

The mandi always buys; we must make demand visible **before** the farmer harvests or travels, and never leave the farmer worse off.

**Build (D7.8 to D7.10, Darshan):**

| Feature | What it does |
|---|---|
| **Buyer requirements board** | A buyer posts "2 tonnes potato, grade A, by 28 Feb, around ₹X per quintal, Kolar or Chikkaballapur". Shown on the buyer site, the FPO screen and the map |
| **"What buyers want" on the phone** | New keypad option: hear active requirements for your district and crops ("a buyer wants 20 quintals of ragi by 10 January near Keregodu") |
| **Requirement alerts** | Farmers who sold that crop before get one call when a matching requirement opens (within calling hours and the daily budget) |
| **Requirement fills first** | Listings that match a requirement are offered to that buyer first at their stated price, before the open auction |
| **Buyer reliability shown** | Each buyer's completed pickups and no-shows (strikes are built) shown to FPOs; a buyer with strikes cannot post requirements |

**Why the farmer is never worse off (say this to judges):**
- The grain stays with the farmer or at the FPO yard until a deal is confirmed and paid; nobody ships first.
- The farmer hears the mandi price and our fair price floor before deciding, and can still go to the mandi.
- If no buyer comes, the listing ends by itself and the farmer can relist, store it, or take a warehouse loan (built).
- A buyer who does not pick up gets a strike; three strikes suspends them (built).

---

## 5. Work list

Phase numbers continue from `docs/TEAM_PLAN.md`. Order matters: things with waiting times (KYC, approvals, people) start first.

### Nahyan (telephony, Bhashini, people, legal, demo)

Carried over from the first plan, still needed (none of these were done):

| ID | Task | Done when |
|---|---|---|
| N0.1 | Free Oracle server, DuckDNS name, ports 80/443 open (`deploy/README.md`) | Darshan can log in by SSH |
| N0.2 | New data.gov.in key; Bhashini credentials into the server `.env` (never in chat or git) | `/health` shows fresh prices |
| N2.1 | Telephony live calls on the chosen provider (after T1 to T4) | A missed call from a button phone ends in a listing |
| N2.2 | Native Kannada and Hindi speakers correct every prompt line (export from D2.4) | Corrected CSV back to Darshan |
| N3.1 | FPO field data: real collection points, members' crops by season, deductions, how they pay farmers | Written notes with sources |
| N3.2 | 3 or more trader calls: would they pay 1.5 %? lot size? how they pay? would they post requirements (P7)? | Written notes |
| N3.3 | Test roster: 10 to 20 people who agree to be test farmers, with villages | CSV |
| N3.4 | Request farmer-registry access (future step, not a blocker) | Request sent |
| N3.5 | Check the crop ranking against what the FPO says members grow | List of corrections |
| N4.1, N4.2 | Two-number bridge call test; helper flow five times as agent and farmer | Screenshots, issues filed |
| N5.1, N5.2, N5.3 | Real storage, transport and interest figures; advice wording tested with a farmer; Store & Borrow on a real phone | Figures with sources; issues filed |
| N6.1 | Real devices: cheap Android on mobile data (agent app install, camera, GPS, offline capture); button phone for every voice flow | Issues filed |
| N6.2 | Legal checklist: privacy and terms text (DPDP), APMC trading licence notes, TRAI rules for automated calls and DLT for SMS | Text sent to Darshan |
| N6.3 | Final acceptance run on the real server, twice in a row | Signed off |
| N6.4 | Demo: deck, 3-minute video on the real server, printed fallback sheet, backup laptop | Ready |

New:

| ID | Task | Done when |
|---|---|---|
| T1 to T4 | Telephony decision and purchase (section 2) | Paid number working |
| N7.1 | Bhashini: confirm the licence terms in writing; list the voices available for kn, hi, en; try 5 test lines | Note with voice names and terms |
| N7.2 | Listen to every Bhashini clip Darshan generates (B1) with the native speakers; mark bad ones | Approved list |
| N7.3 | Unlisted crops: collect 20 short recordings of crop names from real farmers (with consent), some in noisy places, to test B3 | Recordings plus the right answers |
| N7.4 | Unit economics sheet with real provider prices (section 4, P1) | One-page sheet |
| N7.5 | Ask one FPO for a letter of interest or a pilot agreement | Letter or a written no |
| N7.6 | Two buyers try the requirements board and the new map (after D7.6, D7.8) | Feedback notes |

### Darshan (code)

| ID | Task | Needs |
|---|---|---|
| D7.0 | Deploy `main` on Nahyan's server; backups to off-site storage; repeat the load run there | N0.1 |
| D7.1 to D7.4 | FPO manager role and `/fpo` screen: members, points and agents, stock, settlement, reports | |
| D7.5 | FPO-set crop menu; "crop not listed" recording to helper queue with Bhashini suggestion | N7.1, N7.3 for testing |
| D7.6 | Buyer map: filters, zoom levels, district shading, distance, watch alerts | |
| D7.7 | PIN code by keypad for new callers, nearest collection points | India Post PIN code data |
| D7.8 to D7.10 | Requirements board, "what buyers want" keypad option, requirement alerts and first offer | |
| D7.11 | Bhashini audio generation in `prewarm_audio.py` (B1, B2), Edge TTS kept as a fallback | N7.1 credentials |
| D7.12 | Second telephony adapter **only if** T3 picks a provider other than Exotel | T3 |
| D7.13 | SMS receipts (listing code, deal price, payment) once DLT templates are approved | N6.2, provider |
| D7.14 | Open security items from Phase 6: login token in a secure cookie, react-router upgrade | |

### Suggested order

1. **Today:** Nahyan starts T1, T2, N7.1, N0.1 (they all involve waiting). Darshan starts D7.1 (FPO manager) and D7.8 (requirements board), which need nobody.
2. **When the server is ready:** D7.0 deploy.
3. **When telephony is decided:** N2.1 live calls (and D7.12 if needed).
4. **When Bhashini voices are known:** D7.11, then N7.2 and N2.2 review.
5. Then D7.5, D7.6, D7.7, D7.9, D7.10.
6. **Last week:** N6.1 devices, N6.3 acceptance run twice, N6.4 demo.

---

## 6. Open questions for both of you

- What is the date of the next hackathon? The order above fits any length; dates go in once it is known.
- What is the budget for calls for the pilot? It decides T3.
- Which FPO and district do we demo with? It decides the crop menu, the map data and the demo story.
