# Paper evidence and taxonomy discovery

Use the [v2 statistical prompt](prompts/paper_discovery_v2.md) and
[recipe](run_specs/three_source_papers_v2.json) for a new extraction after
checking the page selections. The [workflow](WORKFLOW.md) includes the native
text scanner, source review, denominator rules and validation steps. The
reviewed pilot retains the frozen v1 model extraction for comparison.

`papers.py` implements the first paper path: verified PDFs → page packets →
structured study evidence → candidate taxonomy, mappings, proposals, and review
reports. It uses OpenAI Responses with a strict JSON schema, the native PDF,
and text labeled with physical PDF page numbers.

Keep extraction quality separate from the downstream [design and confounding
checks](EVIDENCE_SYNTHESIS.md). A faithfully transcribed result can still have
selection bias. For future batches capture who entered and completed each arm,
which test each adjustment applies to, which groups share students, and the
precision of the specific contrast. The [metric report](examples/synthesis/three_source_report.md)
shows these limits for P005 and P007.

After extraction and [source reconciliation](MERGING.md), the
[seed discovery stage](SEED_DISCOVERY.md) now proposes links to the starting
concept catalog and value domains, applies explicit review decisions and saves
an application-compatible candidate. It reuses accepted evidence without new
model calls and keeps source measurements distinct.

Implementation status, December 3, 2026: the real OpenAI pilot completed for
P005 and P007. Run `discovery-85e828905db143bff307a291` produced 3 study records,
32 findings, 38 candidate variables and 17 enumerated values. All accepted
quotations and reported numbers passed source validation. Eleven representative
[source reference checks](examples/papers/pilot_reference_review.json) passed;
completed replay verified the same artifacts without an API call. The test
suite passes 67 checks. The taxonomy remains provisional.

The initial quota rejection, nonstreaming timeout, and P007 output-length
failure remain in earlier run records. They produced no accepted P007 evidence.
Streaming, a bounded per-paper output allowance and citation-only repair now
handle the cases found in this pilot. API receipts and rejected responses are
retained alongside the accepted evidence for review.

The three-source rebuild uses `discovery-2524dda58e22def8a7ad6762`.
Its local receipt `runs/three_source_papers_result.json` lists the registered
artifact paths. The readable review and candidate taxonomy are under that
run's `outputs/` directory. The
[reference cases](examples/papers/pilot_reference_checks.json) are source-reviewed
evaluation material; they were not provided to the model as extraction input.

Review remains necessary for three unresolved multivariate outcome groupings,
the unranked `No Grade (Dropped)` category, canonical measurement units,
cross-study aliases and the confidence assessments. These are candidate
definitions, not a finalized schema or a normalized participant-level dataset.

## Run the two-paper pilot

From the repository root:

```sh
.venv/bin/python -m pip install -r math_evidence/requirements-papers.txt
.venv/bin/python math_evidence/papers.py math_evidence/run_specs/paper_discovery.json --preflight
.venv/bin/python math_evidence/papers.py math_evidence/run_specs/paper_discovery.json
```

Set `OPENAI_API_KEY` in the shell or `math_evidence/.env`; the latter is
Git-ignored. The key never belongs in a specification, prompt, snapshot,
receipt, or source-control commit. API billing credits must be available for
the key's account. Preflight does not load a key or make network/model calls.

The pilot selects P005, *Getting Back on Track*, and P007, *Example Problems
that Improve Student Learning in Algebra*. These have different experimental
conditions and multiple performance measures; P005 also reports engagement
measures. P007 contains two experiments that must remain distinct. Full source
descriptions and original locations are in the [manifest](MANIFEST.md).

The [v3 recipe](run_specs/paper_discovery.json) starts from the empty taxonomy
seed and processes both complete local PDFs. It uses `gpt-6.2-sol`, medium
reasoning effort, at most 24,000 output tokens per P005 call and 32,000 per P007
call, at most 16 findings per paper, at most two full-response validation repairs
and one small citation-only repair per paper, and at most six generation calls
per frozen run. Source limits are 100 pages and 180,000 native-text
characters per paper. Limits fail explicitly; the reader never silently
truncates a source. Native text is required; OCR is not implemented.

Original PDFs and their page text are sent to OpenAI with `store: false`.
Raw responses, requests, and receipt data stay in the local Git-ignored run
and model-cache directories. Requests contain the source documents but no
authorization header. `store: false` controls response storage at the API;
it is not a claim about every provider retention policy.

## Evidence contract

The strict schema in [paper_records.py](paper_records.py) contains:

| Record | Contents |
| --- | --- |
| Study | Experiment ID, design, assignment unit, population, reported sample size and its meaning, supporting passages. |
| Variable | Meaning, type, unit, measurement context, outcome family, study membership, categories, proposed aliases, actual experimental status and supporting passages. |
| Finding | Specific comparison, outcome, timing, reported direction, statistical conclusion, attribution scope, related variables, reported statistics, limitations and quality assessments. |
| Citation | One-based physical PDF page and a supporting quotation. |

Performance and engagement are outcome families, not interchangeable outcome
scales. Variables describe their actual role: intervention, outcome, covariate,
moderator, component, or context. Their verification status distinguishes
randomized, measured, described, and not established.

Each accepted finding must cite a configured current-study results page.
Quotations must contain at least eight normalized characters and occur on their
cited page after narrow whitespace, Unicode,
and line-break normalization. Numerical statistics and sample sizes must occur
in their supporting quotations; the pipeline does not calculate or convert
unreported statistics. Group labels, adjustment, unit and comparison context
remain explicit. Deterministic checks establish source traceability, not the
correctness of every model interpretation. Rendered figures and tables still
need review for label/value relationships and footnotes.

