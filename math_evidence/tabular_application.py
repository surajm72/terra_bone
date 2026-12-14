"""Canonical source rows, retained separately from reported paper comparisons."""

import copy
from collections import Counter

import runs
from dataset_readers import display, is_datetime, number, observation_rows
from outcome_comparability import PROFILE_FIELDS, describe_outcome, make_comparison, profile_snapshot, source_definition
from storage import EvidenceError
from taxonomy import stable_id


def require(value, message):
    if not value:
        raise EvidenceError(message)


def field_role(profile):
    return "outcome" if profile["outcome_family"] else "identifier" if profile["role"] == "identifier" else "context"


def validate_tabular_config(config, source_ids):
    require(isinstance(config, dict) and config and set(config) <= set(source_ids), "Declare selected tabular sources.")
    for value in config.values():
        runs.object_fields(value, ("time_point", "time_point_evidence"), "tabular source")
        evidence = value["time_point_evidence"]
        if value["time_point"] is None:
            require(evidence is None, "An unknown time point must not claim source evidence.")
        else:
            runs.text_value(value["time_point"], "tabular time point")
            runs.object_fields(evidence, ("table", "row", "column", "quote"), "tabular time-point evidence")
            runs.text_value(evidence["table"], "evidence table")
            runs.text_value(evidence["quote"], "evidence quotation")
            runs.positive_integer(evidence["row"], "evidence row")
            runs.positive_integer(evidence["column"], "evidence column")
            require(value["time_point"] in evidence["quote"], "The time point must occur in its source quotation.")


def verify_time_point(path, reader, setting):
    if setting["time_point"] is None:
        return
    evidence = setting["time_point_evidence"]
    # A bounded supported source-cell quotation, rather than inferred calendar metadata.
    require(reader["format"] == "florida_xls", "This adapter checks time-point quotations in the Florida workbook; leave other occasions unknown.")
    import xlrd
    with xlrd.open_workbook(path) as book:
        sheet = book.sheet_by_name(evidence["table"])
        actual = display(sheet.cell_value(evidence["row"] - 1, evidence["column"] - 1))
    require(actual == evidence["quote"], "The declared measurement occasion does not match its exact source cell.")


def convert_cell(raw, field, variable, source_id):
    from dataset_model import category_matches
    profile = field["profile"]
    text = display(raw)
    missing = {"": "missing", **{m["raw_value"].strip(): m["status"] for m in field["missing_values"]}}
    result = {"field_id": profile["id"], "variable_id": field["variable_id"], "raw_value": raw,
              "value": None, "status": "reported", "category_ids": [], "outcome_bucket_id": None}
    if text.strip() in missing:
        result["status"] = missing[text.strip()]
        return result
    dtype = profile["data_type"]
    numeric = number(raw)
    if dtype in {"integer", "continuous"}:
        if numeric is None or (dtype == "integer" and not numeric.is_integer()):
            result["status"] = "invalid"
        else:
            result["value"] = int(numeric) if dtype == "integer" else numeric
    elif dtype == "boolean":
        values = {"0": False, "1": True, "false": False, "true": True}
        if text.strip().casefold() in values:
            result["value"] = values[text.strip().casefold()]
        else:
            result["status"] = "invalid"
    elif dtype in {"categorical", "ordinal"}:
        matches = category_matches(variable, text, source_id) if variable else []
        if len(matches) == 1:
            result.update(value=matches[0]["label"], category_ids=[matches[0]["id"]])
        else:
            result["status"] = "unresolved_category"
    elif dtype == "datetime":
        result["value"] = text if is_datetime(text) else None
        if result["value"] is None:
            result["status"] = "invalid"
    elif dtype == "text":
        result["value"] = text
    else:
        result["status"] = "unresolved_type"
    if field["mapping_status"] != "mapped":
        result["status"] = "unmapped"
    comparison = field["outcome_comparison"]
    if result["status"] == "reported" and comparison and comparison["status"] == "provisional":
        result["outcome_bucket_id"] = comparison["bucket_id"]
    return result


def field_comparison(field, source_id, taxonomy, time_point):
    profile = field["profile"]
    _, context = source_definition(taxonomy, source_id, profile["id"], field["variable_id"])
    if describe_outcome(profile, context) is None:
        return None
    aggregate = profile["record_kind"] == "aggregate_statistic"
    statistic = profile["measurement_context"].get("statistic")
    form = "group_percentage" if aggregate and statistic == "percentage" else "group_mean" if aggregate and statistic == "mean" else "individual_value"
    # This is a field descriptor, not an additional reported statistic or invented value.
    descriptor = {"statistic_type": form, "unit": profile["unit"], "adjustment": "not_reported",
                  "label": profile["label"], "value": None, "group": None, "operator": "="}
    unit = profile["observation_level"] + "_summary" if aggregate else profile["observation_level"] + "_event" if profile["record_kind"] == "event" else profile["observation_level"]
    return make_comparison(profile, field["variable_id"], descriptor, time_point, source_id, None, unit,
                           mapping_status=field["mapping_status"], identity_context=context)


