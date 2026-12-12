-- Phase 5 (D5.4): Store & Borrow. The platform never holds money: it records who stored what, who lent what, and what is due.
CREATE TABLE IF NOT EXISTS warehouses (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  name text NOT NULL,
  operator text,
  district_code text NOT NULL REFERENCES districts(code),
  lat double precision NOT NULL,
  lon double precision NOT NULL,
  capacity_qtl numeric(10,2) NOT NULL CHECK (capacity_qtl > 0),
  rate_qtl_month numeric(8,2) NOT NULL CHECK (rate_qtl_month >= 0),
  accredited boolean NOT NULL DEFAULT false,
  contact text,
  email text NOT NULL UNIQUE,
  password_hash text NOT NULL,
  sample boolean NOT NULL DEFAULT true,          -- shown as "sample partner" until a real one signs up
  active boolean NOT NULL DEFAULT true,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS lenders (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  name text NOT NULL,
  ltv_pct numeric(5,2) NOT NULL CHECK (ltv_pct > 0 AND ltv_pct <= 90),
  rate_pct_year numeric(5,2) NOT NULL CHECK (rate_pct_year >= 0),
  max_days int NOT NULL CHECK (max_days > 0),
  email text NOT NULL UNIQUE,
  password_hash text NOT NULL,
  sample boolean NOT NULL DEFAULT true,
  active boolean NOT NULL DEFAULT true,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS storage_lots (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  listing_id uuid NOT NULL REFERENCES listings(id) ON DELETE CASCADE,
  warehouse_id uuid NOT NULL REFERENCES warehouses(id),
  qty_qtl numeric(10,2) NOT NULL CHECK (qty_qtl > 0),
  grade text CHECK (grade IN ('A','B','C')),
  receipt_no text,
  booked_by text NOT NULL CHECK (booked_by IN ('FARMER','AGENT')),
  booked_at timestamptz NOT NULL DEFAULT now(),
  deposited_at timestamptz,
  closed_at timestamptz,
  status text NOT NULL DEFAULT 'BOOKED' CHECK (status IN ('BOOKED','DEPOSITED','RELEASED','SOLD'))
);
CREATE UNIQUE INDEX IF NOT EXISTS storage_live_listing_uq ON storage_lots (listing_id) WHERE status IN ('BOOKED','DEPOSITED');
CREATE UNIQUE INDEX IF NOT EXISTS storage_receipt_uq ON storage_lots (warehouse_id, receipt_no) WHERE receipt_no IS NOT NULL;

CREATE TABLE IF NOT EXISTS loans (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  storage_lot_id uuid NOT NULL REFERENCES storage_lots(id) ON DELETE CASCADE,
  lender_id uuid NOT NULL REFERENCES lenders(id),
  principal numeric(12,2) NOT NULL CHECK (principal > 0),
  rate_pct_year numeric(5,2) NOT NULL,
  value_at_offer numeric(12,2) NOT NULL,
  status text NOT NULL DEFAULT 'OFFERED' CHECK (status IN ('REQUESTED','OFFERED','ACCEPTED','DISBURSED','REPAID','CLOSED','DECLINED')),
  offered_at timestamptz NOT NULL DEFAULT now(),
  accepted_at timestamptz,
  disbursed_at timestamptz,
  repaid_at timestamptz,
  due_date date
);
CREATE UNIQUE INDEX IF NOT EXISTS loan_live_lot_uq ON loans (storage_lot_id) WHERE status IN ('REQUESTED','OFFERED','ACCEPTED','DISBURSED');

ALTER TABLE ledger DROP CONSTRAINT IF EXISTS ledger_entry_check;
ALTER TABLE ledger ADD CONSTRAINT ledger_entry_check CHECK (entry IN ('PLATFORM_FEE','FPO_VERIFICATION_FEE','LOAN_REPAYMENT','STORAGE_FEE'));
ALTER TABLE call_jobs DROP CONSTRAINT IF EXISTS call_jobs_kind_check;
ALTER TABLE call_jobs ADD CONSTRAINT call_jobs_kind_check CHECK (kind IN ('CALLBACK','BID_OFFER','PROXY_CONFIRM','LOAN_OFFER'));
ALTER TABLE call_sessions DROP CONSTRAINT IF EXISTS call_sessions_kind_check;
ALTER TABLE call_sessions ADD CONSTRAINT call_sessions_kind_check CHECK (kind IN ('LISTING','BID_OFFER','PROXY_CONFIRM','LOAN_OFFER','UNKNOWN_CALLER'));
