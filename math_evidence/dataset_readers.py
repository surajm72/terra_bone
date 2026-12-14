"""Streaming source-field profiles. Original data rows stay in the source files."""

import csv
import hashlib
import io
import json
import math
import re
import zipfile
from contextlib import contextmanager
from datetime import datetime

from taxonomy import TaxonomyError, stable_id


def display(value):
    if isinstance(value, float) and math.isfinite(value) and value.is_integer():
        return str(int(value))
    return str(value) if value is not None else ""


def number(value):
    text = display(value).strip()
    if not re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][+-]?\d+)?", text):
        return None
    result = float(text)
    return result if math.isfinite(result) else None


def is_datetime(value):
    value = value.strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}(?:[ T]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?)?", value):
        return False
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
        return True
    except ValueError:
        return False


class FieldProfile:
    def __init__(self, source, table, header_row, column, raw_label, label, hints, level, limit, record_kind="source_row"):
        self.hints, self.limit = hints, limit
        self.field = {"id": stable_id("field_", [source["sha256"], table, header_row, column, raw_label]),
                      "source_id": source["source_id"], "source_sha256": source["sha256"],
                      "table": table, "column": column, "header_row": header_row,
                      "raw_label": raw_label, "label": label, "observation_level": level, "record_kind": record_kind}
        self.total = self.present = self.numeric = self.integral = self.dates = self.booleans = 0
        self.leading_zero = False
        self.minimum = self.maximum = None
        self.missing = {}
        self.values = {}
        self.examples = []
        self.overflow = False

    def add(self, raw, row):
        self.total += 1
        text = display(raw)
        locator = {"row": row, "column": self.field["column"], "table": self.field["table"]}
        missing_codes = {"": "missing", **self.hints.get("missing_values", {})}
        code = text.strip()
        if code in missing_codes:
            key = (text, missing_codes[code])
            if key not in self.missing:
                self.missing[key] = {"raw_value": text, "status": key[1], "count": 0, "first_locator": locator}
            self.missing[key]["count"] += 1
            return
        self.present += 1
        if len(self.examples) < 3 and not any(e["display_value"] == text for e in self.examples):
            self.examples.append({"raw_value": raw, "display_value": text, "locator": locator})
        numeric = number(raw)
        if numeric is not None:
            self.numeric += 1
            self.integral += int(numeric.is_integer())
            self.minimum = numeric if self.minimum is None else min(self.minimum, numeric)
            self.maximum = numeric if self.maximum is None else max(self.maximum, numeric)
        self.dates += int(is_datetime(text))
        self.booleans += int(text.strip().casefold() in {"true", "false"} or isinstance(raw, bool))
        self.leading_zero |= bool(re.fullmatch(r"0\d+", text.strip()))
        if not self.overflow:
            if text not in self.values:
                if len(self.values) >= self.limit:
                    self.overflow = True
                    self.values = {}
                    return
                self.values[text] = {"value": text, "count": 0, "first_locator": locator}
            self.values[text]["count"] += 1

    def finish(self):
        hints, field = self.hints, self.field
        label = field["label"]
        role = hints.get("role")
        if role is None:
            role = "identifier" if re.search(r"(?:^|[ _])(?:id|identifier|code|row)(?:$|[ _])", label, re.I) or self.leading_zero else "unknown"
        data_type = hints.get("data_type")
        if role == "identifier" and data_type not in (None, "text"):
            raise TaxonomyError("Identifier fields must preserve text; explicitly set role: context for categorical codes.")
        if data_type is None:
            if role == "identifier":
                data_type = "text"
            elif not self.present:
                data_type = "unresolved"
            elif self.booleans == self.present:
                data_type = "boolean"
            elif self.numeric == self.present:
                data_type = "integer" if self.integral == self.present else "continuous"
            elif self.dates == self.present:
                data_type = "datetime"
            elif not self.overflow:
                data_type = "categorical"
            else:
                data_type = "text"
        unit = hints.get("unit")
        unit_status = "known" if unit else ("unknown" if data_type in {"integer", "continuous"} else "not_applicable")
        context = hints.get("measurement_context", {"source_scope": field["source_id"]})
        warnings = []
        if "data_type" not in hints or "role" not in hints:
            warnings.append("inferred_field_metadata")
        valid_count = {"integer": self.integral, "continuous": self.numeric,
                       "datetime": self.dates, "boolean": self.booleans}.get(data_type, self.present)
        if data_type == "boolean":
            valid_count = self.present if not self.overflow and all(v.strip().casefold() in {"true", "false", "0", "1"} for v in self.values) else valid_count
        if valid_count < self.present:
            warnings.append("values_conflict_with_declared_type")
        if unit == "percent" and self.minimum is not None and (self.minimum < 0 or self.maximum > 100):
            warnings.append("percentage_outside_0_100")
        if unit in {"count", "students", "seconds"} and self.minimum is not None and self.minimum < 0:
            warnings.append("negative_count_or_duration")
        field.update(role=role, data_type=data_type, unit=unit, unit_status=unit_status,
                     measurement_context=context, outcome_family=hints.get("outcome_family"),
                     definition=hints.get("definition", "Source field {!r}; its scientific meaning requires review.".format(label)),
                     row_count=self.total, nonmissing_count=self.present,
                     missing_values=sorted(self.missing.values(), key=lambda x: (x["status"], x["raw_value"])),
                     observed_values_complete=not self.overflow,
                     observed_values=sorted(self.values.values(), key=lambda x: x["value"]),
                     distinct_count=None if self.overflow else len(self.values),
                     distinct_count_at_least=self.limit + 1 if self.overflow else len(self.values),
                     examples=self.examples, numeric_range={"min": self.minimum, "max": self.maximum} if self.numeric else None,
                     warnings=warnings)
        return field


