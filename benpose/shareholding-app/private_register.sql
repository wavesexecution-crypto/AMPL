create table if not exists private_members(
 shareholder_id uuid primary key references shareholders(id),
 private_group_id uuid references private_groups(id) on delete set null,
 pinned boolean not null default false,
 updated_at timestamptz not null default now()
);
insert into private_members(shareholder_id,private_group_id)
select distinct on (h.shareholder_id) h.shareholder_id,g.id
from shareholder_holdings h join benpos_snapshots b on b.id=h.snapshot_id
left join private_groups g on g.name=h.private_group
where b.snapshot_kind='register' and h.holding_mode='Demat'
order by h.shareholder_id,b.reporting_date desc,(g.id is not null) desc
on conflict do nothing;
create table if not exists private_group_audit(
 id bigserial primary key, action text not null, group_name text not null,
 target_name text, administrator text not null, created_at timestamptz not null default now()
);
