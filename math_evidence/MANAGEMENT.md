# Experiment inventory and cleanup

Implementation checkpoint: December 7, 2026.

December 21, 2026 — The local inventory follows the chain from
[`synthesis-*`](EVIDENCE_SYNTHESIS.md) to [`assessment-*`](EVIDENCE_ASSESSMENT.md)
to `analysis-*`. These last two analytical steps generate local run outputs.
They do not create new hosted datasets. Retaining a synthesis protects its
upstream assessment during cleanup. The model cache remains separate.

```sh
.venv/bin/python math_evidence/manage.py show synthesis-3094f307e4ee6425bfeb77a4 --location local
```

December 16: the same inventory and cleanup paths now recognize `analysis-*`
runs and schema-3 [analysis datasets](ANALYSIS_DATASETS.md). Listings include
outcome-case/segment counts, and local analysis runs retain their parent
application dependency. Original record counts remain distinct from analysis
case counts. Counts later in this document describe earlier checkpoints.

The management CLI lists and inspects local runs, generated taxonomies and
datasets together with their actual Supabase storage status. A storage receipt
is historical evidence, not proof that a version is still stored.

Cleanup uses explicit saved plans. Local cleanup removes whole run directories
from the active inventory into recoverable trash, preserving immutable run
contracts. Stored cleanup exports and verifies backups before using an atomic,
service-only maintenance endpoint. A taxonomy with retained dependent datasets
cannot be deleted. Retained local run dependencies also block cleanup unless
the user explicitly includes those dependents.

The CLI never removes raw downloads, source manifests, Supabase Storage objects
or model caches. Pinned recipes and generated pointer receipts affected by a
cleanup appear in the preview. Generated pointer receipts move with their runs;
tracked recipes are reported for repinning, rather than edited automatically.

Plans bind the selected IDs, current local content, database fingerprints,
creation times, references and row counts. Applying a stale or edited plan
fails. Active runs are protected by status checks and execution locks. Cleanup
and restore have journals, backups and idempotent remote receipts so interrupted
operations can be resumed. Permanent purge affects selected trash/backups only.

The ordinary dataset client keeps SELECT/INSERT access. Restricted maintenance
functions in a private schema perform validated deletions; no direct DELETE
privileges or public client grants are added. Public wrappers are invoker
functions, callable only by the backend service role. Backup restore also
preserves immutable dataset/taxonomy conflict checks.

Verification covers local dependency closure, preview-only behavior, drift,
active runs, path/symlink boundaries, raw-file preservation, restore collisions,
remote references, backups, interrupted apply/retry, immutable restore, CLI
output and an isolated synthetic hosted cleanup/restore. Existing experiments
were only listed and previewed during this implementation.

## Inspect experiments

Run from the repository root using the existing project environment:

```sh
.venv/bin/python math_evidence/manage.py list
.venv/bin/python math_evidence/manage.py list datasets
.venv/bin/python math_evidence/manage.py list taxonomies --location stored
.venv/bin/python math_evidence/manage.py list runs --location local --status failed
.venv/bin/python math_evidence/manage.py show dataset-dd1657996e11e2641333818e
```

The default list combines local and stored versions. Locations are local,
stored or local+stored. Local copies include registered output artifacts and
taxonomies embedded in datasets. Stored status comes from a live catalog query.
Unavailable storage is reported as unknown, with exit status 2, rather than
claiming that versions are absent. Use --location local for offline work.

Add --json for structured inventory and --source SOURCE_ID to filter a list.
Show accepts a full run/dataset ID, taxonomy SHA-256, or taxonomy_id@version.
It reports source IDs, counts, storage state, local paths, references and review
status without dumping every evidence record. Local runs with failed integrity
checks remain visible as problems; cleanup will not silently discard them.

The verified inventory contains 20 local runs, 4 local dataset versions and
9 local taxonomy candidates (including synthetic/development candidates).
Supabase contains 3 dataset versions and 2 taxonomy versions. The latest paper
dataset has 291 records and 38 provisional outcome buckets.

Global --runs-dir must precede the command. This also supports isolated
experiment directories and invocation from another working directory:

```sh
.venv/bin/python math_evidence/manage.py --runs-dir /absolute/path/to/runs list --location local
```

## Preview cleanup

Cleanup only creates a preview. Select explicit runs/datasets/taxonomies, failed
local runs, or all generated experiments in the requested location:

```sh
.venv/bin/python math_evidence/manage.py cleanup --failed --out math_evidence/runs/cleanup_failed_preview.json
.venv/bin/python math_evidence/manage.py cleanup --location stored \
  --dataset dataset-93c15d3f7e9df9b8b93ddc44 --out math_evidence/runs/old_dataset_cleanup.json
.venv/bin/python math_evidence/manage.py cleanup --location all --all \
  --out math_evidence/runs/reset_experiments_preview.json
```

