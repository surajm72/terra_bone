# Algebra I taxonomy structure and discovery method

Planning checkpoint: December 3, 2026, America/Los_Angeles.

Status: the [dataset discovery pipeline](../DISCOVERY.md) implements taxonomy
validation, an [empty seed](../taxonomies/empty.json), field profiling, matching
of labels and known aliases, provisional additions, evidence links, and review
reports. The [paper path](../PAPER_DISCOVERY.md) adds model interpretation,
study-definition records and schema-2 per-finding support/confidence. Its local
execution tests and the real two-paper OpenAI pilot pass. The paper candidate
has 38 variables and 17 enumerated values; three joint outcome groupings remain
unresolved for review. Explicit
merge reconciliation is implemented in
[the first-version contract and usage](../MERGING.md). Its four-source candidate
retains 69 definitions, with 24 comparisons and no unsupported merges. Split
operations remain planned.
The full loop below describes both that implementation and the broader
review workflow.

December 14, 2026: a research-informed [concept seed draft](INITIAL_TAXONOMY.md)
now defines 80 candidate concepts, measurement metadata and a separate unfitted
causal prior. Proposed links cover all 50 variables in the current three-source
pilot without changing their operational definitions. This concept catalog is
consumed by the new [seed discovery stage](../SEED_DISCOVERY.md), which attaches
concept/domain links to a schema-4 operational taxonomy after source reconciliation.

The companion [value-domain registry and checker](../VALUE_DOMAINS.md) define
provisional starting types, units, numeric bounds and category policies for all
80 concepts and 16 metadata fields. They support explicit measurement checks and
versioned revisions without overwriting the input seed. The new stage calls these
checks on source profiles and applies explicit review decisions. Source-specific
scale/category definitions, semantic review and exhaustive row checking remain required.

Discovery will accept a base taxonomy, which can be empty, and produce a new
candidate version. It will read evidence, compare meanings, and record proposed
changes while processing the selected sources. The input taxonomy remains
fixed; intermediate changes belong to a working candidate and its checkpoints.

This expands the [pipeline roadmap](PIPELINE.md) and complements the
[extraction plan](EVIDENCE_EXTRACTION.md). Extraction and discovery can run in
successive batches, with distinct outputs: extracted evidence retains source
meanings and values, while discovery proposes canonical definitions and
mappings. Extraction coverage must not be limited to variables already present
in the working taxonomy.

## Base structure

The taxonomy schema defines the permitted structure before discovery. Discovery
populates and revises its contents. Changes to the schema itself require an
explicit schema version change.

The initial document is:

```json
{
  "schema_version": 1,
  "taxonomy_id": "us-algebra-i",
  "version": "seed-v1",
  "status": "seed",
  "base_version": null,
  "outcome_families": ["performance", "engagement"],
  "variables": []
}
```

`taxonomy_id` identifies the taxonomy across versions. `version` identifies a
particular artifact; `base_version` records its predecessor where applicable.
The run contract will additionally pin the input artifact's file hash.

The proposed taxonomy lifecycle is `seed`, `candidate`, and `finalized`.
These are distinct from the processing run's lifecycle. Finalized versions can
be used for application. Version 4 also supports an explicit provisional policy
for a candidate, preserving its review status and flagging unresolved mappings.
An empty seed supplies the structure and the
established outcome families without predeclaring discovered variables.

## Variable definitions

Each variable should have a stable ID that survives a rename. The following
fields describe the contract implemented in [taxonomy.py](../taxonomy.py).

| Field | Meaning |
| --- | --- |
| `id` | Stable variable identifier, separate from its editable name. |
| `name` | Canonical name. |
| `definition` | Meaning and inclusion or exclusion boundaries. |
| `data_type` | Proposed choices: continuous numeric, integer, boolean, categorical, ordinal, text, datetime, or unresolved while discovery is in progress. |
| `unit` | Measurement unit where relevant; distinguish unknown from not applicable. |
| `unit_status` | Whether the unit is known, unknown, or not applicable. |
| `measurement_context` | Instrument, aggregation, denominator, scale, or other conditions needed to interpret and compare the measurement. |
| `outcome_family` | Performance or engagement where supported; otherwise unset. This does not permanently assign the variable to X or Y. |
| `observation_levels` | Levels supported by its evidence, retaining measurement differences between levels. |
| `record_kinds` | Whether supporting records are source rows, events, or aggregate statistics. |
| `role` | Identifier, context, measure, or unknown; identifiers remain text. |
| `categories` | Stable category IDs, canonical labels, definitions, and explicit ordering for ordinal variables. Numeric variables do not enumerate every possible number. |
| `aliases` | Alternate variable labels with scope and supporting evidence. Category aliases belong to the relevant category. |
| `evidence_refs` | References to extracted definitions, fields, passages, and measurements supporting this variable. |
| `review_status` | Whether the definition or change is provisional, reviewed, or unresolved. |

