-- Phase 7: a buyer "watches" a crop in a region and is told on the site when a matching cluster opens for bidding.
CREATE TABLE IF NOT EXISTS buyer_watches (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  buyer_id uuid NOT NULL REFERENCES buyers(id) ON DELETE CASCADE,
  crop_code text NOT NULL REFERENCES crops(code),
  district_code text REFERENCES districts(code),          -- empty: anywhere (or the whole state below)
  state text,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS buyer_watches_one_idx ON buyer_watches (buyer_id, crop_code, COALESCE(district_code, ''), COALESCE(state, ''));
