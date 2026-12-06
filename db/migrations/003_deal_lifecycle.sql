-- Phase 1: pickup with weighing, buyer no-show, disputes.

-- a cancelled deal (buyer no-show) frees its lot for a new auction: only one LIVE deal per cluster and per bid
ALTER TABLE deals DROP CONSTRAINT IF EXISTS deals_cluster_id_key;
CREATE UNIQUE INDEX IF NOT EXISTS deals_one_live_per_cluster ON deals (cluster_id) WHERE status <> 'CANCELLED';

ALTER TABLE deals
  ADD COLUMN IF NOT EXISTS picked_up_at timestamptz,
  ADD COLUMN IF NOT EXISTS paid_at timestamptz,
  ADD COLUMN IF NOT EXISTS payment_reported_at timestamptz,
  ADD COLUMN IF NOT EXISTS cancelled_at timestamptz,
  ADD COLUMN IF NOT EXISTS cancel_reason text,
  ADD COLUMN IF NOT EXISTS dispute_note text,
  ADD COLUMN IF NOT EXISTS status_before_dispute text;

-- which lots belong to a deal (the listings that accepted the winning bid); kept after pickup for the statement
CREATE TABLE IF NOT EXISTS deal_lots (
  deal_id    uuid NOT NULL REFERENCES deals(id),
  listing_id uuid NOT NULL REFERENCES listings(id),
  agreed_qtl numeric(6,2) NOT NULL,
  actual_qtl numeric(6,2),
  PRIMARY KEY (deal_id, listing_id)
);

-- deals made before this migration: their lots are the ACCEPT answers to the winning bid
INSERT INTO deal_lots (deal_id, listing_id, agreed_qtl, actual_qtl)
SELECT d.id, l.id, l.qty_qtl, l.actual_qtl
FROM deals d JOIN bid_responses r ON r.bid_id = d.bid_id AND r.response = 'ACCEPT'
JOIN listings l ON l.id = r.listing_id
ON CONFLICT DO NOTHING;
