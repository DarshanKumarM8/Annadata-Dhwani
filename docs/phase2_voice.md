# Phase 2: farmer voice (Darshan's part is done; the audio and the data steps need a machine with ffmpeg)

## What changed for the farmer
| Key | Where | What happens |
|---|---|---|
| 2 at the main menu | `STATUS` | Reads each live lot: crop, quantity, then "waiting for buyers", "buyer found at ₹P, we will call you", "sold at ₹P", or "expired". 1 = main menu, 8 = repeat. Silence ends the call normally (not counted as a failed call). |
| 3 at the main menu | `WITHDRAW_PICK` then `WITHDRAW_CONFIRM` | Pick lot 1-3, press 1 to withdraw. Refused with an explanation (`withdraw_locked`) while the cluster is bidding, confirming or has a deal. Withdrawing recomputes the cluster; below 20 quintals a READY cluster goes back to OPEN. |
| 9 at the crop menu | `CROP` | Next page of crops, 3 per page, up to 4 pages (10 crops). Last page says "those are all the crops, press 0 for a helper". The farmer's own recent crops come first. |

Calling hours: `CALL_WINDOW=08:00-20:00` (India time, ignored in demo mode, `off` = any time). Calls due outside the window wait for 08:00. The time farmers have to answer an offer does not run during closed hours. Production retry backoff is 2, 10 and 30 minutes.

## Steps that need ffmpeg (the dev machine here does not have it)
New clip ids were added (the main menu is now `main_menu_v2` because it has new keys; 7 new crops with their name and key clips; status, withdraw and paging prompts). Until their WAV files exist the phone plays a beep for them. Generate and commit them once:

```powershell
winget install Gyan.FFmpeg          # then open a new terminal
pip install edge-tts
python backend/scripts/prewarm_audio.py --langs kn,hi,en
python backend/scripts/prewarm_audio.py --langs kn,hi,en --check     # lists anything missing or in the wrong format
```
Run the migration too: `python backend/scripts/migrate.py` (005 adds the 7 crops and the starting ranking).

## Prompt review with a native speaker
```powershell
python backend/scripts/prompts_export.py --only-unreviewed --out prompts_review.csv     # send this file
python backend/scripts/prompts_import.py --csv prompts_review.csv --dry-run              # check what came back
python backend/scripts/prompts_import.py --csv prompts_review.csv --regenerate           # save and re-synthesise only the changed clips
```
Human recordings: name each file after its clip id (`ask_qty.m4a`), then
`python backend/scripts/import_recordings.py --lang kn --dir recordings/kn`. They are converted to 8 kHz mono 16-bit and will not be overwritten by synthetic speech unless that prompt's text changes.

The Kannada and Hindi for every new prompt is a first draft marked `reviewed: false`.

## Ranking crops (monthly)
`python backend/scripts/build_crop_ranking.py --arrivals arrivals.csv --area area.csv` shows the ranking; add `--apply` to save it. It needs two CSV files (formats are in the script's header): Agmarknet arrivals by month and district, and crop area by district. Until Nahyan supplies them (N3.1), the menu uses the starting order from migration 005. The 7 new crops have wide placeholder price limits and no MSP: fill `crops.msp`, `min_price`, `max_price` and check `agmark_name` against Agmarknet's list.

## Not done here
D2.5 (Exotel URL fixes) waits for Nahyan's N2.1 findings.
