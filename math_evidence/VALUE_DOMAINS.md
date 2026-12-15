# Starting value domains

The [domain registry](taxonomies/algebra_seed_value_domains_v1.json) proposes value
rules for all **80 starting concepts** and **16 measurement/provenance fields**.
It pins the existing concept catalog by ID, version and SHA-256. All rules remain
**provisional**, and the checker operates in **review-only** mode.

The registry is a companion to the concept catalog. The new
[seed discovery stage](SEED_DISCOVERY.md) consumes it after source extraction,
proposes measurement links, runs bounded domain checks and saves reviewed
extensions as a new candidate. Existing dataset builders accept the enriched
taxonomy and retain its seed layer. They continue to use operational source
mappings; exhaustive per-record domain enforcement remains separate work.

## Proposed starting rules

| Measurement | Proposed representation and bounds |
| --- | --- |
| Age or teaching experience | Years, at least 0; no invented upper age/experience cutoff. |
| Household size | Integer people, at least 1. |
| Actual class size | Integer students, at least 1; a class mean or school tested cohort needs a different measurement definition. |
| Tested/matched student count | Integer students, at least 0; denominator metadata, not class size. |
| Exposure counts, errors or scheduled replacements | Integer count, at least 0, with counted event/item and window. |
| Contact/instruction time | Hours or minutes, at least 0; separate profiles and no implicit conversion. |
| Attendance, assignment completion, content coverage, economic composition | Proportion from 0 to 1, or percent from 0 to 100, inclusive; numerator, denominator and window required. |
| School/class start time | Local minutes after midnight, at least 0 and less than 1440; date/term and time zone required. |
| School-night sleep | Hours per night from 0 to 24, inclusive; a dimensional bound, not a recommended range. |
| Household income | Source-defined currency/period; no universal lower or upper bound. Negative net income and source bands require their own interpretation. |
| Per-pupil spending, staff FTE or credits | At least 0, with currency/price year, FTE or credit convention retained. |
| Teacher ratings, engagement surveys and assessment scores | Named instrument, scoring rule, source units and source bounds; no assumed universal 1–5 or 0–100 scale. |
| Course grades and other ordered source categories | Source categories and explicit order; dropped/no-grade is outside the grade scale. |
| Demographics, qualifications, programs and similar categories | Source-defined enumeration and single/multiple selection; no guessed demographic list or crosswalk. |
| Delivery mode | Proposed starting values: in person, online and blended; additional values become review items. |
| Binary indicators | JSON true/false; missing and unknown are separate statuses. |

These bounds describe measurements, not effect sizes, regression coefficients,
standard errors or confidence intervals. A signed treatment effect is not an
invalid achievement score. Statistical results need their own value definitions.
Different instruments, encodings, aggregation levels and study environments
retain distinct operational measurements even when they share a concept.

## How definitions are stored

The registry contains 26 reusable `profiles` and 96 `assignments`. Each concept
or metadata field has one assignment listing its permitted starting profiles,
required measurement context and a note. Multiple profiles are explicit
alternatives, not permission to convert or pool values.

Each profile defines:

- A data type and single/multiple-value representation.
- A known unit, a source-defined unit, or no applicable unit.
- Numeric bounds and inclusive/exclusive endpoints, or a requirement to obtain
  bounds from the source instrument. A null endpoint means no proposed endpoint;
  source-defined bounds still require review until supplied.
- Categories, their order where applicable, and source-scoped aliases.
- A category policy: `source_defined`, `extendable`, or `closed`.
- Required context, review status and the reason for the proposal.

For example, the numeric part of `nonnegative_years` is:

```json
{
  "data_type": "continuous",
  "unit": "years",
  "unit_status": "known",
  "bounds": {
    "minimum": 0,
    "maximum": null,
    "minimum_inclusive": true,
    "maximum_inclusive": true
  },
  "bounds_status": "proposed",
  "review_status": "provisional"
}
```

This is an excerpt; use the complete profile when editing the registry. Shared
profiles affect every assignment that references them. Create a separate profile
when only one measurement needs a different definition.

## Validate and inspect

