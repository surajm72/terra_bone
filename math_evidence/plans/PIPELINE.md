# Algebra I evidence pipeline roadmap

Planning checkpoint: December 7, 2026, America/Los_Angeles.

**Current checkpoint, December 21, 2026** — Start with the [end-to-end workflow](../WORKFLOW.md).
The [reviewed pilot](../examples/readiness/three_source_report.md) adds
source-verified study counts, 20 provisional identity decisions, a cohort
register, question-specific priors, weight sensitivity and 11 source-reference
cases. The [research plan and TODOs](RESEARCH_AREAS.md) cover the four
research areas, the next corpus and outstanding statistical work. No graph
has been fitted. Earlier notes below describe prior checkpoints.

December 21, 2026 — [Evidence synthesis and metric definitions](../EVIDENCE_SYNTHESIS.md)
now follow assessment. The [comparison report](../examples/synthesis/three_source_report.md)
keeps 21 assignment comparisons, seven descriptive grade differences and two
unadjusted school associations separate. Setting coverage and distance,
design checks and weighted control coverage have deterministic calculations
and qualitative drafts. Twenty-four draft reviews cover 30 estimates. Human
review is pending. There are no independent replications of an exact comparison
and no pooled estimates. Earlier implementation notes describe their own stages.

December 21 implementation update: [evidence assessment](../EVIDENCE_ASSESSMENT.md)
now reads a frozen analysis dataset and indexes X/Y evidence without assigning
package effects to proposed mechanisms. The [pilot report](../examples/assessment/three_source_report.md)
includes 28 differences from 22 paper findings, four descriptive standardized
differences and two explicitly selected, unadjusted school associations.
No comparable contrast has multiple studies or linked sampling uncertainty.
The next milestone is to review a specific assignment question, recover
contrast-level precision and outcome denominators where available, and add
independent comparable evidence. Decide on control requirements, risk of bias
and target settings before considering synthesis or changes to the causal graph.

December 16 implementation update: [analysis preparation](../ANALYSIS_DATASETS.md)
now consumes the concept-enriched three-source application dataset. It preserves
all 2,209 evidence records and creates 13,516 outcome cases in 56 source/study
segments, with covariate coverage, study/finding design roles and explicit
student-to-classroom aggregation support. The real pilot has school rows and
paper summaries, so aggregation is verified with separate synthetic student
fixtures. Missing measurements and latent hypotheses remain separate. Intervention
assignment, received treatment and candidate instruments have distinct roles;
none automatically certifies a causal effect. Earlier counts below are historical.

The goal is to turn selected Algebra I datasets and research papers into a
versioned taxonomy and consistent datasets for studying performance and
engagement. Run tracking and a first deterministic dataset discovery pipeline
are implemented. The [working executor](../DISCOVERY.md) profiles raw datasets
and produces a candidate taxonomy and review artifacts. The
[paper executor](../PAPER_DISCOVERY.md) implements PDF evidence, OpenAI
interpretation and result-level confidence. Its real two-paper OpenAI run
completed with 3 study records, 32 findings, 38 candidate variables and 17
enumerated values. The
broader evidence workflow remains in the [extraction plan](EVIDENCE_EXTRACTION.md).

## Final goal

A manifest identifies the exact source files for a run. Versioned code, models,
prompts, and settings process those files into traceable evidence. Discovery
uses that evidence to propose a taxonomy. Review produces a finalized taxonomy
version, which application uses to build consistent datasets.

The main outputs are:

- A taxonomy with stable variable IDs, names, definitions, types, units, allowed
  categories, and aliases where applicable.
- A data model relating sources, studies, observations, variables, measurements,
  reported estimates, and their provenance.
- Analysis datasets whose X variables and Y measures use that taxonomy, with
  compatible observation levels and measurement definitions.
- Run records and validation reports that explain which inputs and decisions
  produced each output.
- Versioned statistical results and an evidence-linked graph, followed by a
  larger reviewed graph suitable for a presentation once the pilot works.

The taxonomy describes variable meanings. Analysis of the evidence determines
relationships with outcomes. Claims about causal effects additionally depend
on study design, assumptions, populations, and uncertainty.

## Established design decisions

### Research-informed concept seed and a separate causal prior

