-- Phase 7: a switch for real phone calls, and buyer requirements (what a buyer needs, before farmers harvest or travel).

-- Settings an admin changes at run time (kept in the database, so a cache flush or restart does not undo them).
CREATE TABLE IF NOT EXISTS app_flags (
  key text PRIMARY KEY,
  value text NOT NULL,
  updated_by text,
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS buyer_requirements (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  code serial UNIQUE,                              -- short id, 'R-12'
  buyer_id uuid NOT NULL REFERENCES buyers(id),
  crop_code text NOT NULL REFERENCES crops(code),
  qty_qtl numeric(10,2) NOT NULL CHECK (qty_qtl > 0 AND qty_qtl <= 10000),
  min_grade text NOT NULL DEFAULT 'C' CHECK (min_grade IN ('A','B','C')),
  price_per_qtl numeric(10,2) NOT NULL CHECK (price_per_qtl > 0),   -- what the buyer will pay; bid for them automatically
  need_by date NOT NULL,
  districts text[] NOT NULL DEFAULT '{}',          -- empty: anywhere
  note text,
  status text NOT NULL DEFAULT 'OPEN' CHECK (status IN ('OPEN','FILLED','CANCELLED','EXPIRED')),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS buyer_requirements_open_idx ON buyer_requirements (crop_code) WHERE status = 'OPEN';

-- a bid placed for a requirement says so, which is how the requirement counts what it has bought
ALTER TABLE bids ADD COLUMN IF NOT EXISTS requirement_id uuid REFERENCES buyer_requirements(id);
