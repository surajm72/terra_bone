# Reconcile source taxonomies

The [latest provisional review](examples/merging/three_source_review.json)
covers all 19 original proposals and one additional cross-source comparison.
The [reviewed recipe](run_specs/three_source_reviewed_merge.json) retains
50 variables, seven related pairs, 13 distinct pairs and no merges. The
decisions are by Codex and remain subject to human review. The [workflow](WORKFLOW.md)
shows how to carry them into the dataset and final report.

Implementation checkpoint: December 7, 2026. This stage comes before expanding
dataset construction or building statistical and graph tools.

The [current three-source rebuild](MIXED_DATASETS.md) uses P005/P007 and D002:
50 source definitions, 50 canonical variables, 19 proposed pairs and zero proven
merges. The default recipe pins these fresh discoveries. The earlier four-source
pilot below is historical and recoverably archived. Raw tabular application is
now implemented through run specification v6.

## First-version contract

Each selected source retains a local candidate taxonomy, its original field
profiles, and evidence. A separate deterministic reconciliation run consumes
completed, fingerprint-pinned dataset and paper discoveries. It produces one
candidate vocabulary, source-to-canonical variable/category mappings, proposed
matches, recorded decisions, and a review report. It does not re-extract sources,
call a model, modify earlier runs, or aggregate observations.

Source provenance is separate from identity context. The context has explicit
construct, instrument, scoring, population, timing, aggregation and scope dimensions;
each dimension records a known value, an unknown, or a supported not-applicable
assessment. Other reported measurement qualifiers remain part of the comparison.
Paper IDs are provenance; measurement boundaries in their descriptions remain
available to reviewers. Missing dimensions are not evidence of equivalence.

Automatic equivalence requires matching supported context, original definitions,
types, units, outcome families, observation levels, record kinds and complete
categorical domains. Similar labels only generate proposals. A review file can
add evidence-backed context and record merge, related, different or defer
decisions. Reviewed merges still cannot bypass contradictory units, instruments,
timing, populations, grain or category order. Transformations are outside v1.
Related variables retain separate IDs. All results remain candidates.

Canonical definitions retain source members and category lineage inside a
schema-3 taxonomy. Application must follow those recorded mappings, rather than
guessing from renamed labels. Existing schema-1/2 taxonomies and frozen runs stay
supported. A combined taxonomy does not make different source populations or
observation levels joinable.

The first real run will combine the existing D002/D003 and P005/P007 discoveries.
Its report must distinguish the number of imported definitions from proven
merges. Zero proven merges is a valid outcome when context is insufficient.

## Build and verification checklist

- Version-5 run recipe, verified discovery snapshots and immutable replay.
- Per-source taxonomy/context inventory and a unified schema-3 candidate.
- Conservative comparisons, explicit reviewed decisions and category aliases.
- Complete lineage, conflict checks across merged groups and application support.
- Tests for genuine equivalence, missing/conflicting context, categorical and
  ordinal ambiguity, rejected or related pairs, transitive conflicts, stale
  inputs, deterministic replay and downstream application.
- Run on the existing paper and dataset pilots; retain reviewable artifacts.

Raw tabular observation exports, statistical estimators and graph generation
remain later deliverables after this reconciliation stage.

## Run the shared pilot

From the repository root:

```sh
.venv/bin/python math_evidence/merge_taxonomies.py math_evidence/run_specs/taxonomy_merge.json
```

The version-5 recipe selects D002 (Florida school aggregates), D003 (KDD tutor
events), P005 (credit recovery) and P007 (example-based learning). It pins the two
completed discoveries by full fingerprints. Source hashes, registered outputs
and completed states are checked. The new run snapshots source taxonomies, field
profiles, mappings, upstream locks/states, implementation code and the review
file when supplied. It retains upstream sampling, including the original seeded
100-student KDD sample.

The executor uses the Python standard library and makes no model calls. Original
Excel files and PDFs are hash-checked, not reinterpreted. Paths in a recipe resolve
relative to its directory. Earlier specifications and frozen runs stay supported.

The verified pilot is reconciliation-0fa30eedc6cd793c8d91c45c, with taxonomy
reconciled-0fa30eedc6cd793c (schema 3, candidate):

| Source | Definitions |
| --- | ---: |
| D002, Florida | 12 |
| D003, KDD | 19 |
| P005, credit recovery | 19 |
| P007, example-based learning | 19 |
| Total | 69 |

The shared candidate retains all 69 variables. There are 24 candidate comparisons
and zero proven merges. Every definition has at least one unknown identity
dimension. The existing paper prose remains available, but the executor does
not infer instruments, populations or timing from it. Dataset profiles also
lack some required context. Review can supply supported context for selected
pairs. Similar labels and shared outcome families alone do not prove equivalence.

The [tracked verification receipt](examples/merging/pilot_verification.json)
records the results. Full artifacts and the editable pilot review are listed in
runs/taxonomy_merge_result.json and remain Git-ignored.

## Outputs and matching

