-- Upgrade existing private dataset stores for paper plus tabular application.
alter table public.math_dataset_records drop constraint math_dataset_records_kind_check;
alter table public.math_dataset_records add constraint math_dataset_records_kind_check
  check (kind in ('source', 'study', 'finding', 'variable_role', 'statistic', 'observation'));
alter table public.math_dataset_records drop constraint math_dataset_records_check;
alter table public.math_dataset_records add constraint math_dataset_records_check
  check ((kind in ('source', 'observation') and study_id is null and finding_id is null and variable_id is null)
      or (kind = 'study' and study_id is not null and study_id = id and finding_id is null and variable_id is null)
      or (kind = 'finding' and study_id is not null and finding_id is not null and finding_id = id)
      or (kind in ('variable_role', 'statistic') and study_id is not null and finding_id is not null));

create or replace function public.math_store_dataset(p_dataset jsonb)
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

create or replace function public.math_evidence_catalog()
returns jsonb language sql stable security invoker set search_path = '' as $$
  select jsonb_build_object(
    'schema_version', 1,
    'datasets', coalesce((
      select jsonb_agg(jsonb_build_object(
        'id', d.id, 'fingerprint', d.fingerprint, 'taxonomy_sha256', d.taxonomy_sha256,
        'application_run_id', d.application_run_id, 'status', d.review_status,
        'created_at', d.created_at, 'record_counts', d.metadata->'record_counts',
        'comparison_policy', d.metadata->'outcome_comparability'->>'policy_version',
        'source_ids', (select coalesce(jsonb_agg(r.source_id order by r.source_id), '[]'::jsonb)
                       from public.math_dataset_records r where r.dataset_id = d.id and r.kind = 'source'),
        'bucket_count', (select count(distinct b.bucket_id) from (
          select r.payload->'outcome_comparison'->>'bucket_id' as bucket_id
          from public.math_dataset_records r where r.dataset_id = d.id and r.kind = 'statistic'
          union all
          select c->>'outcome_bucket_id' from public.math_dataset_records r
          cross join lateral jsonb_array_elements(r.payload->'values') c
          where r.dataset_id = d.id and r.kind = 'observation'
        ) b)
      ) order by d.created_at desc, d.id) from public.math_datasets d), '[]'::jsonb),
    'taxonomies', coalesce((
      select jsonb_agg(jsonb_build_object(
        'id', t.sha256, 'taxonomy_id', t.taxonomy_id, 'version', t.version, 'status', t.status,
        'created_at', t.created_at, 'variable_count', jsonb_array_length(t.document->'variables'),
        'dataset_ids', (select coalesce(jsonb_agg(d.id order by d.id), '[]'::jsonb)
                        from public.math_datasets d where d.taxonomy_sha256 = t.sha256),
        'source_ids', (select coalesce(jsonb_agg(s.source_id order by s.source_id), '[]'::jsonb) from (
          select distinct m->>'source_id' as source_id
          from jsonb_array_elements(coalesce(t.document->'reconciliation'->'members', '[]'::jsonb)) m
          union
          select distinct a->>'source_id'
          from jsonb_array_elements(t.document->'variables') v
          cross join lateral jsonb_array_elements(v->'aliases') a
          where a->>'source_id' is not null
        ) s)
      ) order by t.created_at desc, t.sha256) from public.math_taxonomy_versions t), '[]'::jsonb),
    'cleanup_history', coalesce((
      select jsonb_agg(jsonb_build_object('operation_id', h.operation_id, 'created_at', h.created_at,
        'dataset_count', h.receipt->'dataset_count', 'taxonomy_count', h.receipt->'taxonomy_count',
        'record_count', h.receipt->'record_count') order by h.created_at desc)
      from (select * from math_evidence_admin.cleanup_receipts order by created_at desc limit 50) h
    ), '[]'::jsonb)
  );
$$;
