-- Phase 7: the FPO's manager (runs the FPO's business; agents do the field work), and a record of which farmers were paid.

CREATE TABLE IF NOT EXISTS fpo_managers (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  fpo_id uuid NOT NULL REFERENCES fpos(id),
  name text NOT NULL,
  email text NOT NULL UNIQUE,
  password_hash text NOT NULL,
  active boolean NOT NULL DEFAULT true,
  created_at timestamptz NOT NULL DEFAULT now()
);

-- The platform never holds money: the buyer pays the FPO, the FPO pays each farmer and records it here.
CREATE TABLE IF NOT EXISTS farmer_payouts (
  deal_id uuid NOT NULL REFERENCES deals(id) ON DELETE CASCADE,
  listing_id uuid NOT NULL REFERENCES listings(id) ON DELETE CASCADE,
  amount numeric(12,2) NOT NULL CHECK (amount >= 0),
  reference text,
  marked_by uuid NOT NULL REFERENCES fpo_managers(id),
  paid_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (deal_id, listing_id)
);
