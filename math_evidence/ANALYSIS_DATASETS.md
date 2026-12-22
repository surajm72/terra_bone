# Analysis datasets, comparison segments and classroom summaries

Implementation checkpoint: December 16, 2026.

The v8 analysis recipe builds a versioned analysis view from a completed v4/v6
application run. It preserves the original evidence and taxonomy, adds outcome
cases, comparison segments, covariate coverage and study-design roles, and can
execute explicitly reviewed student-to-classroom summaries. It makes no model
calls and computes no causal effects.

The next stage, [evidence assessment](EVIDENCE_ASSESSMENT.md), reads this
completed analysis to calculate descriptive comparisons and index evidence by X/Y.
The [v10 metric guide](EVIDENCE_SYNTHESIS.md) explains how those estimates
use assignment roles, candidate instruments, coverage profiles and study
identifiers. Keep independent sample IDs, each outcome denominator and
cluster information when preparing additional inputs.

## Run the existing pilot

From the repository root:

```sh
.venv/bin/python math_evidence/analysis_dataset.py math_evidence/run_specs/three_source_analysis.json
.venv/bin/python math_evidence/analysis_dataset.py math_evidence/run_specs/three_source_analysis.json --store
.venv/bin/python math_evidence/manage.py list datasets
```

The input is `dataset-1154b24b7e41edd435d16582`, with the enriched concept seed
and the original P005/P007 paper evidence and Florida D002 school rows. The
recipe pins application run `application-5033057d39d7faed9d53bd66` by its full
fingerprint. Changing a recipe or processing code creates a different run;
unchanged inputs reuse the completed outputs. The run freezes its input dataset,
upstream receipts, recipe, source identities and processing code.

The current output is `dataset-3d5a0c33aade20803b682e15`, analysis run
`analysis-702999214b1ec3e0beba97dc`. The small
[verification receipt](examples/analysis/three_source_verification.json) records
the local checks and complete Supabase readback. Generated paths are in
`runs/three_source_analysis_result.json` and storage confirmation is in
`runs/three_source_analysis_storage.json`.

| Source | Outcome cases | Meaning |
| --- | ---: | --- |
| D002 | 13,419 | Seven outcome fields for each of 1,917 school rows, including suppressed values. |
| P005 | 47 | Reported student outcome arm summaries, pooled arm summaries and effects. |
| P007 | 50 | Reported student outcome arm summaries and effects. |
| Total | 13,516 | Outcome representations, not independent participants or experiments. |

There are 56 segments: 45 candidate segments and 11 with unresolved outcome
definitions. There are 25 covariate coverage profiles and 31 design profiles.
All 2,209 original evidence records are retained exactly. The 60 supporting
paper statistics remain linked without becoming outcome cases. The real pilot
has no individual student/classroom membership data, so its aggregation list is
empty. The [synthetic rollup check](examples/analysis/synthetic_classroom_verification.json)
tests that path separately.

## Dataset structure and query

Dataset schema 3 has kind `analysis_evidence`. It embeds the original schema-1/2
dataset's records and taxonomy, adding an `analysis` object. The existing
`application_run_id` field identifies this analysis producer; the original
dataset's identity and application producer are in `analysis.input_dataset`.

| Analysis member | Contents |
| --- | --- |
| `cases` | One original outcome cell/statistic or explicitly derived outcome, with source, study, unit, segment, coverage/design profile references and value status. |
| `units` | Original observation or reported-summary identity, available feature values, membership status and parent records. |
| `segments` | Outcome dimensions, member case IDs, coverage strata and review issues. |
| `covariate_profiles` | Available features, explicit adjustment declarations, required covariate coverage/timing and latent hypotheses. |
| `design_profiles` | Reported design, assignment unit, finding-specific roles and candidate instrument assumptions. |
| `aggregation_jobs` | Reviewed grouping recipe, derived case references and independence/dependence notes. |
| `comparison_groups` | Reviewed candidate outcome families with measurement differences; no automatic pooling. |

Segment identity includes source/study, outcome definition, observation grain,
record unit, value form, scale/unit, time point, instrument/scoring and adjustment
status. Sample size and treatment-arm labels do not define a segment. Student
values, classroom means, school percentages and reported effects remain separate.
Unknown measurement context remains visible even when other dimensions match.
Sharing a segment is a descriptive grouping, not approval for statistical use.

