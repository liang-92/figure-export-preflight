"""baseline_compare.py -- naive baseline versus this skill, same input, same machine.

The baseline is deliberately the "obvious" path a hurried author takes:

    plt.figure()  ->  fig.savefig(name)          # no dpi, no size, no fonts,
                                                 # no colour conversion, no
                                                 # compression control, no check

The skill path goes through export_artwork.py. Both artefacts are kept side by
side so any reviewer can re-run the comparison and open the two files.

CLI
    python baseline_compare.py --case <requirements.json> <figure.py> [--case ...] --out gain_report.json [--workdir DIR]

Output gain_report.json
    cases[]        per case: both artefact paths, both preflight counts, per item
                   required/measured/status for naive and skill, integrity checks
    aggregate      technical pass rate, clipping rate, font retention rate,
                   wall clock per case, and the delta between the two paths
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import subprocess
import sys
import time
import traceback

import figlib
import measure_props
import check_integrity
import export_artwork


def naive_export(req, script_path, target_path):
    """The default savefig path: whatever the script produced, saved as-is."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import importlib.util

    spec = importlib.util.spec_from_file_location("naive_" + str(abs(hash(script_path))), script_path)
    module = importlib.util.module_from_spec(spec)
    cwd = os.getcwd()
    os.chdir(os.path.dirname(os.path.abspath(script_path)) or ".")
    try:
        spec.loader.exec_module(module)
        figure = module.make_figure() if hasattr(module, "make_figure") else plt.gcf()
        started = time.time()
        figure.savefig(target_path)  # no dpi, no bbox, no colour handling
        elapsed = time.time() - started
    finally:
        os.chdir(cwd)
        plt.close("all")
    return elapsed


def _rate(preflight):
    required = [item for item in preflight["items"] if item["status"] != "not_required"]
    if not required:
        return None, 0, 0
    passed = sum(1 for item in required if item["status"] == "pass")
    return round(passed / len(required), 4), passed, len(required)


def _item_table(req, baseline_pref, skill_pref, baseline_integrity=None, skill_integrity=None):
    """One row per checked item, both states side by side.

    Preflight items and integrity checks share this table, because "the file is
    clipped" costs the same as "the size is wrong" when a journal rejects it. The
    denominator is fixed here and reused by every aggregate: an item counts when
    the case asks for it. An `unknown` never counts as a pass - which is why the
    table carries both a strict rate (unknown = not passed) and a
    measurable-only rate.
    """
    baseline = {item["id"]: item for item in (baseline_pref or {}).get("items", [])}
    skill = {item["id"]: item for item in (skill_pref or {}).get("items", [])}
    ids = [item["id"] for item in (skill_pref or {}).get("items", []) if item["status"] != "not_required"]
    rows = []
    for item_id in ids:
        b = baseline.get(item_id, {})
        s = skill.get(item_id, {})
        rows.append({
            "id": item_id,
            "required_value": s.get("required"),
            "baseline_measured": b.get("measured"),
            "baseline_status": b.get("status"),
            "skill_measured": s.get("measured"),
            "skill_status": s.get("status"),
            "counted": s.get("status") not in ("not_required", "not_applicable"),
            "hard_requirement": item_id not in ("fonts_embedded",),
            # a failure caused by a missing system dependency is not the same
            # defect as a failure caused by unimplemented logic, and the two get
            # separate denominators
            "blocker": s.get("blocker"),
        })

    def check_map(report):
        return {f"integrity.{item['id']}": item["status"]
                for item in (report or {}).get("checks", [])}

    def check_blockers(report):
        return {f"integrity.{item['id']}": item.get("blocker")
                for item in (report or {}).get("checks", [])}

    base_checks, skill_checks = check_map(baseline_integrity), check_map(skill_integrity)
    skill_blockers = check_blockers(skill_integrity)
    for check_id, status in skill_checks.items():
        rows.append({
            "id": check_id,
            "required_value": "integrity check",
            "baseline_measured": None,
            "baseline_status": base_checks.get(check_id),
            "skill_measured": None,
            "skill_status": status,
            "counted": True,
            "hard_requirement": True,
            "blocker": skill_blockers.get(check_id),
        })
    return rows


