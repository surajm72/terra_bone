# Outcome comparability and analysis scope

Planning checkpoint: December 7, 2026.

December 21, 2026 — [Assessment](EVIDENCE_ASSESSMENT.md) matches compatible
arms within a finding. [Synthesis](EVIDENCE_SYNTHESIS.md) separates designs,
assignment questions, descriptive results, ordered alternatives, outcome
definitions, observation levels, timing and adjustment. It measures setting
distance only within an exact comparison. Each of the pilot's 30 comparisons
has a single sample. A missing distance means that diversity remains unknown.

December 16 update: [analysis preparation](ANALYSIS_DATASETS.md) now preserves the
original measurements in an analysis dataset with 13,516 outcome cases, 56
source/study segments, covariate strata and design roles. Eleven segments retain
unresolved outcome definitions. Explicit student-to-classroom jobs are supported
and tested separately with synthetic student rows; the real pilot remains school
results and paper summaries. Environment compatibility and statistical/causal
eligibility remain unassessed.

The [current three-source dataset](MIXED_DATASETS.md),
`dataset-ebcb49c9d153df81fa63ace3`, has 45 provisional buckets: 38 paper
result buckets and seven Florida school fields. Their source and record grains
remain separate. The earlier pilot described below was archived during reset.

Discovery should describe outcome measurements explicitly. Dataset construction
should retain those descriptions and assign provisional comparison buckets.
The bucket describes a candidate grouping, not a statistical eligibility decision.
Taxonomy equivalence defines shared meanings; pooling observations or estimates
is a separate dataset/analysis decision.

## First implementation

Implemented in outcome_comparability.py and the discovery/application adapters.

- Enumerate reported observation level and grain during dataset/paper discovery.
  Preserve the raw label, and leave unfamiliar levels unresolved.
- Distinguish individual outcomes, classroom/school aggregates, paper arm
  summaries, reported effects and supporting statistics.
- Attach outcome definition, instrument/scoring when structured, reported unit,
  time point, value form and adjustment status to each reported statistic.
- Give outcome estimates a deterministic provisional bucket within their source
  and study. Keep sample sizes outside bucket identity. Missing measurement
  context remains visible; missing units/grain/types can prevent assignment.
- Preserve study sample size separately from outcome/group sample size. Never
  infer a school/classroom level from the number of participants, or substitute
  randomized study N for an analyzed outcome's N.
- Retain source/study links and existing covariate relationships. Cross-source
  pooling, environmental compatibility and control-set compatibility stay
  explicitly not assessed.
- Report bucket membership and unresolved context alongside the existing
  application inventory. Older immutable datasets remain readable.

## Current dataset and usage

The comparison-aware pilot is dataset-dd1657996e11e2641333818e, application run
application-a09c7457a652afe4be961166. It pins the shared 69-variable taxonomy
reconciled-0fa30eedc6cd793c and retains the original two-paper evidence: 2 sources,
3 studies, 32 findings, 97 variable-role links and 157 statistics (291 records).
It has been stored in Supabase and completely read back with exact verification.
Earlier datasets remain separate immutable versions.

```sh
.venv/bin/python math_evidence/apply_taxonomy.py math_evidence/run_specs/paper_application_comparability.json
.venv/bin/python math_evidence/apply_taxonomy.py math_evidence/run_specs/paper_application_comparability.json --store
```

The first command builds/reuses local artifacts; the second imports/reuses the
version and verifies a readback. Neither calls a model. The exact receipt is
runs/paper_dataset_comparability_result.json; the small tracked verification is
[outcome_comparability_verification.json](examples/application/outcome_comparability_verification.json).

| Statistic grouping status | Statistics | Buckets |
| --- | ---: | ---: |
| Provisional outcome estimates | 78 | 38 |
| Unresolved outcome estimates | 19 | 0 |
| Supporting statistics | 60 | 0 |

The 38 buckets are analysis metadata, not 38 taxonomy variables or independent
experiments. Instrument/scoring fields remain unknown where discovery supplied
only prose. Unresolved structures, units, mappings or observation levels can
prevent bucket assignment. Supporting statistics, including p-values, standard
deviations and sample sizes, remain linked to their outcomes without becoming
outcome-value buckets. Reported component labels keep distinct grade percentages
and effect definitions apart pending semantic review.

