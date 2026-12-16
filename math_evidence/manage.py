#!/usr/bin/env python3
"""Inspect experiment versions and preview/apply recoverable cleanup."""

import argparse
import json
import re
import sys
from pathlib import Path

import runs
from experiment_catalog import find, inventory, need
from experiment_cleanup import apply_plan, list_trash, make_plan, purge, restore, save_plan
from storage import EvidenceError


def clean(value):
    return re.sub(r"[\x00-\x1f\x7f-\x9f]", " ", str(value))


def table(headers, rows):
    rows = [[clean(v) for v in row] for row in rows]
    if not rows:
        return "(none)"
    widths = [max(len(h), *(len(row[i]) for row in rows)) for i, h in enumerate(headers)]
    return "\n".join("  ".join(v.ljust(widths[i]) for i, v in enumerate(row)).rstrip() for row in [headers] + rows)


def render_catalog(data, kind, status=None, sources=()):
    blocks = []
    for key in ("runs", "datasets", "taxonomies") if kind == "all" else (kind,):
        rows = [r for r in data[key] if (status is None or r["status"] == status) and set(sources) <= set(r["source_ids"])]
        values = []
        for row in rows:
            if key == "runs":
                values.append([row["id"], row["status"], row["name"], ",".join(row["source_ids"])])
            else:
                detail = (row["taxonomy_id"] + "@" + row["version"] + " / " + str(row["variable_count"]) + " variables") if key == "taxonomies" else (
                    str(sum(row["record_counts"].values())) + " records / " + str(row.get("bucket_count", 0)) + " outcome buckets")
                if key == "datasets" and row.get("analysis_summary"):
                    summary = row["analysis_summary"]
                    detail += " / {} outcome cases / {} analysis segments".format(summary["outcome_cases"], summary["segments"])
                values.append([row["id"], "+".join(row["locations"]), row["status"], detail])
        headers = ["ID", "Status", "Name", "Sources"] if key == "runs" else ["ID", "Location", "Status", "Details"]
        blocks.append(key.upper() + "\n" + table(headers, values))
    if data["storage"]["requested"] and not data["storage"]["available"]:
        blocks.append("Stored inventory unavailable: " + clean(data["storage"]["error"]))
    if data["problems"]:
        blocks.append("Unreadable local runs: " + ", ".join(p["run_id"] for p in data["problems"]))
    return "\n\n".join(blocks)


def plan_summary(plan):
    remote = plan["stored"]
    local = plan["local"]
    lines = ["Cleanup preview " + plan["operation_id"],
             "{} local runs; {} pointer receipts; {} local bytes.".format(len(local["runs"]), len(local["pointers"]), sum(e["bytes"] for e in local["runs"])),
             "{} stored datasets; {} stored taxonomies.".format(len(remote["dataset_ids"]) if remote else 0, len(remote["taxonomy_sha256"]) if remote else 0)]
    lines.extend("  local run: " + e["id"] for e in local["runs"])
    if remote:
        lines.extend("  stored dataset: " + x for x in remote["dataset_ids"])
        lines.extend("  stored taxonomy: " + x for x in remote["taxonomy_sha256"])
    lines.append("Blockers: " + str(len(plan["blockers"])))
    lines.extend("  " + json.dumps(b, ensure_ascii=False) for b in plan["blockers"])
    lines.append("Pinned recipe notices: " + str(len(plan["warnings"])))
    lines.extend("  " + clean(w["path"]) for w in plan["warnings"])
    return "\n".join(lines)


