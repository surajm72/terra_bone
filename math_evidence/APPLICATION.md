# Build a dataset from a discovered taxonomy

Use [experiment management](MANAGEMENT.md) to inspect which versions are local or
stored and to preview, back up, remove or restore selected generated versions.

`apply_taxonomy.py` consumes a pinned taxonomy and completed discoveries,
builds a versioned evidence dataset, and optionally stores it in Supabase.
Version 4 retains paper evidence; version 6 adds canonical tabular observations.
The [current three-source run](MIXED_DATASETS.md) is stored as
`dataset-ebcb49c9d153df81fa63ace3`, with 50 taxonomy variables, 32 paper
findings and 1,917 school observations. Statistical estimators and graph generation
remain separate work. Earlier pilot IDs below describe archived versions.

[Seed discovery](SEED_DISCOVERY.md) adds a schema-4 taxonomy containing the concept
catalog, domains and reviewed/proposed source links. Application accepts it while
following the original operational mappings. Its local three-source check retains
the same 2,209 records, with the complete seed layer embedded for provenance.
For the larger batch import, the hosted pilot applies the bounded function timeout
in [seed_dataset_store_timeout.sql](seed_dataset_store_timeout.sql) after the
existing mixed-dataset performance script.

The application makes no model calls. It retains reported values, source
wording and citations while mapping variables and categorical values to the
selected taxonomy. It does not add new taxonomy definitions or invent missing
participant observations, covariate values, precision estimates or causal effects.

## Run the paper pilot

From the repository root:

```sh
.venv/bin/python math_evidence/apply_taxonomy.py math_evidence/run_specs/paper_application.json
.venv/bin/python math_evidence/apply_taxonomy.py math_evidence/run_specs/paper_application.json --store
```

The first command builds local JSON, JSON Lines and review-report artifacts.
The second uses the existing local Supabase configuration to import the
dataset and verify a complete readback. Neither command sends papers to a model.

Both pilot recipes consume the existing P005/P007 discovery.

The [comparison-aware recipe](run_specs/paper_application_comparability.json)
now pins the shared paper/tabular taxonomy and adds explicit outcome observation
levels, source/study buckets and sample-size metadata. Its stored dataset is
dataset-dd1657996e11e2641333818e. See [outcome comparability](OUTCOME_COMPARABILITY.md)
for the 38 provisional buckets, unresolved context, queries and the deferred
environment/control-set pooling decisions. Record counts and reported values
are unchanged.

The record inventory is:

| Record kind | Count | Meaning |
| --- | ---: | --- |
| `source` | 2 | Original paper hashes, discovery references and extraction provenance. |
| `study` | 3 | Distinct study designs, populations and reported sample-size meanings. |
| `finding` | 32 | Comparisons, outcome references, time points, conclusions and evidence assessments. |
| `variable_role` | 97 | X interventions/predictors, adjustment variables, Y outcomes and described components linked to each finding. |
| `statistic` | 157 | Unchanged reported values, units, group labels, adjustment status and citations. |

The dataset has 291 records. Repeated outcomes and comparisons retain their
shared study IDs. These are published-study records, not 291 participants or
291 independent experiments.

The original verified pilot is `dataset-7c6e5179f0715cf2da8f03f6`, built by
`application-66650580112b75148827e90e`. Its taxonomy is the provisional
`candidate-85e828905db143bf`. The [local run receipt](runs/paper_dataset_result.json)
lists the exact registered artifacts and database receipt.

## Pin inputs and review status

The [v4 application recipe](run_specs/paper_application.json) retains the run
tracking fields and adds:

```json
{
  "evidence_runs": [
    {"path": "a completed discovery run directory", "fingerprint": "its exact fingerprint"}
  ],
  "taxonomy_policy": "allow_provisional",
  "value_bindings": []
}
```

The top-level `taxonomy` pins its path, version and file hash. Choose
`require_finalized` for a fully reviewed taxonomy, or explicitly choose
`allow_provisional` to use a candidate. Candidates are never silently promoted
to finalized. This dataset contract marks its outputs provisional and retains
the original review states even when a finalized vocabulary is supplied.

The builder accepts completed v3 paper discoveries and verifies their
fingerprints, raw inputs and registered outputs. It snapshots the accepted
paper evidence and field mappings, the upstream run locks, the application
recipe, the taxonomy, and the builder/storage code. Inputs are then read from
the snapshots. Duplicate selected sources and stale field provenance fail.
Selecting a taxonomy subset leaves omitted mappings explicit in the output.

The existing v1 tracking, v2 dataset-discovery and v3 paper-discovery contracts
remain supported. Older application specifications still require finalized
taxonomies. The candidate policy requires explicit v4/v6 application configuration.

## X and Y representation

Each finding has its canonical Y variable. Its `variable_role` records identify
assigned interventions, tested predictors, covariates, described components or
hypothesized contributors. Covariates without reported values retain null
values with `not_reported` status. Described components retain `described_only`
status. Their roles do not become independently verified causal contributions.

