# IVR states (C8)

Flows: `LISTING` (callback after a missed call), `BID_OFFER` (outbound offer call), `PROXY_CONFIRM` (outbound call confirming a listing an agent entered), `UNKNOWN_CALLER`.
Terminal states: `DONE`, `DONE_OFFER`, `DONE_PROXY`, `HELP`, `BYE`, `NOT_REGISTERED` (Action has `hangup=true`).

| State | Collect | Keys → next | Timeout |
|---|---|---|---|
| `LANG` (first call only) | 1 digit | 1 → kn, 2 → hi, 3 → en → `CONSENT` (older databases get it from migration `002_english_language`) | 6 s |
| `CONSENT` (first call only) | 1 digit | 1 → `MAIN`/`CROP`; 2 → `BYE` | 8 s |
| `MAIN` (has a live listing) | 1 digit | 1 → `CROP`; 2 → `STATUS`; 3 → `WITHDRAW_PICK`; 4 → `CROP` then `ADVICE`; 5 → `STORE_PICK`; 0 → `HELP` | 6 s |
| `STATUS` | 1 digit | reads each live lot (crop, quantity, then waiting for buyers / buyer found at ₹P, we will call / sold at ₹P / expired); 1 → `MAIN`/`CROP`; 8 repeats; silence ends the call normally (no failed-call count) | 6 s |
| `WITHDRAW_PICK` | 1 digit | 1–3 → `WITHDRAW_CONFIRM` (the farmer's live lots, oldest first); 0 → back; no live lot → `nothing_to_withdraw` | 8 s |
| `WITHDRAW_CONFIRM` | 1 digit | 1 → withdraw: `withdrawn`, or `withdraw_locked` when the cluster is `BIDDING`/`CONFIRMING`/`DEAL` or the lot was accepted; 2 → back | 8 s |
| `CROP` | 1 digit | 1–3 → `QTY`; 0 → `HELP`; crop already live → `already_listed` → `MAIN` | 6 s |
| `QTY` | ≤2 digits, `#` or timeout ends | 1..max_listing_qtl → `QTY_CONFIRM` | 8 s |
| `QTY_CONFIRM` | 1 digit | 1 → `PRICE`; 2 → `QTY` | 6 s |
| `PRICE` | ≤5 digits, `#` or timeout ends | in [min_price,max_price]: below afpp×0.97 → `GUARD`, else `FINAL` | 10 s |
| `GUARD` | 1 digit | 1 → `FINAL` (price = afpp); 2 → `FINAL`; 3 → `PRICE` | 8 s |
| `FINAL` | 1 digit | 1 → commit → `DONE`; 2 → `CROP` | 8 s |
| `OFFER` | 1 digit | 1 → `OFFER_CONFIRM`; 2 → reject → `BYE`; 9 → `OFFER` | 8 s |
| `OFFER_CONFIRM` | 1 digit | 1 → accept → `DONE_OFFER`; 2 → `OFFER` | 8 s |
| `ADVICE` | 1 digit | reads price here, best nearby market, trend, recommendation with its range, confidence, "this is a forecast, you decide"; 1 → list this crop now (`QTY`); 2 → `STORE_PICK`; 9 repeats; no price data → `advice_none` | 10 s |
| `STORE_PICK` | 1 digit | pick a live lot to store (keys as in withdraw); 0 back; no live lot → `store_nothing` | 8 s |
| `STORE_CONFIRM` | 1 digit | 1 books the nearest warehouse with space; 2 back | 8 s |
| `LOAN_OFFER` | 1 digit | outbound call: amount and yearly rate; 1 → `LOAN_CONFIRM`; 2 declines; 9 repeats | 10 s |
| `LOAN_CONFIRM` | 1 digit | only 1 accepts; 2 goes back | 8 s |
| `PROXY_READBACK` | 1 digit | reads crop, quantity and price from the stored listing; 1 → listing goes live → `DONE_PROXY`; 2 → withdrawn, ticket flagged → `BYE` (`proxy_declined`); 8 repeats; listing gone → `proxy_gone` | 10 s |
| `NOT_REGISTERED` | none | ticket opened, hang up | — |

Rules: key `8` repeats the prompt in `QTY_CONFIRM`, `PRICE`, `GUARD` and `FINAL` without using a retry (the recorded prompts say "press 8 to repeat"; not in `QTY`, where a lone 8 is a valid quantity);
invalid key or timeout replays the prompt at most 2 times; the 3rd failure → `BYE` and `fail:{phone}`+1;
3 failed calls in 24 h → triage ticket. Total call cap 240 s. A session resumes within 30 min of the last event.
Debounce (simulator only): same digit within 120 ms dropped; any digit within 40 ms dropped.
