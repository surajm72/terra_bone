#!/usr/bin/env python3
"""Build the readable and machine-readable evidence manifest from verified receipts."""

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from storage import ROOT


def build():
    batch = ROOT / "batches" / "001"
    selection = json.loads((batch / "selection.json").read_text())
    screening = json.loads((batch / "screening.json").read_text())
    profiles = json.loads((batch / "dataset_profiles.json").read_text())
    receipts = {r["source_id"]: r for r in map(json.loads, (batch / "receipts.jsonl").read_text().splitlines())}
    sources = []
    for chosen in selection["sources"]:
        source_id = chosen["id"]
        if source_id not in receipts:
            raise ValueError("No verified acquisition receipt for " + source_id)
        receipt = dict(receipts[source_id])
        local = Path(receipt.pop("local_path"))
        if hashlib.sha256(local.read_bytes()).hexdigest() != receipt["sha256"]:
            raise ValueError("Local checksum mismatch for " + source_id)
        receipt["local_path_relative_to_math_evidence"] = str(local.relative_to(ROOT))
        source = dict(chosen, acquisition=receipt)
        source["role"] = chosen.get("role", "primary")
        source["screening"] = screening["sources"].get(source_id, {"evidence_category": "documentation"})
        source["variable_extraction_status"] = "not_started"
        source["causal_effect_extraction_status"] = "not_started"
        source["causal_effects"] = []
        if source_id in profiles:
            source["dataset_profile"] = profiles[source_id]
        if source_id == "D001":
            source["dataset_profile"] = {"tables": receipt["members"], "table_count": len(receipt["members"])}
        sources.append(source)
    primary = [s for s in sources if s["role"] == "primary"]
    counts = {"datasets": sum(s["kind"] == "dataset" for s in primary),
              "research_papers_and_reports": sum(s["kind"] == "research" for s in primary),
              "supporting_documentation_files": sum(s["role"] == "documentation" for s in sources),
              "total_acquired_artifacts": len(sources)}
    if counts != {"datasets": 3, "research_papers_and_reports": 10, "supporting_documentation_files": 4, "total_acquired_artifacts": 17}:
        raise ValueError("Unexpected collection counts")
    manifest = {
        "schema_version": 1, "batch_id": "001", "title": "Algebra 1 evidence collection",
        "created_at": datetime.now(timezone.utc).isoformat(), "user_timezone": "America/Chicago",
        "purpose": selection["purpose"], "counts": counts, "review_scope": screening["review_scope"],
        "selection_method": "Purposive pilot collection of accessible original files spanning access, achievement, instruction, and engagement. It is not a systematic review or an exhaustive taxonomy.",
        "verification": "All raw stored artifacts were downloaded from Supabase and matched against local SHA-256 hashes. Stored provenance was read back. Selected CRDC members also passed source ZIP CRC32 validation.",
        "causal_graph_status": "not_constructed",
        "interpretation_rules": [
            "Candidate topics are screening tags, not certified variables or established causes.",
            "Record exact field names or page/table locators and measurement definitions during variable extraction.",
            "Keep standardized tests, grades, course passing, subsequent enrollment, and engagement measures distinct.",
            "Causal estimates require a specified intervention, outcome, population, time horizon, estimand, identification assumptions, uncertainty, and study-quality review.",
            "Do not attribute a multi-component intervention's full effect to each component or add effects across incompatible studies.",
            "Align geography, year, observation level, measurement, and identifiers before linking sources. Similar variable names do not establish record-level joinability.",
            "Treat demographic attributes as descriptive categories or effect modifiers unless a specific, defensible causal question is stated.",
            "Retain evidence provenance and assess overlapping samples before treating results as independent."
        ],
        "sources": sources
    }
    payload = json.dumps(manifest, indent=2, ensure_ascii=False) + "\n"
    (ROOT / "manifest.json").write_text(payload)
    (batch / "manifest.json").write_text(payload)
    lines = ["# Algebra 1 evidence collection", "", "Collected November 30, 2026.", "",
        "This starter collection contains **3 dataset packages, 10 full-text research papers and reports, and 4 documentation files**. Each stored artifact has a source URL, retrieval time, SHA-256 checksum, and Supabase object path in the [JSON manifest](" + str(ROOT / "manifest.json") + ").",
        "", "The sources span access to Algebra I, achievement, instruction, course placement, and engagement. Candidate topics are preliminary indexing tags. Variable definitions and causal estimates still require extraction and review.", "", "## Datasets", "",
        "| ID | Source and coverage | Contents and limits |", "| --- | --- | --- |"]
    descriptions = {
        "D001": "Seven complete original CSV tables: Algebra I, enrollment, school characteristics, school support, internet/devices, credit recovery, and district characteristics. The six school tables each contain 97,094 school records. Lossless ZIP repackaging preserves original CSV bytes. Privacy perturbation and reserve codes remain intact.",
        "D002": "Original XLS with school identifiers, first-time tester counts, mean scores, proficiency percentages, and achievement-level distributions. One state and administration. Suppressed values and the state-total row need separate handling.",
        "D003": "Original ZIP of anonymous tutor step records: attempts, hints, timing, correctness, skills, and practice opportunities. Training contains 809,694 rows; the 3,967-row master and test views overlap. These logs are behavioral engagement proxies."
    }
    for source in primary:
        if source["kind"] != "dataset":
            continue
        lines.append("| {} | [{}]({}) (coverage: {}) | {} |".format(source["id"], source["title"], source["landing_url"], source["coverage_years"], descriptions[source["id"]]))
    lines += ["", "CRDC and Florida can support school-level linkage after validating a school-code crosswalk and aligning periods. Anonymous tutor students cannot be linked to these school records or to individual study participants.", "", "## Research papers and reports", "",
              "The links open the source records. Cached PDF paths, full citations, versions, and cloud locations are retained in the JSON manifest.", "", "| ID | Paper or report | Preliminary design and applicability |", "| --- | --- | --- |"]
    for source in primary:
        if source["kind"] != "research":
            continue
        screen = source["screening"]
        qualifier = " Background only; the algebra sample is outside the U.S." if source["id"] == "P010" else ""
        lines.append("| {} | [{}]({}) ({}) | {}.{} |".format(source["id"], source["title"], source["landing_url"], source["publication_year"], screen["study_design"], qualifier))
    lines += ["", "Working papers, author manuscripts, research briefs, and published articles are labeled by the version actually acquired. P008 uses nonrandomized school assignment. P009 measures broader grades and advanced mathematics enrollment. P010 supplies engagement concepts and does not supply direct U.S. Algebra I causal evidence.", "", "## Documentation", ""]
    for source in sources:
        if source["role"] == "documentation":
            lines.append("- {}: [{}]({})".format(source["id"], source["title"], source["download_url"]))
    lines += ["", "The CRDC manual defines reserve codes, including suppression for data quality and suppression in compliance with executive order. Its appendix workbook includes the data dictionary. Florida's workbook states that results include first-time testers only and uses asterisks for suppressed values.", "", "## Causal interpretation", "",
              "Randomized assignment can identify effects of the assigned intervention under the study's assumptions. A bundled intervention does not isolate every component. Policy comparisons and observational data require additional identification assumptions. Engagement proxies, potential mediators, and contextual moderators should not be relabeled as independently established causes.", "",
              "For each future graph edge, retain the exposure and outcome definitions, observation level, population, time order, design, adjustment set, effect estimate and units, uncertainty, and exact source locator. No causal contribution weights have been assigned in this batch.", "", "## Files and storage", "",
              "- [Machine-readable manifest](" + str(ROOT / "manifest.json") + ") contains all source records, preliminary screening notes, raw field names, file hashes, local cache paths, and Supabase storage paths.",
              "- [Selection](" + str(batch / "selection.json") + ") records source choices and download URLs.",
              "- [Acquisition receipts](" + str(batch / "receipts.jsonl") + ") record each successful upload and verification.",
              "- Raw data packages and documentation are in `alg_datasets`; research PDFs are in `alg_research`.",
              "- [Manifest upload receipts](" + str(ROOT / "manifest_upload_receipts.json") + ") identify immutable manifest snapshots in both buckets.", "",
              "All 17 stored artifacts passed SHA-256 verification after retrieval from Supabase. The CRDC package is a selected-table archive, not a byte-for-byte copy of the full federal ZIP; each selected original CSV also has its own hash and source CRC32. Originals remain in the Git-ignored local downloads cache.", ""]
    readable = "\n".join(lines)
    (ROOT / "MANIFEST.md").write_text(readable)
    (batch / "MANIFEST.md").write_text(readable)
    return counts


if __name__ == "__main__":
    print(json.dumps(build(), indent=2))