The first preview is already prepared: five failed local paper-discovery runs,
8,981,395 bytes, no dependent runs or pinned-recipe notices. It has not been
applied. The preview file identifies every selected run and can become stale
if files change before application.

--location local is the cleanup default. Stored-only cleanup leaves local
artifacts; local-only cleanup leaves stored versions. All operates on both.
--run selects an entire local run, rather than removing one registered output
and leaving a broken immutable run. Selecting a local dataset or taxonomy
selects its owning run(s). With location all, stored outputs produced by selected
runs are included as well. Raw files, empty taxonomy seeds, configuration,
standalone exports outside the runs tree and model caches are outside cleanup.

A retained run depending on a selected run blocks removal. A selected taxonomy
with retained stored datasets is also blocked by the database. Add
--include-dependents to explicitly include the dependent runs/datasets:

```sh
.venv/bin/python math_evidence/manage.py cleanup --location all \
  --taxonomy us-algebra-i@candidate-85e828905db143bf --include-dependents \
  --out math_evidence/runs/taxonomy_cleanup_preview.json
```

Inspect the expanded selection before applying it. Pinned recipe paths that
would need updating are notices in the plan. Recipes are not rewritten.
Generated top-level run receipts move with their selected runs; unrelated review
files stay in place. An existing plan file is reused only for the same unchanged
preview. Choose a new path when the selection/content changes.

## Apply, recover and purge

Apply exactly the saved plan:

```sh
.venv/bin/python math_evidence/manage.py apply math_evidence/runs/cleanup_failed_preview.json --yes
.venv/bin/python math_evidence/manage.py trash
.venv/bin/python math_evidence/manage.py restore CLEANUP_OPERATION_ID --yes
.venv/bin/python math_evidence/manage.py purge CLEANUP_OPERATION_ID --yes
```

Apply/restore/purge require --yes because they change the selected experiment
inventory or recovery data. Listing and previewing need no confirmation.
Blockers, changed contents, changed database references, changed storage project
and active execution locks prevent application. A stale running status must be
resolved before selecting the run; cleanup does not terminate processes.

Local runs and pointer receipts move under runs/.trash/OPERATION_ID. Stored
dataset/taxonomy backups are saved there first, verified, and only then submitted
to the exact atomic removal plan. The database rechecks IDs, fingerprints,
creation times, row counts and retained references while holding write locks.
Each successful stored operation has a persistent idempotency receipt.

File moves and a database transaction cannot share one transaction. The journal
records progress. If a response is lost or cleanup is interrupted, rerun apply
with the same plan to resume; its remote operation ID prevents a second deletion.
Alternatively restore the operation. Recovery files remain available when an
operation fails. Purge refuses unresolved operations.

Restore defaults to both locations; use --location local or --location stored
to restore one side. It verifies backup hashes, preserves immutable conflict
checks, and never overwrites a different active run or pointer. Restored database
content is identical, with new storage creation timestamps. A retained run using
a trash file as raw input blocks permanent purge.

After restore, create a fresh preview for another cleanup. Reapplying a completed
operation returns its earlier receipt, with its verification timestamp; it does
not delete versions subsequently recreated by a new import. Purge permanently
removes that operation's quarantined files and backups, retaining a small audit
manifest. Stored cleanup receipts remain in the private audit table.

## Storage access and deployment

The hosted migration math_evidence_experiment_management_v1 is defined in
[experiment_management.sql](experiment_management.sql), applied after the base
[dataset store schema](dataset_store.sql). It adds:

- A service-only catalog RPC with lightweight metadata and recent cleanup history.
- A public invoker wrapper and a private, privileged cleanup implementation.
- A service-only immutable taxonomy restore RPC.
- A private audit table with RLS enabled.

The privileged function has an empty search path, fixed table targets, bounded
validated identifiers, reference checks and preview equality checks. It is an
intentional administration endpoint; anon/authenticated cannot execute it.
Direct service-role DELETE grants remain revoked on evidence tables. No Storage
API endpoints or bucket permissions are changed. This follows
[Supabase's API access guidance](https://supabase.com/docs/guides/api/securing-your-api)
and [PostgreSQL locking rules](https://www.postgresql.org/docs/17/explicit-locking.html).

## Verification

```sh
.venv/bin/python -m unittest discover -s math_evidence -p 'test_*.py'
```

134 tests pass, including 17 management tests. An opt-in hosted test created a
uniquely named synthetic fixture, verified referenced-taxonomy rejection and stale
plan rejection, backed up/deleted/restored the fixture exactly, checked immutable
restore conflicts and idempotency, then removed it and purged its backups:

```sh
.venv/bin/python math_evidence/examples/management/verify_hosted.py --execute-fixture
```

The [verification receipt](examples/management/pilot_verification.json) confirms
that all three existing research dataset versions and both stored taxonomies
were unchanged. Security, performance and health checks reported no warnings or
critical findings after the migration. Raw source files were also preserved in
the local cleanup/restore/purge tests.