Aliases need their original label, relevant source or context restrictions, and
supporting evidence. Similar spelling alone does not establish an alias.
Measurement conversions require explicit transformations and must not be
represented as simple label aliases. Different instruments or aggregation levels
can describe related concepts while requiring distinct variable definitions.

## Associated discovery artifacts

Keep the taxonomy, source mappings, and change history distinguishable:

| Artifact | Responsibility |
| --- | --- |
| Candidate taxonomy | Current proposed canonical variables, types, units, categories, and aliases. |
| Source mappings | Links from original fields and values to proposed canonical IDs, including scope, evidence, transformations, and unresolved matches. |
| Change proposals and decisions | Requested changes, their rationale, supporting evidence, review state, and recorded decisions. |
| Checkpoint and review report | Working state, processed evidence, unresolved items, and information needed to resume or review. |

Mappings use stable IDs rather than copying editable names. Merging or splitting
definitions must preserve identifier lineage and record the affected mappings.
The observation values themselves remain in the evidence or dataset artifacts.

## Discovery loop

1. Load and verify the selected base taxonomy and input manifest. Create a
   working candidate that records its base version.
2. Read the next evidence batch. Preserve the extracted source fields,
   definitions, values, populations, measurement context, and source locations.
3. Compare candidate concepts with the working taxonomy. Check definitions,
   measurement context, units, observation level, and category meanings as well
   as labels. An existing approved mapping may be reused within its scope.
4. Produce explicit proposals: match an existing definition, add a variable,
   add a category, add an alias, revise a definition, merge, split, or leave an
   item unresolved. Each proposal identifies its evidence and rationale.
5. Validate proposal structure and references in code. Record provisional
   additions in the candidate. Ambiguous equivalences, merges, splits, and
   changes that alter existing meanings become review items before affected
   mappings are accepted. Model similarity alone does not approve a change.
6. Save a checkpoint of the candidate, proposals, mappings, and processed
   evidence so the run can resume and decisions can be inspected.
7. After processing the selected inputs, reconcile the complete candidate and
   revisit earlier mappings affected by later discoveries. Reaching the end of
   the input does not by itself resolve outstanding semantic conflicts.
8. Review the candidate and record accept, rename, merge, split, or reject
   decisions. Finalize a new version once required definitions and conflicts
   have been addressed; remaining unmapped evidence stays explicitly unresolved.

For the first pass, review the proposed taxonomy before application. Working
candidate updates are provisional and must not silently overwrite finalized
definitions. Preserve model and prompt versions alongside the evidence and
decision records.

## Discovery and analysis

The loop grows the vocabulary and source mappings while files are processed.
Estimating associations or causal effects is separate analytical work. A paper
can supply a reported estimate as evidence, but discovering a variable or alias
does not estimate its effect on performance or engagement.

After review, application uses the finalized taxonomy across the selected
evidence to build a consistent dataset. This ensures that records processed
early and late in discovery use the same approved definitions and mappings.
The [implemented paper application path](../APPLICATION.md) can also pin a
candidate for a clearly marked provisional dataset. It makes no new semantic
discoveries, and keeps ambiguous mappings visible.

## Run integration

Run-specification version 2 pins its base taxonomy under
`discovery.base_taxonomy`, including path, version, and hash. Use the empty seed
for a first run and a reviewed or finalized version for subsequent discovery.
The implementation also accepts a candidate being refined. Existing version 1
specifications and frozen records remain supported.

The existing `taxonomy` reference remains the finalized taxonomy required for
application. Both discovery versions retain `taxonomy: null`; version 2 supplies
the base through its separate discovery configuration. See
[dataset discovery usage](../DISCOVERY.md) for executable examples.

## Next implementation milestone

The contract, validator, basic resolver, sample selection, and dataset readers
now have executable examples and tests, including the paper path. Next,
review the per-source context inventories and shared candidate before expanding
dataset construction. Explicit reconciliation, review decisions and application
of merge lineage are implemented. Split
operations and broader document coverage follow this first pass.
