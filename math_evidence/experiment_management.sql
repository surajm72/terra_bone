-- Hosted migration: math_evidence_experiment_management_v1.
-- Intentionally privileged deletion lives in an unexposed schema, behind exact
-- preview preconditions and service-only execute grants. Import grants stay unchanged.
create schema math_evidence_admin;
revoke all on schema math_evidence_admin from public, anon, authenticated, service_role;
grant usage on schema math_evidence_admin to service_role;

create table math_evidence_admin.cleanup_receipts (
  operation_id text primary key check (operation_id ~ '^cleanup-[a-f0-9]{64}$'),
  request jsonb not null,
  receipt jsonb not null,
  created_at timestamptz not null default now()
);
alter table math_evidence_admin.cleanup_receipts enable row level security;
revoke all on math_evidence_admin.cleanup_receipts from public, anon, authenticated, service_role;
grant select on math_evidence_admin.cleanup_receipts to service_role;

create function public.math_evidence_catalog()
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

create function math_evidence_admin.cleanup(
  p_dataset_ids text[], p_taxonomy_sha256 text[], p_expected jsonb,
  p_operation_id text, p_execute boolean
)
returns jsonb language plpgsql security definer set search_path = '' set timezone = 'UTC' as $$
declare
  v_preview jsonb;
  v_request jsonb;
  v_previous record;
  v_receipt jsonb;
  v_records bigint;
begin
  if p_dataset_ids is null or p_taxonomy_sha256 is null or p_execute is null
     or cardinality(p_dataset_ids) + cardinality(p_taxonomy_sha256) < 1
     or cardinality(p_dataset_ids) > 500 or cardinality(p_taxonomy_sha256) > 500
     or exists (select 1 from unnest(p_dataset_ids) id where id is null or id !~ '^dataset-[a-f0-9]{24}$')
     or exists (select 1 from unnest(p_taxonomy_sha256) sha where sha is null or sha !~ '^[a-f0-9]{64}$')
     or cardinality(p_dataset_ids) <> (select count(distinct id) from unnest(p_dataset_ids) id)
     or cardinality(p_taxonomy_sha256) <> (select count(distinct sha) from unnest(p_taxonomy_sha256) sha) then
    raise exception using errcode = '22023', message = 'Select unique bounded generated dataset or taxonomy identifiers';
  end if;
  select coalesce(array_agg(id order by id), '{}'::text[]) into p_dataset_ids from unnest(p_dataset_ids) id;
  select coalesce(array_agg(sha order by sha), '{}'::text[]) into p_taxonomy_sha256 from unnest(p_taxonomy_sha256) sha;
  v_request := jsonb_build_object('dataset_ids', p_dataset_ids, 'taxonomy_sha256', p_taxonomy_sha256, 'expected', p_expected);
  if p_execute then
    if p_expected is null or p_operation_id is null or p_operation_id !~ '^cleanup-[a-f0-9]{64}$' then
      raise exception using errcode = '22023', message = 'Execution requires the reviewed preview and operation identity';
    end if;
    perform pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended('math_evidence_cleanup', 0));
    select request, receipt into v_previous from math_evidence_admin.cleanup_receipts where operation_id = p_operation_id;
    if found then
      if v_previous.request is distinct from v_request then
        raise exception using errcode = '23505', message = 'Cleanup operation identity conflict';
      end if;
      return v_previous.receipt || jsonb_build_object('reused', true);
    end if;
    -- Match import's taxonomy -> dataset -> record write order. Reads remain available.
    lock table public.math_taxonomy_versions in share row exclusive mode;
    lock table public.math_datasets in share row exclusive mode;
    lock table public.math_dataset_records in share row exclusive mode;
  end if;
  select jsonb_build_object(
    'schema_version', 1,
    'datasets', coalesce((
      select jsonb_agg(jsonb_build_object('id', d.id, 'fingerprint', d.fingerprint,
        'taxonomy_sha256', d.taxonomy_sha256, 'created_at', d.created_at,
        'record_count', (select count(*) from public.math_dataset_records r where r.dataset_id = d.id))
        order by d.id) from public.math_datasets d where d.id = any(p_dataset_ids)), '[]'::jsonb),
    'taxonomies', coalesce((
      select jsonb_agg(jsonb_build_object('id', t.sha256, 'taxonomy_id', t.taxonomy_id, 'version', t.version,
        'created_at', t.created_at, 'dataset_ids', (select coalesce(jsonb_agg(d.id order by d.id), '[]'::jsonb)
          from public.math_datasets d where d.taxonomy_sha256 = t.sha256))
        order by t.sha256) from public.math_taxonomy_versions t where t.sha256 = any(p_taxonomy_sha256)), '[]'::jsonb),
    'missing_datasets', (select coalesce(jsonb_agg(x.id order by x.id), '[]'::jsonb) from unnest(p_dataset_ids) x(id)
                         where not exists (select 1 from public.math_datasets d where d.id = x.id)),
    'missing_taxonomies', (select coalesce(jsonb_agg(x.sha order by x.sha), '[]'::jsonb) from unnest(p_taxonomy_sha256) x(sha)
                           where not exists (select 1 from public.math_taxonomy_versions t where t.sha256 = x.sha)),
    'blockers', (select coalesce(jsonb_agg(jsonb_build_object('taxonomy_sha256', d.taxonomy_sha256, 'dataset_id', d.id)
                 order by d.taxonomy_sha256, d.id), '[]'::jsonb)
                from public.math_datasets d where d.taxonomy_sha256 = any(p_taxonomy_sha256) and not d.id = any(p_dataset_ids))
  ) into v_preview;
  if not p_execute then return v_preview; end if;
  if v_preview is distinct from p_expected then
    raise exception using errcode = '40001', message = 'Cleanup preview is stale; create a new plan';
  end if;
  if jsonb_array_length(v_preview->'missing_datasets') > 0 or jsonb_array_length(v_preview->'missing_taxonomies') > 0
     or jsonb_array_length(v_preview->'blockers') > 0 then
    raise exception using errcode = '23503', message = 'Cleanup has missing targets or retained taxonomy references';
  end if;
  delete from public.math_dataset_records where dataset_id = any(p_dataset_ids);
  get diagnostics v_records = row_count;
  delete from public.math_datasets where id = any(p_dataset_ids);
  delete from public.math_taxonomy_versions where sha256 = any(p_taxonomy_sha256);
  v_receipt := jsonb_build_object('schema_version', 1, 'operation_id', p_operation_id, 'executed', true, 'reused', false,
    'dataset_count', cardinality(p_dataset_ids), 'taxonomy_count', cardinality(p_taxonomy_sha256), 'record_count', v_records,
    'dataset_ids', p_dataset_ids, 'taxonomy_sha256', p_taxonomy_sha256);
  insert into math_evidence_admin.cleanup_receipts(operation_id, request, receipt) values (p_operation_id, v_request, v_receipt);
  return v_receipt;
