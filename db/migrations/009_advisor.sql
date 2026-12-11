-- Phase 5 (D5.2): inputs for the sell-or-hold advisor. Placeholder rates until Nahyan's sheets (N3.1, N5.1) arrive.
ALTER TABLE deduction_rules ADD COLUMN IF NOT EXISTS transport_per_qtl_km numeric(6,3) NOT NULL DEFAULT 1.2;  -- Rs per quintal per km to another mandi
ALTER TABLE deduction_rules ADD COLUMN IF NOT EXISTS interest_pct_year numeric(5,2) NOT NULL DEFAULT 12;      -- what money tied up in stored grain costs
ALTER TABLE crops ADD COLUMN IF NOT EXISTS shrinkage_pct_month numeric(5,3) NOT NULL DEFAULT 0.3;            -- weight lost in storage per month

CREATE TABLE IF NOT EXISTS advice_log (            -- every written explanation: which model, what it cost (the numbers come from services/advisor.py)
  id bigserial PRIMARY KEY,
  at timestamptz NOT NULL DEFAULT now(),
  who text,
  crop_code text,
  source text NOT NULL CHECK (source IN ('TEMPLATE','MODEL','MODEL_REJECTED','MODEL_FAILED')),
  model text,
  input_tokens int,
  output_tokens int,
  cost_usd numeric(10,6)
);