From `math_evidence`, with the existing project environment:

```sh
../.venv/bin/python seed_domains.py validate
../.venv/bin/python seed_domains.py show concept.teacher_total_experience_years
../.venv/bin/python seed_domains.py show concept.instructional_delivery_mode
```

Validation checks the pinned catalog, complete target coverage, preferred types,
profile references, units, bounds, category ordering and conflicting alias scopes.
It checks structure and consistency; it does not establish a scientific scale's
validity or verify a source quotation.

An explicitly selected measurement can be checked before integration:

```sh
../.venv/bin/python seed_domains.py check concept.teacher_total_experience_years \
  --profile nonnegative_years --value 12 --unit years \
  --context '{"source_id":"example","observation_level":"teacher","measurement_time":"baseline","measurement_definition":"Years taught before the target course","reference_date":"2026-09-01"}'
```

`--value` and `--context` take JSON. The checker never guesses a profile from a
value's magnitude. A percent passed to a proportion profile is flagged, not
rescaled. Numeric strings and boolean codes are not silently coerced.

For a source score, context must additionally supply `instrument_id`,
`scoring_rule`, `measurement_window` and `source_bounds`, for example
`{"minimum":1,"maximum":5}`. Inclusive endpoints default to true. Bounds must
come from the instrument definition, not the minimum/maximum observed in a sample.
For source categories, supply `category_scheme_id`, `source_categories` and
`value_cardinality` (`single` or `multiple`); ordinal profiles additionally need
`source_category_order`. Context is a supplied claim, not independently verified evidence.

Results retain the original value, source/measurement context, pinned catalog,
selected profile and registry version:

| Status | Meaning |
| --- | --- |
| `compatible` | Matches this proposed representation and its supplied context; not an approval or merge decision. |
| `needs_review` | Missing source definitions, an additional category, a provisional alias or other unresolved interpretation. |
| `violates_domain` | Conflicts with the selected type, unit, category domain or bounds. Keep it for review. |
| `missing` | Explicit missing/suppressed/not-reported status with a null normalized value. |

All results have `approved: false`. Proposed aliases are suggestions until
reviewed; reviewed aliases still respect their source scope. No file, taxonomy,
category list, range or stored data changes during a check. Exit status is 0 for
compatible/explicitly missing, 2 for review/violations, and 1 for invalid commands
or definitions.

Preserve source sentinels and missing reasons in evidence. Use an explicit status
with `--value null`; a suppressed result is not a zero, and a raw no-grade label
must not become the bottom of an ordered grade scale.

## Revising after review or discovery

1. Keep the input seed fixed. Record the source, original value/label, units,
   instrument and context for a proposed category, alias, bound or new profile.
2. Create a separate candidate snapshot:

   ```sh
   ../.venv/bin/python seed_domains.py revise \
     --output taxonomies/algebra_seed_value_domains_v2.json \
     --version draft-v2 --note 'Review additional delivery categories from the next sources'
   ```

   The command refuses to overwrite files, records the predecessor's version and
   exact SHA-256, and marks the revision and its profiles provisional. It creates
   a candidate copy, not an updated discovery input.

3. Edit its assignments/profiles and explain each changed rule in its note or
   rationale. Keep genuinely new encodings/instruments as separate profiles.
   A changed alias needs new evidence, correct source scope and provisional
   status until reviewed. Unknown categories do not automatically widen a domain.
4. Validate the candidate and review its diff:

   ```sh
   ../.venv/bin/python seed_domains.py \
     --registry taxonomies/algebra_seed_value_domains_v2.json validate
   git diff --no-index taxonomies/algebra_seed_value_domains_v1.json taxonomies/algebra_seed_value_domains_v2.json
   ```

5. Select a reviewed version explicitly when integrating the concept seed with
   discovery. If the catalog itself expands, update its pinned snapshot and all
   domain assignments in the new registry version. Keep earlier snapshots for
   reproducibility.

The standalone CLI reports individual review items. The
[seed discovery workflow](SEED_DISCOVERY.md) now assembles the source-linked
queue, applies reviewed extensions and retains prior versions.
