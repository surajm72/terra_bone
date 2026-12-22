# Algebra I evidence workflow

Start with one research question. End with a report showing the estimates,
the evidence behind them, the assumptions still open and the results held back.

[Reviewed pilot report](examples/readiness/three_source_report.md) · [Metric definitions](EVIDENCE_SYNTHESIS.md) · [Research areas and open tasks](plans/RESEARCH_AREAS.md)

[Inspect the 11 scored cases](examples/readiness/validation.json). These checks
use prior source-reviewed examples and the new study supplements. They
measure reproducibility on those selected facts. They cannot establish
independent human agreement or how many eligible results went undetected.
Two prompted human judgments matched three fields. P005 assigned 613 students
to the online course and 611 to the face-to-face course. P007 Experiment 1
analyzed 116 students. The P005 counts describe assignment only. Independent
review of a held-out study remains open.

## Reproduce the reviewed pilot

Run from the repository root. The commands assume the project's Python
environment, [manifest](batches/001/manifest.json) and matching local raw files.
The [paper](requirements-papers.txt) and [dataset](requirements-discovery.txt)
requirements pin the readers. Source files, credentials, local run directories
and the model cache are excluded from Git.

```sh
.venv/bin/python math_evidence/reviewed_pilot.py
```

This is the offline path. It verifies the two completed pilot discoveries,
replays the reviewed merge, applies the concept seed, builds the local dataset
and analysis view, calculates comparisons, verifies statistical evidence and
generates the report. It uses deterministic draft notes. It does not publish
to a database, modify the source papers or refit the graph.

```sh
.venv/bin/python math_evidence/reviewed_pilot.py --rediscover
```

This path starts from the original Florida file and both PDFs using the
original paper prompt. A matching completed discovery or cached response
avoids a new API request. **A cache miss can use the local OpenAI key and
incur charges.** Add `--model-review` to either command for bounded
model-generated qualitative notes. Use `--through-assessment` to stop
after calculating the v9 estimates.

This runner is specific to the three pilot sources. It generates versioned
recipes under `math_evidence/runs/.reviewed-pilot/` and returns the run IDs,
recipe and output paths as JSON. It checks a digest of all 50 original
operational definitions before carrying concept hints forward. New or changed
variables require fresh review. Do not bypass that check by changing the digest.

### Verified checkpoint

The raw-file replay used cached model responses. The frozen-discovery replay
produced the same 30 estimates, with new dataset-specific case IDs.

| Stage | Raw-file replay |
| --- | --- |
| Tabular | `discovery-291608e024960a4788b6f327` |
| Papers | `discovery-ec43f80c12b44fec697841f7` |
| Reconciliation | `reconciliation-24080013c7f45f08309e9701` |
| Concepts | `reconciliation-d3430135b24ad6f0f66690a4` |
| Application | `application-f34d30e32f96eba2f01129a1` |
| Analysis | `analysis-2abd90a7c02a7bbd702c3822` |
| Assessment | `assessment-f2878da0a323903835747f82` |
| Synthesis | `synthesis-d3e4be9b449ae2ca1873f2a5` |

The local application dataset is `dataset-a48335d8e0e3a2a5312fa1eb`. Its
analysis view is `dataset-b8d2e5ae70928022d879f0ba`. Across two papers and
one school file, 2,209 evidence records produce 13,516 outcome cases. Those
cases include different measurements on the same units.

```sh
run_dir=math_evidence/runs/synthesis-d3e4be9b449ae2ca1873f2a5
.venv/bin/python math_evidence/runs.py verify "$run_dir"
.venv/bin/python math_evidence/synthesis.py pair "$run_dir" assigned_summer_credit_recovery_course summer_algebra_ib_credit_recovery
.venv/bin/python math_evidence/synthesis.py pair "$run_dir" instructional_staffing_and_in_person_support summer_algebra_ib_credit_recovery
.venv/bin/python math_evidence/synthesis.py pair "$run_dir" number_of_students mean_scale_score
```

