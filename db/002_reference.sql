-- Reference seed data for Annadata Dhwani
-- Load after the migrations, safe to run again:
--   psql -v venue_lat=12.97 -v venue_lon=77.59 -v seed_pw=<password> -v agent_pin=<4-6 digits> -f db/002_reference.sql
-- seed_pw and agent_pin are for the demo accounts below; use long, private values on a real server.
CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- 1. Districts
INSERT INTO districts (code, name, state, agmark_state, agmark_district, default_lang)
VALUES
    ('KA-MANDYA', 'Mandya', 'Karnataka', 'Karnataka', 'Mandya', 'kn'),
    ('KA-MYSURU', 'Mysuru', 'Karnataka', 'Karnataka', 'Mysore', 'kn')
ON CONFLICT DO NOTHING;

-- 2. Crops
INSERT INTO crops (code, name_en, agmark_name, msp, max_listing_qtl, min_price, max_price)
VALUES
    ('ragi', 'Ragi', 'Ragi (Finger Millet)', 5205, 50, 1500, 9000),
    ('paddy_common', 'Paddy', 'Paddy(Dhan)(Common)', 2441, 50, 1000, 5000),
    ('maize', 'Maize', 'Maize', 2410, 50, 1000, 5000)
ON CONFLICT DO NOTHING;

-- 3. Crop Calendar (Months 10, 11, 12 for both districts)
INSERT INTO crop_calendar (district_code, month, crop_code, rank)
VALUES
    ('KA-MANDYA', 10, 'ragi', 1),
    ('KA-MANDYA', 10, 'paddy_common', 2),
    ('KA-MANDYA', 10, 'maize', 3),
    ('KA-MANDYA', 11, 'ragi', 1),
    ('KA-MANDYA', 11, 'paddy_common', 2),
    ('KA-MANDYA', 11, 'maize', 3),
    ('KA-MANDYA', 12, 'ragi', 1),
    ('KA-MANDYA', 12, 'paddy_common', 2),
    ('KA-MANDYA', 12, 'maize', 3),
    ('KA-MYSURU', 10, 'ragi', 1),
    ('KA-MYSURU', 10, 'paddy_common', 2),
    ('KA-MYSURU', 10, 'maize', 3),
    ('KA-MYSURU', 11, 'ragi', 1),
    ('KA-MYSURU', 11, 'paddy_common', 2),
    ('KA-MYSURU', 11, 'maize', 3),
    ('KA-MYSURU', 12, 'ragi', 1),
    ('KA-MYSURU', 12, 'paddy_common', 2),
    ('KA-MYSURU', 12, 'maize', 3)
ON CONFLICT DO NOTHING;

-- 3b. Seven more crops and a starting order for every month (migration 005 does the same on databases that already exist)
INSERT INTO crops (code, name_en, agmark_name, msp, max_listing_qtl, min_price, max_price)
VALUES
    ('jowar', 'Jowar', 'Jowar(Sorghum)', NULL, 50, 1500, 8000),
    ('tur', 'Tur dal', 'Arhar (Tur/Red Gram)(Whole)', NULL, 50, 3000, 15000),
    ('groundnut', 'Groundnut', 'Groundnut', NULL, 50, 2500, 12000),
    ('sunflower', 'Sunflower', 'Sunflower', NULL, 50, 3000, 12000),
    ('green_gram', 'Green gram', 'Green Gram (Moong)(Whole)', NULL, 50, 3000, 14000),
    ('black_gram', 'Black gram', 'Black Gram (Urd Beangram)(Whole)', NULL, 50, 3000, 14000),
    ('horse_gram', 'Horse gram', 'Horse Gram', NULL, 50, 2000, 10000)
ON CONFLICT DO NOTHING;

INSERT INTO crop_calendar (district_code, month, crop_code, rank, source_note)
SELECT d.code, m.month, c.crop, c.rank, 'seed: typical order, replace by scripts/build_crop_ranking.py'
FROM districts d CROSS JOIN generate_series(1, 12) AS m(month)
CROSS JOIN (VALUES ('ragi', 1), ('paddy_common', 2), ('maize', 3), ('tur', 4), ('groundnut', 5), ('jowar', 6),
                   ('green_gram', 7), ('black_gram', 8), ('sunflower', 9), ('horse_gram', 10)) AS c(crop, rank)
