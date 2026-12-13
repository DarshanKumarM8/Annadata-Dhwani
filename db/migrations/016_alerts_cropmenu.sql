-- Requirement alerts (D7.10): one call to farmers who sold a crop before, when a buyer asks for it.
ALTER TABLE call_jobs DROP CONSTRAINT IF EXISTS call_jobs_kind_check;
ALTER TABLE call_jobs ADD CONSTRAINT call_jobs_kind_check
  CHECK (kind IN ('CALLBACK','BID_OFFER','PROXY_CONFIRM','LOAN_OFFER','REQ_ALERT'));
ALTER TABLE call_sessions DROP CONSTRAINT IF EXISTS call_sessions_kind_check;
ALTER TABLE call_sessions ADD CONSTRAINT call_sessions_kind_check
  CHECK (kind IN ('LISTING','BID_OFFER','PROXY_CONFIRM','LOAN_OFFER','UNKNOWN_CALLER','REQ_ALERT'));
ALTER TABLE farmers ADD COLUMN IF NOT EXISTS alerts_off boolean NOT NULL DEFAULT false;   -- pressed 0 on an alert call

-- FPO-set crop menu (D7.5): what this FPO's members hear on the keypad. month 0 = every month without its own list.
CREATE TABLE IF NOT EXISTS fpo_crop_menu (
  fpo_id    uuid NOT NULL REFERENCES fpos(id) ON DELETE CASCADE,
  month     smallint NOT NULL CHECK (month BETWEEN 0 AND 12),
  crop_code text NOT NULL REFERENCES crops(code),
  rank      smallint NOT NULL,
  PRIMARY KEY (fpo_id, month, crop_code)
);
