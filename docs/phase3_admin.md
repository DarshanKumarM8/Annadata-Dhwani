# Phase 3: onboarding and administration (Darshan's part)

## What exists now
- **Admin accounts** (`admins` table, `POST /api/auth/admin/login`, lockout after 5 wrong passwords). The old `admin@demo.test` buyer row is gone; migration 006 moves any existing one to the new table. First production admin: `backend/scripts/create_admin.py` (see `deploy/README.md`).
- **Admin console** at `/admin`: Buyers, Farmers (+ CSV import with preview), FPOs and agents (collection point picked on a map, temporary PIN shown once), Crops and rules (bounds, MSP, deduction rules with a source note, crop calendar order), Prices (status, refresh now, manual entry with a source note), Deals and ledger (filters, dispute resolution, CSV export), System (health, call budget, queue, Exotel mode, recent errors, audit trail).
- **Audit trail**: every admin change writes an `audit_log` row (who, what, when, before, after) in the same transaction. No PINs, passwords or farmer names are stored in it.
- **Farmer import rules**: phone to +91 form, village within 5 km of one of the FPO's collection points (nearest is assigned; the rejection says how far it was), upsert by phone, a changed name resets language and consent. A 200-row file with 5 bad rows imports 195 and lists the 5 (tested).
- **Farmer ID and exact location** (D3.3a): the agent's new Farmers tab. "I have seen the farmer's ID card" needs the last 4 digits (5 wrong tries lock it for an hour); "Record farm location" needs GPS accuracy of 50 m or better and a spot within 5 km of the collection point. The agent never receives the ID number or the full phone. Buyers see none of it.
- **Official registry lookup**: `services/farmer_registry.py` is built but off (`FARMER_REGISTRY_ENABLED=0`). With it off no outside call is made (tested) and no screen says "verified online". Switching it on needs written access (N3.4) and the consent step; until then the code raises `NotImplementedError` rather than guess.
- **Deleting a farmer on request**: name becomes "Deleted farmer", phone becomes a keyed one-way hash, ID number and exact location are erased, the farmer is blocked, live lots are withdrawn, call records lose the number, and a `consent_log` row records the request. Refused while a lot is in an auction or deal. Trade records stay without personal data.
- **Buyer self-registration** at `/register` (password 10+ characters, 10 attempts per hour per address). New buyers are PENDING; sign-in says "awaiting approval"; the admin sees them first with a count badge. No emails are sent.
- **Privacy and terms** pages at `/privacy` and `/terms`, linked in the footer.

## Needs Nahyan
- **N5.1 text**: the privacy and terms pages hold draft plain-language text marked as a draft. Replace it with the reviewed text (`frontend/src/routes/Legal.tsx`).
- **N3.1 data** (collection points, deductions, crop bounds and MSP, shelf life) can now be entered in the console; Darshan no longer needs to write migrations for it.
- **N3.4**: registry access request. Record the reply in `docs/registry_access.md`.
- Run `python backend/scripts/migrate.py` (006) on the real database, then create the first admin.

## Not in this phase
Shelf life and storage per crop belong to Phase 5. Farmer registry lookup stays off until access is granted.
