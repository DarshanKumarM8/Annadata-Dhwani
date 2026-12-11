# Phase 4: helper queue (Darshan's part)

Branch `phase-4` (on top of `phase-3`). Migration `007_helper_queue.sql`: run `python backend/scripts/migrate.py` on every real database.

## What an agent can do (Helper tab in the agent app)
1. **Queue.** Tickets for the agent's FPO (and unknown callers): village, first name, reason, waiting time. The phone number is never sent. The list updates by itself on `task.created` events (kind `TRIAGE`) and the tab shows an unread count.
2. **Claim.** One agent per ticket; a second agent gets `409 ALREADY_CLAIMED`.
3. **Call** (`POST /api/agent/triage/{id}/bridge`). Spends the ticket's 2-digit code and starts a masked call; the code is shown once.
   - `mode: "exotel"` rings the agent first, then the farmer, with the ExoPhone as caller ID on both phones (`telephony/exotel.py: bridge`). `mode: "simulated"` means nothing rang, and the screen says so.
   - The real call is only placed for numbers listed in `TEAM_PHONES` (when set) and never for the made-up `98000000xx` demo numbers.
   - If Exotel refuses, the code is given back (`502 CALL_FAILED`) so nothing was shown.
   - Second try: `409 CODE_USED`. After 24 hours: `409 CODE_EXPIRED`. The ticket stays open until resolved.
4. **Enter listing for farmer** (`POST /api/agent/triage/{id}/proxy-listing`, body `{crop_code, qty_qtl, ask_price}`).
   - Whole numbers only (the phone reads them back); crop limits apply; the farmer must have accepted the terms (`NO_CONSENT` otherwise).
   - The listing is `PENDING_CONFIRM`, source `AGENT_PROXY`, **not counted in the cluster**, hidden from buyers. A `PROXY_CONFIRM` call job is queued.
   - There is no endpoint to edit it: what the farmer hears is exactly what was stored.
5. **Resolve** (`POST /api/agent/triage/{id}/resolve`, `{reason, note}`), reasons `HELPED, LISTING_ENTERED, NO_ANSWER, WRONG_NUMBER, NOT_A_FARMER, OTHER`. A proxy lot still waiting is withdrawn and its call cancelled.

## What the farmer hears (engine state `PROXY_READBACK`)
Reads crop, quantity and price from the stored listing. **1** → the lot becomes `ACTIVE` and joins the cluster (`proxy_done`). **2** → `WITHDRAWN`, the ticket is flagged for review (`proxy_declined`). 8 repeats; any other key or silence never confirms. If the lot expired or was withdrawn meanwhile: `proxy_gone`.
The call is retried like an offer call (3 tries, calling hours respected, daily call budget counted). If nobody answers, the ticket is flagged "farmer not reached". Unconfirmed lots expire after 48 hours (sweeper) and the ticket is flagged.

## Things Nahyan must do (N4.1, N4.2)
- Enable two-number calls on the Exotel account and test a bridge between two team phones; both must show only the ExoPhone number (screenshots).
- The five new prompts (`proxy_*`) have Kannada and Hindi **drafts** (`reviewed: false`): get them checked and recorded, then generate audio (`prewarm_audio.py`, needs ffmpeg). Until then the phone plays a beep for those clips.
- Run the whole helper flow five times on staging as agent and farmer.

## Known limits
- A pending proxy lot creates an empty `OPEN` cluster if none existed; it shows as 0 quintals until the farmer confirms.
- Agent events go to all agents, not just one FPO's; the payload holds only the ticket id, and each agent's list is filtered by FPO on the server.
