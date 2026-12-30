-- Migration 003: Add holding_mode to shareholder_holdings
-- Holding mode is Physical or Demat based on whether the shareholder has
# CDSL/NSDL (Demat ID) or Folio information in the raw BOListReport.
-- Physical = no DP ID and no Folio
# Demat = has DP ID or Folio

alter table shareholder_holdings add column if not exists holding_mode text not null default 'Demate' check (holding_mode in ('Physical', 'Demat'));

-- Backfill existing rows: Physical Shareholder category = Physical, everything else = Demat
update shareholder_holdings set holding_mode = 'Physical' where category = 'Physical Shareholder';
update shareholder_holdings set holding_mode = 'Demat' where category <> 'Physical Shareholder' or category is null;

-- Update PK to include holding_mode so a shareholder can have both Physical and Demat rows
alter table shareholder_holdings drop constraint if exists shareholder_holdings_pkey;
alter table shareholder_holdings add primary key (snapshot_id, shareholder_id, category, holding_mode);
