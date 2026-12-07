# Algebra I evidence pipeline roadmap

Planning checkpoint: December 7, 2026, America/Los_Angeles.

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
Row-level normalized datasets
are not generated. Run records currently live locally; database persistence is a
later workstream. See [run specification usage](../RUNS.md) for tracking commands.

## Build sequence

| Step | Workstream | Deliverable | Status |
| --- | --- | --- | --- |
| 1 | Run specification and tracking | Reproducible input contract, snapshots, lifecycle, and artifact records. | Implemented locally. |
| 2 | Evidence extraction | Field catalog, dataset observations, study evidence, and extraction report. | Dataset profiles and sampling implemented. Two-paper OpenAI pilot completed with source-checked study/results evidence. Row exports remain planned. |
| 3 | Taxonomy discovery and reconciliation | Candidate variables, definitions, categories, aliases, and review items. | Deterministic construction, known aliases and paper model proposals implemented. Merge/split tools remain planned. |
| 4 | Review and finalization | Recorded accept, rename, merge, split, or reject decisions and a finalized taxonomy version. | Planned. |
| 5 | Application and dataset generation | Values mapped to the fixed taxonomy and analysis datasets with compatible X and Y definitions. | Planned. |
| 6 | Database persistence and validation reporting | Relational evidence and taxonomy storage, dataset/run relationships, and coverage and quality reports. | Planned. |
| 7 | Statistical analysis and graph generation | Analysis eligibility checks, justified estimates and uncertainty, and graph links backed by specific study results. | Planned. |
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

The agreed target sequence is discovery, a taxonomy sanity check, dataset
generation, database storage, statistical analysis, and graph generation. Once
a basic version works end to end, expand the source collection, refine the
taxonomy through manual vetting, and produce the presentation graph.

The next implementation should build dataset application and persistence using
the existing P005/P007 evidence. Broader taxonomy review can proceed
incrementally. For the pilot, prepare a small reviewable set of variable,
category and alias decisions, pin the accepted scope to an immutable version,
and keep excluded or unresolved definitions in the discovery candidate. A
pilot approval is scoped to those definitions and sources. It does not certify
the entire growing taxonomy or the scientific conclusions.

The current application contract requires a finalized taxonomy. The pilot must
either use an explicitly reviewed, finalized subset or introduce an explicitly
provisional application mode with corresponding dataset status. A candidate
must not be silently relabeled finalized. The three unresolved multivariate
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

The immediate deliverable is a dataset builder that consumes a discovery run
and pinned taxonomy version, stores a queryable dataset, and verifies a round
trip from the database. The following deliverable is the first analysis and
graph run. Raw-dataset observation exports can then feed their own compatible
analysis views using the same versioning and provenance rules.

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
