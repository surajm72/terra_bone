# Dataset taxonomy discovery

`discover.py` executes a local pipeline from hash-verified raw datasets to field
profiles, a candidate taxonomy, source mappings, change proposals, and a review
report. It supports CSV, TSV, an explicitly selected TSV inside a ZIP, and the
Florida B.E.S.T. Algebra I school-results XLS layout used by D002.

The resolver uses compatible types, roles, units, measurement context,
observation levels, record kinds, labels, and existing scoped aliases. It adds
new variables and categorical values as provisional candidates. Similar labels
with uncertain meanings become review items. It makes no model calls and does
not infer previously unknown semantic synonyms. A separate
[paper discovery executor](PAPER_DISCOVERY.md) now implements PDF evidence and
model-assisted taxonomy proposals. The [reconciliation executor](MERGING.md)
combines source candidates and records merge/related/separation decisions.
The [seed discovery stage](SEED_DISCOVERY.md) maps those results into the starting
concept catalog and value domains. [Mixed application](MIXED_DATASETS.md) builds
paper records and tabular observations; variable splitting remains future work.

## Run the real dataset pilot

From the repository root, create a Python 3.9+ environment and install the pinned
legacy Excel reader if needed:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r math_evidence/requirements-discovery.txt
.venv/bin/python math_evidence/discover.py math_evidence/run_specs/dataset_discovery.json
```

The command prints the run directory and registered output paths as JSON. It
profiles all eligible Florida school rows, excluding the separately identified
state total and non-school rows, and the KDD training records for the seeded
sample of up to 100 distinct students. Both inputs are existing local cached
originals referenced by the collection manifest; the pipeline does not download
from Supabase automatically. Missing or changed raw files fail verification.

The taxonomy remains `candidate` even when the processing run is `completed`.
Completion means the declared artifacts were generated and verified; scientific
and semantic review is still required. The original four-source v1 pilot record
and its paper inputs are preserved independently.

## Inspect the alias example

This small fixture is explicitly synthetic and is not research evidence:

```sh
.venv/bin/python math_evidence/discover.py math_evidence/examples/discovery/run.json
```

It demonstrates that the `Delivery mode` field maps to an existing
`instructional_format` variable. The reviewed base taxonomy maps `Face-to-face`
and `In person` to one `in_person` category, and recognizes case variants of
`online`. `Hybrid` becomes a proposed new category. Student identifiers remain
text, suppressed scores remain distinct from zero, and score values do not
become categories. The supplied base taxonomy is not overwritten.

## Output artifacts

| Output name | Contents |
| --- | --- |
| `field_profiles` | Original headers, definitions or review placeholders, role/type/unit metadata, observation context, bounded observed values and counts, missing codes, examples, ranges, and source locators. |
| `taxonomy_candidate` | Stable variable/category IDs, canonical labels, scoped aliases, measurement contexts, evidence links, and review states. |
| `source_mappings` | Each source field's canonical variable and each enumerated source value's category, including unresolved cases and matching basis. |
| `change_proposals` | Additions, matches, and alias changes with their source evidence. |
| `review_report` | Source coverage, sampling, exclusions, type/range issues, new definitions, and ambiguous matches. Registered as both JSON and readable Markdown. |

The JSON profiles are the intermediate evidence for this first version. Original
rows stay in the raw files and are identified by their hash, table/member, row,
and column. For CSV/TSV records, the row locator is the physical ending line of
the parsed record; Excel locators are worksheet row numbers. Empty physical
CSV/TSV lines are ignored. Quoted multiline records are parsed by the CSV reader.

Observed category values are bounded by `category_limit` (32 in the pilot). On
overflow, profiles report an explicit lower bound and examples instead of
claiming an exact distinct count or enumerating a partial category set. Numeric
variables retain numeric types and observed ranges. Identifiers must remain
text. Categories are observed possibilities, not a claim that all possible
values have been discovered. The first version retains composite tutor fields
as text rather than inventing their component structure.

## Configure a source

Dataset discovery uses run-specification version 2, adding a `discovery` object:

```json
{
  "base_taxonomy": {
    "path": "../taxonomies/empty.json",
    "version": "seed-v1",
    "sha256": "the exact lowercase SHA-256 of the taxonomy file"
  },
  "category_limit": 32,
  "readers": {
    "SOURCE_ID": {
      "format": "csv",
      "observation_level": "student",
      "record_kind": "source_row",
      "fields": {}
    }
  }
}
```

The complete [dataset pilot spec](run_specs/dataset_discovery.json) supplies all
required run fields. Version 2 currently supports deterministic discovery only:
`model` is null, `prompts` is empty, and `taxonomy` is null. The base taxonomy is
pinned under `discovery.base_taxonomy`; it may be a valid seed, candidate being
refined, or finalized version. Version 1 run specifications and frozen records
remain supported by the tracking CLI.

Reader formats are `csv`, `tsv`, `zip_tsv`, and `florida_xls`. A zipped TSV must
specify exactly one archive member in the source's sampling policy. Plain CSV,
TSV, and the Florida adapter require `partition: null`. The Florida adapter
requires all rows, school observation level, and aggregate-statistic record kind.
CSV/TSV field names must be nonempty and unique, and data rows must match the
header width. A reader is required for every selected source; unsupported inputs
are rejected explicitly rather than silently skipped.

`fields` maps exact source header labels to optional hints: `role`, `data_type`,
`unit`, `definition`, `outcome_family`, `measurement_context`, and
`missing_values`. Missing-value hints map original codes to statuses such as
`suppressed`; only blank values are treated as missing without such a hint.
The Florida adapter supplies its documented suppression rule itself.

Provide measurement definitions and context from source documentation when
available. Unspecified metadata is inferred conservatively and flagged.
Generic sources default to a source-specific measurement scope, so matching
column names from unrelated datasets do not establish equivalence. Explicit
shared measurement contexts and reviewed scoped aliases allow supported reuse.
Field hints are configuration, not independently verified scientific evidence.

The checked-in synthetic example also shows a local-file manifest: its
acquisition record uses `origin: local`, a file hash, byte count, and relative
cache path. Such records make no claim that a file has been stored in Supabase.

## Taxonomy and review contract

`taxonomy.validate_taxonomy` validates the document and variable structures,
unique IDs, data types, units, record kinds, category/alias records, and review
states. A finalized taxonomy must have reviewed variables, categories, and
aliases; ordinal categories require explicit ordering. Schema validation does
not establish scientific correctness.

Variable and category IDs survive user edits to labels. Aliases contain a label,
an optional source restriction, evidence references, and a review status.
Discovery reuses known aliases within their scope. New lexical variants are
recorded as provisional aliases; arbitrary semantic synonyms require review
and an explicit base-taxonomy update before a subsequent run. Multiple eligible
variable or category matches remain unresolved. Unit or record-kind conflicts
must not be resolved by matching a label alone.

The first version produces proposals and a report for review; it does not
automatically finalize a candidate. To refine it, review a copy, retain stable
IDs, add supported aliases or correct definitions, validate that document, and
pin its version and hash as the next run's base. Explicit merge/split operations
and their mapping migrations are not implemented yet.

## Run integrity and retry behavior

The run freezes its base taxonomy, configuration, reader/resolver code,
requirements, and any declared additional code. The Python runtime and used
legacy-reader version participate in the fingerprint. State and artifact
updates use the existing atomic writes and file locks; an execution lock also
serializes workers for a run.

After each source, `work/checkpoint.json` records progress and the working
candidate. On retry, this first implementation recomputes the profiles from the
verified inputs, so a checkpoint is not trusted as a source of evidence. Output
registration is idempotent. Repeating a completed run verifies and reuses its
artifacts without another processing attempt. Changed inputs, settings, code,
or base taxonomy produce a new run. Run directories remain local and Git-ignored.

## Checks

```sh
.venv/bin/python -m unittest discover -s math_evidence -p 'test_*.py' -v
```

Tests cover real temporary CSV/ZIP inputs, contextual alias reuse, new
categories, identifier preservation, suppressed values versus zero, ambiguous
matches, sampling, malformed sources, run integrity, and completed-run replay.
The real dataset pilot provides a separate integration check against the cached
Florida workbook and KDD archive.