Use the returned synthesis directory for a different run. The queries should
show one course-package difference, a staffing hypothesis with no isolated
estimate, and an unadjusted school association. These are three distinct
answers.

## Run a new corpus

Use separate copies of the recipes below in `math_evidence/run_specs/`.
Every relative input path resolves from its recipe. Record new run directories,
fingerprints and artifact SHA-256 values as stages complete. Verify a parent
with `runs.py verify <run_dir>` before pinning it. Do not edit the frozen run.

### 1. Define the question and select raw files

Record the eligible population, setting, intervention or exposure, comparator,
outcome, unit, timing, target effect, acceptable designs and exclusions.
For example, a lottery for online versus face-to-face summer Algebra IB recovery
can address an assignment question. Separately record credit attainment,
common-test performance and engagement among survey respondents.

Give each file a persistent source ID, title, origin, acquisition path, byte
count and SHA-256. Use the [manifest format](MANIFEST.md). Keep companion
reports and codebooks linked to their main evidence. The original
`build_manifest.py` checks fixed batch 001 counts. For another corpus create a
new versioned manifest and point the recipes to it. Select a primary research
area and optional secondary tags. Keep a screening log, including reasons
for exclusion. A paper can contain multiple studies, and several papers can
describe the same participants.

### 2. Discover fields and extract paper evidence

For a tabular file set the reader, sheet, header, unique unit, suppression
rules and sampling policy. Verify the selected row count and granularity.
For a PDF select physical result pages and visual review pages. The revised
[v2 extraction prompt](prompts/paper_discovery_v2.md) asks for arm flow,
missing outcomes, clusters, SEs, confidence levels, timing and adjustment.
It uses the existing v3 paper schema. The revised recipe passed PDF preflight.
The verified checkpoint above used the original cached extraction.

```sh
.venv/bin/python math_evidence/discover.py math_evidence/run_specs/three_source_florida.json
.venv/bin/python math_evidence/papers.py math_evidence/run_specs/three_source_papers_v2.json --preflight
.venv/bin/python math_evidence/papers.py math_evidence/run_specs/three_source_papers_v2.json
```

The last command runs model extraction on a cache miss. Review the configured
call budget and rendered figures first. The model produces studies, roles,
outcomes, findings, statistics and citations. Inspect grounding errors, omitted
findings, incompatible definitions and conflicting values. Source checks
validate text and numbers. A correct quotation can still be assigned to
the wrong arm or statistical test.

### 3. Locate and verify statistical information

```sh
paper_run=math_evidence/runs/discovery-ec43f80c12b44fec697841f7
.venv/bin/python math_evidence/study_evidence.py "$paper_run"
```

This scans verified page text for counts, exclusions, uncertainty and
clustering. It extracts simple N, SE and interval patterns as **unlinked**
candidates. Check the original pages, charts, table headings and footnotes.
The scan can miss images, unusual notation and multi-line intervals.

Use the [statistical review](examples/readiness/study_evidence.json) as a
template. Each fact binds a count, stage and optional arm to a source hash,
physical page and exact short quote. Keep aggregate and subgroup counts
separate. Report the number of classrooms or sites separately from statistical
handling of clustering. Leave unresolved outcome counts absent. Final study
and contrast IDs come from steps 5–6. The review is applied in step 7.

### 4. Reconcile operational definitions and map concepts

Copy [the merge recipe](run_specs/three_source_merge.json), pin the completed
discoveries, preserve their sampling and start with `review: null`. Generate a
queue and inspect **every** proposed match.

```sh
.venv/bin/python math_evidence/merge_taxonomies.py math_evidence/run_specs/three_source_merge.json --write-review-template math_evidence/runs/new-review.json
.venv/bin/python math_evidence/merge_taxonomies.py math_evidence/run_specs/three_source_reviewed_merge.json
.venv/bin/python math_evidence/seed_discovery.py math_evidence/run_specs/three_source_seed.json
```

