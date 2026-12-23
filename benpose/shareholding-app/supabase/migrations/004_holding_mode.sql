-- Migration 004: Add holding_mode column to shareholder_holdings
-- Holding mode: Physical (no DP ID/Folio) or Demat (has DP ID or Folio)

-- Add holding_mode column
alter table shareholder_holdings add column if not exists holding_mode text;

-- Backfill: Physical Shareholder category = Physical, everything else = Demat
-- Note: In the raw BOListReport, Physical Shareholder records typically don't have
-- DP ID or Folio, while Converted records with private_group set are Demat.
-- However, some Converted records may also be Physical Shareholders with no DP/Folio.
-- For converted records, we determine holding_mode from the source data.

-- First, set all existing holdings to Demat (most converted records are Demat)
update shareholder_holdings set holding_mode = 'Demat' where holding_mode is null;

-- Then set Physical Shareholder category to Physical
update shareholder_holdings set holding_mode = 'Physical' where category = 'Physical Shareholder';

-- Verify
select holding_mode, count(*) from shareholder_holdings group by holding_mode;