# Research-informed Algebra I variable seed

Draft for review — December 14, 2026.

Use a cited starting vocabulary, discover operational measurements beneath it, and propose
extensions when sources do not fit. Keep causal hypotheses separate from variable meanings.

This draft contains **80 candidate concepts**, **16 measurement/provenance
fields**, two derived-analysis definitions, and a small prior with **15 nodes and
25 hypothetical edges**. It also proposes links for all 50 existing operational variables.

[Concept catalog](../taxonomies/algebra_seed_concepts_v1.json) · [Causal prior](../taxonomies/algebra_causal_prior_v1.json) · [Pilot link proposals](../examples/taxonomy_seed/pilot_concept_links.json)

The companion [starting value domains](../VALUE_DOMAINS.md) now propose types,
units, ranges, categories and source-definition requirements for all 80 concepts
and 16 metadata fields. The registry and its checker are provisional; seed
discovery uses them for source-linked mapping and domain proposals.

## Status and scope

This concept catalog is now an input to the [seed discovery stage](../SEED_DISCOVERY.md).
Source discovery retains its existing operational seed. The new stage links source
measurements to concepts/domains and saves a schema-4 taxonomy compatible with the
existing application and storage tools. The pilot adds proposed links to the 50
operational variables; the application check retains all 2,209 original records.

Most proposed inputs are not measured in the current pilot. Inclusion means a construct
is worth defining and looking for; it does not establish prediction or causation. References
provide framework, measurement or research motivation, not a systematic review of each edge.
Preferred value types can differ from an actual source's scale or categorical bands.
The table's levels describe the native construct. Class/school summaries require
distinct operational definitions with their aggregation, instrument and cohort retained.
References motivate constructs or study designs; exact item correspondence and instrument
validation remain to be reviewed.

Concepts do not have permanent X/Y roles. Baseline and posttest can instantiate the same
construct at different times. Adjustment depends on the exposure and estimand. Core/extension
priority is a review convenience and does not restrict discovery.

## Domains

| Domain | Concepts |
| --- | ---: |
| Learner background | 10 |
| Family and home | 8 |
| Teacher preparation and experience | 6 |
| Curriculum and instruction | 18 |
| Classroom and peer context | 5 |
| School resources and schedule | 8 |
| Engagement, motivation and participation | 10 |
| Achievement and academic progression | 15 |

## Learner background

| Concept key | Meaning / measurement | Preferred type; level |
| --- | --- | --- |
| `age_at_baseline` | Years at a dated baseline; preserve precision. | continuous; student |
| `grade_level` | Enrollment grade during the target course; retain accelerated Algebra I placement. | ordinal; student |
| `gender_identity_as_recorded` | Preserve reporter, source categories and definition; distinguish from sex. | categorical; student |
| `sex_as_recorded` | Retain source wording and categories; ambiguously labeled fields remain unresolved. | categorical; student |
| `race_as_recorded` | Preserve source classifications, multiple selections, respondent and year. | categorical; student |
| `ethnicity_as_recorded` | Keep combined versus separate race/ethnicity schemes; no guessed crosswalk. | categorical; student |
| `home_language` | Language or languages used at home; distinct from proficiency or program status. | categorical; student, household |
| `english_learner_status` | Source-defined current/former support-program status and reference date. | categorical; student |
| `learning_support_status` | Documented support classifications and assessment accommodations; provision differs from underlying need. | categorical; student |
| `prior_algebra_exposure` | Prior enrollment, completion, failure or partial course exposure; specify semester and timing. | categorical; student |

## Family and home