December 14, 2026: drafted the [initial variable catalog](INITIAL_TAXONOMY.md)
with 80 candidate concepts (45 core, 35 extensions), 16 measurement/provenance
fields and two derived-analysis definitions. The separate prior contains 15
time-indexed nodes and 25 hypothetical relationships, including a proposed
previous grades → posttest relationship whose interpretation is deferred to
analysis. The drafts distinguish proposed variables from observed measurements
and established effects.

Concept-link proposals cover the current 50 operational variables: 39 construct
links, six package/composite review items and five metadata links. Sharing a
concept does not merge instruments, scopes or values. Pretest availability is
measurement metadata; baseline achievement is a measured construct. Teacher
ratings require instrument, rater, date and separation from target outcomes.

The [seed discovery stage](../SEED_DISCOVERY.md) now consumes the catalog and
proposed value domains after source reconciliation. A v7 recipe freezes these
inputs, generates concept/profile proposals, applies explicit reviewed extensions
and saves a schema-4 candidate. The existing application and taxonomy storage
paths accept that enriched document. The real pilot retains 50 operational
variables, proposes 50 links covering 30 concepts, and preserves all 2,209 records
in the local application check. Review remains pending; no real-source extension
has been approved. Next, review definitions, links and measurement domains before
source/design-specific analysis. The causal prior guides questions and assumptions;
fitting data cannot automatically prove the graph or an absent edge.

### Separate discovery from application

Discovery can propose new variables, categories, and alias relationships.
Review finalizes a taxonomy version. Application uses a fixed version; new or
ambiguous values become review items rather than silently changing that version.
Later discoveries can lead to another version and a new application run.
Discovery will take a base taxonomy, initially empty, and produce a candidate
without overwriting its input. The proposed structure and update loop are
recorded in the [taxonomy discovery design](TAXONOMY_DISCOVERY.md).

### Preserve distinct outcome measures

Performance and engagement are outcome families. Test scores, course passing,
grades, attendance, participation, and survey measures retain their own
definitions, scales, populations, and time points. Behavioral proxies must be
labeled as proxies. A source does not need to report both outcome families.

### Describe the observation explicitly

Each observation needs structural metadata in addition to its measured values.

| Metadata | Meaning | Examples |
| --- | --- | --- |
| `observation_level` | Who or what was measured | Student, classroom, school, district, state. |
| `record_kind` | What the record contains | Event, aggregate statistic, reported effect estimate. |
| Identifiers and observation grain | Which unit and measurement occasion the record represents | Student plus problem step; school plus year and subgroup; study sample plus comparison, outcome, and time point. |

For a paper, retain the underlying measured unit along with the sample, study,
and comparison context. A reported estimate does not create individual student
records. One taxonomy can describe several kinds of evidence, while analysis
datasets select compatible observations.

### Preserve source evidence during normalization

Canonical values can combine confirmed semantic aliases within their relevant
variable and context. Keep original labels, values, units, and exact source
locations. Uncertain equivalences require review. Combining labels does not
automatically combine observations or establish that samples are independent.
Missing and suppressed values remain distinguishable from zero.

### Outcome comparison groups and cross-source pooling

December 7 decision: add [outcome comparability metadata](../OUTCOME_COMPARABILITY.md)
to discovery/application before analysis. Outcome definition, observation grain,
aggregation level, value form, unit and measurement occasion describe provisional
comparison groups. Sample size is separate; a study with 1,000 participants is
not a school record solely because of its N.

Equivalent X/Y taxonomy definitions do not establish environmental comparability.
Keep source/study partitions and reported covariate links. Dataset/metrics work
must explicitly decide whether to retain separate metrics, stratify, aggregate,
partially pool or synthesize results, based on population/setting, control sets,
estimands, clustering, overlap and uncertainty. These are deferred analysis
decisions, not additional taxonomy merges. Default cross-source pooling remains
not assessed. Record each later decision and its assumptions with that
dataset/analysis version.

The first implementation is complete: new discovery profiles describe outcome
levels/grain, and application adds provisional measurement buckets, separate
sample-size meanings and a comparison inventory. The comparison-aware paper
dataset has 38 source/study buckets, 19 unresolved outcome estimates and 60
supporting statistics; all original values and control-variable links remain.
Cross-source environmental and adjustment-set decisions are still deferred as
specified above.

### Keep the storage model stable as the taxonomy grows

Raw files remain in Supabase Storage. The planned relational layer will store
taxonomy versions, evidence, normalized values, run relationships, and provenance
in Postgres. Treat the evolving taxonomy as versioned metadata within that model;
adding a variable should normally add metadata and values rather than require a
new database column. Exact database tables remain to be designed.

