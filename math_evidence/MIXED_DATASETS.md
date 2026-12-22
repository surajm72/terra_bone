# Three-source mixed evidence pilot

Implementation checkpoint: December 7, 2026.

December 21, 2026 — The [metric report](examples/synthesis/three_source_report.md)
follows this pilot through v8 analysis, v9 assessment and [v10 synthesis](EVIDENCE_SYNTHESIS.md).
The 28 paper differences and two school associations are calculated summaries.
The two school results use the same 1,723 schools. Counting them twice would
overstate the amount of independent evidence.

December 16: the concept-enriched application version is
`dataset-1154b24b7e41edd435d16582`. Its [analysis view](ANALYSIS_DATASETS.md),
`dataset-3d5a0c33aade20803b682e15`, adds comparison segments, coverage/design
profiles and aggregation infrastructure while retaining the same 2,209 records.
The original rebuild identities below remain historical checkpoints.

Requested sequence: archive/remove all existing generated experiment versions,
discover candidates from P005/P007 and D002, run context-based taxonomy
reconciliation, and build/store one dataset against the resulting shared version.
Raw sources, model caches, configuration and recoverable cleanup backups remain.

Run specification v6 now combines
completed paper (v3) and tabular (v2) discoveries. Dataset schema 2 retains paper
studies/findings/statistics and adds one observation record per eligible source
row. Each row stores original values, canonical values/status, field/variable
links and its exact table/row locator. Source-level field catalogs hold definitions,
roles, units, mappings and provisional outcome bucket descriptors once.

The first real tabular source is Florida Spring 2025 B.E.S.T. Algebra I school
results. State totals and non-school rows stay excluded, suppression codes stay
distinct from zero, and school/district codes retain leading zeros. The workbook
title supplies a checked measurement occasion. A number-of-students column is
retained as reported context, without inventing participant rows or outcome N.

Paper arm summaries and school observations retain different record kinds,
outcome grains and source/study partitions. A shared container does not pool
their observations or certify statistical compatibility. Reconciliation may
retain all definitions when equivalence is unproven.

## Completed rebuild

The reset archived 20 local runs, five generated pointer receipts, three stored
datasets and two stored taxonomy versions. Active local and hosted catalogs were
verified empty before discovery. Recovery operation:
`cleanup-6de2d554245e8d3ae4806e2b4ab59df398af21ec3ae76bb79c317a68c5c21a3a`.
See [management](MANAGEMENT.md) to inspect or restore backups.

| Source | Content | Definitions |
| --- | --- | ---: |
| P005 | Online versus face-to-face Algebra I credit recovery | 19 |
| P007 | Correct/incorrect worked examples, two experiments | 19 |
| D002 | Florida Spring 2025 school-level Algebra I results | 12 |

Discovery re-read the verified sources and reused six cached OpenAI responses,
including extraction/citation repairs. Grounding and contract validation ran
again. This was not a new independent model extraction.

The shared candidate is `reconciled-6f54fbb9c0b94975`: **50 variables, 19
proposed comparisons, zero proven merges**. Required identity context remains
incomplete. Similar labels or shared outcome families do not establish equivalence.
The editable review queue is `runs/three_source_merge_review.json`; this build
used the explicit `allow_provisional` policy.

The final dataset is `dataset-ebcb49c9d153df81fa63ace3`, from
`application-311344be8a4c7f08530b8e17`. It is stored in Supabase and its
complete paginated readback matched the local artifact exactly.

| Record kind | Count |
| --- | ---: |
| source | 3 |
| study | 3 |
| finding | 32 |
| variable_role | 97 |
| statistic | 157 |
| observation | 1,917 |
| Total | 2,209 |

All 157 paper statistics match accepted evidence. All 23,004 school cells match
their source rows: 21,646 reported and 1,358 suppressed. There are 45 provisional
outcome buckets: 38 paper result buckets and seven school measurements.
School IDs retain leading zeros. Student counts remain reported context,
without replacing paper outcome sample sizes.

The hosted catalog contains one dataset and one shared taxonomy version. Local
storage also retains source-discovery candidates and reconciliation artifacts.
Earlier verification examples describe archived experiments. The
[verification receipt](examples/application/three_source_verification.json)
records the checks and output identities.

## Run and inspect

From the repository root:

```sh
.venv/bin/python math_evidence/discover.py math_evidence/run_specs/three_source_florida.json
.venv/bin/python math_evidence/papers.py math_evidence/run_specs/three_source_papers.json
.venv/bin/python math_evidence/merge_taxonomies.py math_evidence/run_specs/three_source_merge.json
.venv/bin/python math_evidence/apply_taxonomy.py math_evidence/run_specs/three_source_application.json --store
.venv/bin/python math_evidence/manage.py list
```

Recipes pin upstream fingerprints and the taxonomy hash. Unchanged inputs
reuse completed runs; code, review or source changes require repinning downstream
recipes. Application makes no model calls. The default merge and paper application
recipes were also repinned so they no longer reference deleted active directories.

Each tabular source record contains a `payload.tabular_application.fields`
catalog with profiles, original/canonical variable IDs, analysis roles, units,
missingness conventions and outcome descriptors. Each `observation` has its
physical row locator and a `values` array with raw/canonical values, category
IDs, status and outcome-bucket references. Paper findings retain X/Y roles and
group statistics in their original record types. Identifiers and context fields
are not asserted to be causal predictors.

```sql
select r.id, r.payload->'locator' as locator, c->>'field_id' as field_id,
       c->>'variable_id' as variable_id, c->>'value' as value, c->>'status' as status
from public.math_dataset_records r
cross join lateral jsonb_array_elements(r.payload->'values') c
where r.dataset_id = 'dataset-ebcb49c9d153df81fa63ace3' and r.kind = 'observation'
order by r.ordinal
limit 24;
```

## Storage and validation

Existing stores upgrade with [mixed_dataset_store.sql](mixed_dataset_store.sql).
The deployed [performance follow-up](mixed_dataset_store_performance.sql)
materializes source fields, cells and canonical IDs during reference checks.
The first import timed out and rolled back completely; the optimized import
succeeded under the existing eight-second API timeout. The superseded local
build was recoverably archived. The shared dataset is about 6.8 MB in canonical JSON.

Imports remain atomic, immutable and service-only. Legacy schema-1 paper datasets
and schema-2 mixed datasets are both supported. Catalog bucket counts include
tabular cells. Full readback, idempotent import and SQL rejection of an invalid
tabular variable reference were verified. A large invalid REST payload also hit
the API timeout; its reference rejection was checked directly through SQL.

The full suite has 143 passing tests, covering source/sampling drift, aliases,
suppression versus zero, row grain and identity, X/Y roles and legacy reads.
Next: manually review taxonomy matches and define compatible source-specific
analysis views. Statistical estimators and the causal/evidence graph remain
later stages.
