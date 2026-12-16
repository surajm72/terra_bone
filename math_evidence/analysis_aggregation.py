"""Explicit student-to-classroom summaries with membership and missingness lineage."""

import math
import statistics
import copy
import json
from collections import Counter, defaultdict

import runs
from analysis_config import need
from outcome_comparability import observation_level
from taxonomy import stable_id


def aggregate(base, jobs, field_catalog, source_rows):
    units, cases, receipts = [], [], []
    records = {r["id"]: r for r in base["records"]}
    seen = set()
    for job in jobs:
        runs.object_fields(job, ("id", "source_id", "subject_field", "group_fields", "outcome_field", "method", "success_values", "time_point",
                                "covariates", "reviewer", "rationale", "evidence_refs"), "aggregation recipe")
        runs.text_value(job["id"], "aggregation ID", identifier=True)
        need(job["id"] not in seen, "Duplicate aggregation job ID.")
        seen.add(job["id"])
        sid = job["source_id"]
        need(sid in field_catalog and source_rows.get(sid), "Aggregation requires tabular source records.")
        fields = field_catalog[sid]
        runs.strings(job["group_fields"], "classroom grouping fields")
        selected = job["group_fields"] + [job["subject_field"], job["outcome_field"]]
        need(set(selected) <= set(fields) and job["subject_field"] not in job["group_fields"] and
             job["outcome_field"] not in job["group_fields"] + [job["subject_field"]], "Unknown/overlapping subject, group or outcome fields.")
        need(job["method"] in {"mean", "proportion"}, "Supported aggregation methods are mean and proportion.")
        need(isinstance(job["success_values"], list), "Success values must be a list.")
        if job["method"] == "mean":
            need(not job["success_values"] and fields[job["outcome_field"]]["profile"]["data_type"] in {"continuous", "integer"},
                 "Means require a numeric measurement, not ordinal/category codes.")
        else:
            need(job["success_values"] and len({runs.canonical(v) for v in job["success_values"]}) == len(job["success_values"]),
                 "Proportions need distinct, explicit success values.")
            dtype = fields[job["outcome_field"]]["profile"]["data_type"]
            for value in job["success_values"]:
                need(value is not None and type(value) in (str, bool, int, float) and
                     (type(value) is not float or math.isfinite(value)), "Success values must be finite canonical scalar values.")
                need(dtype != "boolean" or type(value) is bool, "Boolean outcomes require boolean success values.")
                need(dtype not in {"continuous", "integer"} or type(value) in (int, float), "Numeric outcomes require numeric success values.")
        for key in ("time_point", "reviewer", "rationale"):
            runs.text_value(job[key], "aggregation " + key)
        need(job["reviewer"].strip().casefold() != "unreviewed", "Aggregation recipes need an identified reviewer.")
        runs.strings(job["evidence_refs"], "aggregation evidence")
        need(all(r in records and records[r]["source_id"] == sid for r in job["evidence_refs"]), "Aggregation evidence must come from its source.")
        need(isinstance(job["covariates"], list), "Declare covariate rollups explicitly.")
        cov_seen = set()
        for cov in job["covariates"]:
            runs.object_fields(cov, ("field_id", "method", "role", "timing"), "aggregate covariate")
            need(cov["field_id"] in fields and cov["field_id"] not in cov_seen and cov["field_id"] != job["outcome_field"], "Unknown/duplicate covariate field.")
            cov_seen.add(cov["field_id"])
            need(cov["method"] in {"mean", "constant"} and cov["role"] in {"context", "baseline_covariate"} and
                 cov["timing"] in {"pre_exposure", "unknown"}, "Unsupported covariate rollup/role/timing.")
            if cov["method"] == "mean":
                need(fields[cov["field_id"]]["profile"]["data_type"] in {"integer", "continuous"}, "Numeric covariate means cannot average category codes.")
        groups, subjects_in_groups = defaultdict(list), defaultdict(set)
        source = next(r for r in base["records"] if r["kind"] == "source" and r["source_id"] == sid)
        known_time = source["payload"]["tabular_application"]["time_point"]
        need(known_time is None or known_time == job["time_point"], "Aggregation cannot replace a known measurement occasion.")
        for row in source_rows[sid]:
            payload = row["payload"]
            need(observation_level(payload["observation_level"])["level"] == "student" and payload["record_kind"] == "source_row",
                 "Classroom aggregation requires individual student rows; school totals, events and paper summaries are not eligible.")
            values = {v["field_id"]: v for v in payload["values"]}
            keys = [values[f] for f in job["group_fields"] + [job["subject_field"]]]
            need(all(v["status"] == "reported" and v["value"] is not None for v in keys), "Every included student needs reported classroom and subject identifiers.")
            group_values = [v["value"] for v in keys[:-1]]
            group_key = runs.canonical(group_values)
            subject_key = runs.canonical(keys[-1]["value"])
            need(not any(s == subject_key for _, _, s in groups[group_key]), "Duplicate student within a classroom/occasion; resolve repeated records before aggregation.")
            groups[group_key].append((row, values, subject_key))
            subjects_in_groups[subject_key].add(group_key)
        derived_ids = []
        for key, entries in sorted(groups.items()):
            uid = stable_id("analysis_unit_", [base["fingerprint"], job["id"], key.decode()])
            valid, excluded = [], []
            for row, values, _ in entries:
                cell = values[job["outcome_field"]]
                if cell["status"] == "reported" and cell["value"] is not None:
                    if job["method"] == "mean":
                        need(type(cell["value"]) in (int, float) and math.isfinite(cell["value"]), "Reported mean inputs must be finite numeric values.")
                    valid.append((row, values, cell["value"]))
                else:
                    excluded.append({"record_id": row["id"], "status": cell["status"]})
            n = len(valid)
            if job["method"] == "mean":
                value = statistics.fmean(v for _, _, v in valid) if n else None
                sd = statistics.stdev(v for _, _, v in valid) if n > 1 else None
                numerator = None
            else:
                successes = {runs.canonical(v) for v in job["success_values"]}
                numerator = sum(runs.canonical(v) in successes for _, _, v in valid)
                value, sd = (numerator / n if n else None), None
            features = []
            for cov in job["covariates"]:
                cells = [values[cov["field_id"]] for _, values, _ in valid]
                reported = [c["value"] for c in cells if c["status"] == "reported" and c["value"] is not None]
                if cov["method"] == "mean":
                    need(all(type(v) in (int, float) and math.isfinite(v) for v in reported), "Numeric covariate rollups require finite measurements.")
                    x = statistics.fmean(reported) if reported else None
                else:
                    unique = {runs.canonical(v) for v in reported}
                    need(len(unique) <= 1, "A constant classroom covariate varies within the group; declare another representation.")
                    x = reported[0] if reported else None
                features.append({"variable_id": fields[cov["field_id"]]["variable_id"], "field_id": cov["field_id"],
                    "value": x, "status": "reported" if reported else "missing", "role": cov["role"], "timing": cov["timing"],
                    "observed_n": len(reported), "eligible_n": n, "population": "students_with_observed_outcome",
                    "excluded_status_counts": dict(sorted(Counter(c["status"] for c in cells if c["status"] != "reported").items()))})
            grouping = json.loads(key)
            units.append({"id": uid, "source_id": sid, "study_id": None, "level": "classroom", "record_unit": "derived_classroom_summary",
                "membership_status": "derived_from_explicit_student_and_group_ids", "group_values": grouping,
                "features": features, "parent_record_ids": [r["id"] for r, _, _ in entries]})
            field = fields[job["outcome_field"]]
            measurement = field["outcome_comparison"]
            need(measurement is not None, "Aggregation outcome must be a declared performance/engagement measurement.")
            dimensions = copy.deepcopy(measurement["dimensions"])
            dimensions.update(observation_level="classroom", observation_grain="classroom", record_unit="derived_classroom_summary",
                              value_form="group_mean" if job["method"] == "mean" else "group_percentage", source_record_kind="aggregate_statistic",
                              reported_unit=field["profile"]["unit"] if job["method"] == "mean" else "proportion", time_point=job["time_point"], adjustment="not_applicable")
            derived_measure = stable_id("derived_measure_", [job["id"], field["variable_id"], job["method"], job["group_fields"], job["success_values"]])
            dimensions["derived_measure_id"] = derived_measure
            cid = stable_id("analysis_case_", [uid, derived_measure])
            derived_ids.append(cid)
            cases.append({"id": cid, "source_id": sid, "study_id": None, "finding_id": None, "unit_id": uid,
                "origin_record_id": None, "field_id": job["outcome_field"], "variable_id": field["variable_id"],
                "value": value, "value_status": "reported" if n else "missing", "derived": True, "dimensions": dimensions,
                "group": grouping, "source_bucket_id": None,
                "supporting_record_ids": [], "sample_size": {"outcome_n": n, "eligible_n": len(entries), "cluster_count": 1},
                "uncertainty": {"descriptive_sd": sd, "standard_error": None, "precision_status": "not_estimated_independence_not_assumed"},
                "lineage": {"job_id": job["id"], "parent_record_ids": [r["id"] for r, _, _ in entries],
                    "included_record_ids": [r["id"] for r, _, _ in valid], "excluded": excluded,
                    "numerator": numerator, "denominator": n, "covariate_population": "students_with_observed_outcome"}})
        receipts.append({"job": job, "derived_case_ids": derived_ids, "groups": len(groups),
            "input_records": sum(len(v) for v in groups.values()), "subjects_in_multiple_groups": sum(len(v) > 1 for v in subjects_in_groups.values()),
            "independence": "not_assumed", "input_level": "student", "output_level": "classroom"})
    return units, cases, receipts