| Concept key | Meaning / measurement | Preferred type; level |
| --- | --- | --- |
| `household_income` | Income in a defined period; currency, year, household definition and band bounds required. | continuous; household |
| `household_size` | People sharing the relevant income/resources under a dated household definition. | integer; household |
| `guardian_education` | Educational attainment of an identified guardian; preserve whose education and category scheme. | ordinal; guardian, household |
| `guardian_academic_support` | Specific supportive behaviors, frequency, reporter and time window; separate homework help from autonomy support. | continuous; student, guardian |
| `guardian_academic_expectations` | Expected mathematics/educational attainment; distinguish expectations from aspirations. | ordinal; guardian, student |
| `guardian_school_communication` | Contacts in a specified period; record initiator and routine versus problem-triggered purpose. | continuous; guardian, student |
| `quiet_study_space_access` | Access to a usable quiet study space; preserve graded availability and reporter if supplied. | boolean; student, household |
| `home_internet_access` | Availability and adequacy for coursework; preserve source-defined access/reliability categories. | categorical; student, household |

## Teacher preparation and experience

| Concept key | Meaning / measurement | Preferred type; level |
| --- | --- | --- |
| `teacher_total_experience_years` | Accumulated teaching years before the interval; retain breaks and reference date. | continuous; teacher |
| `teacher_algebra_experience_years` | Years teaching Algebra I before the interval; distinct from total experience. | continuous; teacher |
| `teacher_math_qualification` | Documented degrees, preparation or qualifications; keep different qualification measures separate. | categorical; teacher |
| `teacher_instruction_observation_rating` | Named observation rubric, rater, dates, domains and scale; not a universal quality score. | continuous; teacher, classroom |
| `teacher_professional_learning_hours` | Hours, content, format and dates of Algebra I-related learning; attendance does not establish implementation. | continuous; teacher |
| `teacher_continuity` | Teacher changes, substitutions or co-teaching during the interval, with dates. | categorical; student, classroom |

## Curriculum and instruction

| Concept key | Meaning / measurement | Preferred type; level |
| --- | --- | --- |
| `curriculum_program_version` | Named program, version, unit and intended population; distinguish prescribed from delivered practices. | categorical; classroom, school |
| `curriculum_content_coverage` | Content actually covered in a specified topic domain; denominator required for coverage proportions. | continuous; classroom |
| `curriculum_topic_sequence` | Order and timing of topics/prerequisites, with planned/delivered status; no invented sequence-quality score. | text; classroom, school |
| `instructional_delivery_mode` | Source-defined in-person, online or blended arrangement; preserve support and synchrony details. | categorical; student_course, classroom |
| `instructional_technology_platform` | Product/version and reported features or use; a platform is distinct from delivery mode. | categorical; student_course, classroom |
| `correct_worked_example_exposure` | Assigned/received exposure to correct solved examples; preserve counts versus time and the task. | continuous; student, classroom |
| `incorrect_worked_example_exposure` | Assigned/received exposure to error-containing examples; preserve labeling, analysis task and dose. | continuous; student, classroom |
| `guided_practice_exposure` | Practice received with guidance/feedback; scheduled counts, completed counts and time remain separate measures. | continuous; student, classroom |
| `self_explanation_support` | Prompts/activities eliciting explanations; preserve type, response format and dose. | categorical; student, classroom |
| `solution_strategy_instruction` | Selecting, comparing or generating solution methods; preserve source strategy definitions. | categorical; student, classroom |
| `formative_assessment_use` | Separate administering an assessment, receiving results and adapting instruction; distinct from data availability. | categorical; teacher, classroom |
| `feedback_timeliness` | Delay between work and feedback in hours or source categories; quality is not implied by speed. | continuous; student, classroom |
| `tutoring_exposure` | Mathematics support actually received; minutes/hours, provider and period; assignment is a different measure. | continuous; student |
| `allocated_algebra_instruction_time` | Scheduled minutes per week/unit; distinguish allocation from attendance and active task time. | continuous; student_course, classroom |
| `prior_content_remediation` | Revisiting prerequisites; record targeted content, diagnostic basis, timing and dose. | categorical; student, classroom |
| `instructional_treatment_package` | Study-specific assigned condition with all bundled differences and assignment unit/method. | categorical; student, classroom, school |
| `practice_replacement_policy` | Planned practice problems replaced by other activities, relative to a specified schedule; not received practice dose. | integer; student_course, classroom |
| `instructional_support_staffing` | Roles/availability of teachers, mentors or support staff; retain qualifications and actual contact separately. | text; student_course, classroom |

