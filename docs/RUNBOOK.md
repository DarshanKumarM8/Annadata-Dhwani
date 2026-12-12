# Runbook

How to run the live server. First-time server set-up and the first deploy are in [`deploy/README.md`](../deploy/README.md).
All commands run on the server, in the repo folder (`cd ~/annadata`). In them, `C` stands for:

```bash
C="docker compose -f docker-compose.prod.yml --env-file .env"
```

## 1. Is it working?

- `https://<site>/health`
  - `db`, `redis`: must be `ok`.
  - `alarms`: `PRICES_STALE` means the mandi prices are old (section 7).
  - `queue_depth`: calls waiting to be made. It should fall to 0 within minutes.
  - `budget`: outbound calls used today and the daily limit (`DAILY_CALL_BUDGET`).
  - `last_exotel_error`: the latest problem talking to Exotel (numbers masked).
- `https://<site>/ops` (admin sign-in): calls changing state live, queued calls, key presses.
- Logs: `$C logs -f --tail 200 api`. They are one JSON object per line with a `request_id`; the same id is in the
  `X-Request-ID` header of the response, so `$C logs api | grep <id>` finds one request.

## 2. Deploy and roll back

```bash
./deploy/backup.sh && ./deploy/deploy.sh            # latest main
git log --oneline -10                               # to roll back: find the last good commit
git checkout <commit> && $C up -d --build
```

A rollback does not undo database migrations. If the older code cannot work with the newer tables, restore the backup
taken just before the deploy (section 4).

## 3. Backups

`deploy/backup.sh` saves the database and the photos to `backups/`, keeps 14 days, and copies them off the server when
`BACKUP_REMOTE` is set. **Without `BACKUP_REMOTE` a dead server loses everything.**

Set up once:

1. `sudo apt install rclone`, then `rclone config` and create a remote for any free storage (Oracle Object Storage has a
   free tier and lives in the same account).
2. Add `BACKUP_REMOTE=<remote>:<bucket or folder>` to `.env`.
3. `./deploy/backup.sh` once by hand; check that it says `copied to ...`.
4. `crontab -e` and add (02:15 every night):

```
15 2 * * * cd $HOME/annadata && mkdir -p backups && ./deploy/backup.sh >> backups/backup.log 2>&1
```

Keep a copy of `.env` somewhere private (a password manager). It is **not** in the backups.
The backups contain farmers' phone numbers and photos: do not share them.

## 4. Restore

```bash
./deploy/restore.sh latest --yes                    # or a stamp: ./deploy/restore.sh 20261213T020000Z --yes
```

This **replaces** the database, adds the photos, and restarts.

**On a new server** (the old one is gone): install Docker and rclone, clone the repo, put `.env` back, run `rclone config`
again for the same storage, then run the command above. Move the DuckDNS name to the new server's address.

**Drill** (do one before launch and after big changes): restore on a second machine and compare the number of farmers and
deals with the live server. Last drill: 12 December 2026, on a laptop with the production containers: 40 farmers, their
locations, 14 listings and a photo came back identical. The off-site copy step (rclone) has not been tried yet.

## 5. Change (rotate) keys and passwords

Edit `.env`, then `$C up -d api` to restart with the new values.

| What | How | Effect |
|---|---|---|
| `JWT_SECRET` | `openssl rand -hex 32` | Everyone signs in again |
| `WEBHOOK_SECRET` | `openssl rand -hex 32`, then update the URLs in the Exotel flow | Calls fail until both match |
| `EXOTEL_API_KEY`, `EXOTEL_API_TOKEN` | Create new ones in the Exotel dashboard, delete the old | None |
| `DATA_GOV_KEY` | New key on data.gov.in | None |
| `POSTGRES_PASSWORD` | First `$C exec db psql -U postgres -c "ALTER USER postgres PASSWORD '<new>'"`, then `.env` | Restart needed |
| An admin password | `$C exec api python backend/scripts/create_admin.py --email <email> --name "<name>"` | That admin signs in again |
| An agent's PIN | Admin page, Places, the agent, reset PIN | None |

If a key may have leaked (pasted in a chat, committed to git), change it the same day.

## 6. Exotel is down

Symptoms: missed calls are not answered, `last_exotel_error` in `/health`, or `FAILED` jobs on the ops page.

1. Check the Exotel balance, the ExoPhone and the flow in the Exotel dashboard, and `$C logs api | grep exotel`.
2. Farmers are not lost: listings can still be taken in person by the agent, and offers are retried.
3. **To keep demonstrating**, use the phone simulator on a laptop, not on the live server:
   start the development stack (README) and open `/sim`, or `/demo` for the projector page.

Do not set `TELEPHONY_PROVIDER=sim` on a server with real farmers: the simulator lets anyone act as any phone number.

## 7. Other problems

| Problem | Do |
|---|---|
| `PRICES_STALE` | Admin page, Prices: press refresh. If data.gov.in is down, enter today's prices by hand there |
| A farmer is told the line is busy | After a cache outage a cut call can stay "busy" for up to 5 minutes. A restart of the API clears it |
| Disk filling up | `docker system prune -f`; check `du -sh backups` |
| API not healthy after a deploy | `$C logs --tail 80 api`. In production it refuses to start on example secrets |
| Calls not made at night | Expected: outbound calls only inside `CALL_WINDOW` (India time) |
| Login says `LOCKED` | 5 wrong tries on one account, or 30 from one address: wait 15 minutes |
