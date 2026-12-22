# Evidence pipeline run specifications

The [workflow](WORKFLOW.md) covers the complete sequence. Use
`.venv/bin/python math_evidence/reviewed_pilot.py` for local replay or
add `--rediscover` to begin with the raw files and original model prompt.
With the optional v10 readiness inputs, the run freezes the cohort registry,
base graph, question prior, statistical review, reference cases, human checks
and verified paper packets alongside the assessment.

Use the [experiment management CLI](MANAGEMENT.md) to list local/stored versions,
inspect dependencies, preview cleanup, restore and purge selected experiments.
The commands below handle run execution and integrity tracking.

`runs.py` implements the first pipeline layer: select source files, verify their
bytes, freeze a reproducible input contract, and record a run's lifecycle and
outputs. It uses Python 3.9+ and the standard library on macOS/Linux. Commands
return JSON; errors return JSON on stderr and a nonzero exit code.

This tracking module works locally and makes no network requests or model calls.
The [dataset discovery executor](DISCOVERY.md) now uses it to profile raw datasets,
execute sampling, and produce a candidate taxonomy and review artifacts. The
tracking commands themselves do not execute that work. Supabase bucket/object
references are retained from the manifest. Generated paper datasets can now be
stored in Supabase through the separate application/storage layer.

The [pipeline roadmap](plans/PIPELINE.md) records the overall goal, design
decisions, and implementation status. The
[evidence extraction plan](plans/EVIDENCE_EXTRACTION.md) records the proposed
next stage. The [taxonomy discovery design](plans/TAXONOMY_DISCOVERY.md) describes
the overall structure and update loop. Deterministic dataset discovery and
base-taxonomy inputs are implemented. The [paper executor](PAPER_DISCOVERY.md)
adds PDF evidence, bounded OpenAI extraction and result-level confidence.
The [reconciliation executor](MERGING.md) now combines per-source candidates and
records merge, related, different and defer decisions. Split operations remain
future work.

Version 6 adds mixed paper/tabular application with frozen reader settings,
exact discovery sampling and canonical source rows. See the
[current three-source rebuild](MIXED_DATASETS.md) for recipes and verification.

Version 7 adds [concept-seed reconciliation](SEED_DISCOVERY.md): pin the source
reconciliation run, concept catalog, value domains, optional link hints, review
file and previous enriched taxonomy. It retains upstream sampling, makes no
model calls, and emits a schema-4 candidate plus concept/domain review artifacts.
Earlier pilot identities below are historical and were archived during reset.

Version 8 adds [analysis preparation](ANALYSIS_DATASETS.md) from a pinned v4/v6
dataset run. It preserves original evidence and adds outcome segments,
covariate/design profiles and explicitly reviewed classroom aggregation jobs.
It makes no model calls and does not certify statistical or causal eligibility.

```sh
.venv/bin/python math_evidence/analysis_dataset.py math_evidence/run_specs/three_source_analysis.json --store
```

Version 9 adds [evidence assessment](EVIDENCE_ASSESSMENT.md) from a completed
v8 analysis. It registers a local JSON pair index with estimates and a Markdown
review report. The input dataset and comparison choices are frozen with the run.

```sh
.venv/bin/python math_evidence/assess.py run math_evidence/run_specs/three_source_assessment.json
```

Version 10 adds [evidence synthesis and the metric guide](EVIDENCE_SYNTHESIS.md).
It pins the completed v9 run and assessment artifact, freezes comparison policies
and adds a metric report, queryable estimates and review notes. The preflight
checks review capacity without contacting the model. The pilot recipe uses
OpenAI for draft notes during execution. An offline option is documented in the guide.

```sh
.venv/bin/python math_evidence/synthesis.py preflight math_evidence/run_specs/three_source_synthesis.json
.venv/bin/python math_evidence/synthesis.py run math_evidence/run_specs/three_source_synthesis.json
```

## Reconcile source taxonomies

Run-specification version 5 freezes completed v2/v3 discoveries and explicit
review decisions. It separates provenance from identity context and produces a
shared schema-3 candidate with variable/category lineage.

```sh
.venv/bin/python math_evidence/merge_taxonomies.py math_evidence/run_specs/taxonomy_merge.json
```

Unknown context blocks equivalence. See [taxonomy reconciliation](MERGING.md)
for the review-file contract, four-source pilot and downstream application.

## Apply a discovered taxonomy

Run-specification version 4 adds deterministic dataset application. It pins a
taxonomy and completed paper-discovery runs, freezes accepted evidence and
source mappings, and produces a versioned study-evidence dataset plus a review
report. Candidate taxonomies require the explicit `allow_provisional` policy;
older application contracts continue to require finalized taxonomies.