def build_tabular(taxonomy, bundle, source, path, setting):
    from dataset_model import resolve_variable
    sid = source["source_id"]
    fields = sorted((p for p in bundle["fields"] if p["source_id"] == sid), key=lambda p: p["column"])
    mappings = {m["field_id"]: m for m in bundle["mappings"]["mappings"] if m["source_id"] == sid}
    coverages = [c for c in bundle["coverage"] if c["source_id"] == sid]
    require(fields and len(coverages) == 1, "Tabular application requires frozen profiles and coverage for each source.")
    coverage = coverages[0]
    require(len(mappings) == len(fields) and {f["column"] for f in fields} == set(range(1, len(fields) + 1)),
            "Tabular fields must cover every source column exactly once.")
    catalog = []
    for profile in fields:
        require(profile["source_sha256"] == source["sha256"], "Tabular field provenance is stale.")
        variable, status = resolve_variable(profile, mappings[profile["id"]], taxonomy)
        field = {"profile": profile_snapshot(profile), "column": profile["column"], "header_row": profile["header_row"], "raw_label": profile["raw_label"],
                 "source_variable_id": mappings[profile["id"]]["variable_id"], "variable_id": variable["id"] if variable else None,
                 "mapping_status": status, "missing_values": copy.deepcopy(profile["missing_values"]),
                 "analysis_role": field_role(profile),
                 "outcome_comparison": None}
        field["outcome_comparison"] = field_comparison(field, sid, taxonomy, setting["time_point"])
        catalog.append(field)
    verify_time_point(path, bundle["readers"][sid], setting)
    iterator = observation_rows(path, bundle["readers"][sid], bundle["sampling"][sid], coverage)
    header, labels, table = next(iterator)
    require([f["raw_label"] for f in catalog] == header and [f["profile"]["label"] for f in catalog] == labels and
            all(p["table"] == table for p in fields), "Tabular header/table differs from the frozen field catalog.")
    source_record = {"id": stable_id("source_", [sid, source["sha256"]]), "kind": "source", "source_id": sid,
        "study_id": None, "finding_id": None, "variable_id": None, "payload": {**source, "source_kind": "tabular_dataset",
        "evidence_run_id": bundle["run_id"], "evidence_fingerprint": bundle["fingerprint"],
        "tabular_application": {"policy_version": "tabular-observations-v1", "table": table, "time_point": setting["time_point"],
            "time_point_evidence": setting["time_point_evidence"], "coverage": coverage, "fields": catalog,
            "causal_identification": "not_assessed", "cross_source_pooling": "not_assessed"}}}
    records, counts = [source_record], Counter()
    variables = {v["id"]: v for v in taxonomy["variables"]}
    for row_number, raw in iterator:
        require(len(raw) == len(catalog), "Tabular row width changed.")
        values = [convert_cell(value, field, variables.get(field["variable_id"]), sid) for field, value in zip(catalog, raw)]
        counts.update(v["status"] for v in values)
        records.append({"id": stable_id("observation_", [sid, source["sha256"], table, row_number]),
            "kind": "observation", "source_id": sid, "study_id": None, "finding_id": None, "variable_id": None,
            "payload": {"observation_level": fields[0]["observation_level"], "record_kind": fields[0]["record_kind"],
                "locator": {"table": table, "row": row_number}, "value_origin": "reported", "derived": False, "values": values}})
    require(len(records) - 1 == coverage["rows_profiled"], "Application row count differs from discovery; no rows may silently disappear.")
    return records, {"source_id": sid, "observation_count": len(records) - 1, "value_count": sum(counts.values()),
                     "value_status_counts": dict(sorted(counts.items())), "field_count": len(catalog)}