Statistics reference the canonical Y variable and finding. Their `group_binding`
links the original group label to a canonical X variable and its category IDs.
For example, `F2F` can resolve to the same category as `Face-to-Face` through a
known scoped alias. Whole-label matching is used; arbitrary substring matches
and semantic guesses are not accepted.

Pooled labels need explicit `value_bindings`, scoped by source and paper-variable
ID. Each binding provides the original label, canonical category labels,
rationale and review status. The builder resolves those to category IDs and
preserves the set. It never creates a new category called “pooled examples”.
The pilot has ten provisional bindings. These are recorded mapping decisions,
not independent human approvals.

Omnibus comparator descriptions such as “Among the three example arms” remain
unresolved comparison labels. They are not manufactured into a pairwise control
arm. A statistic's group may be a different reported arm from the primary
pairwise comparison; its source label remains available. Narrative and table
variants remain separate records with their original labels and units.

The input taxonomy is unchanged. Retained canonical IDs support reviewed
renames; incompatible units/types/contexts and ambiguous aliases become mapping
issues. Three multivariate outcome groupings remain typed `unresolved`, affecting
four findings. They are preserved for review and are not scalar measurements.

Schema-3 [reconciled taxonomies](MERGING.md) are also accepted. Each source field
resolves through the retained source member and canonical assignment. The
source hash and original type/unit/context must still match; missing lineage
cannot be repaired by a label guess. Original variable/category IDs remain
traceable inside the pinned taxonomy. The existing stored paper pilot continues
to use its original schema-2 taxonomy; reconciliation does not overwrite it.

## Outputs and analysis readiness

| Output role | Artifact |
| --- | --- |
| `dataset` | A validated JSON dataset containing its fingerprint, taxonomy document, typed records and provenance. |
| `dataset_records` | The same typed records as JSON Lines for inspection and downstream import. |
| `application_report` | JSON and readable Markdown with mapping coverage and missing statistical inputs. |

The report inventories effect-size, contrast-precision and outcome-sample-size
availability. A within-group standard error is not counted as precision of a
between-group contrast. Unknown units, unresolved comparisons and provisional
evidence remain flagged. Statistical eligibility and causal identification are
explicitly `not_assessed`; no estimator is run and no analysis is certified.

Current pilot flags include missing reported contrast precision and
outcome-specific sample-size statistics for all 32 findings, five ambiguous
canonical-unit cases, eight unresolved comparator descriptions, and four
findings with unresolved outcome structure. Some arm counts and SDs exist in
the source evidence; the statistical stage must validate and structure those
before deriving additional quantities. Evidence confidence is not a variance.

## Supabase storage

The TerraBone project has the schema defined in [dataset_store.sql](dataset_store.sql),
applied as the hosted migration `math_evidence_dataset_store_v1`:

- `math_taxonomy_versions` stores immutable taxonomy documents, versions and hashes.
- `math_datasets` stores dataset identities, taxonomy references and run metadata.
- `math_dataset_records` stores typed, ordered, queryable values and evidence.

New taxonomy variables and categories are metadata, not new SQL columns.
Study/finding references stay within the dataset; application validation also
checks source and category ownership. The import RPC validates references and
counts, then inserts the complete version in one transaction.

`math_store_dataset` is `SECURITY INVOKER`. Tables have RLS enabled with no client
policies; `anon` and `authenticated` have no table or function access. The backend
service role has SELECT/INSERT and RPC execution, with UPDATE/DELETE revoked.
The configured secret key stays in local environment configuration. A future
user-facing app needs an explicit access model before client grants are added.

The private tables intentionally produce the informational RLS-with-no-policy
notice: [Supabase explanation](https://supabase.com/docs/guides/database/database-linter?lint=0008_rls_enabled_no_policy).
New indexes may also be reported as unused before queries exercise them:
[Supabase explanation](https://supabase.com/docs/guides/database/database-linter?lint=0005_unused_index).
Security, performance and health checks returned no warning or critical findings.

Importing the same dataset again checks the existing content and reuses it.
A conflicting payload fails instead of overwriting a version. Changed inputs,
taxonomy, mappings or builder code create another application/dataset version;
earlier versions remain stored. After import, the client reads every record
with pagination and checks the reconstructed dataset's fingerprint and exact
content against the local artifact. A failed or uncertain network response can
be retried safely through the same idempotent import.

For an already-built artifact:

```sh
.venv/bin/python math_evidence/dataset_store.py /absolute/path/to/dataset.json
```

The CLI writes a storage receipt after successful verification. Application
`--store` keeps it under the run's `work/storage_receipt.json`; it is distinct
from the immutable generated dataset. Loading through `DatasetStore.load(id)`
requires no paper re-extraction or model credential.

## Verification

```sh
.venv/bin/python -m unittest discover -s math_evidence -p 'test_*.py'
```

143 tests pass, including mixed application, candidate-policy checks, input drift, frozen evidence,
canonical aliases and category sets, unresolved mappings, X/Y record links,
original numeric values, group versus contrast precision, completed replay,
storage pagination, corruption detection, idempotent imports and credential-safe
errors. The real pilot was also imported and read back from Supabase with exact
content verification. Run artifacts and raw caches remain Git-ignored; archive
them separately when retaining the complete extraction audit trail.