```sh
.venv/bin/python math_evidence/apply_taxonomy.py math_evidence/run_specs/paper_application.json
.venv/bin/python math_evidence/apply_taxonomy.py math_evidence/run_specs/paper_application.json --store
```

The optional store step imports into Supabase and verifies a complete readback.
See [taxonomy application](APPLICATION.md) for the contract, data model, grouping
decisions, storage access and current pilot results. No model calls are made.

The [comparison-aware application recipe](run_specs/paper_application_comparability.json)
pins the shared schema-3 taxonomy and adds [outcome comparison metadata](OUTCOME_COMPARABILITY.md).
Discovery and application snapshot the comparison policy code. Sample size is
separate from observation level; source/study buckets do not authorize pooling.

## Execute dataset discovery

Run-specification version 2 supports the working dataset executor:

```sh
.venv/bin/python math_evidence/discover.py math_evidence/run_specs/dataset_discovery.json
```

See [dataset discovery](DISCOVERY.md) for environment setup, output artifacts,
the synthetic alias example, and configuration. Version 1 specifications and
records remain supported. The following original pilot is version 1 and includes
paper inputs; it remains a prepared specification for the broader workflow.

## Execute paper discovery

Run-specification version 3 adds `paper_discovery`: the pinned base taxonomy,
per-paper results/review pages, source and model-call limits, repair limits and
confidence rubric. It requires an OpenAI model and one versioned
`paper_evidence` prompt. The existing v1 and v2 contracts remain supported.

```sh
.venv/bin/python math_evidence/papers.py math_evidence/run_specs/paper_discovery.json --preflight
.venv/bin/python math_evidence/papers.py math_evidence/run_specs/paper_discovery.json
```

The first command verifies and renders both PDFs without loading a key or
making API calls. The second generates evidence and a candidate taxonomy when
API access and credits are available. See [paper discovery](PAPER_DISCOVERY.md)
for setup, confidence semantics, outputs, and the current live-run status.

## Prepare the original pilot

From the repository root:

```sh
python3 math_evidence/runs.py validate math_evidence/run_specs/pilot_discovery.json
python3 math_evidence/runs.py create math_evidence/run_specs/pilot_discovery.json
```

The pilot selects D002 (Florida school results), D003 (KDD tutor records), P005
(the credit-recovery study), and D002_DOC1 (Florida assessment documentation).
The full original files are hash-checked. D003's future extraction is restricted
to the training partition and a seeded sample of at most 100 distinct students.
The other sources use all of the selected file. The sample is for pipeline
validation and is not a representative U.S. sample.

Paths inside a spec resolve relative to that spec's directory. Source cache paths
resolve relative to `inputs.data_root`, matching the manifest's
`local_path_relative_to_math_evidence` convention. The CLI itself can be invoked
from any working directory by supplying its absolute path and the spec path.

Model and prompt configuration remains intentionally unset in this original
tracking-only pilot. The new paper executor uses a separate v3 specification.
A v1 spec can be valid and
its inputs `prepared` while `execution_configured` is false. Starting that run
is blocked. Later, edit the original spec to select a model and real prompt
files, then create a new frozen run. Never edit a frozen snapshot.

## What a spec records

| Field | Contract |
| --- | --- |
| `schema_version`, `name`, `mode` | Versioned contract and a `discovery` or `application` run. |
| `inputs` | Manifest path, local raw-file root, and an explicit unique list of source IDs. No implicit source expansion. |
| `scope` | Description, inclusion/exclusion criteria, and performance/engagement outcome families. Criteria are instructions for the later extractor, not executable filters in this layer. |
| `sampling` | One explicit policy for each selected source, including archive partition and any sample unit, ID field, limit, and seed. |
| `extraction` | Versioned extraction settings, retained verbatim for the future readers. |
| `model` | `null` while planning, or `{ "provider": "...", "model_id": "...", "parameters": {} }`. Use a versioned model ID when the provider offers one. Credentials belong in the environment, outside run files. |
| `prompts` | A list of `{ "name": "...", "version": "...", "path": "..." }`. Exact prompt bytes are archived and hashed. |
| `code` | A declared code version and additional source-file paths. The run CLI and its local storage module are always archived; include all future pipeline modules and dependency lockfiles in `code.files`. |
| `taxonomy` | `null` for discovery; a pinned version and exact hash for application. V1 requires finalized; v4 can explicitly permit a provisional candidate. |
| `outputs` | Named expected artifacts, descriptions, and whether each is required before completion. Multiple files may be registered under a name. |

