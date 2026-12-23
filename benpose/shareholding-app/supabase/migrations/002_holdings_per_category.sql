-- Migration 002: holdings are per (shareholder, category) so category totals
-- reconcile exactly with workbook pivots for multi-category identities
-- (e.g. DEEPTHI BAJAJ: Public 4,12,867 + Ajmera 69,934 in the same week).
alter table shareholder_holdings drop constraint if exists shareholder_holdings_pkey;
update shareholder_holdings set category='Public' where category is null;
alter table shareholder_holdings alter column category set not null;
alter table shareholder_holdings add primary key (snapshot_id, shareholder_id, category);
