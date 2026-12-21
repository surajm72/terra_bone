# Evidence assessment

[Read the pilot report](examples/assessment/three_source_report.md) · [Inspect the recipe](run_specs/three_source_assessment.json)

This local **v9** stage reads a completed [analysis dataset](ANALYSIS_DATASETS.md).
It answers “what evidence do we have for X → Y?” without treating every mention
of X as a test of X. A variable can be an assignment in one study, a component
in another and a control in a third. Direction belongs to a specific contrast,
outcome and occasion. No causal arrow is certified or updated.

## Run and query

From the repository root, with the original v8 run and raw files available:

```sh
.venv/bin/python math_evidence/assess.py run math_evidence/run_specs/three_source_assessment.json
```

Use the returned `run_dir` in the following commands. Example for this checkpoint:

```sh
assessment_dir=math_evidence/runs/assessment-44f3aa3ac42603d056322d69
.venv/bin/python math_evidence/assess.py list "$assessment_dir"
.venv/bin/python math_evidence/assess.py pair "$assessment_dir" assigned_summer_credit_recovery_course summer_algebra_ib_credit_recovery
.venv/bin/python math_evidence/assess.py pair "$assessment_dir" instructional_staffing_and_in_person_support summer_algebra_ib_credit_recovery
.venv/bin/python math_evidence/assess.py pair "$assessment_dir" number_of_students mean_scale_score
```

Use exact operational variable names or IDs, X first. The first paper query
returns 66% minus 76% = **−10 percentage points** for course assignment.
The second returns a hypothesized contributor with no isolated estimate.
An existing pair without a link returns `no_indexed_evidence`, not a zero effect.
The third returns an unadjusted school association. Concept proposals do not
merge operational variables. The CLI does not run new regressions for arbitrary
pairs on demand.

The run verifies and snapshots the analysis input, source identities, recipe,
upstream receipts and code. It registers `assessment.json` and `review_report.md`
in the local run inventory. Repeating the same inputs reuses verified outputs.
It makes no model calls, database writes or changes to the original dataset.
The example report is a portable copy; the JSON is a local run output.

## Reading the assessment

- `pairs` indexes mentions by X/Y, roles, sources, study IDs, populations,
  comparison IDs and reasons synthesis is blocked. Counts of studies are not
  guarantees of independent samples. School associations are a separate series.
- `findings` retains the authors’ claims, limitations, directional language,
  pages, reported statistics (including inequalities), design and coverage references.
  Partial eta squared describes magnitude, not which arm was higher. Omnibus
  tests, descriptive distributions and pairwise tests have different meanings.
- `contrasts` stores ordered arm records with their original case IDs, values,
  measurement, adjustment, estimator, precision inputs and selection rationale.
  To inspect underlying evidence, join record IDs to the frozen dataset’s
  `records[].id` and case IDs to `analysis.cases[].id`.
- `native_outcomes` describes reported numeric rows by segment. The two
  `row_associations` in this recipe use first-time test-taker count at each
  school, not classroom size. No student-level inference follows.
- `coverage` separates required, measured, timing-compatible and explicitly
  adjusted controls. The fraction is timing-compatible requirements divided
  by named requirements; an empty requirement set gives null. No latent
  values are imputed. `designs` keeps assignment, exposure and candidate
  instruments separate; extraction confidence is not a statistical weight.

## Calculation rules

Within one finding, match the single assigned variable’s disjoint intervention
and reference category sets, including aliases. A set requires a reported group
summary; never average the constituent arms. Require exact values and the same
statistic label, component, form, units, time, adjustment and measurement
dimensions except for a single arm versus a declared arm set. An unresolved
measurement cannot produce a difference. Several compatible presentations of
one component are held unless the recipe selects an ordered pair of record IDs
with a rationale. All reported versions remain in the finding.

| Quantity | Calculation and required inputs |
| --- | --- |
| Signed difference | A − B in the original score unit. For percentages use percentage points; multiply a difference in proportions by 100. Higher need not mean better. |
| Descriptive standardized difference | (A − B) / √((SD_A² + SD_B²) / 2). Equal weight to each arm variance. No correction for sample size or implied precision. See [unweighted variance standardization](https://search.r-project.org/CRAN/refmans/esci/html/CI_smd_ind_contrast.html). |
| Hedges’ g | For explicitly independent unadjusted groups with outcome-specific sizes, divide A − B by the pooled SD and multiply by approximately 1 − 3 / (4df − 1), df = n_A + n_B − 2. The pooled variance weights each variance by n − 1. [Effect measures](https://www.cochrane.org/authors/handbooks-and-manuals/handbook/current/chapter-06). |
| Precision of A − B | Use a matched reported interval (level left unknown) or matched contrast SE. For declared independent means, SE = √(SD_A² / n_A + SD_B² / n_B), rescaled to difference units. Approximate 95% limits are difference ± 1.96 SE. These limits are for the raw difference, not g. |
| Native rows | Within one specified source segment, use one complete numeric X/Y per unit, equal weights. Pearson r = Sxy / √(Sxx Syy); slope per increment h = h Sxy / Sxx, using centered sums. Exclusions are counted once, Y first. No interval assumes independent schools. |

## Extending the recipe

Start with empty `selections`, `precision_links` and `associations` and pin the
full analysis fingerprint. Use the first report and its source statistics to
prepare any explicit choices. Run the revised recipe as a new version.

- `selections`: intervention then reference statistic IDs in `arm_ids`, plus a rationale.
- `precision_links`: the same ordered pair, a rationale and matching `support_ids`.
  Methods: `arm_sds` (two SDs in arm order), `independent_means` (same, with
  independent samples explicitly justified), `reported_se` (one contrast SE)
  or `reported_interval` (lower then upper). A link asserts that the statistic
  applies to the exact comparison; check this in the paper. Do not select
  independent means for paired or clustered data. Mismatched links fail.
- `associations`: specify a native outcome segment ID, numeric X variable ID,
  positive reporting increment and rationale. The first pass excludes derived
  classroom rows to avoid counting their source rows again.

## What remains open

We need to choose a target population and weighting for diversity, a
design-specific bias rubric for causal credibility, and a justified control
set per question. Repeated results within a study are not replications.
The index groups exact contrasts for review; it does not synthesize even
matching records. Before estimating a pooled effect or heterogeneity (τ² or
I²), review the measurement, estimand, adjustment, population, sampling
uncertainty and dependence of each estimate. [Cochrane’s synthesis guidance](https://www.cochrane.org/authors/handbooks-and-manuals/handbook/current/chapter-10)
describes the limitations of heterogeneity estimates with few studies.
No mediation or instrumental-variable effects are estimated.
