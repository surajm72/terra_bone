# Expand the concept seed from source discoveries

`seed_discovery.py` connects the starting concept catalog and value domains to
the existing paper/dataset discovery pipeline. It consumes a completed source
reconciliation, proposes concept/profile links, checks available source values,
applies explicit review decisions, and saves a new **schema-4 candidate taxonomy**.

The taxonomy retains its original operational variables and reconciliation
lineage. Its `concept_seed` layer contains the versioned catalog, domain registry,
source-field profiles, concept mappings, review decisions and predecessor hashes.
The original input seed is never overwritten. A processing run can complete
while its taxonomy still requires human review.

## First pilot

The checked-in [recipe](run_specs/three_source_seed.json) uses the existing P005,
P007 and Florida D002 discoveries, already reconciled into 50 operational
variables. No papers are re-extracted and no model is called.

The pilot produces 50 proposed concept/metadata links, covering 30 of the 80
starting concepts, with six composite measurements kept explicit. Thirty-eight
members receive a provisional measurement profile and 43 available extrema,
categories or examples are checked. Twelve members need profile selection or a
new representation; six of those are composites. The domain queue contains 166
items, including missing context, proposed source aliases and representation
conflicts. These are review items, not 166 new variables.

All 50 links remain proposed. No real-source concept extension or alias has been
approved. The review application tests separately demonstrate adding a new
concept, a new profile and an assignment using synthetic evidence.

Four proposed profile assignments conflict with their source values because
single identifier/name fields were linked to metadata represented as identifier
lists. This calls for reviewing the link or adding a single-value representation;
it does not establish that the source data are wrong. Other issues include
missing instrument bounds, source category definitions and measurement timing.

The [application recipe](run_specs/three_source_seed_application.json) demonstrates
that the existing mixed-dataset builder accepts the enriched candidate. It retains
all 2,209 records exactly, including all 1,917 school observations and 32 paper
findings. Concept links do not combine observations or create student records.

The [tracked verification](examples/taxonomy_seed/three_source_seed_verification.json)
records candidate `seeded-27c5b6c940d89be7` and dataset
`dataset-1154b24b7e41edd435d16582`, both saved in Supabase and verified by complete
readback. All 174 tests pass. Earlier input seeds, source definitions and causal
prior files retain their original hashes.

## Run and inspect

From the repository root:

```sh
.venv/bin/python math_evidence/seed_discovery.py math_evidence/run_specs/three_source_seed.json
.venv/bin/python math_evidence/seed_discovery.py math_evidence/run_specs/three_source_seed.json \
  --write-review-template /absolute/path/to/a/new-review.json
.venv/bin/python math_evidence/manage.py list taxonomies --location local
```

The CLI prints registered artifact paths. Review templates refuse to overwrite
existing files. The pilot's editable template is also saved locally at
`math_evidence/runs/seed_discovery_review.json`; the pointer receipt is
`math_evidence/runs/seed_discovery_result.json`. These generated files are Git-ignored.

| Artifact | Contents |
| --- | --- |
| `taxonomy_candidate` | Application-compatible operational taxonomy plus its complete concept/domain layer. |
| `concept_catalog` | Candidate concept catalog, with source-provenance anchors and any explicitly reviewed additions. |
| `value_domains` | Candidate domain registry pinned to the exact exported catalog bytes. |
| `concept_mappings` | Every source member's proposed/reviewed targets, selected profile, evidence and bounded domain assessment. |
| `change_proposals` | Link alternatives, draft new targets, source-specific profile suggestions, alias observations and domain issues. |
| `review_decisions` | The exact review input, including approved extension operations. |
| `review_report` | Counts and readable variable-level review table, as JSON and Markdown. |

The run freezes the seed files, optional hints, review file, source taxonomy,
source profiles, upstream lock/state and implementation code. Source originals
and artifacts are hash-checked. Changed inputs or code create a new run;
completed replay verifies and reuses the saved outputs. The inventory and cleanup
tools recognize the source-run and taxonomy dependencies.

## What proposals mean

Without hints, deterministic label/token similarity nominates up to three
targets. Its lexical score is a ranking aid, not semantic confidence. The pilot
also supplies the earlier 50 unreviewed concept-link proposals as optional hints,
pinned to their exact source taxonomy. Hints never approve a mapping. New sources
can omit hints or provide a separately reviewed proposal artifact.

Profiles are nominated using declared types and units, with preference for an
exact known-unit match. The checker never picks a percent/proportion encoding
from a value's magnitude. Unknown scale limits stay unknown. Observed numeric
minimum/maximum values are checked against a domain; they never define its
permissible limits.

Assessment coverage is limited to discovery-profile extrema, categories and
examples. Paper profiles often contain definitions without scalar observations;
these report `no_values_in_discovery_profile`. Treatment effects, p values and
standard errors are not substituted for direct achievement/engagement values.
The stage does not claim exhaustive row validation. A compatible check is still
not approval of a taxonomy or statistical comparability.

