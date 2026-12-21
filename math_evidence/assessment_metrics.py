"""Descriptive estimates on a single outcome scale. No automatic causal interpretation."""

import math
from collections import Counter
from decimal import Decimal
from statistics import mean, median, stdev

from analysis_config import need


def numeric(value):
    return type(value) in (int, float) and math.isfinite(value)


def difference(left, right, form, unit):
    """Use the printed precision and keep a scale score distinct from a rate."""
    factor = 1
    result_unit = unit
    key = unit.strip().casefold()
    if key in {"%", "% correct", "percent", "percent correct", "percentage"}:
        result_unit = "percentage points"
        need(all(0 <= x <= 100 for x in (left, right)), "Percentage outside [0, 100].")
    elif key in {"proportion", "proportion correct"}:
        factor, result_unit = 100, "percentage points"
        need(all(0 <= x <= 1 for x in (left, right)), "Proportion outside [0, 1].")
    else:
        need(form == "group_mean", "Unrecognized percentage unit.")
    value = float((Decimal(str(left)) - Decimal(str(right))) * factor)
    return {"value": value, "unit": result_unit, "multiplier": factor,
            "measure": "percentage_point_difference" if factor == 100 or result_unit == "percentage points" else "mean_difference",
            "direction": "higher" if value > 0 else "lower" if value < 0 else "equal_as_reported"}


def coverage(profile):
    """Count documented requirements; unknown adjustment is not evidence of no adjustment."""
    slots = profile["required_covariates"]
    measured = [s for s in slots if s["availability"] == "available"]
    timely = [s for s in measured if s["timing_status"] == "satisfied"]
    known = set(profile["declared_adjustment_variables"])
    used = [s for s in timely if known.intersection(s["matched_variable_ids"])]
    return {"reported_adjustment": profile["reported_adjustment"],
            "required": len(slots) or None, "measured": len(measured) if slots else None,
            "timing_satisfied": len(timely) if slots else None,
            "documented_adjustments": len(used) if slots else None,
            "timely_fraction": len(timely) / len(slots) if slots else None,
            "measured_covariate_ids": sorted(f["variable_id"] for f in profile["features"]
                if f["reported_role"] in ("covariate", "baseline_covariate", "review_declared_covariate", "adjustment_covariate")
                and f["availability"] in ("observed", "reported_measured_no_unit_value")),
            "adjusted_variable_ids": sorted(known), "adjustment_set_status": profile["adjustment_set_status"],
            "latent_hypothesis_ids": [v["id"] for v in profile["latent_hypotheses"]],
            "control_sufficiency": "not_assessed"}


def describe(cases):
    counts = Counter(c["value_status"] for c in cases)
    values = [c["value"] for c in cases if c["value_status"] == "reported" and numeric(c["value"])]
    return {"rows": len(cases), "statuses": dict(counts), "numeric_n": len(values),
            "mean": mean(values) if values else None, "median": median(values) if values else None,
            "min": min(values, default=None), "max": max(values, default=None),
            "sample_sd": stdev(values) if len(values) > 1 else None}


def association(cases, units, x_id, increment):
    """Unweighted paired rows within one native segment; no independence assumption."""
    pairs, excluded, seen = [], Counter(), set()
    for case in cases:
        uid = case["unit_id"]
        need(uid not in seen, "Multiple outcomes per unit in this segment; select a single measure.")
        seen.add(uid)
        features = [f for f in units[uid]["features"] if f["variable_id"] == x_id]
        need(len(features) == 1 and features[0]["role"] not in {"identifier", "outcome"},
             "Each unit needs one non-identifier X feature distinct from its outcomes.")
        x = features[0]
        for label, item, status in (("y", case, case["value_status"]), ("x", x, x["status"])):
            if status != "reported" or not numeric(item["value"]):
                excluded[label + "_" + (status if status != "reported" else "nonnumeric")] += 1
                break
        else:
            pairs.append((x["value"], case["value"]))
    result = {"complete_rows": len(pairs), "exclusions": dict(excluded), "x_increment": increment,
              "pearson_r": None, "slope_per_increment": None, "status": "insufficient_pairs"}
    if len(pairs) < 2:
        return result
    xs, ys = zip(*pairs)
    mx, my = mean(xs), mean(ys)
    xx = math.fsum((x - mx) ** 2 for x in xs)
    yy = math.fsum((y - my) ** 2 for y in ys)
    xy = math.fsum((x - mx) * (y - my) for x, y in pairs)
    if xx:
        result["slope_per_increment"] = increment * xy / xx
    if xx and yy:
        result.update(pearson_r=max(-1, min(1, xy / math.sqrt(xx * yy))), status="descriptive")
    else:
        result["status"] = "constant_x" if not xx else "constant_y"
    return result


