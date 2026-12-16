-- Resumable bounded uploads; only the final transaction creates a public dataset.
-- Apply analysis_dataset_store.sql first. No full analysis JSON RPC is needed.
create table math_evidence_admin.analysis_imports (
  dataset_id text primary key,
  header jsonb not null,
  manifest jsonb not null,
  created_at timestamptz not null default now()
);
create table math_evidence_admin.analysis_import_chunks (
  dataset_id text not null references math_evidence_admin.analysis_imports(dataset_id) on delete cascade,
  collection text not null,
  chunk_index integer not null check (chunk_index >= 0),
  sha256 text not null,
  item_count integer not null check (item_count between 1 and 500),
  payload jsonb not null check (jsonb_typeof(payload) = 'array'),
  primary key (dataset_id, collection, chunk_index)
);
create table public.math_analysis_chunks (
  dataset_id text not null references public.math_datasets(id) on delete cascade,
  collection text not null check (collection in ('cases','units','segments','covariate_profiles','design_profiles','aggregation_jobs','comparison_groups')),
  chunk_index integer not null check (chunk_index >= 0),
  sha256 text not null,
  item_count integer not null check (item_count between 1 and 500),
  payload jsonb not null check (jsonb_typeof(payload) = 'array'),
  primary key (dataset_id, collection, chunk_index)
);
alter table math_evidence_admin.analysis_imports enable row level security;
alter table math_evidence_admin.analysis_import_chunks enable row level security;
alter table public.math_analysis_chunks enable row level security;
revoke all on math_evidence_admin.analysis_imports, math_evidence_admin.analysis_import_chunks, public.math_analysis_chunks from public, anon, authenticated, service_role;
grant select, insert, delete on math_evidence_admin.analysis_imports, math_evidence_admin.analysis_import_chunks to service_role;
grant select, insert on public.math_analysis_chunks to service_role;

create function public.math_begin_analysis_dataset(p_header jsonb, p_manifest jsonb)
returns jsonb language plpgsql security invoker set search_path = '' set statement_timeout = '45s' as $$
declare
  v_id text := p_header->>'dataset_id';
  v_saved record;
  v_row record;
  v_part record;
  v_keys text[];
