-- PIN code by keypad (D7.7): a caller who is not registered types a 6-digit postal PIN code and picks a nearby collection
-- point, so the helper ticket reaches the right FPO. pincodes is filled by backend/scripts/load_pincodes.py.
CREATE TABLE IF NOT EXISTS pincodes (
  pin      text PRIMARY KEY CHECK (pin ~ '^[1-9][0-9]{5}$'),
  district text NOT NULL DEFAULT '',
  state    text NOT NULL DEFAULT '',
  lat      double precision NOT NULL,
  lon      double precision NOT NULL
);
ALTER TABLE triage_tickets ADD COLUMN IF NOT EXISTS pin text;
ALTER TABLE triage_tickets ADD COLUMN IF NOT EXISTS collection_point_id uuid REFERENCES collection_points(id) ON DELETE SET NULL;