## Current implementation

The source collection has 3 datasets, 10 papers or reports, and 4 supporting
documents. The [manifest](../manifest.json) records source information, file
hashes, local cache paths, and Supabase references. See the
[collection overview](../MANIFEST.md) for coverage and interpretation limits.

The original run specification implementation is in commit `69c082d`. It provides:

- Explicit source selection, scope, sampling rules, extraction settings, and
  slots for model and prompt configuration.
- Input hash checks and frozen specification, manifest, code, prompt, and
  application-taxonomy snapshots when configured.
- Discovery and application modes, with a finalized taxonomy version and hash
  required for application.
- Duplicate-safe run creation, status history, retry counts, and hashed output
  receipts.

The original four-source pilot record remains `prepared`, with model and prompt
settings unset. A separate version 2 dataset pilot now executes Florida and KDD
readers, the seeded student sample, field profiling, taxonomy construction,
context-aware label and known-alias matching, and review reporting. Its processing
run can complete while its taxonomy remains a candidate requiring review.

The [dataset executor](../DISCOVERY.md) makes no model calls. Generic semantic
synonyms are not inferred automatically. Source profiles, mappings, proposals,
and a candidate taxonomy are generated. The separate paper executor can produce
study/result evidence and schema-2 taxonomy support. Its real pilot passed
source checks, representative reference checks and completed replay.
The [application executor](../APPLICATION.md) now consumes a pinned taxonomy and
completed paper discoveries, produces canonical study-evidence records and an
analysis-input inventory, and stores the dataset in Supabase with exact readback
verification. The pilot has 291 records: 2 sources, 3 studies, 32 findings,
97 variable-role links and 157 reported statistics. The taxonomy and dataset
remain explicitly provisional. Raw tabular observation exports remain planned.
Full run directories stay local; generated paper datasets and taxonomy versions
are persisted in Postgres. See [run specification usage](../RUNS.md).

## Build sequence

| Step | Workstream | Deliverable | Status |
| --- | --- | --- | --- |
| 1 | Run specification and tracking | Reproducible input contract, snapshots, lifecycle, and artifact records. | Implemented locally. |
| 2 | Evidence extraction | Field catalog, dataset observations, study evidence, and extraction report. | Dataset profiles and sampling implemented. Two-paper OpenAI pilot completed with source-checked study/results evidence. Row exports remain planned. |
| 3 | Taxonomy discovery and reconciliation | Candidate variables, definitions, categories, aliases, and review items. | Per-source inventories and v5 context-based reconciliation implemented. Four-source pilot retains 69 definitions and nominates 24 pairs; no unsupported merges applied. |
| 4 | Review and finalization | Recorded accept, rename, merge, split, or reject decisions and a finalized taxonomy version. | Context annotations and merge/related/different/defer review files implemented. Splitting and full finalization tooling remain planned. Explicit provisional application preserves review states. |
| 5 | Application and dataset generation | Values mapped to the fixed taxonomy and analysis datasets with compatible X and Y definitions. | Paper/tabular adapters and concept-enriched application implemented. Analysis views add source/study segments, coverage/design profiles and explicit classroom rollups. |
| 6 | Database persistence and validation reporting | Relational evidence and taxonomy storage, dataset/run relationships, and coverage and quality reports. | Original and analysis datasets and taxonomy versions use immutable Supabase imports and exact readback verification. |
| 7 | Statistical analysis and graph generation | Analysis eligibility checks, justified estimates and uncertainty, and graph links backed by specific study results. | v9 computes estimates and linked precision. v10 adds design checks, review and gated exploratory pooling. Causal estimation and graph fitting remain open. |
| 8 | Scale and presentation | Expanded source coverage, manual taxonomy refinement, sensitivity checks, and a graph exported for presentation. | Planned after the complete pilot. |

Database design should be informed by the extraction contracts. The first pass
should demonstrate the full sequence on a bounded pilot before expanding to
the rest of the collection.

## Current pilot configuration

The broader [original pilot spec](../run_specs/pilot_discovery.json) selects:

