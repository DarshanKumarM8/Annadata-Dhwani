# Annadata Dhwani

A marketplace for farmers who have only a button phone. A missed call gets a callback; the farmer lists produce with
keypad digits. Small lots are pooled at a collection point, checked by an FPO agent, auctioned to buyers, and the farmer
accepts or rejects the winning price on a phone call. Stored lots can be pledged for a warehouse-receipt loan.

| Part | Technology |
|---|---|
| Calls | Exotel (missed call, outbound, keypad), or the built-in phone simulator |
| Backend | Python, FastAPI, one worker |
| Data | PostgreSQL 16 with PostGIS; Valkey for live call state |
| Web | React, Vite, Tailwind; the agent screens install as an app (PWA) |
| Server | Docker Compose and Caddy (automatic HTTPS) on any small Linux machine |

## Run it on a laptop

Needs Docker, Python 3.12 or newer, and Node 22.

```bash
git clone https://github.com/DarshanKumarM8/Annadata-Dhwani.git && cd Annadata-Dhwani
cp .env.example .env                 # the defaults work: simulator phones, demo mode
docker compose up -d db cache
python -m venv .venv
.venv/bin/pip install -r backend/requirements.txt          # Windows: .venv\Scripts\pip
.venv/bin/python backend/scripts/migrate.py                # tables
docker compose exec -T db psql -U postgres -d annadata -v ON_ERROR_STOP=1 \
  -v venue_lat=12.97 -v venue_lon=77.59 -v seed_pw=demo-password -v agent_pin=1234 < db/002_reference.sql
.venv/bin/python backend/scripts/seed_demo.py              # sample farmers and clusters
cd backend && ../.venv/bin/python -m uvicorn app.main:app --port 8000
```

In a second terminal:

```bash
cd frontend
printf 'VITE_API_BASE=http://localhost:8000\nVITE_WS_BASE=ws://localhost:8000\n' > .env.local
npm ci && npm run dev                # http://localhost:5173
```

**PIN codes (optional).** A caller who is not registered can type their PIN code to pick a nearby collection point.
It stays off until the PIN table is loaded from the [GeoNames](https://www.geonames.org/) India postal file
(`https://download.geonames.org/export/zip/IN.zip`, 1.7 MB, CC BY 4.0):
Its positions are estimates, sometimes 20 to 30 km out (Mandya 571401 lands 22 km from the town), so the
distances the phone reads are rough. Use it for testing; check better data before real callers hear it.

```bash
.venv/bin/python backend/scripts/load_pincodes.py IN.zip
```

| Page | Who | Sign in |
|---|---|---|
| `/sim` | the farmer's phone (simulator) | none |
| `/buyer`, `/register` | buyers | `buyer1@demo.test` at `/login` |
| `/agent` | FPO field agent | `+919800000101`, the PIN you chose |
| `/admin`, `/ops` | platform team | `admin@demo.test` |
| `/warehouse`, `/lender` | storage and loan partners | created on the admin page |

## Test

```bash
cd backend
docker compose exec db createdb -U postgres annadata_test      # once
DATABASE_URL=postgresql://postgres:postgres@localhost:5432/annadata_test REDIS_URL=redis://localhost:6379/1 \
  ../.venv/bin/python -m pytest -q
cd ../frontend && npm run build
```

| Run | What it does | Results |
|---|---|---|
| `pytest` | unit, API, database, call-flow and authorisation tests | in CI |
| `python scripts/e2e.py` | a whole trade clicked through in a browser (`pip install -r requirements-e2e.txt`) | `docs/test_results/phase6_e2e.md` |
| `python scripts/load_test.py [--chaos]` | load targets; with `--chaos` also stops the database and cache | `docs/test_results/phase6_load.md` |

`load_test.py --chaos` stops and restarts the containers named `annadata-db-1` and `annadata-cache-1`: run it only on a
development machine. Both scripts expect Postgres on port 5433 unless `LOAD_DATABASE_URL` or `E2E_PG` says otherwise.

## Where things are

| Path | What |
|---|---|
| `backend/app/engine` | the call flow (state machine) and sessions |
| `backend/app/telephony` | Exotel and simulator adapters |
| `backend/app/api`, `backend/app/services` | web API; auctions, clusters, jobs, prices, advice, storage |
| `frontend/src/routes` | one file per screen |
| `db/migrations` | the database, applied in order at start-up |
| `audio/` | recorded prompts (imported with `backend/scripts/import_recordings.py`) |
| `deploy/` | server files, deploy, backup and restore scripts |

## Documents

- [Runbook](docs/RUNBOOK.md): deploy, restore, rotate keys, what to do when Exotel fails
- [API reference](docs/API.md)
- [Demo script](docs/DEMO_SCRIPT.md)
- [Plan and who does what](docs/TEAM_PLAN.md), [what is left](docs/remaining_features.md)
- [Full specification](FINAL_IMPLEMENTATION_PLAN.md)
