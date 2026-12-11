-- Phase 4: helper queue. Tickets record who claimed, bridged and resolved them; a proxy listing (entered by an agent for a farmer
-- who called for help) waits as PENDING_CONFIRM until the farmer confirms it by phone.
ALTER TABLE triage_tickets
  ADD COLUMN IF NOT EXISTS claimed_at   timestamptz,
  ADD COLUMN IF NOT EXISTS bridged_at   timestamptz,
  ADD COLUMN IF NOT EXISTS resolution   text,
  ADD COLUMN IF NOT EXISTS resolved_note text,
  ADD COLUMN IF NOT EXISTS resolved_at  timestamptz,
  ADD COLUMN IF NOT EXISTS needs_review boolean NOT NULL DEFAULT false,
  ADD COLUMN IF NOT EXISTS review_note  text;

ALTER TABLE listings
  ADD COLUMN IF NOT EXISTS proxy_agent_id  uuid REFERENCES agents(id),
  ADD COLUMN IF NOT EXISTS proxy_ticket_id uuid REFERENCES triage_tickets(id) ON DELETE SET NULL,
  ADD COLUMN IF NOT EXISTS confirmed_at    timestamptz;