These are example recipes with existing pilot pins. For new data use your own
recipe paths and a new queue path. Record field references from both members,
reviewer, rationale, identity context and one action from `merge`, `related`,
`different` or `defer`. Pin the new review file path and digest. Inspect the
new taxonomy and conflicts before using it. The [pilot decisions](examples/merging/three_source_review.json)
are provisional source reviews by Codex. They retain seven related pairs and
13 distinct pairs. All 50 definitions remain separate.

In the seed recipe, pin the reviewed reconciliation, concept catalog, domains
and any reviewed links. Hints must refer to that exact taxonomy. Use null
for optional hints if none apply. A common concept such as achievement is
useful for finding related research. It cannot make a school scale score
equivalent to an individual course grade.

### 5. Apply the taxonomy, store evidence and segment outcomes

Copy the [application](run_specs/three_source_seed_application.json) and
[analysis](run_specs/three_source_analysis.json) recipes. Replace the taxonomy
path, version and hash with the seeded candidate, and use the original
discovery fingerprints. Check assignments, category sets, missing values,
variable provenance and any provisional mappings. Pin the application
fingerprint in the analysis recipe.

```sh
.venv/bin/python math_evidence/apply_taxonomy.py math_evidence/run_specs/three_source_seed_application.json
.venv/bin/python math_evidence/analysis_dataset.py math_evidence/run_specs/three_source_analysis.json
```

Both commands write local versioned outputs. For an explicitly requested
hosted publication use the relevant executor's `--store` option and verify
the receipt and readback. The pilot replay stays local.

An analysis case is a measurement of a unit at a time. Group by observation
level, population, instrument, scale, component, time, adjustment and role.
Review unresolved segments and measurement differences. Modelled participation,
assigned intervention and candidate instrument have separate roles. Record
baseline timing, known adjustments and latent hypotheses. Only aggregate
student records when membership, outcome and classroom grouping are defensible.
Keep the original and derived samples linked.

### 6. Calculate each comparison before combining results

Pin the analysis run in [the assessment recipe](run_specs/three_source_assessment.json).
Start with empty selections, associations and precision links. Inspect the
first assessment and add specific choices in a new version.

```sh
.venv/bin/python math_evidence/assess.py run math_evidence/run_specs/three_source_assessment.json
.venv/bin/python math_evidence/assess.py list math_evidence/runs/assessment-f2878da0a323903835747f82
```

Select the ordered intervention and comparator statistic IDs if a paper
presents multiple versions. Tie SDs, SEs or intervals to the same contrast.
Choose native school X/Y segments and reporting increments explicitly.
Read the [formulas and eligibility checks](EVIDENCE_ASSESSMENT.md) before
using the results. Keep joint tests and unmatched evidence in the index.

When a usable quantity was missed in the original extraction, add a row to
`contrasts` in the statistical review. Use the actual v9 `contrast_id`,
ordered `arm_ids`, output `unit`, exact `adjustment` and a `rationale`.
Use two entries for `outcome_ns`, one per arm. Use `se` for a contrast SE
and `interval` for `lower`, `upper` and `level_percent`. Each reported number
requires its own `{"value": 90, "page": 5, "quote": "…"}` citation.
Use nulls for missing numbers and a null interval when no interval is reported.
Do not assign a study count to an outcome. Never infer precision from a p-value
alone. The supplement verifies numbers and binding. The statistical reviewer
must verify the meaning of the quote and the applicable model.

### 7. Assess repetitions, confounding and credibility

Copy [the synthesis template](run_specs/three_source_synthesis.json) and pin
the v9 run fingerprint and assessment JSON SHA-256. The base template defines
the settings, control-variable mappings, model and budgets. The reviewed pilot
adds a `synthesis.readiness` object. Inspect its generated recipe at the
`recipe` path printed by the runner. For each file below give a relative
`path` and `sha256`. Use `shasum -a 256 FILE` to compute the digest.

