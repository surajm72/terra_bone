# Algebra 1 evidence collection

Collected November 30, 2026.

This starter collection contains **3 dataset packages, 10 full-text research papers and reports, and 4 documentation files**. Each stored artifact has a source URL, retrieval time, SHA-256 checksum, and Supabase object path in the [JSON manifest](/Users/sjmickiemouse/Desktop/terra_bone/math_evidence/manifest.json).

The sources span access to Algebra I, achievement, instruction, course placement, and engagement. Candidate topics are preliminary indexing tags. Variable definitions and causal estimates still require extraction and review.

## Datasets

| ID | Source and coverage | Contents and limits |
| --- | --- | --- |
| D001 | [2023-24 Civil Rights Data Collection: Algebra I and selected school context tables](https://ocrdata.ed.gov/data) (coverage: 2023-2024) | Seven complete original CSV tables: Algebra I, enrollment, school characteristics, school support, internet/devices, credit recovery, and district characteristics. The six school tables each contain 97,094 school records. Lossless ZIP repackaging preserves original CSV bytes. Privacy perturbation and reserve codes remain intact. |
| D002 | [Florida Spring 2025 B.E.S.T. Algebra 1 EOC: State Report of Schools](https://www.fldoe.org/accountability/assessments/k-12-student-assessment/results/2025.stml) (coverage: Spring 2025) | Original XLS with school identifiers, first-time tester counts, mean scores, proficiency percentages, and achievement-level distributions. One state and administration. Suppressed values and the state-total row need separate handling. |
| D003 | [KDD Cup 2010: Algebra I 2005-2006 development dataset](https://www.kdd.org/kdd-cup/view/kdd-cup-2010-student-performance-evaluation/Data) (coverage: 2005-2006) | Original ZIP of anonymous tutor step records: attempts, hints, timing, correctness, skills, and practice opportunities. Training contains 809,694 rows; the 3,967-row master and test views overlap. These logs are behavioral engagement proxies. |

CRDC and Florida can support school-level linkage after validating a school-code crosswalk and aligning periods. Anonymous tutor students cannot be linked to these school records or to individual study participants.

## Research papers and reports

The links open the source records. Cached PDF paths, full citations, versions, and cloud locations are retained in the JSON manifest.

| ID | Paper or report | Preliminary design and applicability |
| --- | --- | --- |
| P001 | [Effectiveness of Reading and Mathematics Software Products: Findings From Two Student Cohorts](https://eric.ed.gov/?id=ED504657) (2009) | Randomized educational-software evaluation across two student cohorts. |
| P002 | [Intensive Math Instruction and Educational Attainment: Long-Run Impacts of Double-Dose Algebra](https://www.nber.org/papers/w20211) (2014) | Regression discontinuity around the double-dose assignment threshold. |
| P003 | [The Aftermath of Accelerating Algebra: Evidence from a District Policy Initiative](https://eric.ed.gov/?id=ED529166) (2012) | Quasi-experimental analysis of policy-induced changes in algebra timing across cohorts. |
| P004 | [Access to Algebra I: The Effects of Online Mathematics for Grade 8 Students](https://eric.ed.gov/?id=ED527394) (2012) | School-randomized trial of access to an online Algebra I course. |
| P005 | [Getting Back on Track: Comparing the Effects of Online and Face-to-Face Credit Recovery in Algebra I](https://www.air.org/resource/brief/comparing-effectiveness-online-and-face-face-credit-recovery-algebra-i) (2016) | Student-randomized online versus face-to-face summer credit-recovery trial. |
| P006 | [College Preparatory Curriculum for All: Academic Consequences of Requiring Algebra and English I for Ninth Graders in Chicago](https://consortium.uchicago.edu/publications/college-preparatory-curriculum-all-academic-consequences-requiring-algebra-and-english) (2009) | Interrupted time-series cohort design with multiple comparisons. |
| P007 | [Example Problems that Improve Student Learning in Algebra: Differentiating between Correct and Incorrect Examples](https://eric.ed.gov/?id=ED543090) (2013) | Two classroom experiments with randomized worked-example conditions. |
| P008 | [Comparing and Discussing Multiple Strategies: An Approach to Improving Algebra Instruction](https://doi.org/10.1080/00220973.2021.1903377) (2021) | Nonrandomized school-level delayed-treatment comparison with covariate adjustment. |
| P009 | [A National Experiment Reveals Where a Growth Mindset Improves Achievement](https://www.nature.com/articles/s41586-019-1466-y) (2019) | Preregistered student-randomized trial in a nationally sampled public-high-school population. |
| P010 | [Better to Be Frustrated than Bored: The Incidence, Persistence, and Impact of Learners' Cognitive-Affective States during Interactions with Three Different Computer-Based Learning Environments](https://learninganalytics.upenn.edu/ryanbaker/publications.html) (2010) | Observational affect and behavior analyses across three learning environments. Background only; the algebra sample is outside the U.S. |

Working papers, author manuscripts, research briefs, and published articles are labeled by the version actually acquired. P008 uses nonrandomized school assignment. P009 measures broader grades and advanced mathematics enrollment. P010 supplies engagement concepts and does not supply direct U.S. Algebra I causal evidence.

## Documentation

- D001_DOC1: [2023-24 CRDC Public-Use Data File User's Manual](https://ocrdata.ed.gov/assets/downloads/2023-24%20User%27s%20Manual.pdf)
- D001_DOC2: [2023-24 Master List of CRDC Definitions](https://ocrdata.ed.gov/assets/downloads/2023-24%20Master%20List%20of%20CRDC%20Definitions.pdf)
- D001_DOC3: [2023-24 CRDC Appendix Workbook](https://ocrdata.ed.gov/assets/downloads/2023-24%20Appendix%20Workbook.xlsx)
- D002_DOC1: [2024-25 Florida B.E.S.T. End-of-Course Assessments Fact Sheet](https://cdn.fldoe.org/core/fileparse.php/20102/urlt/2425BESTEOCFactSheet.pdf)

The CRDC manual defines reserve codes, including suppression for data quality and suppression in compliance with executive order. Its appendix workbook includes the data dictionary. Florida's workbook states that results include first-time testers only and uses asterisks for suppressed values.

## Causal interpretation

Randomized assignment can identify effects of the assigned intervention under the study's assumptions. A bundled intervention does not isolate every component. Policy comparisons and observational data require additional identification assumptions. Engagement proxies, potential mediators, and contextual moderators should not be relabeled as independently established causes.

For each future graph edge, retain the exposure and outcome definitions, observation level, population, time order, design, adjustment set, effect estimate and units, uncertainty, and exact source locator. No causal contribution weights have been assigned in this batch.

## Files and storage

- [Machine-readable manifest](/Users/sjmickiemouse/Desktop/terra_bone/math_evidence/manifest.json) contains all source records, preliminary screening notes, raw field names, file hashes, local cache paths, and Supabase storage paths.
- [Selection](/Users/sjmickiemouse/Desktop/terra_bone/math_evidence/batches/001/selection.json) records source choices and download URLs.
- [Acquisition receipts](/Users/sjmickiemouse/Desktop/terra_bone/math_evidence/batches/001/receipts.jsonl) record each successful upload and verification.
- Raw data packages and documentation are in `alg_datasets`; research PDFs are in `alg_research`.
- [Manifest upload receipts](/Users/sjmickiemouse/Desktop/terra_bone/math_evidence/manifest_upload_receipts.json) identify immutable manifest snapshots in both buckets.

All 17 stored artifacts passed SHA-256 verification after retrieval from Supabase. The CRDC package is a selected-table archive, not a byte-for-byte copy of the full federal ZIP; each selected original CSV also has its own hash and source CRC32. Originals remain in the Git-ignored local downloads cache.