ON CONFLICT DO NOTHING;

-- 3c. Mandya's hand order (migration 017 does the same on databases that already exist)
UPDATE crop_calendar c
   SET rank = v.rank, updated_at = now(),
       source_note = 'seed: hand order from the NABARD and ICAR-CRIDA district crop lists, not arrival data'
  FROM (VALUES ('horse_gram', 4), ('tur', 5), ('groundnut', 6), ('jowar', 7), ('green_gram', 8), ('black_gram', 9),
               ('sunflower', 10)) AS v(crop, rank)
 WHERE c.district_code = 'KA-MANDYA' AND c.crop_code = v.crop AND (c.source_note IS NULL OR c.source_note LIKE 'seed:%');

-- 4. Deduction Rules
INSERT INTO deduction_rules (district_code, transport_per_qtl, handling_per_qtl, pct_deduction, source_note)
VALUES
    ('KA-MANDYA', 50, 10, 0.0200, 'assumed; confirm with FPO'),
    ('KA-MYSURU', 50, 10, 0.0200, 'assumed; confirm with FPO')
ON CONFLICT DO NOTHING;

-- 5. FPO
INSERT INTO fpos (id, name, district_code, payee_details)
VALUES
    ('00000000-0000-0000-0000-000000000001', 'Keregodu Farmer Producer Company', 'KA-MANDYA', 'UPI keregodu-fpo@bank (demo)')
ON CONFLICT DO NOTHING;

-- 6. Collection Points
INSERT INTO collection_points (id, fpo_id, name, district_code, geog)
VALUES
    ('00000000-0000-0000-0000-000000000011', '00000000-0000-0000-0000-000000000001', 'Keregodu FPO yard', 'KA-MANDYA', ST_SetSRID(ST_MakePoint(76.9200, 12.6300), 4326)::geography),
    ('00000000-0000-0000-0000-000000000012', '00000000-0000-0000-0000-000000000001', 'Hosahalli point', 'KA-MANDYA', ST_SetSRID(ST_MakePoint(76.8800, 12.5800), 4326)::geography),
    ('00000000-0000-0000-0000-000000000013', '00000000-0000-0000-0000-000000000001', 'Venue demo point', 'KA-MANDYA', ST_SetSRID(ST_MakePoint(:venue_lon, :venue_lat), 4326)::geography)
ON CONFLICT DO NOTHING;

-- 7. Agents
INSERT INTO agents (id, fpo_id, name, phone, pin_hash, active)
VALUES
    ('00000000-0000-0000-0000-000000000021', '00000000-0000-0000-0000-000000000001', 'Kavya', '+919800000101', crypt(:'agent_pin', gen_salt('bf')), true),
    ('00000000-0000-0000-0000-000000000022', '00000000-0000-0000-0000-000000000001', 'Suresh', '+919800000102', crypt(:'agent_pin', gen_salt('bf')), true)
ON CONFLICT DO NOTHING;

-- 8. Buyers
INSERT INTO buyers (id, org_name, email, password_hash, phone, status)
VALUES
    ('00000000-0000-0000-0000-000000000031', 'Mysuru Grain Traders', 'buyer1@demo.test', crypt(:'seed_pw', gen_salt('bf')), '+919800000201', 'APPROVED'),
    ('00000000-0000-0000-0000-000000000032', 'Mandya Agro Foods', 'buyer2@demo.test', crypt(:'seed_pw', gen_salt('bf')), '+919800000202', 'APPROVED')
ON CONFLICT DO NOTHING;

-- 9. Admin (a separate table since migration 006)
INSERT INTO admins (id, email, password_hash, name)
VALUES ('00000000-0000-0000-0000-000000000033', 'admin@demo.test', crypt(:'seed_pw', gen_salt('bf')), 'Admin')
ON CONFLICT DO NOTHING;