| Output | Contents |
| --- | --- |
| source_taxonomies | Each source's candidate, evidence, member IDs and structured contexts. |
| taxonomy_candidate | Shared definitions, original source members, canonical assignments, category lineage, decisions and related-variable links. |
| source_mappings | Each selected field's original/canonical variable IDs, source hash and category mappings. |
| merge_proposals | Pairs nominated by labels/aliases or a declared shared construct, with context comparisons and blocking issues. |
| merge_decisions | Automatic/reviewed decisions, evidence and context annotations. |
| review_report | Counts, candidate pairs and missing-context inventory as JSON and Markdown. |

Each context dimension has status (known, unknown or not_applicable), value,
supporting field IDs and its basis. Not-applicable assessments have null values
and require explicit support. Structured source keys such as instrument,
population, statistic and aggregation populate dimensions. Other reported
qualifiers, including achievement level, denominator and behavioral-proxy status,
must also agree. Source IDs are provenance. Descriptive prose supplies the
source's scope boundary and stays available to reviewers.

Automatic equivalence also requires matching specific source definitions,
types/roles, identical units, outcome families, observation levels and record
kinds. Unknown units and unresolved types block equivalence. The first version
keeps different instruments, populations, occasions and grains separate even
when they may share a broader concept. Numeric conversions are outside v1.

Categorical variables require complete enumerations within the profiled sample,
a unique one-to-one category alignment, and matching known ordinal order.
Completeness describes the selected data, not every possible population value.
Different or partial observed domains require further review or a corrected
discovery. Canonical categories retain scoped aliases. Whole-group checks
prevent transitive aliases from collapsing distinct source values.

## Review workflow

An empty starting file is [examples/merging/review.json](examples/merging/review.json).
Generate a queue containing the pending pairs with:

```sh
.venv/bin/python math_evidence/merge_taxonomies.py math_evidence/run_specs/taxonomy_merge.json \
  --write-review-template /absolute/path/to/a/new-review.json
```

Existing review files are never overwritten. Pending pairs start as defer with
reviewer unreviewed and evidence references from both members. This is an editable
queue, not an approval. The real pilot queue is already available at
runs/taxonomy_merge_review.json. Generating another queue preserves existing
manual decisions and context annotations.

A review file has the following shape. Replace placeholders with IDs from the
artifacts and actual source-supported values:

```json
{
  "schema_version": 1,
  "context_annotations": [
    {
      "member_id": "MEMBER_ID",
      "context": {
        "instrument": {"status": "known", "value": "Source-supported instrument"}
      },
      "reviewer": "Reviewer name",
      "rationale": "Explain the source passage or column documentation supporting this value.",
      "evidence_refs": ["FIELD_ID_FOR_THIS_MEMBER"]
    }
  ],
  "decisions": [
    {
      "members": ["LEFT_MEMBER_ID", "RIGHT_MEMBER_ID"],
      "action": "merge",
      "reviewer": "Reviewer name",
      "rationale": "Explain why the definitions and context establish equivalence.",
      "evidence_refs": ["LEFT_FIELD_ID", "RIGHT_FIELD_ID"],
      "category_pairs": []
    }
  ]
}
```

Members retain field definitions, column locations and paper citations.
Annotations require an identified reviewer, rationale and that member's evidence.
They fill missing dimensions. Construct and scope can be interpreted explicitly;
known measurement facts cannot be overwritten. Correct an erroneous instrument,
scale, population, timing or grain in the source discovery. The software checks
references and consistency; the reviewer is responsible for semantic judgments.

Actions are merge, related, different and defer. A reviewed merge can accept
paraphrased definitions but still requires supported compatible context.
Related keeps two variable IDs and records the relationship. Different/defer
prevents both direct and indirect merging. Conflicting manual decisions fail.

For categorical synonyms not already aligned by known aliases, supply source
category IDs in one-to-one category_pairs entries. Orientation follows members:

```json
[{"left": "LEFT_CATEGORY_ID", "right": "RIGHT_CATEGORY_ID"}]
```

Pin the review in reconciliation.review in a copy of the recipe:

```json
{"path": "../examples/merging/review.json", "sha256": "EXACT_REVIEW_FILE_SHA256"}
```

Changing context or decisions creates a new run and candidate. Earlier discoveries
and reconciliations stay unchanged. Canonical IDs are chosen deterministically
from source identifiers, with distinct IDs for collisions. Every original ID
retains its mapping when the representative changes between versions. No source
fields are dropped; unresolved or contradictory discovery fields fail explicitly.

## Application and verification

The paper builder accepts a pinned schema-3 taxonomy with the existing explicit
provisional policy. It resolves original fields through their source members
and canonical assignments. Source hash, original type/unit/context and category
ownership must still match. A label guess cannot substitute for missing lineage.

In-memory application of the real shared candidate preserved all 291 paper
records and all 157 reported statistics. It did not publish another Supabase
dataset. Tabular observation exports remain the next dataset adapter. A shared
vocabulary does not join Florida schools, KDD students or paper participants.

```sh
.venv/bin/python -m unittest discover -s math_evidence -p 'test_*.py'
```

134 tests pass, including 23 reconciliation tests covering equivalent variables,
unknown/conflicting context, reviewed paraphrases, category aliases and order,
transitive conflicts, unrecorded changes, input drift, pinned reviews, CLI replay,
review-file preservation and downstream X/Y/value preservation.
