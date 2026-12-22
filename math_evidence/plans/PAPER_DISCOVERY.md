# Paper to taxonomy pilot plan

Planning checkpoint: December 3, 2026, America/Los_Angeles.

December 21, 2026 — The [downstream metric review](../EVIDENCE_SYNTHESIS.md)
retains 28 paper differences from 22 findings. Ten findings have no matching
arm contrast. The next extraction benchmark should include unmatched tests,
shared controls, outcome denominators and the distinction between adjusted
tests and descriptive means.

Status: implemented locally in [the paper executor](../PAPER_DISCOVERY.md),
with source validation, bounded model extraction, result-level confidence,
candidate taxonomy construction, review artifacts and retry/replay tests.
The pilot now selects two papers, P005 and P007 (two experiments in the latter).
The live OpenAI run completed as `discovery-85e828905db143bff307a291`: 3 study
records, 32 findings, 38 candidate variables and 17 enumerated values. Source
validation, 11 representative reference checks and completed replay passed.
The candidate still requires semantic and scientific review, including three
unresolved multivariate outcome groupings and the unranked dropped-grade status.
Initial quota, timeout and output-length failures are preserved separately.

The original plan below started with one complete path using P005,
*Getting Back on Track: Comparing the Effects of Online and Face-to-Face Credit
Recovery in Algebra I*. Start from the empty taxonomy seed and preserve the
existing dataset candidate independently. The broader context is in the
[extraction plan](EVIDENCE_EXTRACTION.md).

## Small implementation sequence

1. **Define paper evidence records and reference examples.** Record source ID,
   file hash, page and passage/table location, original labels, definitions,
   units, possible values, and study/measurement context. Distinguish measured
   variables, assigned intervention conditions, and described context. Keep
   reported results separate from variable definitions. Manually check a small
   set of P005 examples to guide the implementation.

2. **Read the PDF with source locations.** Extract page text and tables while
   retaining headings, captions, and footnotes. Inspect relevant rendered pages
   to verify layout-dependent associations. Flag unreadable or chart-only
   findings for review when reliable values cannot be recovered; missing
   information remains explicit.

3. **Add bounded model extraction.** Choose a model/provider and versioned
   prompt that turn relevant passages into structured evidence records and
   candidate variable/category definitions. Require supporting passages and
   page references. Save model configuration, prompts, outputs, and unresolved
   interpretations. Define execution limits before the first model run.

4. **Connect paper evidence to taxonomy discovery.** Extend the shared contracts
   for paper definitions and reported statistics/estimates, preserving their
   study context. Reuse the existing taxonomy validation, mapping, and proposal
   machinery where applicable. Record proposed new meanings and aliases for
   review. Add a paper-capable execution configuration while keeping existing
   dataset specifications and frozen runs compatible.

5. **Run and check the pilot.** Compare extracted measures, categories,
   definitions, and representative reported results against the checked source
   examples. Test citation validity, missing information, repeated mentions,
   and context distinctions. Generate a candidate taxonomy, source mappings,
   change proposals, and a readable review report. Confirm safe reruns.

## First milestone

One real paper produces inspectable evidence and candidate taxonomy entries,
with each proposal linked to its supporting page/passage or table. The report
identifies omissions and unresolved interpretations. No individual student rows
are synthesized from published summaries, and a described intervention
component is not treated as an independently measured effect.

Once that path passes review, expand to the remaining papers and additional PDF
layouts. The first pass does not aim to solve every scanned document, chart,
or table format.