## Classroom and peer context

| Concept key | Meaning / measurement | Preferred type; level |
| --- | --- | --- |
| `class_size` | Students in the actual instructional class at a date; school test-cohort counts are not class size. | integer; classroom |
| `peer_baseline_achievement` | Classmates' prior scores; instrument/cohort/aggregation required; exclude focal student for individual peer exposure. | continuous; classroom |
| `perceived_teacher_support` | Student-reported personalized support under a named instrument; distinct from staff counts or observed instruction. | continuous; student |
| `grading_expectation_clarity` | Perceived clarity of grading expectations; retain item/scale and distinguish mathematical explanation clarity. | continuous; student |
| `perceived_course_difficulty` | Source-defined difficulty perception; higher difficulty is not automatically worse teaching or lower engagement. | continuous; student |

## School resources and schedule

| Concept key | Meaning / measurement | Preferred type; level |
| --- | --- | --- |
| `school_start_time` | Local school-day start time with term, date and time zone; distinct from Algebra I lesson time. | continuous; school |
| `algebra_class_start_time` | Local lesson start time, rotation/day, term and schedule changes. | continuous; student_course, classroom |
| `per_pupil_instructional_spending` | Currency, price year, expenditure scope and enrollment denominator required. | continuous; school, district |
| `school_math_support_staffing` | Support-personnel FTE/headcount, roles, denominator and year; distinct from staff assigned to one class. | continuous; school |
| `school_economic_composition` | Economic composition under a source criterion; preserve denominator/year and distinguish eligibility proxies from income. | continuous; school |
| `school_location_context` | Source-defined setting/urbanicity/geography and year; school identifiers alone are not this exposure. | categorical; school |
| `school_safety_climate` | Reported/observed safety-related conditions; retain instrument, reporter, aggregation and window. | continuous; student, school |
| `school_night_sleep_duration` | Hours/night and averaging window; distinguish baseline sleep from sleep during a schedule intervention. | continuous; student |

## Engagement, motivation and participation

| Concept key | Meaning / measurement | Preferred type; level |
| --- | --- | --- |
| `student_engagement` | Source engagement instrument pending item/dimension review; no inferred behavioral/emotional/cognitive subtype. | continuous; student |
| `behavioral_engagement` | Participation, effort or task involvement under a named log, observation or survey measure. | continuous; student |
| `emotional_engagement` | Affective involvement/reactions under a named measure; related attitudes remain separately defined. | continuous; student |
| `cognitive_engagement` | Strategic investment in understanding or self-regulation; do not infer a score from test achievement alone. | continuous; student |
| `math_interest` | Interest or liking under a named instrument, domain and time; combined liking/confidence requires composite review. | continuous; student |
| `math_self_efficacy` | Belief in capability on specified tasks; retain task scope and instrument, distinct from achievement. | continuous; student |
| `math_anxiety` | Named scale and context; distinguish mathematics anxiety from test anxiety. | continuous; student |
| `attendance_rate` | Days/lessons attended relative to eligible days/lessons in a specified window; preserve tardiness separately. | continuous; student |
| `assignment_completion_rate` | Completed/assigned tasks with period and denominator; submission and correctness differ. | continuous; student |
| `computer_use_comfort` | Self-reported comfort/enjoyment with item/scale; technology attitudes are distinct from proficiency or overall engagement. | continuous; student |

## Achievement and academic progression