Each run registers eight outputs: the dataset, cases, units, comparison segments,
coverage profiles, design profiles, aggregation lineage and a JSON/Markdown review
report. The dataset stores the complete view; the other files support inspection
without opening the entire dataset.

Supabase stores the original records in `math_dataset_records`, a small analysis
header in `math_datasets.metadata`, and the large analysis collections in
`math_analysis_chunks`. The Python client reconstructs the same complete local
dataset on readback. Each case references its measurement dimensions through its
segment; those dimensions are stored once per segment. For example:

```sql
select s->>'id' as segment_id, s->>'source_id' as source_id,
       s#>>'{dimensions,record_unit}' as record_unit,
       s#>>'{dimensions,value_form}' as value_form,
       s#>>'{dimensions,reported_unit}' as unit,
       s->>'case_count' as cases, s->>'reported_count' as reported,
       s->>'status' as status
from public.math_analysis_chunks a
cross join lateral jsonb_array_elements(a.payload) s
where a.dataset_id = 'dataset-3d5a0c33aade20803b682e15'
  and a.collection = 'segments';
```

Cases link to coverage and design profiles by their IDs. To inspect available
controls for one case, join `analysis.cases[].covariate_profile_id` to
`analysis.covariate_profiles[].id`; inspect `features`, `required_covariates`,
`reported_adjustment` and `declared_adjustment_variables`. The Python helper
`analysis_model.compare_coverage(left, right)` reports shared and source-specific
available variables and matching declared adjustments. Matching declarations do
not establish a complete adjustment set or sufficient causal controls.

## Coverage, missingness and latent variables

The recipe's `covariates` list declares named requirements with canonical
`variable_ids` and `required_timing` (`pre_exposure` or `any`). It does not select
a statistically justified adjustment set. Native tabular values retain their
reported/missing/suppressed status; source timing starts unknown. Paper covariate
relations can indicate a measured variable without providing individual values.
Neither presence in a table nor a finding relation means it was used for adjustment.

Reviewed `annotations.covariates` can specify `measured`, `not_collected`,
`not_reported` or `unknown`, timing and whether it was used for adjustment.
Annotations include an identified reviewer, rationale and original-record
evidence references, scoped to a source and optionally a study, finding or exact
record. Record scope supports different controls for adjusted and unadjusted
estimates. Contradictory measurement/adjustment declarations are rejected.
These annotations are auditable manual judgments; the builder does not verify
their interpretation of the cited source text.

`latent_variables` are separate `latent.*` hypotheses with a label and rationale.
Their values remain null and their status is `hypothesized_unmeasured`. Missing
observed measurements do not become latent constructs. There is no imputation.

## Assigned intervention, received exposure and an instrument

An intervention is the treatment whose effect the question concerns. Keep the
assignment/offer distinct from the dose actually received. Randomized assignment
can support an assignment-effect analysis under the study's design assumptions;
received exposure can still reflect attendance, motivation or noncompliance.
Changing exposure alone does not establish that it caused a change in the outcome.

