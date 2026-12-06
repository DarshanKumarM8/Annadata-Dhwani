-- Phase 3: admin accounts, audit trail, farmer ID and exact location, deletion on request, manual price entries.

CREATE TABLE IF NOT EXISTS admins (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  email         text NOT NULL UNIQUE,
  password_hash text NOT NULL,
  name          text NOT NULL,
  active        boolean NOT NULL DEFAULT true,
  created_at    timestamptz NOT NULL DEFAULT now()
);

-- Until now an admin was a buyer row whose email started with "admin@". Move those rows (same password) to the new table
-- and drop them from buyers when they never placed a bid, so the special case in the code can go.
INSERT INTO admins (id, email, password_hash, name)
SELECT id, email, password_hash, COALESCE(NULLIF(org_name, ''), 'Admin') FROM buyers WHERE email LIKE 'admin@%'
ON CONFLICT (email) DO NOTHING;
DELETE FROM buyers b WHERE b.email LIKE 'admin@%' AND NOT EXISTS (SELECT 1 FROM bids x WHERE x.buyer_id = b.id)
  AND NOT EXISTS (SELECT 1 FROM deals d WHERE d.buyer_id = b.id);

CREATE TABLE IF NOT EXISTS audit_log (
  id          bigserial PRIMARY KEY,
  at          timestamptz NOT NULL DEFAULT now(),
  actor_id    text NOT NULL,             -- admin id, or 'system'
  actor_label text NOT NULL,             -- admin email at the time
  action      text NOT NULL,             -- 'buyer.approve', 'farmer.delete', ...
  target_type text NOT NULL,
  target_id   text,
  before      jsonb,
  after       jsonb
);
CREATE INDEX IF NOT EXISTS audit_log_at_idx ON audit_log (at DESC);
CREATE INDEX IF NOT EXISTS audit_log_target_idx ON audit_log (target_type, target_id);

ALTER TABLE farmers ADD COLUMN IF NOT EXISTS farmer_id_no text;
ALTER TABLE farmers ADD COLUMN IF NOT EXISTS farmer_id_type text CHECK (farmer_id_type IN ('AGRISTACK','FRUITS','OTHER'));
ALTER TABLE farmers ADD COLUMN IF NOT EXISTS id_verified_by uuid REFERENCES agents(id);
ALTER TABLE farmers ADD COLUMN IF NOT EXISTS id_verified_at timestamptz;
ALTER TABLE farmers ADD COLUMN IF NOT EXISTS id_verification text NOT NULL DEFAULT 'UNVERIFIED'
  CHECK (id_verification IN ('UNVERIFIED','SEEN_BY_AGENT','VERIFIED_ONLINE'));
ALTER TABLE farmers ADD COLUMN IF NOT EXISTS location_source text NOT NULL DEFAULT 'ROSTER_VILLAGE'
  CHECK (location_source IN ('ROSTER_VILLAGE','AGENT_GPS'));
ALTER TABLE farmers ADD COLUMN IF NOT EXISTS location_accuracy_m numeric(8,2);
ALTER TABLE farmers ADD COLUMN IF NOT EXISTS deleted_at timestamptz;
CREATE UNIQUE INDEX IF NOT EXISTS farmers_id_no_uniq ON farmers (farmer_id_no) WHERE farmer_id_no IS NOT NULL;

ALTER TABLE mandi_prices ADD COLUMN IF NOT EXISTS source_note text;   -- who typed a manual price, and where it came from
ALTER TABLE buyers ADD COLUMN IF NOT EXISTS status_note text;