All current paper outcomes describe students; their reported arm summaries
remain arm summaries. A study N of 1,224 never reclassifies its records as a school.
No outcome/group N is filled from the randomized or analyzed study sample size.
Only a uniquely reported, compatible group-specific sample-size statistic can
populate it. Duplicate/ambiguous counts remain unresolved. No cluster counts
are inferred from a passage or from enrollment.

Each new finding retains an outcome_profile and outcome_measurement. Each
statistic adds outcome_comparison containing:

- Policy version, source/study scope, provisional bucket ID and assignment status.
- Dimensions: canonical outcome, source definition, observation level/grain,
  record unit, reported form/unit, time point, instrument/scoring, adjustment and
  reported outcome component where needed.
- Separate study N and outcome/group N metadata, preserving sample-size meaning.
- Explicit review issues, with statistical eligibility and cross-source pooling
  still not assessed.

Bucket IDs exclude numerical outcome values, group labels and sample counts.
Intervention/comparator groups remain separate linked records inside a candidate
bucket. Source/study scope is included; environmental and control-set similarity
never causes automatic pooling. The report inventories memberships and gaps.
Membership does not establish independence, remove narrative/table duplicates
or approve a statistical analysis.

Metadata is queryable in the existing JSONB payloads; no new tables or client
grants were needed. See [Supabase's JSON query documentation](https://supabase.com/docs/guides/database/json).
For example:

```sql
select
  source_id,
  study_id,
  payload->'outcome_comparison'->>'bucket_id' as bucket_id,
  payload->'outcome_comparison'->'dimensions'->>'record_unit' as record_unit,
  count(*) as statistics
from public.math_dataset_records
where dataset_id = 'dataset-dd1657996e11e2641333818e'
  and kind = 'statistic'
  and payload->'outcome_comparison'->>'bucket_id' is not null
group by 1, 2, 3, 4;
```

134 tests pass, including 12 outcome-comparability tests. They cover
student/classroom/school separation, unchanged buckets as N varies, instrument,
unit, time and representation differences, supporting statistics, scoped sample
counts, source/study isolation, semantic tamper rejection, discovery snapshots
and older datasets. The live pilot preserved all 157 statistic payloads (apart
from added metadata) and all 97 variable-role records exactly. Database checks
confirmed 38 buckets and zero buckets crossing a source/study boundary.

## Deferred dataset and metrics decisions

Two sources can use equivalent X and Y definitions while describing different
populations, places, periods, instructional settings, interventions or assignment
mechanisms. A shared taxonomy variable or outcome bucket does not authorize
pooling their records, assume a common causal effect, or imply that the same
adjustment variables are available or sufficient.

Before cross-source synthesis, each versioned dataset/analysis must decide:

1. The research question, target population and effect/association being estimated.
2. Whether the Y measurements, time points, denominators, levels and reported
   effect definitions are compatible for that question.
3. Which covariates were measured and used in each source; whether adjusted and
   unadjusted results target comparable quantities; and what important controls
   are missing. Availability of a variable does not justify adjusting for it.
4. How to retain source/study environment, clustering, repeated outcomes,
   shared participants and overlapping datasets without treating them as
   independent replications.
5. Whether to keep source-specific metrics, stratify, aggregate with an explicit
   transformation, partially pool, meta-analyze compatible estimates, or build
   a justified pooled observation dataset.
6. How to record per-source metrics, heterogeneity, uncertainty, missingness,
   exclusions and sensitivity analyses alongside any combined metric.

For now, keep source/study partitions and all reported control-variable links.
The dataset adapter and final metrics stage will own these decisions. The
taxonomy layer retains the definitions and measurement boundaries needed to
support them; it does not settle environmental comparability.

The [pipeline roadmap](plans/PIPELINE.md) records this sequencing. Statistical
methods must account for data structure and dependence; see
[Cochrane's unit-of-analysis guidance](https://www.cochrane.org/authors/handbooks-and-manuals/handbook/current/chapter-23).
