-- Horse gram was last in the placeholder crop menu, though the NABARD district document names it among Mandya's major crops
-- (paddy, sugarcane, ragi, horse gram). It moves to fourth; page one (ragi, paddy, maize) is unchanged. Only placeholder
-- rows change: a ranking built by scripts/build_crop_ranking.py is left alone. Sugarcane is not a crop this service lists.
UPDATE crop_calendar c
   SET rank = v.rank, updated_at = now(),
       source_note = 'seed: hand order from the NABARD and ICAR-CRIDA district crop lists, not arrival data'
  FROM (VALUES ('horse_gram', 4), ('tur', 5), ('groundnut', 6), ('jowar', 7), ('green_gram', 8), ('black_gram', 9),
               ('sunflower', 10)) AS v(crop, rank)
 WHERE c.district_code = 'KA-MANDYA' AND c.crop_code = v.crop AND (c.source_note IS NULL OR c.source_note LIKE 'seed:%');