| Key | File or binding |
| --- | --- |
| `discoveries` | List of completed paper runs, each with `path` and full `fingerprint`. Their source IDs and hashes must match the assessment. |
| `evidence` | [Source-bound counts and contrast evidence](examples/readiness/study_evidence.json). Include each study even when its facts are empty. |
| `registry` | [Cohorts, overlapping reports and research areas](examples/readiness/cohorts.json). Use the same sample ID in the synthesis contexts. |
| `base_graph` and `prior` | [Starting graph](taxonomies/algebra_causal_prior_v1.json) and [question-specific prior](taxonomies/algebra_question_prior_v2.json). Match exposure, design and outcome family. |
| `references` | [Frozen reference cases](examples/papers/pilot_reference_checks.json). The scorer contains a pilot adapter. For another corpus provide its actual paper hashes and an empty checks list until its reference cases and adapter exist. |
| `human_checks` | [Human judgments](examples/readiness/human_checks.json). Record how each judgment was collected and preserve disagreements. An empty list means no human checks. |

Review these files before estimating. Repeated reports of the same cohort
share a sample ID. Link other pairs as disjoint, overlapping or possibly
overlapping with evidence. Unreviewed pairs stay unresolved. Confirming
disjoint participants is only one part of deciding statistical independence.
The reviewed path withholds distance and pooling when overlap is unresolved.
A shared control can make two contrasts dependent even in a randomized study.
See [Cochrane on multiple reports](https://www.cochrane.org/authors/handbooks-and-manuals/handbook/current/chapter-05)
and [shared groups and cluster designs](https://www.cochrane.org/authors/handbooks-and-manuals/handbook/current/chapter-23).

For an independent check, first record the reviewer's answer from the source
without showing them the extracted value. Each entry in `human_checks.checks`
has `reviewer`, `id`, `field`, `expected` and `evidence` (page and reason).
A study ID supports flow fields such as `analyzed`, `Online.assigned` and
`has_outcome_denominators`. An estimate ID supports `design`, `question`,
`sample_id` and, for arm differences, `value` and `unit`. Store the expected
answer as the same JSON type. A disagreement stays visible in the report.
Use `human_reviews` separately for qualitative evaluation of the three metrics.

### 8. Verify and release the final report

```sh
.venv/bin/python math_evidence/synthesis.py preflight "$recipe"
.venv/bin/python math_evidence/synthesis.py run "$recipe"
.venv/bin/python math_evidence/runs.py verify "$run_dir"
.venv/bin/python -m unittest discover -s math_evidence -p 'test_*.py' -q
```

Set `recipe` to your new recipe path and `run_dir` to the returned directory.
Preflight checks the budget without model calls. For deterministic notes set
`model` to null, `prompts` to an empty list and `max_model_calls` to zero.
With model review enabled, inspect each draft against the cited source and
record corrections under `human_reviews` in a new recipe.

- Inspect `synthesis.json` for ordered estimates, uncertainty, repeated arms,
  exact comparison groups, overlap blockers, benchmark disagreements and
  missing controls. `qualitative_reviews.json` preserves note provenance.
- Read `review_report.md` for the combined metric tables and findings held
  aside. Check for incompatible outcomes, incorrect signs, missing null
  results or controls attached to the wrong test. Resolve failed checks before
  using results for decisions. An empty benchmark is unvalidated.
- Compare the priority-weight and equal-weight columns. Review candidate
  common causes **before** fitting an observational model. Check selection
  and attrition separately in randomized studies. See [Cochrane's discussion of
  confounding](https://www.cochrane.org/authors/handbooks-and-manuals/handbook/current/chapter-25).
- Keep designs and target effects separate. For any candidate pooled estimate
  follow the [explicit membership and uncertainty checks](EVIDENCE_SYNTHESIS.md#what-can-be-combined).
  The pilot has no eligible pool. No report automatically changes a causal edge.

Retain the run IDs, frozen inputs, decisions, model receipts and versioned report
together. Publish only reviewed results with limitations and provenance.
The [next research plan](plans/RESEARCH_AREAS.md) lists open statistical work.
