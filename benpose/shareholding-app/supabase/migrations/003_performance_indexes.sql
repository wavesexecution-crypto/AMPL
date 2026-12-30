-- Migration 003: performance indexes (from EXPLAIN analysis on Neon)
create extension if not exists pg_trgm;
create index if not exists idx_holdings_shareholder_snap
    on shareholder_holdings(shareholder_id, snapshot_id);
create index if not exists idx_locations_snapshot
    on shareholder_locations(snapshot_id, country, state, city);
create index if not exists idx_movements_shareholder
    on shareholder_movements(shareholder_id, snapshot_id);
create index if not exists idx_shareholders_name_trgm
    on shareholders using gin (canonical_name gin_trgm_ops);
create index if not exists idx_shareholders_display_trgm
    on shareholders using gin (display_name gin_trgm_ops);
create index if not exists idx_aliases_name_trgm
    on shareholder_aliases using gin (alias_name gin_trgm_ops);
analyze shareholder_holdings;
analyze shareholder_locations;
analyze shareholders;
analyze shareholder_movements;
