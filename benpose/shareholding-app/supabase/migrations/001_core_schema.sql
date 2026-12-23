-- AMPL Capital Central Data Brain - migration 001 (core schema)
-- Target: Supabase PostgreSQL (also runs on vanilla Postgres 14+ for local tests).
-- Idempotent: safe to re-run. Snapshots are append-only; nothing overwrites history.

create extension if not exists pgcrypto;

-- ---------------------------------------------------------------------------
-- Core shareholder identity
-- ---------------------------------------------------------------------------
create table if not exists shareholders (
    id uuid primary key default gen_random_uuid(),
    canonical_name text not null,
    canonical_norm text not null unique,
    display_name text not null,
    pan text,
    status text not null default 'current' check (status in ('current','exited','prospect')),
    first_seen_date date,
    last_seen_date date,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);
create unique index if not exists uq_shareholders_pan
    on shareholders(pan) where pan is not null and pan <> '';

create table if not exists shareholder_identifiers (
    id uuid primary key default gen_random_uuid(),
    shareholder_id uuid not null references shareholders(id) on delete cascade,
    id_type text not null check (id_type in ('pan','dp_id','client_id','folio')),
    id_value text not null,
    source text,
    created_at timestamptz not null default now(),
    unique (shareholder_id, id_type, id_value)
);
create index if not exists idx_identifiers_value on shareholder_identifiers(id_value);

create table if not exists identity_mappings (
    id uuid primary key default gen_random_uuid(),
    shareholder_id uuid not null references shareholders(id) on delete cascade,
    source_key text not null unique,
    match_level text not null check (match_level in ('L1_exact','L2_multi_field','L3_fuzzy_candidate')),
    verified boolean not null default false,
    notes text,
    created_at timestamptz not null default now()
);

create table if not exists shareholder_aliases (
    id uuid primary key default gen_random_uuid(),
    shareholder_id uuid not null references shareholders(id) on delete cascade,
    alias_name text not null,
    alias_norm text not null,
    source text,
    unique (shareholder_id, alias_norm)
);
create index if not exists idx_aliases_norm on shareholder_aliases(alias_norm);

-- ---------------------------------------------------------------------------
-- Historical Benpos records
-- ---------------------------------------------------------------------------
create table if not exists source_files (
    id uuid primary key default gen_random_uuid(),
    filename text not null,
    sha256 text not null unique,
    reporting_date date,
    file_role text check (file_role in ('raw','converted','unknown')),
    storage_path text,
    size_bytes bigint,
    uploaded_at timestamptz not null default now()
);

create table if not exists benpos_snapshots (
    id uuid primary key default gen_random_uuid(),
    reporting_date date not null,
    snapshot_kind text not null default 'register' check (snapshot_kind in ('register','holder_series')),
    source_file_id uuid references source_files(id),
    total_records integer,
    total_shares numeric(20,0),
    validation_status text not null default 'pending'
        check (validation_status in ('pending','success','failed','partial')),
    validation_report jsonb not null default '{}'::jsonb,
    processed_at timestamptz not null default now(),
    unique (reporting_date, snapshot_kind)
);
create index if not exists idx_snapshots_date on benpos_snapshots(reporting_date desc);

create table if not exists shareholder_holdings (
    snapshot_id uuid not null references benpos_snapshots(id) on delete cascade,
    shareholder_id uuid not null references shareholders(id) on delete cascade,
    shares numeric(20,0) not null,
    ownership_pct numeric(10,6),
    category text,
    private_group text,
    primary key (snapshot_id, shareholder_id)
);
create index if not exists idx_holdings_shareholder on shareholder_holdings(shareholder_id, snapshot_id);

create table if not exists shareholder_movements (
    id uuid primary key default gen_random_uuid(),
    snapshot_id uuid not null references benpos_snapshots(id) on delete cascade,
    shareholder_id uuid not null references shareholders(id) on delete cascade,
    movement_type text not null check (movement_type in
        ('first_appearance','increased','decreased','unchanged','new','exited','returned_after_absence')),
    previous_shares numeric(20,0),
    current_shares numeric(20,0),
    difference numeric(20,0),
    created_at timestamptz not null default now(),
    unique (snapshot_id, shareholder_id)
);

create table if not exists processing_runs (
    id uuid primary key default gen_random_uuid(),
    source_file_id uuid references source_files(id),
    status text not null check (status in ('success','failed','skipped_duplicate')),
    started_at timestamptz not null default now(),
    finished_at timestamptz,
    report jsonb not null default '{}'::jsonb
);

-- ---------------------------------------------------------------------------
-- Private lists
-- ---------------------------------------------------------------------------
create table if not exists private_groups (
    id uuid primary key default gen_random_uuid(),
    name text not null unique,
    description text,
    created_at timestamptz not null default now()
);

create table if not exists group_members (
    private_group_id uuid not null references private_groups(id) on delete cascade,
    shareholder_id uuid not null references shareholders(id) on delete cascade,
    status text not null default 'active' check (status in ('active','inactive')),
    primary key (private_group_id, shareholder_id)
);