| Concept key | Meaning / measurement | Preferred type; level |
| --- | --- | --- |
| `mathematics_assessment_achievement` | Instrument/version, content, scoring, occasion and population; may include more than Algebra I. | continuous; student |
| `algebra_assessment_achievement` | Instrument-specific Algebra I results; scale scores, percent correct and achievement distributions remain different measures. | continuous; student |
| `conceptual_understanding` | Understanding of concepts/relationships within a domain; broad and targeted item sets remain distinct. | continuous; student |
| `procedural_fluency` | Execution of procedures; preserve accuracy, efficiency and trained/isomorphic item-set definitions. | continuous; student |
| `transfer_problem_solving` | Applying learning to tasks extending beyond training; define novelty and item set. | continuous; student |
| `mathematical_reasoning` | Justification/explanation assessed under tasks/rubrics; distinguish assessment from explanation prompts. | continuous; student |
| `conceptual_encoding_errors` | Task-coded reconstruction errors involving specified conceptual features; retain task, rules and denominator. | integer; student |
| `nonconceptual_encoding_errors` | Task-coded reconstruction errors classified as non-conceptual; preserve error taxonomy and denominator. | integer; student |
| `procedural_flexibility` | Producing/selecting effective methods under a rubric; generation and efficient-strategy selection differ. | continuous; student |
| `course_grade` | Course mark, grading scheme and date; dropped/no-grade remains outside the ordered grade scale. | ordinal; student_course |
| `algebra_credit_attainment` | Whether defined Algebra I credit was earned; preserve passing rule, semester, population and denominator. | boolean; student_course |
| `subsequent_math_enrollment` | Enrollment in a defined later course/level and follow-up interval; distinct from credit attainment. | boolean; student |
| `subsequent_math_credit_attainment` | Credit in a specified later course/semester; distinct from enrollment-conditional passing. | boolean; student_semester |
| `cumulative_math_credits` | Accumulated math credits by a cutoff; preserve semester/full-year credit convention. | continuous; student |
| `graduation_on_track` | Administrative status under a defined credit/failure rule and date; distinct from actual graduation. | boolean; student |

## Clarifications for the initial examples

- Parenting becomes specific academic support, expectations, communication and home resources,
  with reporter, behavior and time window. Support can respond to earlier difficulty.
- Pretest availability is metadata. Pretest scores measure baseline achievement; diagnostic
  use to change instruction is a separate exposure.
- Preserve source gender, sex, race and ethnicity definitions. Investigate explicit access,
  resource and treatment mechanisms; no presumed innate-ability edges or guessed category crosswalks.
- Income needs currency, period, household definition and band bounds. School economic
  composition and meal eligibility are different proxies/aggregates.
- Teacher rating needs rubric, rater and date. Observation ratings, student perceptions and
  outcome-derived value-added measures require separate definitions. A rating using the
  target posttest is not a pre-course cause. Experience is distinct from instructional quality.
- Curriculum separates program/version, content, sequence, mode, examples, practice, prompts,
  strategies, remediation, staffing and time. Preserve bundled treatment assignments.
- School bell time differs from the Algebra I lesson time; sleep and attendance are possible
  mechanisms whose direction/size must be assessed in the relevant population.

## Measurement and provenance

| Field | Meaning |
| --- | --- |
| `pretest_available` | Usable pre-instruction measurement exists in the available evidence. |
| `posttest_available` | Usable post-instruction measurement exists. |
| `paired_student_linkage_available` | Pre/post values can be linked to the same students with known coverage. |
| `assessment_instrument_ids` | Pre/post instruments, versions, content scopes and scales. |
| `assessment_dates` | Measurement dates relative to the instructional exposure. |
| `measurement_scale_and_unit` | Scoring rules, units, bounds and documented linking/equating. |
| `observation_level` | Actual student/class/school measurement unit, independent of sample size. |
| `aggregation_and_denominator` | Statistic, eligible cohort and denominator for an aggregate. |
| `tested_student_count` | Tested students represented by a result; distinct from enrollment and class size. |
| `matched_student_count` | Students represented at both occasions under documented linkage. |
| `missingness_or_suppression_reason` | Missing/suppressed/not collected/not applicable status and original source code. |
| `assignment_method` | Assignment design, unit and date, retaining any uncertainty. |
| `measurement_reporter_and_rater` | Reporter/rater and protocol; student, guardian, teacher, observer or administrative source. |
| `source_study_cohort_ids` | Source/study/cohort/group provenance. |
| `student_class_teacher_school_ids` | Linkage identifiers with dates; identifiers alone are not causal mechanisms. |
| `teacher_rating_method` | Rubric, dates, rater and whether student outcomes or the target posttest enter the rating. |

