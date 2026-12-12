# Phase 5: market advice, urgency and Store & Borrow

## What is built

| Part | What it does | Where |
|---|---|---|
| D5.1 Price runs | Prices are fetched at 10:30 and 14:30 IST with retries; `/health` raises `PRICES_STALE` after 2 days | `services/scheduler.py`, table `price_runs` |
| D5.3 Shelf life | Each cluster gets an urgency level; bidding gets shorter at HIGH and CRITICAL; buyers see badges; agents are told | `services/urgency.py`, migration 008 |
| D5.2 Advisor | Net price here, nearby mandi and holding, with a range and confidence. Keypad 4; agent and buyer cards | `services/advisor.py`, `api/advice.py` |
| D5.4 Store & Borrow | Book, warehouse receipt, loan offer, keypad accept, pay out, sell, repay. Keypad 5 | `services/storage.py`, `api/partner.py`, migration 010 |

## Store & Borrow, step by step

1. Admin console, **Warehouses and lenders**: create one warehouse and one lender account. Leave "sample partner" ticked until a real one signs up.
2. A lot is booked: the farmer presses 5, or the agent presses **Store** on the lot in the agent app. The nearest warehouse in the district with room is chosen.
3. The warehouse signs in at `/warehouse` and records weight, grade and receipt number.
4. The lender signs in at `/lender`, sees value and photo (never a name or phone) and offers up to its loan-to-value limit.
5. The farmer gets a call: 1 then 1 accepts, 2 declines.
6. The lender pays the farmer itself, then presses **Mark paid out**.
7. When the lot is sold and weighed, the ledger records `STORAGE_FEE` (per started month) and `LOAN_REPAYMENT` (principal plus daily interest).

The platform never holds money. A lot with an accepted or paid-out loan cannot be withdrawn or released.

## Simplifications to know about

- A stored lot is sold from its **original pickup point**, not from the warehouse. The plan asks for the warehouse to become the collection point; that is not built.
- Each lot has one live loan at a time.
- Shelf life, storage, shrinkage, transport and interest numbers are placeholders until Nahyan's sheets (N3.1, N5.1).

## Settings

- `ANTHROPIC_API_KEY` (optional, paid): advice explanations are written by a model (`ADVICE_MODEL`, default `claude-haiku-5-5`). Without it a fixed
  template is used. A model text containing any number that is not in the result is thrown away. This also needs `pip install anthropic`.

## Not done

- 90-day price backfill: needs a live data.gov.in key and a history source that has been checked.
- Audio: the new prompts are in `backend/prompts.yaml`; generate them with `scripts/prewarm_audio.py` (needs ffmpeg). Until then the phone beeps.
- Kannada and Hindi wording of all new prompts needs a native review (N5.2).
- The `mandis` table is empty until `scripts/import_mandis.py` is run with Nahyan's CSV, so "sell at another mandi" does not appear.

## After pulling

```
python backend/scripts/migrate.py
```