def validate_observations(dataset, by_id, variables):
    from dataset_model import resolve_variable
    catalogs = {}
    for source in dataset["records"]:
        if source["kind"] != "source" or source["payload"].get("source_kind") != "tabular_dataset":
            continue
        metadata = source["payload"]["tabular_application"]
        require(source["id"] == stable_id("source_", [source["source_id"], source["payload"]["sha256"]]),
                "Tabular source identity changed.")
        require(metadata["policy_version"] == "tabular-observations-v1" and metadata["cross_source_pooling"] == "not_assessed"
                and metadata["causal_identification"] == "not_assessed",
                "Unsupported tabular application policy.")
        validate_tabular_config({source["source_id"]: {k: metadata[k] for k in ("time_point", "time_point_evidence")}}, [source["source_id"]])
        fields = metadata["fields"]
        require(fields and len({f["profile"]["id"] for f in fields}) == len(fields), "Invalid tabular field catalog.")
        require([f["column"] for f in fields] == list(range(1, len(fields) + 1)), "Tabular column order changed.")
        for f in fields:
            p = f["profile"]
            require(set(p) == set(PROFILE_FIELDS) and p["source_id"] == source["source_id"] and p["source_sha256"] == source["payload"]["sha256"],
                    "Tabular source profile has invalid provenance.")
            require(f["analysis_role"] == field_role(p) and type(f["header_row"]) is int and f["header_row"] > 0 and
                    all(p[k] == fields[0]["profile"][k] for k in ("observation_level", "record_kind")),
                    "Tabular analysis role or row grain changed.")
            variable, status = resolve_variable(p, {"variable_id": f["source_variable_id"]}, dataset["taxonomy"]["document"])
            require(f["variable_id"] == (variable["id"] if variable else None) and f["mapping_status"] == status,
                    "Tabular canonical assignment is inconsistent.")
            require(f["outcome_comparison"] == field_comparison(f, source["source_id"], dataset["taxonomy"]["document"], metadata["time_point"]),
                    "Tabular outcome descriptor changed.")
        catalogs[source["source_id"]] = (source, metadata)
    counts = Counter()
    for row in dataset["records"]:
        if row["kind"] != "observation":
            continue
        require(row["source_id"] in catalogs, "An observation has no tabular source catalog.")
        source, metadata = catalogs[row["source_id"]]
        payload, fields = row["payload"], metadata["fields"]
        require(payload["derived"] is False and payload["value_origin"] == "reported" and
                payload["locator"]["table"] == metadata["table"] and type(payload["locator"]["row"]) is int and
                payload["locator"]["row"] > fields[0]["header_row"] and
                payload["locator"]["row"] not in {e["row"] for e in metadata["coverage"].get("excluded_rows", [])} and
                payload["observation_level"] == fields[0]["profile"]["observation_level"] and payload["record_kind"] == fields[0]["profile"]["record_kind"],
                "Observation grain or source locator is invalid.")
        require(row["id"] == stable_id("observation_", [row["source_id"], source["payload"]["sha256"], metadata["table"], payload["locator"]["row"]]),
                "Observation identity changed.")
        require(len(payload["values"]) == len(fields), "Observation values must cover the source field catalog.")
        for cell, field in zip(payload["values"], fields):
            expected = convert_cell(cell["raw_value"], field, variables.get(field["variable_id"]), row["source_id"])
            require(cell == expected, "Observation canonical value, missingness, category or outcome bucket changed.")
        counts[row["source_id"]] += 1
    require(catalogs and all(counts[sid] == meta["coverage"]["rows_profiled"] for sid, (_, meta) in catalogs.items()),
            "Tabular source and observation coverage disagree.")


def tabular_inventory(records, paper_inventory):
    result = copy.deepcopy(paper_inventory)
    counts, sources, buckets = Counter(), [], {}
    for row in records:
        if row["kind"] == "source" and row["payload"].get("source_kind") == "tabular_dataset":
            meta = row["payload"]["tabular_application"]
            sources.append({"source_id": row["source_id"], "observation_count": meta["coverage"]["rows_profiled"],
                            "field_count": len(meta["fields"])})
            for f in meta["fields"]:
                c = f["outcome_comparison"]
                if c and c["bucket_id"]:
                    buckets[c["bucket_id"]] = {"bucket_id": c["bucket_id"], "scope": c["scope"], "dimensions": c["dimensions"],
                        "status": c["status"], "statistic_count": 0, "observation_count": 0, "value_count": 0,
                        "finding_count": 0, "review_issues": c["review_issues"]}
        elif row["kind"] == "observation":
            for cell in row["payload"]["values"]:
                counts[cell["status"]] += 1
                if cell["outcome_bucket_id"]:
                    b = buckets[cell["outcome_bucket_id"]]
                    b["observation_count"] += 1
                    b["value_count"] += 1
    result.update(paper_bucket_count=result["bucket_count"], tabular_bucket_count=len(buckets),
                  tabular_sources=sources, tabular_value_status_counts=dict(sorted(counts.items())))
    result["buckets"].extend(buckets.values())
    result["bucket_count"] = len(result["buckets"])
    return result
