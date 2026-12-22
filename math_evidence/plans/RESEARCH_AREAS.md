# Research areas and next corpus

[Workflow](../WORKFLOW.md) · [Cohort register](../examples/readiness/cohorts.json) · [Reviewed pilot](../examples/readiness/three_source_report.md)

## How to organize the files

Use the four areas as **research tags**. Give each study or cohort one primary
tag for browsing and any additional tags justified by its content. Store each
original file once. A study linking multiple areas retains one identity.
The first tag in the registry is primary. An empty list means general evidence
or an unresolved intervention. A topic is never a reason to pool estimates.

| Area and ID | What belongs here | Example question |
| --- | --- | --- |
| Classroom practice · `classroom_practice` | How instruction takes place, delivery format, teacher practice, staffing, feedback and classroom routines | Does offering online versus in-person summer recovery change credit attainment? |
| Curriculum content · `curriculum_content` | What students learn or practice, sequence, materials, problem design and specific course programs | Do worked examples replacing a defined amount of guided practice improve transfer? |
| Tutoring and extra-school learning · `supplemental_learning` | Additional instruction beyond the main course, including after-school tutoring, mentoring and voluntary practice | Does an invitation to tutoring increase end-of-term achievement? What do we know separately about uptake? |
| External conditions and quality of life · `external_conditions` | Breakfast, sleep, travel, household resources and school start time | Does a later school start affect attendance or performance, and what changes in sleep? |

The boundary between the first two areas is the distinction between how a
lesson is delivered and what material it contains. A curriculum delivered
through an online course may involve both. A classroom software product
called a tutor still belongs with its instructional role. A software name
alone says nothing about additional tutoring outside class.

P005 is primarily classroom practice with curriculum content as a secondary
tag. Both P007 experiments focus on curriculum content and also involve
classroom practice. D002 remains general outcome context. No tutoring or
external-condition corpus has been assembled. The pilot did not move any
raw files or change physical storage buckets.

## Suggested next corpus

Start with online versus face-to-face summer Algebra I credit recovery, since
P005 gives us an existing assignment comparison and a set of questions to
replicate. This is a proposal. The area and scope remain open for selection.

1. Record a dated search plan, eligible grades, geography, school years,
   failed-course eligibility, comparison, study designs, outcomes and exclusions.
2. Gather primary studies, companion reports, appendices and codebooks.
   Record repeated publications against one cohort before counting studies.
3. Seek independent studies with the same target question. Keep credit,
   course grades, common tests, self-reported engagement and later enrollment
   in separate measurement groups. Record retention and actual uptake.
4. Select a human-coded validation sample before seeing model results.
   Include missing outcomes, negative findings, changing denominators,
   multiple reports, shared controls, suppressed rows and near-match variables.
5. Compare extraction recall against the enumerated eligible results and
   precision against all extracted results in the sampled documents. Count
   wrong sign, unit, group, test type and design separately. Record sample
   size, reader identities and disagreements. Freeze the acceptance standard
   before expanding. The current 11 regression cases do not provide these rates.
6. Run the [workflow](../WORKFLOW.md). Review failed checks, unresolved links
   and coverage before choosing whether to expand or change the search.

## Statistical TODOs

- [ ] **Instrumental-variable strength and uptake.** Extract the first-stage
  treatment contrast and uncertainty. Add weak-instrument diagnostics for
  the chosen estimator, assess independence, exclusion and monotonicity,
  and distinguish an offer from receipt among compliers.
- [ ] **Regression Robustness Value.** Implement and independently validate
  sensitivity to omitted confounding for supported regression models. State
  the target reduction, degrees of freedom and benchmark covariates. See
  [Cinelli and Hazlett](https://academic.oup.com/jrsssb/article/82/1/39/7056023).
- [ ] **Adjusted observational causal estimates.** Define the treatment,
  comparator, eligible population, time zero, follow-up and target effect.
  Justify the pre-exposure adjustment set, check balance and overlap, account
  for clustering and missingness, and evaluate unmeasured confounding before
  interpreting an adjusted contrast causally.

## Further review

- [ ] Obtain independent human coding for a held-out sample and resolve disagreements.
- [ ] Confirm or revise provisional equivalence decisions and prior weights.
- [ ] Run a new extraction with the revised statistical prompt and compare it
  against the held-out sample. Only PDF preflight was performed with this prompt.
- [ ] Fit and visualize an evidence-backed graph after reviewing individual
  claims, compatible replications and uncertainty. Keep unsupported edges
  labeled as hypotheses.