begin
  if jsonb_typeof(p_header) is distinct from 'object' or octet_length(p_header::text) > 2500000
     or p_header->>'schema_version' is distinct from '3' or p_header->>'kind' is distinct from 'analysis_evidence'
     or p_header->>'review_status' is distinct from 'provisional' or p_header->>'review_required' is distinct from 'true'
     or coalesce(v_id !~ '^dataset-[a-f0-9]{24}$', true)
     or coalesce((p_header->>'fingerprint') !~ '^[a-f0-9]{64}$', true)
     or v_id is distinct from 'dataset-' || left(p_header->>'fingerprint',24)
     or p_header ? 'records' or jsonb_typeof(p_header#>'{taxonomy,document}') is distinct from 'object'
     or coalesce((p_header#>>'{taxonomy,sha256}') !~ '^[a-f0-9]{64}$',true)
     or p_header#>>'{analysis,policy}' is distinct from 'analysis-preparation-v1'
     or p_header#>>'{analysis,causal_identification}' is distinct from 'not_assessed'
     or p_header#>>'{analysis,statistical_eligibility}' is distinct from 'not_assessed'
     or coalesce((p_header#>>'{analysis,input_dataset,schema_version}') not in ('1','2'),true)
     or jsonb_typeof(p_manifest) is distinct from 'object' then
    raise exception using errcode='22023', message='Invalid bounded analysis import header';
  end if;
  select array_agg(k order by k) into v_keys from jsonb_object_keys(p_manifest) k;
  if v_keys is distinct from array['aggregation_jobs','cases','comparison_groups','covariate_profiles','design_profiles','records','segments','units'] then
    raise exception using errcode='22023', message='Invalid analysis collection manifest';
  end if;
  for v_row in select key,value from jsonb_each(p_manifest) loop
    if jsonb_typeof(v_row.value) is distinct from 'array' or jsonb_array_length(v_row.value) > 256
       or (v_row.key <> 'records' and (p_header->'analysis') ? v_row.key) then
      raise exception using errcode='22023', message='Analysis collections must use bounded chunks';
    end if;
    for v_part in select value,n from jsonb_array_elements(v_row.value) with ordinality e(value,n) loop
      if (v_part.value->>'index')::integer is distinct from (v_part.n-1)::integer
         or coalesce((v_part.value->>'sha256') !~ '^[a-f0-9]{64}$',true)
         or coalesce((v_part.value->>'items')::integer not between 1 and 500,true) then
        raise exception using errcode='22023', message='Invalid analysis chunk manifest entry';
      end if;
    end loop;
  end loop;
  perform pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended('math_dataset:'||v_id,0));
  if exists(select 1 from public.math_datasets where id=v_id) then
    if not exists(select 1 from public.math_datasets where id=v_id and fingerprint=p_header->>'fingerprint') then
      raise exception using errcode='23505', message='Immutable analysis dataset conflict';
    end if;
    return jsonb_build_object('dataset_id',v_id,'reused',true);
  end if;
  insert into math_evidence_admin.analysis_imports(dataset_id,header,manifest) values(v_id,p_header,p_manifest) on conflict do nothing;
  select header,manifest into v_saved from math_evidence_admin.analysis_imports where dataset_id=v_id;
  if v_saved.header is distinct from p_header or v_saved.manifest is distinct from p_manifest then
    raise exception using errcode='23505', message='Immutable pending analysis import conflict';
  end if;
  return jsonb_build_object('dataset_id',v_id,'reused',false,'uploaded',coalesce((
    select jsonb_agg(jsonb_build_object('collection',collection,'index',chunk_index,'sha256',sha256))
    from math_evidence_admin.analysis_import_chunks where dataset_id=v_id),'[]'::jsonb));
end;
$$;

create function public.math_stage_analysis_chunk(p_dataset_id text,p_collection text,p_index integer,p_sha256 text,p_text text)
returns jsonb language plpgsql security invoker set search_path = '' set statement_timeout = '45s' as $$
declare
  v_expected jsonb;
  v_payload jsonb;
begin
  if p_text is null or octet_length(p_text) > 1048576 or p_index is null or p_index < 0
     or encode(sha256(convert_to(p_text,'UTF8')),'hex') is distinct from p_sha256 then
    raise exception using errcode='22023', message='Invalid analysis chunk size or hash';
  end if;
  perform pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended('math_dataset:'||p_dataset_id,0));
  select manifest->p_collection->p_index into v_expected from math_evidence_admin.analysis_imports where dataset_id=p_dataset_id;
  if not found and exists(select 1 from public.math_datasets where id=p_dataset_id) then
    return jsonb_build_object('dataset_id',p_dataset_id,'completed',true);
  end if;
  v_payload := p_text::jsonb;
  if v_expected is null or v_expected->>'sha256' is distinct from p_sha256
     or jsonb_typeof(v_payload) is distinct from 'array'
     or jsonb_array_length(v_payload) is distinct from (v_expected->>'items')::integer then
    raise exception using errcode='22023', message='Analysis chunk disagrees with its manifest';
  end if;
  insert into math_evidence_admin.analysis_import_chunks(dataset_id,collection,chunk_index,sha256,item_count,payload)
    values(p_dataset_id,p_collection,p_index,p_sha256,jsonb_array_length(v_payload),v_payload) on conflict do nothing;
  if not exists(select 1 from math_evidence_admin.analysis_import_chunks where dataset_id=p_dataset_id and collection=p_collection
                and chunk_index=p_index and sha256=p_sha256 and payload=v_payload) then
    raise exception using errcode='23505', message='Immutable analysis chunk conflict';
  end if;
  return jsonb_build_object('dataset_id',p_dataset_id,'collection',p_collection,'index',p_index,'verified',true);
end;
$$;

create function public.math_finish_analysis_dataset(p_dataset_id text)
returns jsonb language plpgsql security invoker set search_path = '' set statement_timeout = '45s' as $$
declare
  v_header jsonb;
  v_manifest jsonb;
  v_tax jsonb;
  v_counts jsonb;
  v_invalid boolean;
  v_row record;
  v_n bigint;
begin
  perform pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended('math_dataset:'||p_dataset_id,0));
  if exists(select 1 from public.math_datasets where id=p_dataset_id) then
    return jsonb_build_object('dataset_id',p_dataset_id,'reused',true,'record_count',(
      select count(*) from public.math_dataset_records where dataset_id=p_dataset_id));
  end if;
  select header,manifest into v_header,v_manifest from math_evidence_admin.analysis_imports where dataset_id=p_dataset_id;
  if not found then
    raise exception using errcode='22023', message='No pending analysis import';
  end if;
  if exists(select 1 from jsonb_each(v_manifest) m cross join lateral jsonb_array_elements(m.value) e
    left join math_evidence_admin.analysis_import_chunks c on c.dataset_id=p_dataset_id and c.collection=m.key
      and c.chunk_index=(e->>'index')::integer and c.sha256=e->>'sha256' and c.item_count=(e->>'items')::integer
    where c.dataset_id is null) then
    raise exception using errcode='22023', message='Analysis upload is incomplete';
  end if;
  for v_row in select * from (values ('cases','outcome_cases'),('units','units'),('segments','segments'),
    ('covariate_profiles','covariate_profiles'),('design_profiles','design_profiles'),('aggregation_jobs','aggregation_jobs'),
    ('records','original_record_count')) s(collection,summary_key) loop
    select coalesce(sum(item_count),0) into v_n from math_evidence_admin.analysis_import_chunks
      where dataset_id=p_dataset_id and collection=v_row.collection;
    if (v_header->'analysis'->'summary'->>v_row.summary_key)::bigint is distinct from v_n then
      raise exception using errcode='22023', message='Analysis summary count mismatch';
    end if;
  end loop;
  select jsonb_object_agg(kind,n) into v_counts from (
    select r->>'kind' as kind,count(*) as n from math_evidence_admin.analysis_import_chunks c
    cross join lateral jsonb_array_elements(c.payload) r where c.dataset_id=p_dataset_id and c.collection='records' group by 1) s;
  if v_counts is distinct from v_header->'record_counts' then
    raise exception using errcode='22023', message='Original evidence record counts mismatch';
  end if;
  v_tax := v_header->'taxonomy';
  if v_tax->>'taxonomy_id' is distinct from v_tax#>>'{document,taxonomy_id}'
     or v_tax->>'version' is distinct from v_tax#>>'{document,version}'
     or v_tax->>'status' is distinct from v_tax#>>'{document,status}' then
    raise exception using errcode='22023', message='Analysis taxonomy identity mismatch';
  end if;
  with records as materialized (
    select r->>'id' as id,r->>'kind' as kind,r->>'source_id' as source_id,r->>'study_id' as study_id,
           r->>'finding_id' as finding_id,r->>'variable_id' as variable_id
    from math_evidence_admin.analysis_import_chunks c cross join lateral jsonb_array_elements(c.payload) r
    where c.dataset_id=p_dataset_id and c.collection='records'
  ), cases as materialized (
    select x as c from math_evidence_admin.analysis_import_chunks c cross join lateral jsonb_array_elements(c.payload) x
    where c.dataset_id=p_dataset_id and c.collection='cases'
  ), refs as materialized (
    select collection,x->>'id' as id,x->>'source_id' as source_id from math_evidence_admin.analysis_import_chunks c
    cross join lateral jsonb_array_elements(c.payload) x where c.dataset_id=p_dataset_id
    and c.collection in ('units','segments','covariate_profiles','design_profiles')
  ), variables as materialized (select v->>'id' as id from jsonb_array_elements(v_tax#>'{document,variables}') v)
  select exists (
    select 1 from records r left join records s on s.id=r.study_id left join records f on f.id=r.finding_id
    where (r.study_id is not null and (s.id is null or s.kind<>'study' or s.source_id<>r.source_id))
      or (r.finding_id is not null and (f.id is null or f.kind<>'finding' or f.source_id<>r.source_id or f.study_id is distinct from r.study_id))
      or (r.variable_id is not null and not exists(select 1 from variables v where v.id=r.variable_id))
      or not exists(select 1 from records s where s.kind='source' and s.source_id=r.source_id)
    union all
    select 1 from cases c
    left join refs u on u.collection='units' and u.id=c.c->>'unit_id'
    left join refs s on s.collection='segments' and s.id=c.c->>'segment_id'
    left join refs p on p.collection='covariate_profiles' and p.id=c.c->>'covariate_profile_id'
    left join refs d on d.collection='design_profiles' and d.id=c.c->>'design_profile_id'
    left join records o on o.id=c.c->>'origin_record_id'
    where u.id is null or s.id is null or p.id is null or d.id is null
      or u.source_id is distinct from c.c->>'source_id' or s.source_id is distinct from c.c->>'source_id'
      or d.source_id is distinct from c.c->>'source_id' or jsonb_typeof(c.c->'derived') is distinct from 'boolean'
      or (c.c->>'derived'='false' and (o.id is null or o.source_id is distinct from c.c->>'source_id'))
  ) into v_invalid;
  if v_invalid then
    raise exception using errcode='22023', message='Analysis evidence, case or profile reference mismatch';
  end if;
  insert into public.math_taxonomy_versions(sha256,taxonomy_id,version,status,document)
    values(v_tax->>'sha256',v_tax->>'taxonomy_id',v_tax->>'version',v_tax->>'status',v_tax->'document') on conflict do nothing;
  if not exists(select 1 from public.math_taxonomy_versions where sha256=v_tax->>'sha256' and document=v_tax->'document') then
    raise exception using errcode='23505', message='Immutable taxonomy conflict';
  end if;
  insert into public.math_datasets(id,fingerprint,taxonomy_sha256,application_run_id,review_status,metadata)
    values(p_dataset_id,v_header->>'fingerprint',v_tax->>'sha256',v_header->>'application_run_id','provisional',
      jsonb_set(v_header,'{taxonomy}',v_tax-'document') || jsonb_build_object('analysis_storage',
        jsonb_build_object('version',1,'manifest',v_manifest-'records')));
  insert into public.math_dataset_records(dataset_id,id,ordinal,kind,source_id,study_id,finding_id,variable_id,payload)
    select p_dataset_id,r->>'id',(row_number() over(order by c.chunk_index,n))::integer,r->>'kind',r->>'source_id',
      r->>'study_id',r->>'finding_id',r->>'variable_id',r->'payload'
    from math_evidence_admin.analysis_import_chunks c cross join lateral jsonb_array_elements(c.payload) with ordinality e(r,n)
    where c.dataset_id=p_dataset_id and c.collection='records';
  insert into public.math_analysis_chunks(dataset_id,collection,chunk_index,sha256,item_count,payload)
    select dataset_id,collection,chunk_index,sha256,item_count,payload from math_evidence_admin.analysis_import_chunks
    where dataset_id=p_dataset_id and collection<>'records';
  delete from math_evidence_admin.analysis_imports where dataset_id=p_dataset_id;
  return jsonb_build_object('dataset_id',p_dataset_id,'reused',false,'record_count',(
    select count(*) from public.math_dataset_records where dataset_id=p_dataset_id));
end;
$$;

revoke all on function public.math_begin_analysis_dataset(jsonb,jsonb), public.math_stage_analysis_chunk(text,text,integer,text,text), public.math_finish_analysis_dataset(text) from public, anon, authenticated;
grant execute on function public.math_begin_analysis_dataset(jsonb,jsonb), public.math_stage_analysis_chunk(text,text,integer,text,text), public.math_finish_analysis_dataset(text) to service_role;
notify pgrst,'reload schema';