Each operational measurement also needs instrument/version, scoring/category domain,
population, timing, aggregation/denominator and source evidence. Source-defined categories
remain source-defined until reviewed aliases or explicit transformations are supported.
Missing/suppressed values remain distinct from zero.

Comparable learning gain requires matched/comparable cohorts and linked measurement scales.
A baseline-adjusted posttest comparison requires a defined exposure, appropriate baseline
and justified adjustment set. For longstanding family/school exposures, baseline achievement
may mediate earlier effects. The Florida school snapshot supplies no paired pre/post data.

## Initial causal sketch

All arrows are hypotheses. This diagram mirrors all 15 nodes and 25 edges in the JSON
prior. Further causes, measurement and selection structure are still omitted; it is not
yet a sufficient adjustment DAG. Effect signs/magnitudes and numeric prior confidence
are unset. The [Mermaid source](../taxonomies/algebra_causal_prior_v1.mmd) is also saved.

```mermaid
flowchart LR
  subgraph phase_history["Earlier history"]
    income_history["Household income before the course"]
    support_history["Earlier guardian support"]
    previous_grades["Previous mathematics grades"]
  end
  subgraph phase_baseline["Before instruction"]
    baseline_achievement["Baseline achievement"]
    baseline_engagement["Baseline engagement"]
    teacher_experience["Assigned teacher experience"]
    curriculum["Curriculum/program"]
    assignment["Package/course assignment"]
    class_size["Assigned class size"]
    start_time["School start time"]
  end
  subgraph phase_instruction["During instruction"]
    examples["Examples actually received"]
    sleep["Sleep during the course"]
    attendance["Attendance during the course"]
    engagement["During-course engagement"]
  end
  subgraph phase_posttest["Posttest"]
    posttest["Posttest achievement"]
  end
  income_history -.-> baseline_achievement
  support_history -.-> baseline_achievement
  support_history -.-> engagement
  baseline_achievement -.-> assignment
  baseline_achievement -.-> posttest
  baseline_achievement -.-> engagement
  baseline_engagement -.-> engagement
  baseline_engagement -.-> posttest
  teacher_experience -.-> examples
  teacher_experience -.-> posttest
  curriculum -.-> examples
  assignment -.-> examples
  assignment -.-> posttest
  examples -.-> engagement
  examples -.-> posttest
  class_size -.-> posttest
  class_size -.-> engagement
  start_time -.-> sleep
  start_time -.-> attendance
  sleep -.-> engagement
  sleep -.-> posttest
  attendance -.-> engagement
  attendance -.-> posttest
  engagement -.-> posttest
  previous_grades -.-> posttest
```

The proposed arrow **previous mathematics grades → posttest achievement** leaves open
whether grades add information after accounting for baseline achievement. Earlier
grades can represent preparation, habits or grading context; the arrow does not
establish a direct causal effect. The current pilot's summer course grade is a
later outcome, not an already observed prior-grade input.

The JSON prior separates baseline/during-course engagement, assignment and received dose.
Randomized package assignment and observational course placement require different graphs.
Incoming assignment arrows must reflect the actual design. Received dose is not automatically
randomized, and package effects cannot be allocated to individual components by assumption.
Within-period feedback requires finer time indexing or alternative longitudinal graphs.

Teacher ratings and availability/attrition require measurement/selection models. Demographic
descriptors remain in the catalog without default innate-ability or direct-score assumptions.
Observational fit can challenge implications, but cannot automatically prove the whole graph
or prove an edge absent. Identification, clustering, interference and transportability remain open.

## Existing-pilot link proposals

The dataset remains `dataset-ebcb49c9d153df81fa63ace3`. No sources were re-extracted or
stored versions changed. All links are construct/metadata review proposals, not aliases,
measurement-equivalence approvals, scalar decompositions or pooling decisions.

| Proposal status | Existing variables |
| --- | ---: |
| composite_or_package_review | 6 |
| concept_link_proposed | 39 |
| metadata_link_proposed | 5 |

