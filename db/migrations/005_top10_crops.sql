-- D2.2: ten crops for the keypad menu (three per page, "9 for more"), and a note on where each ranking came from.
--
-- The new crops get PLACEHOLDER price bounds (wide, only to stop typing mistakes) and no MSP: Nahyan fills in msp and the
-- Agmarknet commodity names from the official lists (N3.1) with a follow-up UPDATE. Until a crop has price data the farmer
-- hears "no price today" and types a price, exactly as for any crop without a mandi price.

ALTER TABLE crop_calendar ADD COLUMN IF NOT EXISTS score numeric(8,4);
ALTER TABLE crop_calendar ADD COLUMN IF NOT EXISTS source_note text;
ALTER TABLE crop_calendar ADD COLUMN IF NOT EXISTS updated_at timestamptz NOT NULL DEFAULT now();

INSERT INTO crops (code, name_en, agmark_name, msp, max_listing_qtl, min_price, max_price) VALUES
  ('jowar',      'Jowar',      'Jowar(Sorghum)',                  NULL, 50, 1500,  8000),
  ('tur',        'Tur dal',    'Arhar (Tur/Red Gram)(Whole)',     NULL, 50, 3000, 15000),
  ('groundnut',  'Groundnut',  'Groundnut',                       NULL, 50, 2500, 12000),
  ('sunflower',  'Sunflower',  'Sunflower',                       NULL, 50, 3000, 12000),
  ('green_gram', 'Green gram', 'Green Gram (Moong)(Whole)',       NULL, 50, 3000, 14000),
  ('black_gram', 'Black gram', 'Black Gram (Urd Beangram)(Whole)', NULL, 50, 3000, 14000),
  ('horse_gram', 'Horse gram', 'Horse Gram',                      NULL, 50, 2000, 10000)
ON CONFLICT (code) DO NOTHING;

-- Starting order for every month and district already in the database, until scripts/build_crop_ranking.py computes the real
-- one. The first three keep the order the pilot already used.
INSERT INTO crop_calendar (district_code, month, crop_code, rank, source_note)
SELECT d.code, m.month, c.crop, c.rank, 'seed: typical order, replace by scripts/build_crop_ranking.py'
FROM districts d
CROSS JOIN generate_series(1, 12) AS m(month)
CROSS JOIN (VALUES ('ragi', 1), ('paddy_common', 2), ('maize', 3), ('tur', 4), ('groundnut', 5), ('jowar', 6),
                   ('green_gram', 7), ('black_gram', 8), ('sunflower', 9), ('horse_gram', 10)) AS c(crop, rank)
ON CONFLICT (district_code, month, crop_code) DO NOTHING;