| Source | Role in the pilot |
| --- | --- |
| D002, Florida Algebra I school results | School aggregates, with the state total identified separately. |
| D003, KDD Algebra I tutor records | Student problem-step observations from the training partition; a seeded sample of up to 100 distinct students, retaining their rows. |
| P005, Algebra I credit-recovery research brief | Study context, performance and engagement measures, and reported results. |
| D002_DOC1, Florida assessment fact sheet | Definitions and interpretation context for D002. |

The runnable [dataset pilot](../run_specs/dataset_discovery.json) selects D002
and D003. It starts from the empty taxonomy and produces field profiles,
mappings, change proposals, a candidate taxonomy, and review reports. The
[synthetic example](../examples/discovery/run.json) demonstrates categorical
values and reviewed aliases without treating fixture values as research data.

This is a pipeline test, not a representative national sample. Florida school
codes, anonymous tutor students, and paper participants are not assumed to be
joinable. Supporting documentation is not an independent study.

## Next milestone and open choices

Completed the three-source reset with P005/P007 and Florida D002. Added the
tabular observation adapter, archived old generated versions through the
management CLI, and ran discovery, reconciliation and application. The
[mixed evidence dataset](../MIXED_DATASETS.md) is stored and fully readback-verified:
50 candidate variables, 19 pending merge proposals, zero proven merges,
32 paper findings and 1,917 school observations across 45 provisional outcome
buckets. Raw sources and recovery backups remain intact.