end;
$$;

create function public.math_cleanup_evidence(
  p_dataset_ids text[] default '{}', p_taxonomy_sha256 text[] default '{}',
  p_expected jsonb default null, p_operation_id text default null, p_execute boolean default false
)
returns jsonb language sql security invoker set search_path = '' as $$
  select math_evidence_admin.cleanup(p_dataset_ids, p_taxonomy_sha256, p_expected, p_operation_id, p_execute);
$$;

create function public.math_restore_taxonomy(p_taxonomy jsonb)
returns jsonb language plpgsql security invoker set search_path = '' as $$
begin
  if jsonb_typeof(p_taxonomy) is distinct from 'object'
     or coalesce((p_taxonomy->>'sha256') !~ '^[a-f0-9]{64}$', true)
     or coalesce(p_taxonomy->>'status' not in ('candidate', 'finalized'), true)
     or jsonb_typeof(p_taxonomy->'document') is distinct from 'object'
     or p_taxonomy->>'taxonomy_id' is distinct from p_taxonomy->'document'->>'taxonomy_id'
     or p_taxonomy->>'version' is distinct from p_taxonomy->'document'->>'version'
     or p_taxonomy->>'status' is distinct from p_taxonomy->'document'->>'status'
     or jsonb_typeof(p_taxonomy->'document'->'variables') is distinct from 'array' then
    raise exception using errcode = '22023', message = 'Invalid taxonomy restore document';
  end if;
  insert into public.math_taxonomy_versions(sha256, taxonomy_id, version, status, document)
    values (p_taxonomy->>'sha256', p_taxonomy->>'taxonomy_id', p_taxonomy->>'version', p_taxonomy->>'status', p_taxonomy->'document')
    on conflict (sha256) do nothing;
  if not exists (select 1 from public.math_taxonomy_versions t where t.sha256 = p_taxonomy->>'sha256'
    and t.taxonomy_id = p_taxonomy->>'taxonomy_id' and t.version = p_taxonomy->>'version'
    and t.status = p_taxonomy->>'status' and t.document = p_taxonomy->'document') then
    raise exception using errcode = '23505', message = 'Immutable taxonomy restore conflict';
  end if;
  return jsonb_build_object('sha256', p_taxonomy->>'sha256', 'restored', true);
end;
$$;

revoke all on function math_evidence_admin.cleanup(text[], text[], jsonb, text, boolean) from public, anon, authenticated, service_role;
revoke all on function public.math_evidence_catalog() from public, anon, authenticated, service_role;
revoke all on function public.math_cleanup_evidence(text[], text[], jsonb, text, boolean) from public, anon, authenticated, service_role;
revoke all on function public.math_restore_taxonomy(jsonb) from public, anon, authenticated, service_role;
grant execute on function math_evidence_admin.cleanup(text[], text[], jsonb, text, boolean) to service_role;
grant execute on function public.math_evidence_catalog() to service_role;
grant execute on function public.math_cleanup_evidence(text[], text[], jsonb, text, boolean) to service_role;
grant execute on function public.math_restore_taxonomy(jsonb) to service_role;
