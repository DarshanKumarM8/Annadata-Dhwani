# Deploying Annadata Dhwani

One server runs everything: Postgres + PostGIS, Valkey, the API, and Caddy (the website, HTTPS and the proxy to the API).
Only ports 80 and 443 are open to the internet. Files: `docker-compose.prod.yml`, `backend/Dockerfile`,
`frontend/Dockerfile`, `deploy/Caddyfile`, `deploy/deploy.sh`.

## 1. One-time server set-up (Nahyan, N0.1)

Oracle Cloud Always Free Ampere A1 (ARM), Ubuntu 24.04, ports 80/443 open in the security list **and** the server
firewall, a DuckDNS name pointing at the server, Docker with the compose plugin, a `deploy` user with SSH-key login.

## 2. First deploy (Darshan)

```bash
ssh deploy@<name>.duckdns.org
git clone https://github.com/DarshanKumarM8/Annadata-Dhwani.git annadata && cd annadata
cp .env.example .env && nano .env
```

Set at least these in `.env` (generate secrets with `openssl rand -hex 32`):

| Setting | Value |
|---|---|
| `DEMO_MODE` | `0` (the server refuses to start with example secrets) |
| `SITE_ADDRESS` | `<name>.duckdns.org` |
| `PUBLIC_BASE_URL` | `https://<name>.duckdns.org` |
| `JWT_SECRET`, `WEBHOOK_SECRET` | 32+ random characters each |
| `POSTGRES_PASSWORD` | a long random value |
| `SEED_PASSWORD` | the password for the seeded accounts (not `change-me`) |
| `DATA_GOV_KEY` | the new data.gov.in key (N0.2) |
| `TELEPHONY_PROVIDER`, `EXOTEL_*` | `exotel` and the keys, once Nahyan has them (N2.1) |

`DATABASE_URL` and `REDIS_URL` in `.env` are ignored on the server: compose points the API at its own `db` and `cache`.

```bash
chmod +x deploy/deploy.sh && ./deploy/deploy.sh
```

Then check `https://<name>.duckdns.org/health`. Caddy gets the Let's Encrypt certificate on the first request; if it
fails, port 80 is usually still closed somewhere (Oracle security list or `iptables`).

Load the reference data once (districts, crops, deductions, the first FPO and demo accounts). Choose a private password
and PIN:

```bash
docker compose -f docker-compose.prod.yml exec -T db psql -U postgres -d annadata -v ON_ERROR_STOP=1 \
  -v venue_lat=12.97 -v venue_lon=77.59 -v seed_pw='<password>' -v agent_pin='<pin>' < db/002_reference.sql
```

For a demonstration server only, also add sample farmers and clusters (never on a server with real farmers):

```bash
docker compose -f docker-compose.prod.yml exec api python backend/scripts/seed_demo.py
```

## 3. Every later deploy

```bash
cd ~/annadata && ./deploy/deploy.sh          # or ./deploy/deploy.sh <branch> for a staging test
```

It pulls, builds, applies database migrations (`db/migrations`), restarts, and waits for `/health`.

## 4. Fallback: laptop + ngrok (no server yet)

Same stack on the laptop; ngrok provides HTTPS. Works only while the laptop is on.

```powershell
# .env: SITE_ADDRESS=:80, PUBLIC_BASE_URL=https://<static ngrok domain>, POSTGRES_PASSWORD=..., real secrets
docker compose -f docker-compose.prod.yml --env-file .env up -d --build
ngrok http 80 --url <static ngrok domain>
```

Stop the development stack first if it uses the same ports (`docker compose down`; the dev database is kept).

## 5. Useful commands

```bash
C="docker compose -f docker-compose.prod.yml"
$C ps                       # status and health
$C logs -f --tail 100 api   # API logs
$C exec db psql -U postgres -d annadata
$C exec api python backend/scripts/migrate.py
```

The API runs **one** worker on purpose: the job worker, auction closer, sweeper and WebSocket hub are loops inside the
API process, and two workers would run each of them twice.


## First admin account
Production has no default admin. After the first start, create one on the server (it asks for the password, 12 characters or more):

```
docker compose -f docker-compose.prod.yml exec api python backend/scripts/create_admin.py --email you@example.org --name "Your Name"
```
Then sign in at `https://<your-name>.duckdns.org/admin`. Run the same command again to reset that admin's password.
