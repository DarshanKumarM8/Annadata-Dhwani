# Demo script (about 6 minutes)

Everything here runs on the simulator, so it needs no Exotel credit and no network outside the laptop. With a real phone,
replace step 1 with a missed call to the ExoPhone.

## Before

- Start the stack as in the [README](../README.md). Load `db/002_reference.sql`, then `python backend/scripts/seed_demo.py --reset`.
- Windows/tabs: `/sim`, `/agent` (sign in), `/buyer` (sign in at `/login` first), `/ops` (sign in).
- Press "Enable sound" on the phone. Prompts without a recorded clip play a beep (see Honest limits).
- Rehearse the missed-call limit: 3 callbacks per number in 10 minutes. Set `RL_CB_10M=50` in `.env` for rehearsals.

## Script

| Time | Show | Say |
|---|---|---|
| 0:00 | Slide: the problem | A farmer with a button phone and two quintals cannot use a marketplace app, and no truck comes for two quintals. |
| 0:45 | `/sim`: missed call, the phone rings back, choose the crop, quantity, price, confirm | One missed call, free for the farmer. Keys only: nothing to read, no speech recognition to get wrong. |
| 2:00 | `/ops` beside it | Every key press is stored, and a cut call resumes where it stopped. |
| 2:30 | `/agent`: open the cluster, photo, grade, submit | Small lots pool at one collection point. The agent checks them at the yard; the location is checked. |
| 3:15 | `/buyer`: the cluster appears, place a bid | Buyers bid on a verified truckload, never below the farmers' asks. |
| 4:00 | `/sim`: the offer call rings; press 1, then 1 | The farmer decides. Only an explicit 1 binds them. |
| 4:45 | `/buyer`, My deals | The money goes from buyer to FPO directly; we never hold it. |
| 5:15 | `/warehouse`, `/lender` | A farmer who does not want today's price can store the lot and borrow against it. |
| 5:45 | Close | Built on free and open-source parts; the running cost is the phone calls. |

## If something fails

- The phone does not ring: check `/ops` queued calls; a number that was just called is ignored for 20 seconds.
- Stale screen: reload; dashboards replay what they missed.
- Start over: `seed_demo.py --reset`.

## Honest limits (say them if asked)

- Kannada and Hindi audio for the newest menus is not generated or reviewed yet.
- Warehouse, lender and price figures used for storage advice are sample data.
- The agent app has not yet been installed and tested on a real Android phone.
