-- Deleting a deal (dev resets, test clean-up) also removes its lots and ledger rows.
ALTER TABLE deal_lots DROP CONSTRAINT IF EXISTS deal_lots_deal_id_fkey;
ALTER TABLE deal_lots ADD CONSTRAINT deal_lots_deal_id_fkey FOREIGN KEY (deal_id) REFERENCES deals(id) ON DELETE CASCADE;
ALTER TABLE ledger DROP CONSTRAINT IF EXISTS ledger_deal_id_fkey;
ALTER TABLE ledger ADD CONSTRAINT ledger_deal_id_fkey FOREIGN KEY (deal_id) REFERENCES deals(id) ON DELETE CASCADE;