A composite can relate to several concepts, but cannot select one scalar profile
for all its components. No component values or isolated causal effects are
manufactured. Shared concepts and domains do not establish instrument equivalence,
measurement merging or permission to pool sources.

## Apply review decisions

A review file is bound to the exact catalog, domain and source-taxonomy hashes.
Its `decisions` list uses source member IDs from the proposal queue. A decision
contains:

```json
{
  "member_id": "copy from the proposal",
  "action": "link",
  "target_ids": ["concept.teacher_total_experience_years"],
  "profile_id": "nonnegative_years",
  "relationship": "single",
  "context": {},
  "reviewer": "identified reviewer",
  "rationale": "Explain why the source measures this concept in this representation.",
  "evidence_refs": ["copy this member's source field ID"]
}
```

This example illustrates the shape; it is not a decision about the pilot.
Actions are `link`, `reject` and `defer`. Reject/defer use empty targets, a null
profile and empty context. A link may leave the profile null while its measurement
representation remains unresolved. A composite link uses multiple targets,
`relationship: composite` and a null profile.

Accepted changes need an identified reviewer, rationale and evidence from the
selected sources. Context annotations can supply missing metadata, including
instrument bounds and source category ordering. They cannot overwrite known
source facts or silently convert a unit. The checker validates consistency of
supplied claims; it does not independently verify a reviewer's new quotation.

The `extensions` list supports:

- `add_concept`, `add_metadata`, `add_domain`, `add_profile`: a complete new definition.
- `set_assignment`: a complete concept/metadata domain assignment.
- `revise_profile`: a complete replacement profile, allowing explicitly reviewed
  category, alias or bound changes.

Each extension contains exactly `kind`, `payload`, `expected_sha256`, `reviewer`,
`rationale` and `evidence_refs`. Additions use a null expected hash; edits must
pin `seed_reconciliation.object_hash(existing_definition)`. An added concept
also needs a valid assignment/profile, domain and references. The proposals
include a draft target and source-specific profile where appropriate. Draft
targets deliberately leave domain choice marked `REVIEW_REQUIRED`.

`set_assignment` retains existing profiles; shared profile edits affect every
assignment using them. Prefer a distinct profile for a source-specific scale or
encoding. Aliases retain their source scope and review status. A reviewed concept
link does not resolve a missing instrument scale or make an outlying value valid.

Copy the recipe, set `seed_reconciliation.review` to the review file's path and
SHA-256, then run it. The new version contains the reviewed changes and preserves
the earlier run. Stale reviews, missing targets, contradictory known units,
duplicate operations and partial domain assignments are rejected.

## Expand again with new evidence

1. Use the existing dataset/paper discovery tools on the new sources. Source
   discovery still uses its operational schema-1/2 base; it is not limited to
   the 80 concepts.
2. Reconcile the desired old/new source discoveries with `merge_taxonomies.py`.
3. In a new v7 recipe, pin that source run and the previous output's
   `concept_catalog` and `value_domains` files and versions.
4. Optionally pin the previous schema-4 taxonomy under `previous_taxonomy`.
   Its embedded seed must match the selected seed files. Reviewed mappings carry
   forward only for unchanged source members/operational identities; their domain
   checks are recomputed. An explicit defer revokes carried review status.
5. Review the resulting queue and save another candidate through the same process.

The initial causal prior is separate and is not expanded or fitted by this stage.

## Save in Supabase and build a dataset

The enriched schema-4 document fits the existing immutable taxonomy table.
Standalone saving uses the existing service-only immutable registration/restore
RPC, then reads the complete taxonomy back and compares its content:

```sh
.venv/bin/python math_evidence/taxonomy_store.py /absolute/path/to/taxonomy_candidate.json
```

Alternatively, pass `--publish` to `seed_discovery.py`. A successful publish
writes a separate storage receipt; a local completed run is not evidence of a
successful hosted save. Publishing the same file is idempotent. If hosted saving
fails, the seed CLI returns exit status 2 with the completed local run and paths,
and marks storage unconfirmed. Retry publishing the exact taxonomy file once the
service responds.

For dataset construction, pin the candidate taxonomy's path/version/hash in an
existing application recipe. The pilot uses:

```sh
.venv/bin/python math_evidence/apply_taxonomy.py math_evidence/run_specs/three_source_seed_application.json
```

The normal dataset storage tool preserves the embedded catalog, domains and
concept links along with the concrete variables. Application still follows the
operational source mappings; it does not replace source measurement values with
provisional concept categories or apply the discovery checks to every record.
Use `allow_provisional` explicitly while reviewing candidates.

The hosted pilot exposed the API's inherited eight-second limit on a batch
dataset import. [seed_dataset_store_timeout.sql](seed_dataset_store_timeout.sql)
sets a bounded 45-second timeout on the existing service-only import function;
apply it after the existing mixed-dataset performance script. The table model,
validation body, invoker security and grants stay the same. This uses Supabase's
[function-level timeout configuration](https://supabase.com/docs/guides/database/postgres/timeouts),
and does not change role-wide or global timeouts.