def parser():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--runs-dir", type=Path, default=runs.ROOT / "runs")
    commands = cli.add_subparsers(dest="command", required=True)
    listing = commands.add_parser("list", help="List local/stored runs, generated datasets and taxonomies.")
    listing.add_argument("kind", nargs="?", choices=("all", "runs", "datasets", "taxonomies"), default="all")
    listing.add_argument("--location", choices=("local", "stored", "all"), default="all")
    listing.add_argument("--status")
    listing.add_argument("--source", action="append", default=[])
    listing.add_argument("--json", action="store_true")
    showing = commands.add_parser("show", help="Inspect one version and its dependencies without dumping the full evidence.")
    showing.add_argument("id")
    showing.add_argument("--location", choices=("local", "stored", "all"), default="all")
    cleanup = commands.add_parser("cleanup", help="Preview cleanup and optionally write a reviewed plan; never delete here.")
    cleanup.add_argument("--location", choices=("local", "stored", "all"), default="local")
    cleanup.add_argument("--run", action="append", default=[])
    cleanup.add_argument("--dataset", action="append", default=[])
    cleanup.add_argument("--taxonomy", action="append", default=[])
    cleanup.add_argument("--failed", action="store_true")
    cleanup.add_argument("--all", action="store_true")
    cleanup.add_argument("--include-dependents", action="store_true")
    cleanup.add_argument("--out", type=Path)
    cleanup.add_argument("--json", action="store_true")
    applying = commands.add_parser("apply", help="Apply exactly a saved cleanup preview.")
    applying.add_argument("plan", type=Path)
    applying.add_argument("--yes", action="store_true")
    trash = commands.add_parser("trash", help="List recovery operations, including incomplete operations and purge receipts.")
    trash.add_argument("--json", action="store_true")
    restoring = commands.add_parser("restore", help="Restore an operation's local files and/or stored backups.")
    restoring.add_argument("operation")
    restoring.add_argument("--location", choices=("local", "stored", "all"), default="all")
    restoring.add_argument("--yes", action="store_true")
    purging = commands.add_parser("purge", help="Permanently remove one operation's recovery data; keep its audit manifest.")
    purging.add_argument("operation")
    purging.add_argument("--yes", action="store_true")
    return cli


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        if args.command in {"list", "show"}:
            data = inventory(args.runs_dir, args.location)
            if args.command == "show":
                kind, row = find(data, args.id)
                result = {"kind": kind, **row}
                result["storage_status"] = data["storage"]
                if kind == "runs":
                    result["retained_dependents"] = [r["id"] for r in data["runs"] if row["id"] in r["dependencies"]]
                print(json.dumps(result, indent=2, ensure_ascii=False))
            elif args.json:
                if args.kind != "all":
                    data = {**{k: v for k, v in data.items() if k not in {"runs", "datasets", "taxonomies"}}, args.kind: data[args.kind]}
                for key in ("runs", "datasets", "taxonomies"):
                    if key in data:
                        data[key] = [r for r in data[key] if (args.status is None or r["status"] == args.status) and set(args.source) <= set(r["source_ids"])]
                print(json.dumps(data, indent=2, ensure_ascii=False))
            else:
                print(render_catalog(data, args.kind, args.status, args.source))
            return 2 if data["storage"]["requested"] and not data["storage"]["available"] else 0
        if args.command == "cleanup":
            selection = {"location": args.location, "run_ids": sorted(set(args.run)), "dataset_ids": sorted(set(args.dataset)),
                         "taxonomies": sorted(set(args.taxonomy)), "failed": args.failed, "all": args.all,
                         "include_dependents": args.include_dependents}
            plan = make_plan(args.runs_dir, selection)
            if args.out:
                plan = save_plan(args.out, plan)
            print(json.dumps(plan, indent=2, ensure_ascii=False) if args.json else plan_summary(plan))
            if args.out:
                print("Plan saved: " + str(args.out.resolve()), file=sys.stderr)
            return 2 if plan["blockers"] else 0
        if args.command == "trash":
            rows = list_trash(args.runs_dir)
            print(json.dumps(rows, indent=2) if args.json else table(["Operation", "State", "Runs", "Backups"],
                [[r["operation_id"], r["state"], r.get("local_runs", "?"), r.get("backups", "?")] for r in rows]))
            return 0
        need(args.yes, "Use --yes after reviewing the exact cleanup, restore or purge target.")
        if args.command == "apply":
            journal = apply_plan(args.runs_dir, runs.read_json(args.plan))
        elif args.command == "restore":
            journal = restore(args.runs_dir, args.operation, args.location)
        else:
            journal = purge(args.runs_dir, args.operation)
        print(json.dumps({"operation_id": journal["operation_id"], "state": journal["state"],
                          "reused_operation": journal.get("reused_operation", False),
                          "verified_at": journal["updated_at"],
                          "remote_receipt": journal.get("remote_receipt"),
                          "stored_absence_verified": journal.get("stored_absence_verified"),
                          "restored_locations": journal["restored_locations"]}, indent=2))
        return 0
    except Exception as exc:
        message = str(exc) if isinstance(exc, EvidenceError) else "Experiment management failed; inspect the paths, plan and recovery journal."
        print(json.dumps({"error": message}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
