# Algebra I evidence pipeline roadmap

Planning checkpoint: December 2, 2026, America/Los_Angeles.

The goal is to turn selected Algebra I datasets and research papers into a
versioned taxonomy and consistent datasets for studying performance and
engagement. The run specification layer is implemented. Evidence extraction is
the next build; its proposed approach is recorded in the
[extraction plan](EVIDENCE_EXTRACTION.md).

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

The run specification implementation is in commit `69c082d`, with 28 tests
passing at the last implementation check. It provides:

- Explicit source selection, scope, sampling rules, extraction settings, and
  slots for model and prompt configuration.
- Input hash checks and frozen specification, manifest, code, prompt, and
  application-taxonomy snapshots when configured.
- Discovery and application modes, with a finalized taxonomy version and hash
  required for application.
- Duplicate-safe run creation, status history, retry counts, and hashed output
  receipts.

The current pilot record is `prepared`, with verified inputs and no generated
evidence, taxonomy, or dataset. Its model and prompt settings are unset.
The CLI records work but does not execute extraction or model calls. Run records
currently live locally; database persistence is a later workstream. See
[run specification usage](../RUNS.md) for the implemented commands.

## Build sequence

| Step | Workstream | Deliverable | Status |
| --- | --- | --- | --- |
| 1 | Run specification and tracking | Reproducible input contract, snapshots, lifecycle, and artifact records. | Implemented locally. |
| 2 | Evidence extraction | Field catalog, dataset observations, study evidence, and extraction report. | Planned; next build. |
| 3 | Taxonomy discovery and reconciliation | Candidate variables, definitions, categories, aliases, and review items. | Planned. |
| 4 | Review and finalization | Recorded accept, rename, merge, split, or reject decisions and a finalized taxonomy version. | Planned. |
| 5 | Application and dataset generation | Values mapped to the fixed taxonomy and analysis datasets with compatible X and Y definitions. | Planned. |
| 6 | Database persistence and validation reporting | Relational evidence and taxonomy storage, dataset/run relationships, and coverage and quality reports. | Planned. |

Database design should be informed by the extraction contracts. The first pass
should demonstrate the full sequence on a bounded pilot before expanding to
the rest of the collection.

## Current pilot configuration

The [editable pilot spec](../run_specs/pilot_discovery.json) selects:

| Source | Role in the pilot |
| --- | --- |
| D002, Florida Algebra I school results | School aggregates, with the state total identified separately. |
| D003, KDD Algebra I tutor records | Student problem-step observations from the training partition; a seeded sample of up to 100 distinct students, retaining their rows. |
| P005, Algebra I credit-recovery research brief | Study context, performance and engagement measures, and reported results. |
| D002_DOC1, Florida assessment fact sheet | Definitions and interpretation context for D002. |

This is a pipeline test, not a representative national sample. Florida school
codes, anonymous tutor students, and paper participants are not assumed to be
joinable. Supporting documentation is not an independent study.

## Next milestone and open choices

The next milestone is reviewed extraction from the four pilot files: source
fields and values, observation types, source locations, study context and
reported results, plus a report of exclusions and unresolved items. Taxonomy
discovery will consume those artifacts afterward.

The next design foundation includes the taxonomy structure and discovery loop
alongside the extraction record contract. The
[taxonomy discovery design](TAXONOMY_DISCOVERY.md) and
[empty seed](../taxonomies/empty.json) are drafts; validation and discovery
execution remain to be implemented.

The extraction record schemas, exact reader dependencies, model/provider and
version, prompts, execution limits, and extraction-stage execution interface
remain to be chosen during that build. The
[extraction plan](EVIDENCE_EXTRACTION.md) captures the proposed strategy and
completion criteria. Detailed taxonomy review tooling and database schema
choices belong to their respective later workstreams.