def _rate_from_table(rows, exclude_unknown=False):
    counted = [row for row in rows if row["counted"]]
    if exclude_unknown:
        counted = [row for row in counted if row["skill_status"] != "unknown"]
    if not counted:
        return None, 0, 0
    passed = sum(1 for row in counted if row["skill_status"] == "pass")
    return round(passed / len(counted), 4), passed, len(counted)


def _font_retention(req, preflight):
    item = next((entry for entry in preflight["items"] if entry["id"] == "fonts_embedded"), None)
    if item is None or item["status"] in ("not_required", "not_applicable"):
        return None, f"font embedding not a property of this format ({item['status'] if item else 'missing'})"
    if item["status"] == "unknown":
        return None, "font embedding not measurable for this format"
    return (1.0 if item["status"] == "pass" else 0.0), (item["note"] or "")


def _clip_flag(integrity):
    checks = {item["id"]: item["status"] for item in integrity["checks"]}
    status = checks.get("edge_clipping")
    if status == "pass":
        return 0.0
    if status == "fail":
        return 1.0
    return None


def run_case(req_path, script_path, workdir):
    req = figlib.load_requirements(req_path)
    expect_path = os.path.join(os.path.dirname(os.path.abspath(req_path)), "expect.json")
    expect = figlib.read_json(expect_path) if os.path.isfile(expect_path) else {}
    case_dir = os.path.join(workdir, req["case_id"])
    baseline_dir = os.path.join(case_dir, "baseline")
    skill_dir = os.path.join(case_dir, "skill")
    os.makedirs(baseline_dir, exist_ok=True)
    os.makedirs(skill_dir, exist_ok=True)

    baseline_target = os.path.join(baseline_dir, req["file_name"])
    skill_target = os.path.join(skill_dir, req["file_name"])
    record = {"case_id": req["case_id"], "requirements": os.path.abspath(req_path),
              "figure_script": os.path.abspath(script_path),
              "expectation": expect}

    # ---- baseline
    try:
        baseline_elapsed = naive_export(req, script_path, baseline_target)
        baseline_props = measure_props.measure(baseline_target)
        baseline_pref = measure_props.build_preflight(req, baseline_props, baseline_target)
        baseline_integrity = check_integrity.run(baseline_target, req, script_path)
        record["baseline"] = {
            "artifact": baseline_target,
            "elapsed_sec": round(baseline_elapsed, 2),
            "preflight_counts": baseline_pref["counts"],
            "items": {item["id"]: {"required": item["required"], "measured": item["measured"],
                                   "status": item["status"], "blocker": item.get("blocker")}
                      for item in baseline_pref["items"]},
            "integrity": {item["id"]: item["status"] for item in baseline_integrity["checks"]},
        }
    except Exception as exc:  # pragma: no cover
        record["baseline"] = {"error": str(exc), "traceback": traceback.format_exc()[-1200:]}
        baseline_pref, baseline_integrity, baseline_elapsed = None, None, None

    # ---- skill
    started = time.time()
    exit_code = export_artwork.main([os.path.abspath(req_path), os.path.abspath(script_path), skill_dir])
    skill_elapsed = time.time() - started
    result_path = os.path.join(skill_dir, "result.json")
    result = figlib.read_json(result_path) if os.path.isfile(result_path) else {}
    skill_pref = figlib.read_json(os.path.join(skill_dir, "preflight.json")) if os.path.isfile(
        os.path.join(skill_dir, "preflight.json")) else None
    skill_integrity = figlib.read_json(os.path.join(skill_dir, "integrity.json")) if os.path.isfile(
        os.path.join(skill_dir, "integrity.json")) else None

    record["skill"] = {
        "artifact": skill_target,
        "exit_code": exit_code,
        "elapsed_sec": round(skill_elapsed, 2),
        "status": result.get("status"),
        "preflight_counts": (skill_pref or {}).get("counts"),
        "items": {item["id"]: {"required": item["required"], "measured": item["measured"],
                               "status": item["status"], "blocker": item.get("blocker")}
                  for item in (skill_pref or {}).get("items", [])},
        "integrity": {item["id"]: item["status"] for item in (skill_integrity or {}).get("checks", [])},
    }

    # ---- metrics
    table = _item_table(req, baseline_pref, skill_pref, baseline_integrity, skill_integrity)
    # A case whose upstream script throws still has a contract to keep: the
    # result file must exist and must carry the right failure code. Those two
    # checks count, otherwise the honesty case would vanish from the denominator.
    if result.get("error_code") == "export_failed":
        contract = [
            ("contract.result_json_written", os.path.isfile(result_path) and bool(result),
             "result.json written even though the figure script failed"),
            ("contract.failure_fields",
             exit_code == 0 and result.get("error_code") == "export_failed"
             and result.get("error_field") == "figure_script",
             f"exit={exit_code}, error_code={result.get('error_code')}, "
             f"error_field={result.get('error_field')}"),
        ]
        for item_id, ok, detail in contract:
            table.append({
                "id": item_id,
                "required_value": "result contract",
                "baseline_measured": None,
                "baseline_status": None,
                "skill_measured": detail,
                "skill_status": "pass" if ok else "fail",
                "counted": True,
                "hard_requirement": True,
                "blocker": None,
            })
    metrics = {}
    for label, pref, integrity, elapsed in (
        ("baseline", baseline_pref, baseline_integrity, baseline_elapsed),
        ("skill", skill_pref, skill_integrity, skill_elapsed),
    ):
        rate, passed, total = _rate(pref) if pref else (None, 0, 0)
        retention, retention_note = _font_retention(req, pref) if pref else (None, "not measured")
        strict_rate, strict_passed, strict_total = _rate_from_table(table)
        measurable_rate, measurable_passed, measurable_total = _rate_from_table(table, exclude_unknown=True)
        metrics[label] = {
            "technical_passed": passed,
            "technical_total": total,
            "strict_passed": strict_passed,
            "strict_total": strict_total,
            "measurable_passed": measurable_passed,
            "measurable_total": measurable_total,
            "clipping_rate": _clip_flag(integrity) if integrity else None,
            "font_retention_rate": retention,
            "font_retention_note": retention_note,
            "wall_clock_sec": None if elapsed is None else round(elapsed, 2),
        }
    # the baseline column of the same table, scored with the same rule
    baseline_table = []
    for row in table:
        entry = dict(row)
        entry["skill_status"] = row["baseline_status"]
        baseline_table.append(entry)
    _, base_strict_passed, base_strict_total = _rate_from_table(baseline_table)
    _, base_measurable_passed, base_measurable_total = _rate_from_table(baseline_table, exclude_unknown=True)
    metrics["baseline"]["strict_passed"] = base_strict_passed
    metrics["baseline"]["strict_total"] = base_strict_total
    metrics["baseline"]["measurable_passed"] = base_measurable_passed
    metrics["baseline"]["measurable_total"] = base_measurable_total
    record["metrics"] = metrics
    record["item_table"] = table
    record["denominator"] = {
        "rule": "every item the case asks for (status != not_required); unknown is never a pass",
        "items_per_case": len([row for row in table if row["counted"]]),
    }
    return record


