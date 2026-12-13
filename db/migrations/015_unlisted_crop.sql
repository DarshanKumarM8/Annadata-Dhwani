-- Crop not in the menu (D7.5): the farmer says the crop name and a helper hears it. The file is deleted when the ticket closes.
ALTER TABLE triage_tickets DROP CONSTRAINT IF EXISTS triage_tickets_reason_check;
ALTER TABLE triage_tickets ADD CONSTRAINT triage_tickets_reason_check
  CHECK (reason IN ('IVR_FAIL_3','UNKNOWN_CALLER','HELP_KEY','UNLISTED_CROP'));
ALTER TABLE triage_tickets ADD COLUMN IF NOT EXISTS recording text;