def inference(estimate, arms, support, method):
    """Use only recipe-linked statistics for this exact contrast, never a study N or p-value."""
    result = {"standard_error": None, "confidence_interval": None, "hedges_g": None, "descriptive_smd": None,
              "status": "no_linked_precision", "support_ids": [s["id"] for s in support]}
    if method is None:
        return result
    result["status"] = method
    stats = [s["payload"] for s in support]
    means = [s["payload"] for s in arms]
    source_unit = means[0]["unit"]
    for s in stats:
        need(s["operator"] == "=" and s["adjustment"] == means[0]["adjustment"],
             "Support must be exact and have the same adjustment status as the estimate.")
    if method in ("arm_sds", "independent_means"):
        for m, sd in zip(means, stats):
            unit_match = sd["unit"] == source_unit or (source_unit == "% correct" and sd["unit"] == "percentage points")
            need(m["statistic_type"] == "group_mean" and sd["statistic_type"] == "standard_deviation"
                 and sd["value"] >= 0 and unit_match and
                 set(sd["group_binding"]["category_ids"]) == set(m["group_binding"]["category_ids"]) and
                 sd["group_binding"]["variable_id"] == m["group_binding"]["variable_id"],
                 "SD does not match its assigned arm or unit.")
        variances = [sd["value"] ** 2 for sd in stats]
        need(sum(variances) > 0, "Both SDs are zero.")
        result["descriptive_smd"] = (means[0]["value"] - means[1]["value"]) / math.sqrt(sum(variances) / 2)
        if method == "arm_sds":
            result["status"] = "descriptive_only"
            return result
        # Independent, unadjusted groups must be explicitly declared, not inferred from assignment.
        ns = [m["outcome_comparison"]["sample_sizes"]["outcome_group_n"] for m in means]
        need(means[0]["adjustment"] == "unadjusted" and all(n and n > 1 for n in ns),
             "Independent means require unadjusted means and both outcome-specific group sizes.")
        df = sum(ns) - 2
        pooled_sd = math.sqrt(sum((n - 1) * var for n, var in zip(ns, variances)) / df)
        need(pooled_sd > 0, "Pooled SD must be positive.")
        result.update(outcome_group_sizes=ns, pooled_sd_in_source_units=pooled_sd,
                      hedges_g=(1 - 3 / (4 * df - 1)) * (means[0]["value"] - means[1]["value"]) / pooled_sd,
                      standard_error=estimate["multiplier"] * math.sqrt(sum(v / n for v, n in zip(variances, ns))))
    else:
        need(all(s["group"] is None and s["unit"] == estimate["unit"] for s in stats),
             "Reported precision must describe the contrast in its output units, not a single arm.")
        if method == "reported_interval":
            lo, hi = stats
            need(lo["statistic_type"] == "confidence_interval_low" and hi["statistic_type"] == "confidence_interval_high"
                 and lo["value"] <= estimate["value"] <= hi["value"], "Invalid reported interval for this difference.")
            # Original extraction has no confidence-level field.
            result["confidence_interval"] = {"lower": lo["value"], "upper": hi["value"], "level": None, "method": "reported"}
            return result
        need(stats[0]["statistic_type"] == "standard_error" and stats[0]["value"] > 0, "Invalid reported contrast SE.")
        result["standard_error"] = stats[0]["value"]
    radius = 1.96 * result["standard_error"]
    result["confidence_interval"] = {"lower": estimate["value"] - radius, "upper": estimate["value"] + radius,
                                     "level": 0.95, "method": "normal_approximation"}
    return result