The [analysis views](../ANALYSIS_DATASETS.md) and [first metric suite](../EVIDENCE_SYNTHESIS.md)
are implemented. Next, prioritize taxonomy matches relevant to one target
comparison, verify source identities and outcome definitions, and find an
independent replication. Follow the [scale-up checklist](../EVIDENCE_SYNTHESIS.md#before-a-larger-analysis)
before expanding the corpus or fitting the causal graph.

Experiment iteration tooling: implemented the [management CLI](../MANAGEMENT.md)
to list local/stored versions, inspect dependencies, preview cleanup, quarantine
local runs, back up/remove selected stored versions, restore and purge trash.
Preserve source files and immutable retained experiments. Actual cleanup uses
explicit target plans; building the tooling does not select existing research
results for deletion.

The management CLI is implemented and verified. It lists 20 local runs, 4 local
datasets and 9 local taxonomies, plus 3 stored datasets and 2 stored taxonomy
versions. Saved plans support dependency-aware cleanup, verified remote backups,
local quarantine, restore and permanent recovery-data purge. The hosted synthetic
delete/restore test preserved all existing research versions. A preview for the
five failed local runs is prepared but unapplied.

December 7 sequencing update: implement [source-taxonomy reconciliation](../MERGING.md)
before expanding dataset construction or implementing analysis. Discover a local
candidate for each source, retain structured identity context separately from
provenance, reconcile the paper and tabular candidates with evidence-backed merge
decisions, review the shared candidate, then build datasets against its pinned
version. Related measurements can share a relationship while keeping their IDs.
Unknown context and similar names alone cannot authorize equivalence.

That first reconciliation pass is implemented: the shared candidate includes all
69 definitions from D002/D003/P005/P007, with 24 candidate comparisons and no
proven equivalences yet. The existing extraction formats leave required identity
dimensions unknown, so the merger preserves the definitions for source-backed
review. Schema-3 lineage is accepted by the paper builder; an in-memory check
retained all 291 records and all 157 statistics. Next, review context and mapping
decisions, then implement tabular observation exports and build datasets against
the pinned shared vocabulary before statistical/graph work.

The agreed target sequence is discovery, a taxonomy sanity check, dataset
generation, database storage, statistical analysis, and graph generation. Once
a basic version works end to end, expand the source collection, refine the
taxonomy through manual vetting, and produce the presentation graph.

Dataset application and persistence for the existing P005/P007 evidence are
implemented in [the v4 application path](../APPLICATION.md). The current
original dataset is `dataset-7c6e5179f0715cf2da8f03f6`; it uses the explicit
`allow_provisional` taxonomy policy. Reconciliation across the paper and raw-data
discoveries is implemented in [version 5](../MERGING.md). Statistical input
completion/eligibility and the first evidence-linked graph follow dataset
construction against that shared vocabulary. Broader
taxonomy review can proceed incrementally. For the pilot, prepare a small reviewable set of variable,
category and alias decisions, pin the accepted scope to an immutable version,
and keep excluded or unresolved definitions in the discovery candidate. A
pilot approval is scoped to those definitions and sources. It does not certify
the entire growing taxonomy or the scientific conclusions.

The latest comparison-aware paper dataset is
dataset-dd1657996e11e2641333818e, built by application-a09c7457a652afe4be961166
against the shared 69-variable candidate. Its 291 records were stored and read
back exactly. The [outcome comparability guide](../OUTCOME_COMPARABILITY.md)
records the bucket policy and the deferred source-environment/control-set work.

Older application contracts require a finalized taxonomy. Version 4 can use an
explicitly provisional candidate with corresponding dataset review status;
`require_finalized` remains available. A candidate is not silently relabeled
finalized. The three unresolved multivariate
outcome groupings and the unranked dropped-grade category require explicit
handling before affected records enter a scalar analysis dataset.

### First end to end pilot

1. Record the pilot taxonomy decisions and pin the selected version and hash.
2. Build typed study, arm, comparison and measurement records from the existing
   paper evidence. Preserve X roles, canonical values, Y definitions, time
   points, populations, reported statistics, adjustments, sample-size meaning,
   uncertainty, citations and original values. The paper output remains at
   study/comparison level; it does not manufacture participant observations.
3. Persist the taxonomy version, dataset version, records, mappings and run
   relationships in Supabase. Repeating the same input must be duplicate-safe.
   Read the stored data back and verify counts and content against the local
   dataset artifact.
4. Produce an analysis-readiness report. Check comparable measures, effect and
   variance availability, missing information, overlapping samples, repeated
   outcomes and multi-arm comparisons. Keep unavailable quantities missing.
5. Run justified analyses and save their inputs, methods, estimates, uncertainty
   and eligibility decisions as an analysis version.
6. Build a small graph from the stored analysis and evidence. Each link retains
   its study/comparison references, direction, estimate and uncertainty where
   available, population, timing, and evidence classification. Distinguish
   experimental comparisons, associations, hypotheses and tests with no clear
   difference. Retain the scope of bundled treatments.
7. Verify the complete path, then expand coverage and generate presentation
   exports with the same underlying graph data and provenance.

The dataset-builder deliverable now consumes a discovery run and pinned
taxonomy version, stores a queryable dataset, and verifies a round trip from
the database. Reconciliation, raw-dataset observations, initial analysis and
the local evidence review are complete for the pilot. The fitted graph remains open.

### Statistical and causal scope

The current pilot has 32 findings from three studies; these findings must keep
their shared study/sample structure. They are not 32 independent studies.
Repeated outcomes and multiple comparisons require appropriate analysis rather
than being counted as independent replications. Effect measures and required
inputs depend on outcome type. See [Cochrane Chapter 6](https://www.cochrane.org/authors/handbooks-and-manuals/handbook/current/chapter-06).

The accepted pilot records currently contain no standard-error or
confidence-interval entries and no outcome-specific sample-size statistics.
Some arm counts and standard deviations are reported elsewhere in the records
or source papers. The builder must structure and validate usable inputs or
report them missing before quantitative synthesis. Any derived statistic needs
its formula, inputs and assumptions recorded. The custom evidence-confidence
index is an annotation; it is not a sampling variance or an automatic
statistical weight.

For the pilot, the graph should synthesize reported comparisons with explicit
causal/evidence status. Causal interpretation requires well-defined questions,
appropriate study designs and identification assumptions; statistical analysis
alone does not establish a full causal structure. See [Hernan's discussion of
causal methodology](https://hsph.harvard.edu/profile/miguel-hernan/). Later graph
estimation from raw observational datasets is a separate analysis path with
its own assumptions and validation requirements.

Eleven representative source checks have passed for the paper extraction; this
is not a formal risk-of-bias review. Cross-study aliases, canonical units,
measurement compatibility and the confidence rubric remain manual review
topics as coverage grows.

The next design foundation includes the taxonomy structure and discovery loop
alongside the extraction record contract. The
[taxonomy discovery design](TAXONOMY_DISCOVERY.md) and
[empty seed](../taxonomies/empty.json) now have a validator and a deterministic
dataset implementation. The broader proposal/review method remains partly planned.

Paper schemas, the initial model, prompts, execution limits and confidence
rubric are implemented and documented in [paper discovery](../PAPER_DISCOVERY.md). The
[extraction plan](EVIDENCE_EXTRACTION.md) captures the proposed strategy and
completion criteria. Detailed taxonomy review tooling and database schema
choices belong to their respective later workstreams.
