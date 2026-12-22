# Algebra I evidence extraction plan

Planning checkpoint: December 3, 2026, America/Los_Angeles.

December 21, 2026 — [Review the metric requirements](../EVIDENCE_SYNTHESIS.md#before-a-larger-analysis)
before expanding extraction. Preserve assignment, receipt, the population
actually analyzed, arm-specific Ns, contrast uncertainty, clustering, baseline
timing and which adjusted test each covariate belongs to. Record shared sample
identities across reports and site-specific results where available.

Status: dataset field profiling and deterministic sampling are implemented in
the [dataset discovery pipeline](../DISCOVERY.md). The
[paper executor](../PAPER_DISCOVERY.md) now implements PDF reading, structured
evidence, OpenAI integration, source checks and finding-level confidence. Both
real pilot PDFs completed model extraction and source validation, producing 3
study records and 32 findings with candidate taxonomy definitions. Eleven
representative source checks and completed replay passed. Typed row-observation
exports from raw tabular sources are available in the [mixed dataset](../MIXED_DATASETS.md). The
[application layer](../APPLICATION.md) now generates and stores a versioned
paper-evidence dataset with X/Y role links and unchanged reported statistics. The broader
[pilot spec](../run_specs/pilot_discovery.json) supplies the selected inputs and
intended rules.

The [paper pilot plan](PAPER_DISCOVERY.md) narrows the next implementation to
source-traceable P005 and P007 paper-to-taxonomy runs, with separate experiments
and performance/engagement findings.

The aim is a faithful evidence layer: capture what each source reports, for
whom, when, and where it appears. Source-specific readers will produce shared
provenance and context fields with payloads appropriate to each record kind.
Taxonomy discovery will generalize variable meanings and reconcile aliases from
that evidence. Extraction and discovery can run in successive batches while
retaining separate artifacts. The [taxonomy discovery design](TAXONOMY_DISCOVERY.md)
defines the proposed base structure and update loop.

## Extraction record contract

Define and version the record schemas before building the readers. Each record
should retain:

- Source ID and file hash, extraction version, and a stable source-based record
  identifier.
- An exact source locator: worksheet and cell or row, archive member and row,
  or PDF page and table or supporting passage.
- Observation level, record kind, unit identifiers, observation grain, subgroup,
  population, and measurement period where reported.
- Original field labels, values or text, units, and explicit missing or
  suppression status, alongside any parsed representation.
- Extraction method, supporting context, and unresolved interpretation or
  validation issues.

Keep field definitions and documentation distinct from observed measurements.
Dataset events, aggregate statistics, and study estimates need different
payloads. A reported effect estimate needs its intervention, comparator,
outcome, population, time point, metric, and uncertainty when available. Retain
sample and assignment context without inventing individual participant records.

Source field identifiers should remain traceable before any cross-source
canonical mapping is approved. Parsing a numeric value or recognizing a
documented suppression code is part of extraction; deciding that two constructs
are semantic aliases belongs to taxonomy discovery and review.

## Source readers for the pilot

### Florida school results

Read the original XLS cells and header structure directly. Preserve identifiers
and their formatting, grouped achievement-level headers, original values, and
notes needed to interpret the measurements. Keep percentages distinct from
scale scores and retain the first-time-tester population restriction.

Identify the state-total row separately from school observations. An asterisk
means suppression: retain the original marker and an explicit suppression
status rather than converting it to zero. Link definitions from D002_DOC1 to
these fields. Florida identifiers do not establish a join to other datasets.

### KDD tutor records

Stream `algebra_2005_2006_train.txt` from the original ZIP. Implement the existing
seeded sampling contract over distinct `Anon Student Id` values, selecting up to
100 students with seed 42 and retaining their problem-step rows. The precise
hash-ranking rule is already recorded in [run specification usage](../RUNS.md).

Use the training partition only; master, test, and submission files must not
be concatenated as independent observations. Preserve record identifiers,
problem and step context, timestamps, correctness, attempts, hints, and source
missing values. Student problem-step records remain distinguishable from
student-level summaries. Behavioral measures such as hints and response time
retain their definitions and can be labeled as engagement proxies where
justified. Retain timing context needed to assess predictor availability later.

### Credit recovery research brief

Read the acquired P005 brief, preserving page text, layout, tables, and their
surrounding context. Extract study population and design, interventions and
comparators, measure definitions, reported statistics and estimates, and the
qualifiers needed to interpret them.

Every extracted finding needs a source location and supporting evidence.
Preserve table headings, captions, footnotes, sample definitions, and uncertainty
when relevant to a result. Use visual inspection of relevant pages to check
layout-dependent interpretations. Results available only in a chart or with
ambiguous number-to-label associations should be flagged for review.

### Florida assessment documentation

Extract definitions, measurement scales, population restrictions, and
interpretation rules as documentation linked to D002. These definition records
support interpretation of the school results; they are not additional school
observations or an independent study.

## Division between code and model interpretation

Code should handle file parsing, tabular values, sampling, identifiers,
calculations, and deterministic validation. Document reading should first
produce text and layout with source locations. A model can then interpret
bounded passages or tables together with the surrounding context and return
structured evidence records.

Model interpretation can help identify how engagement was measured, which
population a result describes, whether a number is a group statistic or an
estimated difference, and which intervention and comparison it concerns. Save
the model and prompt versions and retain the evidence supporting each
interpretation. Missing information stays missing, and ambiguous interpretations
become review items.

The v3 paper pilot uses OpenAI `gpt-6.2-sol` with a versioned extraction prompt
and bounded correction calls. The original v1 planning pilot retains its null
model and empty prompt list as an historical snapshot. Version 4 application
consumes accepted paper evidence deterministically without model calls.

## Validation and review

Create a small manually checked reference set spanning dataset values, source
definitions, study context, performance, and engagement. Compare extracted
records with the original cells or relevant rendered PDF pages. Model-reported
confidence alone does not establish correctness.

Checks should cover:

- Traceable source locations and numerical agreement with the source.
- Preserved school identifiers, correctly associated grouped headers, and a
  separate classification for the state total.
- Valid counts and percentage scales, with rounding and suppression handled
  according to the source notes.
- Deterministic student selection and retention of the selected students' rows
  within the chosen KDD partition.
- Correct association of study results with populations, comparisons, outcome
  definitions, time points, and uncertainty where reported.
- Missing values, unresolved mappings, and engagement proxies that remain
  explicitly identified.
- Coverage accounting for selected inputs and relevant extraction targets as
  extracted, excluded with a reason, or unresolved.

Performance measures and engagement measures remain separate. A source that
reports only one outcome family must not acquire invented values for the other.

## Proposed extraction artifacts

These artifact names and schemas are proposals to finalize during implementation.
The implemented first pass uses `field_profiles`, `source_mappings`,
`change_proposals`, `taxonomy_candidate`, and `review_report`. It retains
source-backed profiles rather than exporting all original observation rows.
The paper executor additionally produces `paper_packets`, `paper_evidence`
and `model_responses`, with source-checked study records and reported results.
The artifacts below describe the broader extraction workflow still to complete.

| Artifact | Contents |
| --- | --- |
| `field_catalog.json` | Source field labels, measure definitions, units, missing-value conventions, documentation links, and supported observation contexts. |
| `observations.jsonl` | Selected dataset observations with original values, parsed representations, observation metadata, and source locators. |
| `study_evidence.jsonl` | Study context, definitions, comparisons, reported statistics or estimates, and supporting passages or table references. |
| `extraction_report.json` | Source and record counts, sampling results, exclusions, missingness, validation results, and review items. |

The output should support inspection before taxonomy discovery. It should not
silently merge cross-source aliases, pool incompatible observations, or treat
descriptive associations as independently established causal effects.

## Integration with the run specification

Implement extraction as a stage of the discovery workflow. Add its artifacts
to an updated editable pilot specification, include the reader code and real
prompt files, and create a new frozen run. Keep the existing prepared run as its
original snapshot.

Use the run's source hashes and sampling settings, and register extraction
artifacts with their hashes and validation report. Define extraction-stage
progress separately from full discovery-run completion: producing evidence
does not satisfy the later taxonomy candidate and review deliverables. The
existing lifecycle commands record events; a new entry point must perform the
actual extraction work. Artifacts can remain local until the database
persistence workstream is implemented.

## Implementation order and completion criteria

The sequence below is the original broader four-source target. The separate
dataset and two-paper executors now implement the readers, sampling, bounded
model interpretation, validation and run artifacts for their respective pilots.
Supporting-document interpretation, row exports and a combined four-source
workflow remain planned.

1. Define the shared context, record payloads, source locators, and reference
   examples.
2. Implement the Florida and KDD readers and the deterministic sampling rule.
3. Implement document reading and bounded model interpretation for the paper
   and supporting documentation.
4. Add validation, review output, and run integration, then execute and inspect
   the four-source pilot.

The milestone is complete when the pilot produces inspectable evidence from
all four selected files, the checked reference cases agree with their sources,
the sample and exclusions are accounted for, unresolved items are explicit,
and the artifacts are linked to the exact run configuration. Taxonomy discovery
can then consume that reviewed evidence.