@contextmanager
def text_source(path, config, sampling):
    if config["format"] == "zip_tsv":
        member = sampling["partition"]
        if not isinstance(member, str) or not member:
            raise TaxonomyError("A zip_tsv reader requires an explicit archive partition.")
        with zipfile.ZipFile(path) as archive:
            if archive.namelist().count(member) != 1:
                raise TaxonomyError("The selected archive partition is missing or duplicated.")
            with archive.open(member) as raw, io.TextIOWrapper(raw, encoding="utf-8-sig", newline="") as stream:
                yield stream, member
    else:
        if sampling["partition"] is not None:
            raise TaxonomyError("A plain CSV/TSV reader requires partition: null.")
        with path.open(encoding="utf-8-sig", newline="") as stream:
            yield stream, path.name


def read_header(reader):
    try:
        header = next(reader)
    except StopIteration:
        raise TaxonomyError("The selected table is empty.") from None
    if not header or any(not label.strip() for label in header) or len(header) != len(set(header)):
        raise TaxonomyError("Table headers must be nonempty and unique; disambiguate the source before discovery.")
    return header


def delimited_rows(path, config, sampling):
    with text_source(path, config, sampling) as (stream, table):
        reader = csv.reader(stream, delimiter="," if config["format"] == "csv" else "\t", strict=True)
        header = read_header(reader)
        yield header, table
        for row in reader:
            if not row:
                continue
            if len(row) != len(header):
                raise TaxonomyError("A source row does not match the header width (physical line {}).".format(reader.line_num))
            yield reader.line_num, row


def selected_units(path, config, sampling):
    if sampling["method"] == "all":
        return None, None
    iterator = delimited_rows(path, config, sampling)
    header, _ = next(iterator)
    if sampling["id_field"] not in header:
        raise TaxonomyError("The sampling ID field is missing from the raw table.")
    index = header.index(sampling["id_field"])
    units = set()
    for _, row in iterator:
        if not row[index].strip():
            raise TaxonomyError("Hash sampling encountered a missing unit identifier.")
        units.add(row[index])
    # Same canonical JSON ranking as the existing run specification contract.
    ranked = sorted(units, key=lambda unit: (hashlib.sha256(json.dumps([sampling["seed"], unit],
                    separators=(",", ":"), ensure_ascii=False).encode("utf-8")).hexdigest(), unit))
    return set(ranked[:sampling["max_units"]]), len(units)


def profile_delimited(path, source, config, sampling, limit):
    chosen, unit_count = selected_units(path, config, sampling)
    iterator = delimited_rows(path, config, sampling)
    header, table = next(iterator)
    unknown = set(config["fields"]) - set(header)
    if unknown:
        raise TaxonomyError("Field hints reference a header absent from the source.")
    fields = [FieldProfile(source, table, 1, index + 1, label, label, config["fields"].get(label, {}),
                           config["observation_level"], limit, config.get("record_kind", "source_row")) for index, label in enumerate(header)]
    id_index = header.index(sampling["id_field"]) if chosen is not None else None
    rows_seen = selected = 0
    selected_ids = set()
    for row_number, row in iterator:
        rows_seen += 1
        if chosen is not None and row[id_index] not in chosen:
            continue
        selected += 1
        if chosen is not None:
            selected_ids.add(row[id_index])
        for field, raw in zip(fields, row):
            field.add(raw, row_number)
    if not selected:
        raise TaxonomyError("The selected source contains no eligible data rows.")
    return [f.finish() for f in fields], {"source_id": source["source_id"], "table": table, "rows_seen": rows_seen,
            "rows_profiled": selected, "rows_not_selected": rows_seen - selected, "sampling": sampling,
            "available_units": unit_count, "selected_units": len(selected_ids) if chosen is not None else None,
            "selected_unit_ids": sorted(selected_ids) if chosen is not None else None}