create table if not exists group_membership_history (
    id uuid primary key default gen_random_uuid(),
    private_group_id uuid not null references private_groups(id) on delete cascade,
    shareholder_id uuid not null references shareholders(id) on delete cascade,
    snapshot_id uuid not null references benpos_snapshots(id) on delete cascade,
    membership_status text not null,
    shares_at_snapshot numeric(20,0),
    recorded_at timestamptz not null default now(),
    unique (private_group_id, shareholder_id, snapshot_id)
);

-- ---------------------------------------------------------------------------
-- Prospects (never confirmed shareholders without Benpos evidence)
-- ---------------------------------------------------------------------------
create table if not exists prospects (
    id uuid primary key default gen_random_uuid(),
    name text not null,
    norm_name text not null unique,
    source text,
    status text not null default 'unconfirmed' check (status in ('unconfirmed','confirmed','dropped')),
    shareholder_id uuid references shareholders(id),
    created_at timestamptz not null default now()
);

create table if not exists prospect_history (
    id uuid primary key default gen_random_uuid(),
    prospect_id uuid not null references prospects(id) on delete cascade,
    snapshot_id uuid references benpos_snapshots(id),
    status text not null,
    verified_shares numeric(20,0),
    possible_match jsonb,
    recorded_at timestamptz not null default now()
);

-- ---------------------------------------------------------------------------
-- Geographic intelligence (aggregates only - no residential addresses stored)
-- ---------------------------------------------------------------------------
create table if not exists shareholder_locations (
    shareholder_id uuid not null references shareholders(id) on delete cascade,
    snapshot_id uuid not null references benpos_snapshots(id) on delete cascade,
    country text,
    state text,
    city text,
    level text not null check (level in ('city','state','country','unclassified')),
    primary key (shareholder_id, snapshot_id)
);
create index if not exists idx_locations_region on shareholder_locations(country, state, city);

create table if not exists regional_classifications (
    id uuid primary key default gen_random_uuid(),
    snapshot_id uuid not null references benpos_snapshots(id) on delete cascade,
    region_type text not null check (region_type in ('country','state','city')),
    region_name text not null,
    holders integer not null,
    shares numeric(20,0) not null,
    ownership_pct numeric(10,6),
    private_shares numeric(20,0) not null default 0,
    public_shares numeric(20,0) not null default 0,
    unique (snapshot_id, region_type, region_name)
);

-- ---------------------------------------------------------------------------
-- Exceptions and audit
-- ---------------------------------------------------------------------------
create table if not exists identity_exceptions (
    id uuid primary key default gen_random_uuid(),
    exception_type text not null,
    shareholder_id uuid references shareholders(id),
    name text,
    detail text,
    action_required text,
    status text not null default 'open' check (status in ('open','resolved')),
    created_at timestamptz not null default now(),
    resolved_at timestamptz,
    resolved_by text,
    resolution_note text
);
create index if not exists idx_exceptions_status on identity_exceptions(status, exception_type);

create table if not exists classification_exceptions (
    id uuid primary key default gen_random_uuid(),
    shareholder_id uuid references shareholders(id),
    snapshot_id uuid references benpos_snapshots(id),
    exception_type text not null,
    detail text,
    status text not null default 'open' check (status in ('open','resolved')),
    created_at timestamptz not null default now()
);

create table if not exists audit_logs (
    id bigint generated always as identity primary key,
    actor text,
    action text not null,
    entity_type text,
    entity_id text,
    detail jsonb not null default '{}'::jsonb,
    created_at timestamptz not null default now()
);

-- ---------------------------------------------------------------------------
-- Row Level Security: authenticated administrators only.
-- (service_role bypasses RLS for the backend importer; anon gets nothing.)
-- ---------------------------------------------------------------------------
do $$
declare t text;
begin
  -- Supabase pre-creates this role; vanilla Postgres test instances may not.
  if not exists (select 1 from pg_roles where rolname = 'authenticated') then
    execute 'create role authenticated nologin';
  end if;
  for t in select unnest(array[
    'shareholders','shareholder_identifiers','identity_mappings','shareholder_aliases',
    'source_files','benpos_snapshots','shareholder_holdings','shareholder_movements',
    'processing_runs','private_groups','group_members','group_membership_history',
    'prospects','prospect_history','shareholder_locations','regional_classifications',
    'identity_exceptions','classification_exceptions','audit_logs'
  ]) loop
    execute format('alter table %I enable row level security', t);
    execute format('drop policy if exists ampl_admin_all on %I', t);
    execute format(
      'create policy ampl_admin_all on %I for all to authenticated using (true) with check (true)', t);
  end loop;
end $$;

-- ---------------------------------------------------------------------------
-- Supabase Storage: private bucket organised by year/reporting date.
-- Guarded so the migration also runs on vanilla Postgres (local tests).
-- ---------------------------------------------------------------------------
do $$
begin
  if exists (select 1 from information_schema.schemata where schema_name = 'storage') then
    insert into storage.buckets (id, name, public)
    values ('ampl-benpos', 'ampl-benpos', false)
    on conflict (id) do nothing;
    execute 'drop policy if exists ampl_storage_admin on storage.objects';
    execute $p$
      create policy ampl_storage_admin on storage.objects
      for all to authenticated
      using (bucket_id = 'ampl-benpos') with check (bucket_id = 'ampl-benpos')
    $p$;
  end if;
exception when others then
  raise notice 'storage bucket setup skipped: %', sqlerrm;
end $$;