Unknown fields, duplicate JSON keys/IDs, nonfinite numbers, invalid sample
settings, missing files, and mismatched source hashes/sizes are rejected. Raw
cache paths cannot escape their configured root, including through symlinks.

Sampling policies are `{"method": "all", "partition": null}` or:

```json
{
  "method": "hash_sample",
  "partition": "algebra_2005_2006_train.txt",
  "unit": "student",
  "id_field": "Anon Student Id",
  "max_units": 100,
  "seed": 42
}
```

The contract for the later sampler is: rank distinct nonmissing unit IDs by
SHA-256 of the UTF-8 canonical JSON array `[seed, unit_id]`, breaking ties by
the original string ID; take the first `max_units` IDs, then retain all their
rows within the selected partition. Canonical JSON uses no extra whitespace
and preserves Unicode characters. ID strings must preserve source spelling.
This defines the intended sample without treating individual rows as independent
students. Sampling execution and ID/partition checks belong to the extraction
layer and are not claimed by `validate`.

For original v1 application, `taxonomy` must contain `path`, `version`, and the file's
64-character lowercase `sha256`. Its JSON must include matching `version` and
`"status": "finalized"`. This checks the version/finalization envelope;
validation of the taxonomy's scientific contents belongs to its future layer.
The taxonomy's exact bytes are copied into the run, so edits to its original
file cannot silently change an application run.

## Frozen run records

Creation prints the run directory. It contains:

```text
run.lock.json          Immutable definition, full fingerprint, source hashes,
                      code/prompt/taxonomy hashes, and Python runtime version.
snapshots/spec.json   Exact original run specification.
snapshots/manifest.json
snapshots/code/       Exact local code bytes, including uncommitted edits.
snapshots/prompts/    Prompt bytes, when configured.
snapshots/taxonomy/   Finalized taxonomy bytes, for application runs.
state.json            Status, attempts, event history, and output receipts.
locations.json        Local raw-file cache root; excluded from run identity.
outputs/              Registered, content-addressed artifact copies.
```

Run IDs derive from the full input contract, including snapshots and the Python
runtime. Repeating `create` with identical inputs reuses the existing record
without resetting status, attempts, or outputs. Changing the manifest, selected
sources, settings, prompts, taxonomy, code, or runtime creates a different ID.
Raw source files stay in the existing cache rather than being duplicated.

`runs/` is Git-ignored. Back up run directories separately if they need to survive
loss of the local workspace. Fingerprints detect accidental changes; these are
not digitally signed or tamper-proof audit records. A versioned model ID and
frozen settings also do not guarantee identical future model responses.

## Inspect, verify, and record work

Replace `/path/to/run` with the directory returned by `create`:

```sh
python3 math_evidence/runs.py show /path/to/run
python3 math_evidence/runs.py verify /path/to/run
python3 math_evidence/runs.py verify /path/to/run --data-root /path/to/relocated/cache
```

`show` checks the frozen snapshots. `verify` additionally hashes the selected
raw files and all registered output copies. A relocated cache must contain the
same relative paths and exact bytes. Its original manifest/spec files and live
prompt/taxonomy files are no longer needed to inspect a frozen run.

The lifecycle is `prepared -> running -> completed` or
`prepared -> running -> failed -> running`. A failed run requires a reason;
each restart increments the attempt counter. Completion is terminal. A run
cannot complete until every required output has been registered and its copied
bytes verified. These commands record lifecycle events; they do not start an
extractor or run a model:

```sh
python3 math_evidence/runs.py status /path/to/run running
python3 math_evidence/runs.py record-output /path/to/run taxonomy_candidate /path/to/taxonomy_candidate.json
python3 math_evidence/runs.py record-output /path/to/run review_report /path/to/review_report.json
python3 math_evidence/runs.py status /path/to/run completed
```

For a failure:

```sh
python3 math_evidence/runs.py status /path/to/run failed --message "Reader failed on a source partition."
```

Registering identical bytes under the same output name is idempotent. Artifacts
are copied before recording their receipts; changing the original output file
afterward does not change the run. File locks serialize concurrent creates and
state updates, and JSON state is replaced atomically. Worker scheduling and
execution checkpointing are later work. Completion checks the artifact contract
and file integrity, not the scientific correctness of artifact contents.

## Verification

```sh
python3 -m unittest discover -s math_evidence -p 'test_*.py' -v
```

Tests use temporary fixture evidence and make no network or model calls. They
cover input drift, snapshot integrity, application taxonomy pinning, run identity,
concurrent creation, lifecycle/retry rules, output deduplication, relocation,
and CLI behavior, alongside the existing collection tests.