Florida mean scores and achievement distributions can link to an Algebra I achievement
concept while keeping their instrument, statistic and school-cohort scope. Tested-student
count maps to denominator metadata, never class size. Joint batteries and combined
liking/confidence remain composite-review items; no component values are manufactured.

## Research anchors

- **NRC2001** — [Adding It Up: The Strands of Mathematical Proficiency](https://www.nationalacademies.org/read/9822/chapter/6). Kind: construct_framework. Scope: Primarily pre-K–8 mathematics, including beginning algebra; constructs do not establish instrument equivalence.
- **FREDRICKS2004** — [School Engagement: Potential of the Concept, State of the Evidence](https://journals.sagepub.com/doi/full/10.3102/00346543074001059). Kind: construct_review. Scope: Behavioral, emotional and cognitive engagement; adjacent attitudes and participation proxies remain distinct.
- **HSLS09** — [High School Longitudinal Study of 2009 questionnaires](https://nces.ed.gov/surveys/hsls09/questionnaires.asp). Kind: measurement_design. Scope: US ninth-grade cohort; student, parent, teacher and school instruments with algebra-focused assessments. Collecting a variable is not evidence of its effect.
- **IES_ALGEBRA** — [Teaching Strategies for Improving Algebra Knowledge in Middle and High School Students](https://ies.ed.gov/ncee/wwc/Docs/PracticeGuide/WWC_Algebra_PG_Revised_02022018.pdf). Kind: practice_guide. Scope: Algebra instruction involving solved problems, representations and strategy choice; evidence levels vary by recommendation.
- **PAPAY_KRAFT2015** — [Productivity returns to experience in the teacher labor market](https://annenberg.brown.edu/publications/productivity-returns-experience-teacher-labor-market-methodological-challenges-and-new). Kind: longitudinal_research. Scope: Teacher experience and estimated contributions to achievement; no universal experience effect or teacher-rating scale is assumed.
- **EDWARDS2012** — [Early to rise? The effect of daily start times on academic performance](https://www.sciencedirect.com/science/article/pii/S0272775712000830). Kind: quasi_experimental_research. Scope: Wake County middle schools, 1999–2006; school schedule variation and test scores. Algebra I transportability remains unassessed.
- **KRUEGER1997** — [Experimental Estimates of Education Production Functions](https://www.nber.org/papers/w6051). Kind: randomized_research. Scope: Project STAR, Tennessee kindergarten–grade 3; class-size results are not Algebra I estimates.
- **HERNAN_ROBINS** — [Causal Inference: What If](https://miguelhernan.org/whatifbook). Kind: causal_methods. Scope: Causal assumptions, identification, measurement and selection; data fitting alone does not identify every direction.
- **P005** — Getting Back on Track: Comparing the Effects of Online and Face-to-Face Credit Recovery in Algebra I (existing pilot). Kind: existing_pilot. Scope: Existing extracted source; retain study, measurement and comparison context. No new extraction performed.
- **P007** — Example Problems that Improve Student Learning in Algebra: Differentiating between Correct and Incorrect Examples (existing pilot). Kind: existing_pilot. Scope: Existing extracted source; retain study, measurement and comparison context. No new extraction performed.

## Next review and implementation

1. Review the variable definitions and choose the first exposure, outcome, population and interval.
2. Review the 50 concept-link proposals, especially treatment packages and combined outcomes.
3. Review the [proposed value domains](../VALUE_DOMAINS.md), then specify source-specific
   operational instruments, category domains, timing and scope for accepted concepts.
4. Use the [implemented review workflow](../SEED_DISCOVERY.md) to apply accepted
   construct-to-measurement links and source proposals, preserving operational IDs,
   lineage and exact-context merge safeguards.
5. Review a source/design-specific graph, identify missing measurements, then fit justified analyses.

Artifact checks: JSON parse, unique IDs, reference/target integrity, all 50 pilot variables
represented, graph endpoints, temporal order and cycle check. These do not validate the hypotheses.