def florida_rows(path):
    try:
        import xlrd
    except ImportError:
        raise TaxonomyError("Legacy Excel discovery requires xlrd==2.0.2; install requirements-discovery.txt.") from None
    with xlrd.open_workbook(path, formatting_info=True, logfile=io.StringIO()) as book:
        sheet = book.sheet_by_name("Alg1 Sch")
        header = sheet.row_values(4)
        title = display(sheet.cell_value(0, 0))
        notes = " ".join(display(sheet.cell_value(1, 1)).casefold().split())
        expected = ["District Number", "District Name", "School Number", "School Name", "Number of Students",
                    "Mean Scale Score", "Percentage in Level 3 or Above"]
        labels = [" ".join(display(v).split()) for v in header]
        if labels[:7] != expected or header[7:] != [1.0, 2.0, 3.0, 4.0, 5.0] or sheet.cell_value(3, 7) != "Percentage in Each Achievement Level":
            raise TaxonomyError("The Florida workbook does not match the supported school-results layout.")
        if "B.E.S.T." not in title or "Algebra 1" not in title or "first-time testers only" not in notes:
            raise TaxonomyError("The Florida workbook does not establish the expected assessment and first-time-tester population.")
        for index in range(7, 12):
            labels[index] = "Percentage in Each Achievement Level / " + display(header[index])
        yield header, labels, sheet.name
        for row_index in range(5, sheet.nrows):
            yield row_index + 1, sheet.row_values(row_index)


def profile_florida(path, source, config, sampling, limit):
    if sampling["method"] != "all" or sampling["partition"] is not None or config["observation_level"] != "school":
        raise TaxonomyError("The Florida adapter requires all rows, partition: null, and observation_level: school.")
    iterator = florida_rows(path)
    header, labels, table = next(iterator)
    if set(config["fields"]) - set(labels):
        raise TaxonomyError("A Florida field hint does not match a supported header label.")
    fields = []
    for index, label in enumerate(labels):
        if index < 4:
            hints = {"role": "identifier" if index in (0, 2) else "context", "data_type": "text",
                     "definition": label + " as reported by Florida.", "measurement_context": {"identifier_system": "Florida district and school codes"}}
        else:
            unit = "students" if index == 4 else ("B.E.S.T. Algebra 1 scale-score units" if index == 5 else "percent")
            hints = {"role": "measure", "data_type": "integer" if index == 4 else "continuous", "unit": unit,
                     "definition": label + " for first-time Algebra 1 test takers in the reported school administration.",
                     "outcome_family": "performance" if index > 4 else None,
                     "measurement_context": {"instrument": "Florida B.E.S.T. Algebra 1 EOC", "population": "first-time testers",
                                             "aggregation": "school", "statistic": "count" if index == 4 else ("mean" if index == 5 else "percentage"),
                                             "achievement_level": index - 6 if index >= 7 else None}}
        hints["missing_values"] = {"*": "suppressed"}
        hints.update(config["fields"].get(label, {}))
        fields.append(FieldProfile(source, table, 5, index + 1, header[index], label, hints, "school", limit, "aggregate_statistic"))
    seen = selected = 0
    excluded = []
    for row_number, row in iterator:
        seen += 1
        reason = florida_exclusion(row)
        if reason:
            excluded.append({"row": row_number, "reason": reason, **({"observation_level": "state"} if reason == "state_total" else {})})
            continue
        selected += 1
        for field, raw in zip(fields, row):
            field.add(raw, row_number)
    if not selected:
        raise TaxonomyError("No Florida school records were found.")
    return [f.finish() for f in fields], {"source_id": source["source_id"], "table": table,
            "rows_seen": seen, "rows_profiled": selected, "excluded_rows": excluded, "sampling": sampling}


def profile_source(path, source, config, sampling, limit):
    if config["format"] == "florida_xls":
        return profile_florida(path, source, config, sampling, limit)
    return profile_delimited(path, source, config, sampling, limit)


def florida_exclusion(row):
    district, school = display(row[0]), display(row[2])
    if district == "00":
        return "state_total"
    if not re.fullmatch(r"\d{2}", district) or not re.fullmatch(r"\d{4}", school):
        return "non_school_row"
    return None


def observation_rows(path, config, sampling, coverage):
    """Replay exactly the profiled row partition, preserving physical locators."""
    if config["format"] == "florida_xls":
        iterator = florida_rows(path)
        header, labels, table = next(iterator)
        yield header, labels, table
        for row_number, row in iterator:
            if florida_exclusion(row) is None:
                yield row_number, row
        return
    iterator = delimited_rows(path, config, sampling)
    header, table = next(iterator)
    chosen = coverage.get("selected_unit_ids") if sampling["method"] == "hash_sample" else None
    if sampling["method"] == "hash_sample" and not isinstance(chosen, list):
        raise TaxonomyError("Frozen sampled observations require the original selected unit IDs.")
    chosen = set(chosen) if chosen is not None else None
    index = header.index(sampling["id_field"]) if chosen is not None else None
    yield header, header, table
    for row_number, row in iterator:
        if chosen is None or row[index] in chosen:
            yield row_number, row