An instrumental variable is a separate source of treatment variation used to
identify an effect on the outcome. A randomized tutoring offer could be the
intervention for an assignment-effect question and a candidate instrument for
actual tutoring received. Its relevance, independence and exclusion restriction
need justification. Additional assumptions depend on the intended estimate;
for example, the standard complier-effect interpretation also uses monotonicity.
Randomizing a package does not separately identify effects of its components.
See [Angrist, Imbens and Rubin's identification paper](https://dash.harvard.edu/entities/publication/73120378-82c1-6bd4-e053-0100007fdf3b).

Existing finding roles are preserved. Reviewed role annotations add
`assigned_intervention`, `received_exposure`, `measured_predictor`,
`adjustment_covariate`, `mediator`, `hypothesized_contributor` or
`candidate_instrument`. Roles belong to the study/finding/question, rather than
becoming universal properties of a taxonomy variable. Multiple roles can coexist.
Each candidate instrument names a distinct target treatment variable and records
relevance, independence and exclusion as `unassessed`, `assumed`, `supported` or
`contradicted`, each with rationale. The builder always leaves validity
`not_certified` and causal identification `not_assessed`.

## Explicit student-to-classroom jobs

The recipe's `aggregations` list accepts jobs with these fields:

| Field | Required meaning |
| --- | --- |
| `id`, `source_id` | Unique job and its tabular source. |
| `subject_field` | Profile field ID identifying a student. |
| `group_fields` | Profile field IDs jointly identifying the classroom, including school/occasion where needed. |
| `outcome_field` | Profile field ID of a declared performance/engagement measure. |
| `method`, `success_values` | `mean` with an empty success list, or `proportion` with explicit canonical success values. |
| `time_point` | Reviewed measurement occasion; cannot replace a known source occasion. |
| `covariates` | Field ID, `mean`/`constant` rollup, `context`/`baseline_covariate` role and `pre_exposure`/`unknown` timing. |
| `reviewer`, `rationale`, `evidence_refs` | Identified reviewer, grouping/occasion justification and same-source original-record references. |

Use IDs from the input source's `payload.tabular_application.fields` catalog,
not display labels. Only `student` source rows are eligible. Events, paper
summaries and school aggregates are rejected. Every row needs subject/group
identifiers; duplicate students in a group are rejected until repeated records
are resolved. Include the school in group identity to avoid merging classes with
the same label. Subjects appearing across groups are counted in the job receipt;
independence is never assumed.

Means require numeric measurements, not ordinal/category codes. Proportions are
fractions on 0–1 with an explicit numerator and denominator; boolean success
values must be booleans. Missing/suppressed/invalid values are excluded from the
outcome denominator and logged; zero remains observed. All-missing groups remain
present. Each derived case retains all parent IDs, included IDs and exclusion
statuses, eligible/observed N, a descriptive sample SD where meaningful and a
separate derived-measure identity. No standard error is invented.

Covariate rollups use students with an observed outcome and retain each
covariate's own observed N, eligible N and exclusion counts. A `constant`
covariate must actually be constant. Classroom baseline means can use different
students from other jobs, so coverage and membership must be reviewed before
comparing change scores or fitting models. Student and derived classroom views
coexist and are dependent; do not stack them as independent observations.
Cluster assignment and repeated/shared participants require an appropriate later
analysis; see [Cochrane's unit-of-analysis guidance](https://www.cochrane.org/authors/handbooks-and-manuals/handbook/current/chapter-23).

## Persistence and verification

Apply `analysis_dataset_store.sql` and then `analysis_dataset_chunks.sql` after
the mixed-dataset storage migrations on another database. Hosted migration
`math_evidence_analysis_chunk_storage_v1` installs bounded analysis uploads and
the analysis-aware catalog. The original import RPC retains schema-1/2 support;
schema 3 uses begin/stage/finish RPCs. Older full-metadata analysis versions remain
readable. All functions use service-only invoker permissions and a bounded
45-second timeout. The new public chunk table and two private staging tables have
RLS enabled; no anonymous/authenticated client access is granted.

Uploads use at most 500 items and 768 KiB of canonical JSON per chunk, with an
immutable SHA-256 manifest. Header uploads are bounded separately. Begin/stage
calls are idempotent and retain verified private chunks after interruption.
Finish checks completeness, counts and references, then atomically publishes the
dataset, records and analysis chunks. Until finish commits, the partial version
is absent from the public dataset inventory. Rerun the same `--store` command to
resume. Successful finish removes its private staging rows. The existing cleanup
deletes public chunks by cascade and backup/restore uses the complete hydrated
dataset, without requiring the input dataset to remain stored.

Local validation reconstructs the exact input dataset, verifies it and
deterministically rebuilds the analysis metadata. Rehashing edited cases,
coverage or lineage does not bypass this check. Supabase imports check counts
and references, retain immutable-content conflicts and verify a complete readback
through the Python client. The management CLI lists analysis summaries and
tracks the parent application dependency for cleanup.

This is a bounded pilot storage format: collections live in JSONB chunks and the
client retains a 32 MiB total dataset cap. Larger collections will need an
explicit partitioning and query design. There is no
automatic cross-source pooling, choice of controls, independence certification,
statistical estimator or fitted causal graph in this stage.

```sh
cd math_evidence
../.venv/bin/python -m unittest test_analysis -v
```
