-- Phase 5 (D5.1, D5.3): scheduled price runs, mandis list, shelf-life urgency.

CREATE TABLE IF NOT EXISTS mandis (               -- market names exactly as Agmarknet spells them (loaded by scripts/import_mandis.py)
  id            serial PRIMARY KEY,
  name          text NOT NULL,
  district_code text NOT NULL REFERENCES districts(code),
  lat           double precision,
  lon           double precision,
  UNIQUE (name, district_code)
);

CREATE TABLE IF NOT EXISTS price_runs (           -- one row per scheduled run slot per day ('10:30', '14:30'); retries update the row
  id          bigserial PRIMARY KEY,
  run_date    date NOT NULL,
  slot        text NOT NULL,
  attempts    smallint NOT NULL DEFAULT 0,
  ok          boolean NOT NULL DEFAULT false,
  floors      int,
  error       text,
  started_at  timestamptz,
  finished_at timestamptz,
  next_try_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (run_date, slot)
);

-- Shelf life and storage cost per crop. Placeholder values until Nahyan's crop sheet (N3.1) arrives.
ALTER TABLE crops ADD COLUMN IF NOT EXISTS shelf_life_days int NOT NULL DEFAULT 120 CHECK (shelf_life_days > 0);
ALTER TABLE crops ADD COLUMN IF NOT EXISTS storage_cost_qtl_month numeric(8,2) NOT NULL DEFAULT 20;
UPDATE crops SET shelf_life_days = CASE code
    WHEN 'paddy_common' THEN 180 WHEN 'ragi' THEN 365 WHEN 'maize' THEN 120 WHEN 'jowar' THEN 180
    WHEN 'tur' THEN 240 WHEN 'groundnut' THEN 120 WHEN 'sunflower' THEN 120
    WHEN 'green_gram' THEN 240 WHEN 'black_gram' THEN 240 WHEN 'horse_gram' THEN 240 ELSE shelf_life_days END
 WHERE shelf_life_days = 120;

ALTER TABLE clusters ADD COLUMN IF NOT EXISTS urgency numeric(4,3) NOT NULL DEFAULT 0;
ALTER TABLE clusters ADD COLUMN IF NOT EXISTS urgency_level text NOT NULL DEFAULT 'LOW'
  CHECK (urgency_level IN ('LOW','MEDIUM','HIGH','CRITICAL'));

-- urgency = age of the oldest active lot / shelf life of the crop, capped at 1
CREATE OR REPLACE FUNCTION urgency_calc(cid uuid) RETURNS numeric AS $$
  SELECT COALESCE(LEAST(1, EXTRACT(EPOCH FROM now() - MIN(l.created_at)) / 86400.0 / cr.shelf_life_days), 0)::numeric(4,3)
  FROM clusters c JOIN crops cr ON cr.code = c.crop_code
  LEFT JOIN listings l ON l.cluster_id = c.id AND l.status IN ('ACTIVE','ACCEPTED')
  WHERE c.id = cid GROUP BY cr.shelf_life_days
$$ LANGUAGE sql STABLE;

CREATE OR REPLACE FUNCTION urgency_level_of(v numeric) RETURNS text AS $$
  SELECT CASE WHEN v >= 0.75 THEN 'CRITICAL' WHEN v >= 0.5 THEN 'HIGH' WHEN v >= 0.25 THEN 'MEDIUM' ELSE 'LOW' END
$$ LANGUAGE sql IMMUTABLE;

-- Recompute every live cluster; returns the clusters whose LEVEL changed (the caller emits events for those).
CREATE OR REPLACE FUNCTION refresh_urgency() RETURNS TABLE(cluster_id uuid, old_level text, new_level text) AS $$
DECLARE r record; v numeric; lvl text;
BEGIN
  FOR r IN SELECT id, urgency_level FROM clusters WHERE status IN ('OPEN','READY','BIDDING','CONFIRMING','NO_BID','FAILED') LOOP
    v := COALESCE(urgency_calc(r.id), 0);
    lvl := urgency_level_of(v);
    UPDATE clusters SET urgency = v, urgency_level = lvl WHERE id = r.id AND (urgency <> v OR urgency_level <> lvl);
    IF lvl <> r.urgency_level THEN
      cluster_id := r.id; old_level := r.urgency_level; new_level := lvl; RETURN NEXT;
    END IF;
  END LOOP;
END $$ LANGUAGE plpgsql;