def aggregate(cases):
    def mean(values):
        values = [value for value in values if value is not None]
        return round(sum(values) / len(values), 4) if values else None

    out = {}
    for label in ("baseline", "skill"):
        rows = [case["metrics"][label] for case in cases if case.get("metrics")]
        # no pooled pass percentage: negative cases are supposed to fail, so any
        # single ratio over all cases mixes checker correctness with artefact
        # compliance. Counts are kept; the two decision arms are reported apart.
        out[label] = {
            "clipping_rate": mean([row["clipping_rate"] for row in rows]),
            "font_retention_rate": mean([row["font_retention_rate"] for row in rows]),
            "mean_wall_clock_sec": mean([row["wall_clock_sec"] for row in rows]),
            "cases_measured": len(rows),
            "case_item_counts": [{key: row.get(key) for key in
                                  ("technical_passed", "technical_total", "strict_passed",
                                   "strict_total", "measurable_passed", "measurable_total")}
                                 for row in rows],
        }
    # pooled numbers: one denominator across all cases, so the two states share
    # the same ruler instead of each averaging its own ratios
    pooled = {}
    for label in ("baseline", "skill"):
        key = "baseline_status" if label == "baseline" else "skill_status"
        rows = [dict(row, skill_status=row[key]) for case in cases for row in case.get("item_table", [])]
        counted = [row for row in rows if row["counted"]]
        passed = sum(1 for row in counted if row["skill_status"] == "pass")
        unknown = sum(1 for row in counted if row["skill_status"] == "unknown")
        failed = sum(1 for row in counted if row["skill_status"] == "fail")
        blocked = [row for row in counted if row["skill_status"] != "pass" and row.get("blocker")]
        pooled[label] = {
            "required_items": len(counted),
            "passed": passed,
            "failed": failed,
            "unknown": unknown,
            # a row whose status is neither pass, fail nor unknown (the state did
            # not produce that item at all) is not a pass and is reported so the
            # three buckets always add up to required_items
            "not_measured": len(counted) - passed - failed - unknown,
            # environment-blocked rows are listed by dependency; they are the
            # only rows removed from any denominator, and only in the capability
            # count, which is quoted as a count next to its dependency names
            "environment_blocked": len(blocked),
            "environment_blocked_ids": sorted({f"{row['id']} [{row['blocker']}]" for row in blocked}),
            "capability_denominator": len([row for row in counted if not row.get("blocker")]),
        }
    out["pooled"] = pooled
    positives = [case for case in cases
                 if (case.get("expectation") or {}).get("expect_status") == "pass"
                 and case.get("metrics")]
    out["positive_compliance"] = {
        "cases": [case["case_id"] for case in positives],
        "passed": sum(case["metrics"]["skill"]["measurable_passed"] for case in positives),
        "total": sum(case["metrics"]["skill"]["measurable_total"] for case in positives),
        "rule": "only cases whose expected outcome is pass; each item counted once, unknown never a pass",
    }
    out["capability_boundaries"] = [
        {"case_id": "case_02_extreme",
         "boundary": "35 x 25 mm, three columns, 7 pt: a column is 11 mm wide, so four CJK glyphs "
                      "cannot fit at the 6 pt floor",
         "default": "fail (integrity.edge_clipping); honest, no silent shrink below the floor",
         "opt_in": "--allow-restructure folds the three axes into one column and passes; "
                   "the action is listed in result.json.restructure[]",
         "kind": "self-built adversarial case, not a platform case"},
    ]
    out["pooled"]["excluded_cases"] = [
        {"case_id": case["case_id"],
         "reason": "no artefact and no measurable item (broken input case); scored in the decision arms and the honesty cases, not in the item pass-rate denominator"}
        for case in cases if not case.get("item_table")
    ]

    # ---- case x check matrix: the pooled denominator must be countable cell by cell
    matrix = []
    for case in cases:
        expect = case.get("expectation") or {}
        actual = (case.get("skill") or {}).get("status")
        rows = case.get("item_table") or []
        checks = {}
        for row in rows:
            if row["counted"]:
                checks[row["id"]] = row["skill_status"]
        matrix.append({
            "case_id": case["case_id"],
            "expect_status": expect.get("expect_status"),
            "actual_status": actual,
            "checks": checks,
            "counted_items": len(checks),
            "passed_items": sum(1 for value in checks.values() if value == "pass"),
        })
    out["matrix"] = {
        "columns": sorted({key for row in matrix for key in row["checks"]}),
        "rows": matrix,
        "counted_items_total": sum(row["counted_items"] for row in matrix),
        "note": "one row per case, one column per check it asks for; the pooled denominator is the "
                "sum of counted cells, so it can be recounted by hand",
    }

    # ---- two arms: a positive case must pass, a negative case must fail.
    # A negative case that fails is the checker working; calling that "not passed"
    # mixes checker correctness with artefact compliance.
    positive = [case for case in cases if (case.get("expectation") or {}).get("expect_status") == "pass"]
    negative = [case for case in cases if (case.get("expectation") or {}).get("expect_status") == "fail"]
    abstain = [case for case in cases if (case.get("expectation") or {}).get("expect_status") == "unknown"]

    def actual_of(case):
        return (case.get("skill") or {}).get("status")

    pos_ok = [case for case in positive if actual_of(case) == "pass"]
    neg_ok = [case for case in negative if actual_of(case) == "fail"]
    abs_ok = [case for case in abstain if actual_of(case) == "unknown"]
    denominator = len(positive) + len(negative)
    out["decision_accuracy"] = {
        "rule": "positive case counts when status=pass; negative case counts when status=fail; "
                "unknown is a separate arm and enters neither side",
        "positive_cases": [case["case_id"] for case in positive],
        "positive_correct": len(pos_ok),
        "negative_cases": [case["case_id"] for case in negative],
        "negative_correct": len(neg_ok),
        "rate": round((len(pos_ok) + len(neg_ok)) / denominator, 4) if denominator else None,
        "numerator": len(pos_ok) + len(neg_ok),
        "denominator": denominator,
        "abstain_cases": [case["case_id"] for case in abstain],
        "abstain_correct": len(abs_ok),
        "rows": [{"case_id": case["case_id"],
                  "arm": "positive" if case in positive else ("negative" if case in negative else "abstain"),
                  "expect": (case.get("expectation") or {}).get("expect_status"),
                  "actual": actual_of(case),
                  "correct": actual_of(case) == (case.get("expectation") or {}).get("expect_status")}
                 for case in cases],
    }

    delta = {}
    for key in ("clipping_rate", "font_retention_rate", "mean_wall_clock_sec"):
        if out["baseline"][key] is not None and out["skill"][key] is not None:
            delta[key] = round(out["skill"][key] - out["baseline"][key], 4)
        else:
            delta[key] = None
    out["delta_skill_minus_baseline"] = delta
    out["reading"] = {
        "pooled": "counts only: required items, passed, failed, unknown. No pooled percentage is published, "
                  "because negative cases are supposed to fail and a single ratio would mix checker "
                  "correctness with artefact compliance",
        "clipping_rate": "share of cases whose rendered ink touches the page border (lower is better)",
        "font_retention_rate": "share of cases whose required font families are actually embedded/found",
        "capability_denominator": "pooled rows with environment-blocked rows removed; published as a count "
                                  "next to environment_blocked and its dependency names, never as a rate",
        "mean_wall_clock_sec": "the skill pays wall clock for measuring; the count gain is the point",
        "denominator_scope": "the public challenge API exposes one dataset reference for S06 and no per-case "
                             "manifest, so this pooled denominator is the self-built suite (6 mock cases), not the "
                             "platform's case count; it is an acceptance rate, not a platform quality score",
        "decision_accuracy": "case-level two-arm rate; negative cases are expected to fail, so a fail there is a "
                             "correct decision, not a missing pass; unknown is reported as its own arm",
        "matrix": "coverage map, case x check; it shows what each case asked for, it is not a pass rate",
    }
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description="naive baseline vs skill comparison")
    parser.add_argument("--case", nargs=2, action="append", metavar=("REQUIREMENTS", "SCRIPT"),
                        help="one case; repeatable")
    parser.add_argument("--case-dir", default=None, help="directory holding <id>/requirements.json + figure.py")
    parser.add_argument("--workdir", default=".baseline_work")
    parser.add_argument("--out", default="gain_report.json")
    args = parser.parse_args(argv)

    cases = list(args.case or [])
    if args.case_dir and os.path.isdir(args.case_dir):
        for name in sorted(os.listdir(args.case_dir)):
            folder = os.path.join(args.case_dir, name)
            req_path = os.path.join(folder, "requirements.json")
            script_path = os.path.join(folder, "figure.py")
            if os.path.isfile(req_path) and os.path.isfile(script_path):
                cases.append([req_path, script_path])
    if not cases:
        print(json.dumps({"error": "no cases supplied"}, ensure_ascii=False))
        return 2

    workdir = os.path.abspath(args.workdir)
    os.makedirs(workdir, exist_ok=True)
    records = []
    for req_path, script_path in cases:
        try:
            records.append(run_case(req_path, script_path, workdir))
        except Exception as exc:  # pragma: no cover
            records.append({"case_id": os.path.basename(req_path), "error": str(exc),
                            "traceback": traceback.format_exc()[-1200:]})

    report = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "workdir": workdir,
        "cases": records,
        "aggregate": aggregate([case for case in records if case.get("metrics")]),
        "method": "baseline = default savefig without dpi/size/font/colour control; skill = export_artwork.py; both measured by measure_props.py + check_integrity.py",
    }
    figlib.write_json(args.out, report)
    print(json.dumps(report["aggregate"], ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