Null findings are retained as tested comparisons with no clear difference,
not equivalence or a verified benefit. Random assignment applies to the
assigned condition. A described teacher, pacing, content, or support component
does not inherit the entire package's causal effect. Adjustments and measured
associations remain distinct from randomized contributions. The model must
preserve separate experiments, conflicting reported samples, raw versus
adjusted estimates, exploratory comparisons, and marginal significance.

## Confidence rubric

`paper-triage-v1` is a custom, uncalibrated review index computed by
[evidence_confidence.py](evidence_confidence.py). It is not a probability that a
claim is true, a formal What Works Clearinghouse rating, a statistical confidence
interval, or a completed risk-of-bias assessment. The weights are initial
heuristics that require validation before research synthesis.

| Dimension | Maximum points | Coded assessments |
| --- | ---: | --- |
| Study design | 25 | Randomized 25; quasi-experimental 18; observational 8; descriptive 3; unknown remains unknown. |
| Attribution scope | 15 | Isolated randomized contrast 15; randomized package 12; quasi-experimental contrast 9; tested association 6; descriptive comparison 2; author hypothesis 0. |
| Bias controls for this result | 20 | Reported controls 20; supported concerns 10; high risk 0; not assessed remains unknown. Randomization alone is insufficient. |
| Measurement | 15 | Direct assessment 15; administrative record 13; validated self-report 12; unvalidated self-report or behavioral proxy 8; not assessed remains unknown. |
| Reported uncertainty | 15 | Interval or standard error 15; effect estimate plus significance 10; significance alone 5; unreported remains unknown. Individual-score SD is not effect uncertainty. |
| Analysis status | 10 | Preregistered 10; planned as described 6; exploratory 3; unreported remains unknown. A stated hypothesis does not establish preregistration. |

Known points give the conservative `evidence_index`. Unknown dimensions widen
`evidence_index_upper_bound` by their maximum weight; `assessed_weight` reports
how much could be assessed. Unknown is not silently recoded as low quality.
Domain assessments retain cited reasons. The separate traceability score
indicates successful citation checks and must not be interpreted as scientific
reliability. Statistical significance is stored separately from quality. The
index does not score the correctness of a proposed synonym or variable definition.

Taxonomy schema 2 adds per-variable `evidence_support`, scoped to source,
study, finding, and role. It includes the finding's confidence, experimental
status, attribution scope, and whether the result tested a package or isolated
contrast. Described/hypothesized contributors have attribution score zero;
covariates are adjustment-only; null contrasts have no directional attribution
score. Confidence is not averaged into a misleading paper-wide score.

The result-level distinction is informed by
[Cochrane's risk-of-bias guidance](https://www.cochrane.org/authors/handbooks-and-manuals/handbook/current/chapter-08)
and the [WWC handbooks](https://ies.ed.gov/ncee/wwc/handbooks/), without claiming
to implement either formal method.

## Outputs, review and reruns

| Output role | Artifacts |
| --- | --- |
| `paper_packets` | Native text, layout text, page dimensions, source IDs and hashes. |
| `paper_evidence` | Accepted study, variable and finding records, confidence dimensions, model receipts and coverage notes, separately per paper. |
| `model_responses` | Raw response and secret-free receipt for each returned model attempt, including rejected extractions. |
| `taxonomy_candidate` | Stable IDs, typed definitions, categories, scoped aliases and per-finding support. |
| `source_mappings` | Original paper constructs, citations and their taxonomy mappings. |
| `change_proposals` | Provisional additions and aliases linked to source profiles. |
| `review_report` | JSON coverage/counts/issues and readable findings, confidence ranges, limitations and variable examples. |

The run freezes code, requirements, prompt, source manifest, specification, base
taxonomy, runtime and installed PDF dependency versions. It records the actual
model returned by the API and token usage when a response is received. See the
[Responses reference](https://developers.openai.com/api/reference/resources/responses/methods/create),
[structured-output guide](https://developers.openai.com/api/docs/guides/structured-outputs)
and [PDF input guide](https://developers.openai.com/api/docs/guides/file-inputs).

Validation failures can request a bounded repair with the prior output and all
detected quotation/number errors. After full-response repairs, one small
formatting request may replace failed quotation text on its original page.
Only the failed citation paths are writable; it cannot edit a statistic,
variable, interpretation, or page number. The original interpretation responses,
patch response, exact patches and their receipts remain separately inspectable.
Every repaired result must pass the complete evidence validator again. This
request also consumes the run's model-call budget. Incomplete responses,
refusals and exhausted repairs fail the run. Network, quota and authentication
failures do not trigger automatic request retries. The client streams Responses events, saves the
response ID and request ID when generation starts, and accepts only a terminal
response. Its socket timeout is 600 seconds. A stream ending early is an error;
partial text is not assembled into accepted evidence. The call ledger records a
started request before sending; an uncertain failure still consumes a call from
that run's limit.

Identical request bodies reuse checksum-verified responses from `model_cache/`,
including across new run fingerprints. A completed run verifies and returns its
artifacts before making any model call. Failed runs retain work and receipts;
retrying uses saved responses where available. Model output is not inherently
deterministic, so exact replay uses the saved response rather than claiming
regeneration would produce identical text.

Every new definition and proposed alias remains provisional. Measurement
contexts are source-scoped by default; cross-study equivalence requires review.
The input taxonomy and existing dataset candidate are preserved. The first
pass produces published-result records, not invented participant-level X/Y
rows. The [application layer](APPLICATION.md) now builds and stores a versioned
study-evidence dataset from these outputs. Finalization tools, broader PDF/OCR
coverage, raw tabular row exports and statistical analysis remain later workstreams.

```sh
.venv/bin/python -m unittest discover -s math_evidence -p 'test_*.py'
```
