# Algebra I evidence metrics and synthesis

**Reviewed pilot update.** The [workflow](WORKFLOW.md) and
[new comparison report](examples/readiness/three_source_report.md) add
source-verified participant flow, explicit sample relationships, a
[question-specific prior](taxonomies/algebra_question_prior_v2.json), and
separate reference and human checks. With readiness enabled, the prior
supplies the control slots and weights for each question. The base recipe
maps operational IDs. Both priority-weighted and equal-weight coverage are
reported. The original equal-weight checkpoint below remains reproducible.
Independent human validation and the three [statistical TODOs](plans/RESEARCH_AREAS.md#statistical-todos)
remain open.

[Read the 30 comparisons](examples/synthesis/three_source_report.md) · [Inspect the recipe](run_specs/three_source_synthesis.json) · [Read the review prompt](prompts/synthesis_review_v1.md)

## What the pilot tells us

The December 21, 2026 pilot uses the frozen [v9 assessment](EVIDENCE_ASSESSMENT.md)
of P005, P007 and the Florida school file D002. It covers **22 of 53 indexed
X/Y pairs with estimates**. A link can represent a covariate or a proposed
explanation without supplying an isolated estimate.

| Evidence | What is available | What limits interpretation |
| --- | --- | --- |
| 21 assignment comparisons | Three randomized studies from two papers. Online versus face-to-face summer credit recovery was 66% versus 76%, a difference of −10 percentage points. | The difference applies to the assigned course packages. The exact denominators are missing. Staffing alone has no isolated estimate. |
| 7 descriptive arm comparisons | One finding reports several grade shares and a combined A/B/C share. | The same students contribute to several summaries. The credit recovery significance marker does not carry over. |
| 2 unadjusted school associations | Both use 1,723 of 1,917 school summaries. Per 100 additional first-time test takers, the fitted differences are −2.09 scale points and −4.51 percentage points reaching Level 3 or higher. | Each outcome has 194 suppressed rows. School-level associations cannot establish effects of class size or effects on individual students. |
| 10 other paper findings | The report preserves unmatched evidence such as adjusted omnibus tests. | A joint test alone supplies no signed, two-arm estimate. |

There are 24 performance and six engagement estimates. Four have descriptive
standardized differences. None of the 28 paper contrasts has both outcome
group sizes or a linked interval. No comparison has two distinct samples,
so the pilot has no between-sample distances, heterogeneity estimates or pooled
effects. No comparison has a candidate instrument. The causal prior is unchanged.

## Reading the metrics together

Each estimate has its own effect, support, uncertainty and study design.
Read those alongside the three assessments below. An empty value is
unavailable. A measured zero means the calculation had a denominator.

| Metric | Quantitative calculation | What to check qualitatively |
| --- | --- | --- |
| Size and direction | A − B in the reported unit. Rate differences use percentage points. For native rows use equal-weight Pearson r and slope per specified X increment. | Check what each treatment includes, the reference group and whether a higher value is favorable. |
| Standardization | Descriptive SMD divides the difference by the square root of the average of the two arm variances. Hedges’ g also requires group sizes, pooled SD and a small-sample correction. | Confirm comparable scales, groups and score interpretation. A descriptive SMD provides no sampling precision by itself. |
| Precision | Matched contrast interval or SE. For justified independent means, use the square root of the sum of the two arm variances divided by their respective outcome counts. See [v9 calculations](EVIDENCE_ASSESSMENT.md). | Check clustering, shared controls, repeated measures, attrition, interval level and adjustment. An arm SD cannot replace a contrast SE. |
| Evidence volume | Indexed pairs, findings, studies, estimates, distinct sample IDs, arm-specific outcome counts, complete rows and exclusions. | Check duplicate cohorts, subsets and whether the same study supplies several outcomes. |
| Environment diversity | Setting fields documented, distinct samples, comparable sample pairs, weighted mean distance, shared-field fraction and available district counts. | Identify populations represented, missing settings and limits on transferring the result. |
| Causal credibility | Supported checks divided by applicable checklist length. Counts of concerns, contradictions and unknowns remain visible. Attrition and row completeness are separate diagnostics. | Identify the strongest design feature, potential selection, noncompliance and assumptions that remain unverified. |
| Confounder coverage | Measured weight and explicitly adjusted weight divided separately by all proposed weight. Retain timing evidence and unresolved latent hypotheses. | Examine plausible common causes, timing, balance and residual bias. For randomized assignment, these are baseline diagnostics. |
| Replication and synthesis | Keep design-specific estimates separate. Only approved eligible comparisons can receive a pooled difference, SE, approximate interval, Q, τ² and I². | Review independence, effect definition, target population and consistency before drawing any joint conclusion. |

The documentation fractions are **not probabilities of causation**.
The earlier [paper confidence and source checks](PAPER_DISCOVERY.md) answer
a different question about evidence extraction and reporting. None of these
scores acts as an inverse-variance weight. No composite score is produced.

## Environment diversity

The pilot declares five equally weighted dimensions before comparison.
They cover course context, urbanicity, grade, baseline achievement percentage
and economic disadvantage percentage. The settings and their page references
are provisional entries in the recipe. Grade 9 for P005 denotes the grade
just completed. No income or achievement values were inferred from geography.

1. Use one context per distinct sample within the same comparison. Count known
   field weight divided by total possible field weight across those samples.
2. For each sample pair, compare only fields both have. A categorical mismatch
   contributes 1 and a match contributes 0. Numeric distance is the absolute
   gap divided by the predeclared range. Ordinal distance is the absolute rank
   gap divided by the number of steps. Out-of-domain values fail validation.
3. Divide the weighted sum of gaps by shared weight, then average those
   distances equally across evaluable pairs. Report the number of such pairs.
   Mean shared fraction includes every sample pair, even those sharing no fields.
   With fewer than two samples or no overlap, distance is null.

This adapts [Gower's mixed-variable distance](https://stat.ethz.ch/R-manual/R-devel/library/cluster/html/daisy.html)
with fixed ranges so later data cannot silently rescale earlier gaps. A high
distance on one shared field is weak evidence of broad coverage.

P005 has three of five setting fields and 17 schools. P007 experiment 1 has one
of five fields and three schools. Experiment 2 has three of five and one school.
Each study contributes a combined estimate per comparison. District geography
for D002 is calculated separately on complete rows with known district code.
For counts nᵢ and total N, the share of distinct school pairs in different
districts is 1 − Σ nᵢ(nᵢ−1) / [N(N−1)]. The pilot gives 94.6% across 75 codes.
This describes geographic spread within one source. It cannot establish
demographic diversity or replication across 75 independent studies.

## Causal credibility and confounding

The v10 checklist is a provisional documentation aid. It does not implement
a validated risk-of-bias instrument. Each field can be supported, unknown,
a concern or contradicted. A contradiction blocks pooling. A concern remains
visible even when other checks have support. No checklist certifies causality.

| Analysis | Checks in the first pass | Additional evidence still needed |
| --- | --- | --- |
| Randomized assignment | Reported randomization, verified integrity, assignment contrast, reported selection/bias safeguards, both outcome denominators, verified analysis as assigned. | Allocation integrity and analysis as assigned remain unknown in this version. Collect losses by arm, uptake, crossover, contamination, missing-outcome handling and clustering. |
| Candidate instrumental variable | Relevance, independence, exclusion and monotonicity. Only documented support counts. An assumption marked assumed remains unknown. | v8 has no monotonicity field. Recover treatment uptake, first-stage strength and sensitivity to violations. No effect of receiving treatment is calculated. |
| Observational comparison | Time order, balance, overlap, documented adjustment for the proposed set, sensitivity to unmeasured confounding and outcome availability. | Unadjusted native rows flag missing adjustment. Time order, balance, overlap and sensitivity remain unknown. No adjusted regression or Robustness Value is inferred from r. |

The first P007 experiment reports 116 analyzed out of 134 entrants. The
study-level loss is 1 − 116/134 = **13.4%**. The overall count cannot determine
loss by arm or which students contributed to each outcome. The P005
engagement difference is −0.02 scale points among survey respondents who
persisted. Random assignment alone cannot rule out selection in that subset.

The checks draw on [Cochrane's randomized trial guidance](https://www.cochrane.org/authors/handbooks-and-manuals/handbook/current/chapter-08)
and [nonrandomized study guidance](https://www.cochrane.org/authors/handbooks-and-manuals/handbook/current/chapter-25).
The [instrumental variable estimand](https://www.nber.org/papers/t0118)
can concern students whose participation changes with the instrument.
The [Robustness Value](https://academic.oup.com/jrsssb/article/82/1/39/7056023)
would require a suitable regression analysis and a specified sensitivity target.

### Control policies

A rule names exposures, optionally restricts outcomes, and states a rationale.
Each slot represents a proposed baseline domain with a positive weight and
zero or more alternative operational variable IDs. To count as measured or
adjusted, at least one alternative must have that documentation in **every**
relevant coverage profile. Each slot contributes at most once. Empty mappings
stay in the denominator. Without a policy both fractions are null. The JSON retains
the original v9 coverage profiles for timing, adjustment and latent hypotheses.

The pilot assigns equal weights to baseline math achievement and engagement
for assignment questions. Seven P007 comparisons document achievement,
giving 1/2 measured weight. The remaining paper comparisons document neither
slot in their linked profiles. The 25 paper differences with unreported
adjustment remain unknown. Three explicitly unadjusted differences and two
native associations mark adjustment as unused. **No selected estimate has
documented adjustment for a proposed slot.** Adjusted omnibus tests remain
separate from unadjusted table means.

For school associations the four proposed common causes are prior achievement
mix, grade and course selection, socioeconomic composition and resources.
Their mappings are empty. Zero of four documented is a warning about evidence
coverage. It does not tell us that confounding explains a particular share of
the association. The model neither learns influence weights nor automatically
expands a control set from the prior. Review plausible common causes relative
to the intervention and outcome, excluding inappropriate post-treatment
controls. A missing graph edge leaves the relationship unresolved.

## What can be combined

The v10 grouping key includes operational X and Y, design, question, claim
basis, assignment unit, ordered categories or X increment, measurement
dimensions, output unit and recorded adjustment IDs. Retain distinct effect
targets even within a single trial. The effect of offering a program, receipt
among students induced to participate and a self-selected comparison can all
refer to the same intervention. They answer different questions.

Within a pair, inspect each design and question side by side. The pair index
marks multiple designs when present. Agreement can motivate further review.
Disagreement calls for checking selection, measurement and population
differences. There is no cross-design average or vote. See [Cochrane's
guidance on combining designs](https://www.cochrane.org/authors/handbooks-and-manuals/handbook/current/chapter-24).

The default `reviewed_pools` is empty. An exploratory pool requires at least
two randomized assignment comparisons in distinct studies with distinct
sample IDs, positive contrast SEs, no contradicted checks and no candidate
instrument. A human must confirm independence, compatible measurements and
review of design and controls across **all** members. Unresolved fields and
noncritical concerns require judgment. Missing or differing sample IDs alone
cannot establish independence. The software rejects stale membership and
ineligible approvals. Approval applies only to the frozen recipe.

For an eligible comparison, add an object to `reviewed_pools` using the
actual identifiers, reviewer and rationale. These are illustrative placeholders.

```json
{
  "body_id": "<exact comparison ID>",
  "estimate_ids": ["<first ID>", "<second ID>"],
  "reviewer": "<reviewer>",
  "rationale": "<evidence for matching populations, outcomes, timing, controls, precision and independent samples>",
  "independent": true,
  "measurements_compatible": true,
  "design_and_controls_reviewed": true
}
```

For raw differences dᵢ with sampling variances vᵢ, let wᵢ = 1/vᵢ and d̄ be
their w-weighted mean. Q = Σ wᵢ(dᵢ−d̄)². With df = k−1, the
DerSimonian–Laird estimate is τ² = max(0, (Q−df)/(Σwᵢ−Σwᵢ²/Σwᵢ)).
Reweight by 1/(vᵢ+τ²). The pooled SE is the inverse square root of the
new weight sum. Normal limits are the weighted mean ± 1.96 SE. I² is
100 × max(0, 1−df/Q), or zero for Q = 0. The report flags fewer than
10 studies. With small k, uncertainty and heterogeneity can be very unstable.
Choose the final model before confirmatory work and review [meta-analysis
assumptions and small-sample limitations](https://www.cochrane.org/authors/handbooks-and-manuals/handbook/current/chapter-10).
This path was exercised on synthetic data only.

## Run, inspect and review

From the repository root, use the pinned local v9 run and its original source
manifest and files. Preflight verifies the inputs, policies, group membership
and review budget with zero model calls. The pilot needs one batch of
24 distinct review packets before cache reuse.

```sh
.venv/bin/python math_evidence/synthesis.py preflight math_evidence/run_specs/three_source_synthesis.json
.venv/bin/python math_evidence/synthesis.py run math_evidence/run_specs/three_source_synthesis.json
```

Use the returned directory. The following is the completed pilot.

```sh
run_dir=math_evidence/runs/synthesis-3094f307e4ee6425bfeb77a4
.venv/bin/python math_evidence/runs.py verify "$run_dir"
.venv/bin/python math_evidence/synthesis.py pair "$run_dir" assigned_summer_credit_recovery_course summer_algebra_ib_credit_recovery
.venv/bin/python math_evidence/synthesis.py pair "$run_dir" instructional_staffing_and_in_person_support summer_algebra_ib_credit_recovery
.venv/bin/python math_evidence/synthesis.py pair "$run_dir" number_of_students mean_scale_score
```

Use exact operational names or IDs. The first example returns the course
comparison. The second returns the indexed staffing hypothesis with no
attributable estimate. The third returns a school association. An absent
pair returns `no_indexed_evidence`. For additional hypotheses or adjusted
estimates, first add appropriate evidence to the upstream analysis.

The [local inventory](MANAGEMENT.md) records the dependency on the v9
assessment. Rebuilding a parent with different code can change its fingerprint.
For a new run, copy the recipe alongside the original, replace the manifest
selection and assessment path, full fingerprint and registered JSON SHA-256,
then review the study, sample and variable IDs. Paths are relative to the
recipe file. The three local outputs are as follows.

- `synthesis.json` contains the pair index, individual estimates, groups
  (`bodies`), blockers, diagnostics, context, control coverage, source IDs,
  unmatched findings and review references. Each estimate's `result` retains
  v9 data. Use the outer `question` for the refined v10 classification.
- `qualitative_reviews.json` contains the exact evidence packets, drafts,
  model receipts and optional reviewer notes.
- `review_report.md` is the [portable comparison report](examples/synthesis/three_source_report.md).
  The pipeline does not overwrite the taxonomy, dataset or graph.

### Qualitative notes and human review

The pilot uses `gpt-6.2-sol` with a versioned prompt and structured response
schema. A packet contains study summaries, operational definitions, setting,
limitations, design evidence and control statuses. It excludes raw school
rows, full PDFs and arm values. This is a review of extracted evidence.
It cannot independently verify the source pages. The run checks response
keys and note structure. A reviewer must check factual accuracy.

Seven grade components share one packet because their finding and review
evidence are identical. The 24 packets yield 72 draft notes. No draft was
accepted as a human decision. Review IDs bind a finding or association to
its packet contents. The review is separate from the numeric estimate and
never changes its weight. To record a decision in a new recipe, copy a key
from `reviews` into a `human_reviews` entry. Inspect the cited pages and
the underlying numbers before submitting it.

```json
{
  "review_id": "<packet hash>",
  "reviewer": "<reviewer>",
  "rationale": "<sources checked and reasons for revisions>",
  "notes": {
    "environment": "<settings covered and missing>",
    "credibility": "<design features and threats>",
    "confounders": "<measured, adjusted and unresolved domains>"
  }
}
```

The report displays human notes when present. Both versions remain in JSON.
Unrecognized and duplicate review IDs fail. The pilot allows two model
calls, with at most 24 packets per request. API requests use `store: false`.
The local cache is keyed by the complete request and verified on replay.
A cache miss requires the project's local `OPENAI_API_KEY` and can incur
charges. Review packet contents before enabling a new corpus. To work
offline set `model` to `null`, `prompts` to `[]` and
`synthesis.max_model_calls` to `0` in a copy. The run produces clearly marked
rule-based drafts with the same numeric calculations.

## Before a larger analysis

1. **Pick one decision first.** For example, compare assignment to online
   versus face-to-face summer Algebra IB recovery among students who failed
   ninth-grade Algebra I. Define the credit threshold, follow-up, target
   population and treatment packages before looking at new effects. Keep
   common-test performance and self-reported engagement separate.
2. **Find genuinely comparable evidence.** Seek at least one independent
   replication of that question. Review unresolved taxonomy matches, aliases,
   outcome definitions, missing instruments and scales. Keep a cohort register
   linking papers, sites, student overlap, study arms, years and repeated
   measures. Never count a classroom aggregate and its students twice.
3. **Recover uncertainty and selection data.** Extract assignment and
   analysis units, each arm's assigned, observed and analyzed counts by
   outcome, reported contrasts, SEs or intervals and their levels, adjustment
   sets, baseline timing, uptake, attrition and clustering. Keep record IDs
   and page references. Record unavailable values explicitly.
4. **Review the prior and context rules.** Define plausible pre-exposure
   causes, target settings and useful ranges before fitting. Check sensitivity
   to alternate weights and missing fields. Representativeness requires a
   target distribution. Diversity alone cannot supply one.
5. **Calibrate on a reviewed batch.** Independently double-code a mix of
   studies, tabular sources and negative examples. Compare extraction recall,
   sign and unit errors, control coding, design classification, overlap errors
   and reviewer agreement. Resolve disagreements and record acceptance criteria
   before expanding. Assess source selection and selective outcome reporting.
6. **Stage the larger run.** Preflight each batch, estimate API costs,
   monitor missingness and failed extractions, and keep a held-out validation
   set. Check memory use for frozen datasets, review-packet size and pairwise
   distance cost. The current implementation loads the assessment into memory
   and evaluates every pair within a comparison. Test larger workloads before
   running the full corpus.
7. **Approve the statistical plan.** Specify treatment targets, dependence
   handling, multiple outcomes, missing-data sensitivity and conditions for
   withholding a pooled estimate. Preserve separate evidence by design on any
   eventual graph. A proposed arrow remains a hypothesis until independently
   reviewed against an appropriate identification strategy.
