-- Fresh-install schema, including mixed evidence support. Existing v1 installs
-- use mixed_dataset_store.sql after experiment_management.sql.
create table public.math_taxonomy_versions (
  sha256 text primary key check (sha256 ~ '^[a-f0-9]{64}$'),
  taxonomy_id text not null,
  version text not null,
  status text not null check (status in ('candidate', 'finalized')),
  document jsonb not null check (jsonb_typeof(document) = 'object'),
  created_at timestamptz not null default now(),
  unique (taxonomy_id, version)
);

create table public.math_datasets (
  id text primary key check (id ~ '^dataset-[a-f0-9]{24}$'),
  fingerprint text not null unique check (fingerprint ~ '^[a-f0-9]{64}$'),
  taxonomy_sha256 text not null references public.math_taxonomy_versions(sha256),
  application_run_id text not null,
  review_status text not null check (review_status = 'provisional'),
  metadata jsonb not null check (jsonb_typeof(metadata) = 'object'),
  created_at timestamptz not null default now()
);
create index math_datasets_taxonomy_idx on public.math_datasets(taxonomy_sha256);

create table public.math_dataset_records (
  dataset_id text not null references public.math_datasets(id),
  id text not null,
  ordinal integer not null check (ordinal > 0),
  kind text not null check (kind in ('source', 'study', 'finding', 'variable_role', 'statistic', 'observation')),
  source_id text not null,
  study_id text,
  finding_id text,
  variable_id text,
  payload jsonb not null check (jsonb_typeof(payload) = 'object'),
  primary key (dataset_id, id),
  unique (dataset_id, ordinal),
  foreign key (dataset_id, study_id) references public.math_dataset_records(dataset_id, id) deferrable initially deferred,
  foreign key (dataset_id, finding_id) references public.math_dataset_records(dataset_id, id) deferrable initially deferred,
  check ((kind in ('source', 'observation') and study_id is null and finding_id is null and variable_id is null)
      or (kind = 'study' and study_id is not null and study_id = id and finding_id is null and variable_id is null)
      or (kind = 'finding' and study_id is not null and finding_id is not null and finding_id = id)
      or (kind in ('variable_role', 'statistic') and study_id is not null and finding_id is not null))
);
create index math_dataset_records_study_idx on public.math_dataset_records(dataset_id, study_id);
create index math_dataset_records_finding_idx on public.math_dataset_records(dataset_id, finding_id);
create index math_dataset_records_variable_idx on public.math_dataset_records(dataset_id, variable_id);
create index math_dataset_records_kind_idx on public.math_dataset_records(dataset_id, kind);

alter table public.math_taxonomy_versions enable row level security;
alter table public.math_datasets enable row level security;
alter table public.math_dataset_records enable row level security;
revoke all on public.math_taxonomy_versions, public.math_datasets, public.math_dataset_records from public, anon, authenticated;
revoke all on public.math_taxonomy_versions, public.math_datasets, public.math_dataset_records from service_role;
grant select, insert on public.math_taxonomy_versions, public.math_datasets, public.math_dataset_records to service_role;

create function public.math_store_dataset(p_dataset jsonb)
returns jsonb language plpgsql security invoker set search_path = '' as $$
declare
  v_id text := p_dataset->>'dataset_id';
  v_tax jsonb := p_dataset->'taxonomy';
  v_meta jsonb;
  v_existing jsonb;
  v_records jsonb;
  v_counts jsonb;
  v_invalid boolean;
begin
  if jsonb_typeof(p_dataset) is distinct from 'object'
     or coalesce(not ((p_dataset->>'schema_version' = '1' and p_dataset->>'kind' = 'paper_evidence')
             or (p_dataset->>'schema_version' = '2' and p_dataset->>'kind' = 'mixed_evidence')), true)
     or p_dataset->>'review_required' is distinct from 'true'
     or p_dataset->>'review_status' is distinct from 'provisional'
     or coalesce(v_id !~ '^dataset-[a-f0-9]{24}$', true)
     or coalesce((p_dataset->>'fingerprint') !~ '^[a-f0-9]{64}$', true)
     or coalesce((v_tax->>'sha256') !~ '^[a-f0-9]{64}$', true)
     or jsonb_typeof(p_dataset->'records') is distinct from 'array'
     or jsonb_typeof(v_tax->'document') is distinct from 'object' then
    raise exception using errcode = '22023', message = 'Invalid dataset import contract';
  end if;
  if jsonb_array_length(p_dataset->'records') < 1
     or v_tax->>'taxonomy_id' is distinct from v_tax->'document'->>'taxonomy_id'
     or v_tax->>'version' is distinct from v_tax->'document'->>'version'
     or v_tax->>'status' is distinct from v_tax->'document'->>'status'
     or v_id is distinct from 'dataset-' || left(p_dataset->>'fingerprint', 24) then
    raise exception using errcode = '22023', message = 'Dataset identity or taxonomy mismatch';
  end if;
  select jsonb_object_agg(kind, n) into v_counts
    from (select r->>'kind' as kind, count(*) as n from jsonb_array_elements(p_dataset->'records') r group by r->>'kind') c;
  if v_counts is distinct from p_dataset->'record_counts' then
    raise exception using errcode = '22023', message = 'Dataset record counts mismatch';
  end if;
  if p_dataset->>'schema_version' = '1' and exists (
    select 1 from jsonb_array_elements(p_dataset->'records') r where r->>'kind' = 'observation'
  ) then
    raise exception using errcode = '22023', message = 'Paper-only datasets cannot contain tabular observations';
  end if;
  if p_dataset->>'schema_version' = '2' then
    if not exists (select 1 from jsonb_array_elements(p_dataset->'records') r where r->>'kind' = 'observation')
       or not exists (select 1 from jsonb_array_elements(p_dataset->'records') r where r->>'kind' = 'finding')
       or exists (
         select 1 from jsonb_array_elements(p_dataset->'records') r
         where (r->>'kind' = 'observation' and jsonb_typeof(r->'payload'->'values') is distinct from 'array')
            or (r->>'kind' = 'source' and r->'payload'->>'source_kind' = 'tabular_dataset'
                and jsonb_typeof(r->'payload'->'tabular_application'->'fields') is distinct from 'array')
       ) then
      raise exception using errcode = '22023', message = 'Mixed datasets need paper findings and tabular field catalogs and rows';
    end if;
    with source_records as materialized (
      select r from jsonb_array_elements(p_dataset->'records') r
    ), sources as materialized (
      select r->>'source_id' as source_id, r->'payload'->'tabular_application'->'fields' as fields
      from source_records
      where r->>'kind' = 'source' and r->'payload'->>'source_kind' = 'tabular_dataset'
    ), fields as materialized (
      select s.source_id, f->'profile'->>'id' as field_id, f->>'variable_id' as variable_id
      from sources s cross join lateral jsonb_array_elements(s.fields) f
    ), variables as materialized (
      select v->>'id' as id from jsonb_array_elements(v_tax->'document'->'variables') v
    ), observations as materialized (
      select r from source_records where r->>'kind' = 'observation'
    ), cells as materialized (
      select o.r->>'source_id' as source_id, c->>'field_id' as field_id, c->>'variable_id' as variable_id
      from observations o cross join lateral jsonb_array_elements(o.r->'payload'->'values') c
    )
    select exists (
      select 1 from observations o left join sources s on s.source_id = o.r->>'source_id'
      where s.source_id is null or jsonb_array_length(o.r->'payload'->'values') <> jsonb_array_length(s.fields)
      union all
      select 1 from cells c left join fields f on f.source_id = c.source_id and f.field_id = c.field_id
                           left join variables v on v.id = c.variable_id
      where f.field_id is null or f.variable_id is distinct from c.variable_id
         or (c.variable_id is not null and v.id is null)
    ) into v_invalid;
    if v_invalid then
      raise exception using errcode = '22023', message = 'Tabular field, canonical variable or source reference mismatch';
    end if;
  end if;
  with records as materialized (
    select r->>'id' as id, r->>'kind' as kind, r->>'source_id' as source_id,
           r->>'study_id' as study_id, r->>'finding_id' as finding_id, r->>'variable_id' as variable_id
    from jsonb_array_elements(p_dataset->'records') r
  ), variables as materialized (
    select v->>'id' as id from jsonb_array_elements(v_tax->'document'->'variables') v
  )
  select exists (
    select 1 from records r left join records s on s.id = r.study_id left join records f on f.id = r.finding_id
    where (r.study_id is not null and (s.id is null or s.kind <> 'study' or s.source_id <> r.source_id))
       or (r.finding_id is not null and (f.id is null or f.kind <> 'finding' or f.source_id <> r.source_id or f.study_id is distinct from r.study_id))
       or (r.variable_id is not null and not exists (select 1 from variables v where v.id = r.variable_id))
       or not exists (select 1 from records p where p.kind = 'source' and p.source_id = r.source_id)
  ) into v_invalid;
  if v_invalid then
    raise exception using errcode = '22023', message = 'Dataset source, study, finding or variable reference mismatch';
  end if;
  perform pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended('math_dataset:' || v_id, 0));
  v_meta := jsonb_set(p_dataset - 'records', '{taxonomy}', v_tax - 'document');
  select metadata into v_existing from public.math_datasets where id = v_id;
  if found then
    select jsonb_agg(jsonb_build_object('id', id, 'kind', kind, 'source_id', source_id,
      'study_id', study_id, 'finding_id', finding_id, 'variable_id', variable_id, 'payload', payload) order by ordinal)
      into v_records from public.math_dataset_records where dataset_id = v_id;
    if v_existing is distinct from v_meta or v_records is distinct from p_dataset->'records' then
      raise exception using errcode = '23505', message = 'Immutable dataset content conflict';
    end if;
    return jsonb_build_object('dataset_id', v_id, 'reused', true, 'record_count', jsonb_array_length(v_records));
  end if;
  insert into public.math_taxonomy_versions(sha256, taxonomy_id, version, status, document)
    values (v_tax->>'sha256', v_tax->>'taxonomy_id', v_tax->>'version', v_tax->>'status', v_tax->'document')
    on conflict (sha256) do nothing;
  if not exists (select 1 from public.math_taxonomy_versions where sha256 = v_tax->>'sha256' and document = v_tax->'document') then
    raise exception using errcode = '23505', message = 'Immutable taxonomy content conflict';
  end if;
  insert into public.math_datasets(id, fingerprint, taxonomy_sha256, application_run_id, review_status, metadata)
    values (v_id, p_dataset->>'fingerprint', v_tax->>'sha256', p_dataset->>'application_run_id', 'provisional', v_meta);
  insert into public.math_dataset_records(dataset_id, id, ordinal, kind, source_id, study_id, finding_id, variable_id, payload)
    select v_id, r->>'id', n::integer, r->>'kind', r->>'source_id', r->>'study_id', r->>'finding_id', r->>'variable_id', r->'payload'
    from jsonb_array_elements(p_dataset->'records') with ordinality as records(r, n);
  return jsonb_build_object('dataset_id', v_id, 'reused', false, 'record_count', jsonb_array_length(p_dataset->'records'));
end;
$$;
revoke all on function public.math_store_dataset(jsonb) from public, anon, authenticated;
grant execute on function public.math_store_dataset(jsonb) to service_role;
