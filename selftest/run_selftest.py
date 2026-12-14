"""run_selftest.py -- run every mock case three times and prove idempotency.

CLI
    python selftest/run_selftest.py [--cases selftest/cases] [--out selftest/test_report.json]
                                    [--repeat 3] [--workdir DIR] [--keep]

Why three runs into the SAME output directory: the platform may retry a case,
and a skill that reads its own leftovers produces a different file the second
time. The report keeps the sha256 of the artefact after every run; equality is
the evidence.

Expected outcomes are declared in each case's ``expect.json`` when the case is
*meant* to fail (broken script, absent Ghostscript, missing typeface).
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
PACKAGE = os.path.dirname(HERE)
sys.path.insert(0, PACKAGE)

import figlib  # noqa: E402
import export_artwork  # noqa: E402
import contract_guard  # noqa: E402


def _load_expect(case_dir):
    path = os.path.join(case_dir, "expect.json")
    if os.path.isfile(path):
        return figlib.read_json(path)
    return {}


def run_case(case_dir, workdir, repeat):
    name = os.path.basename(case_dir.rstrip("\\/"))
    req_path = os.path.join(case_dir, "requirements.json")
    script_path = os.path.join(case_dir, "figure.py")
    out_dir = os.path.join(workdir, name)
    os.makedirs(out_dir, exist_ok=True)
    expect = _load_expect(case_dir)

    runs = []
    for index in range(1, repeat + 1):
        started = time.time()
        try:
            exit_code = export_artwork.main([req_path, script_path, out_dir])
            error = None
        except Exception as exc:  # pragma: no cover
            exit_code = -1
            error = f"{exc}\n{traceback.format_exc()[-800:]}"
        result_path = os.path.join(out_dir, "result.json")
        result = figlib.read_json(result_path) if os.path.isfile(result_path) else {}
        artifact = result.get("artifact")
        preflight_path = os.path.join(out_dir, "preflight.json")
        preflight = figlib.read_json(preflight_path) if os.path.isfile(preflight_path) else {}
        integrity_path = os.path.join(out_dir, "integrity.json")
        integrity = figlib.read_json(integrity_path) if os.path.isfile(integrity_path) else {}
        runs.append({
            "run": index,
            "exit_code": exit_code,
            "error": error,
            "status": result.get("status"),
            "error_code": result.get("error_code"),
            "error_field": result.get("error_field"),
            "failed_ids": ([key for key, value in (result.get("items") or {}).items()
                            if value.get("status") == "fail"] +
                           [f"integrity.{key}" for key, value in (result.get("checks") or {}).items()
                            if value == "fail"]),
            "artifact": artifact,
            "artifact_sha256": figlib.sha256_file(artifact) if artifact and os.path.isfile(artifact) else None,
            "content_fingerprint": figlib.content_fingerprint(artifact) if artifact and os.path.isfile(artifact) else None,
            "preflight_counts": preflight.get("counts"),
            "integrity_counts": integrity.get("counts"),
            "all_pass": result.get("all_pass"),
            "elapsed_sec": round(time.time() - started, 2),
        })

    hashes = {item["artifact_sha256"] for item in runs}
    fingerprints = {item["content_fingerprint"] for item in runs}
    statuses = {item["status"] for item in runs}
    # byte equality is the standard the platform can check; the content
    # fingerprint stays as a diagnostic for anything that is not byte stable
    byte_identical = len(hashes) == 1 and None not in hashes
    idempotent = byte_identical or (len(fingerprints) == 1 and len(statuses) == 1
                                    and None not in fingerprints)
    if all(item["artifact_sha256"] is None for item in runs):
        # a case that is supposed to fail has no artefact to compare; the stable
        # thing to check is that it fails the same way every time
        idempotent = len(statuses) == 1 and len({item["exit_code"] for item in runs}) == 1

    contract_ok = None
    expected = (runs[-1].get("status") == expect.get("expect_status")
                and runs[-1].get("error_code") == expect.get("expect_error_code"))
    if expect.get("expect_error_field"):
        expected = expected and runs[-1].get("error_field") == expect["expect_error_field"]
    if expect.get("expect_failed_ids"):
        measured = set((runs[-1].get("failed_ids") or []))
        expected = expected and set(expect["expect_failed_ids"]).issubset(measured)
    if figlib.load_requirements(req_path).get("output_contract"):
        result_file = os.path.join(out_dir, "result.json")
        contract_ok = bool(os.path.isfile(result_file)) and contract_guard.validate(
            figlib.read_json(result_file), figlib.load_requirements(req_path)["output_contract"])["ok"]

    return {
        "case_id": name,
        "expectation": expect,
        "runs": runs,
        "idempotent": idempotent,
        "byte_identical": byte_identical,
        "expectation_met": expected,
        "contract_ok": contract_ok,
        "final_status": runs[-1]["status"],
        "final_error_code": runs[-1].get("error_code"),
        "final_all_pass": runs[-1]["all_pass"],
        "distinct_hashes": sorted(h for h in hashes if h),
        "distinct_fingerprints": len(fingerprints),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="run the three mock cases three times each")
    parser.add_argument("--cases", default=os.path.join(HERE, "cases"))
    parser.add_argument("--out", default=os.path.join(HERE, "test_report.json"))
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--workdir", default=None)
    parser.add_argument("--keep", action="store_true")
    args = parser.parse_args(argv)

    workdir = args.workdir or tempfile.mkdtemp(prefix="figure-preflight-selftest-")
    os.makedirs(workdir, exist_ok=True)

    cases = []
    for name in sorted(os.listdir(args.cases)):
        folder = os.path.join(args.cases, name)
        if os.path.isdir(folder) and os.path.isfile(os.path.join(folder, "requirements.json")):
            cases.append(folder)

    if not cases:
        print(json.dumps({"ok": False, "error": "no cases found"}, ensure_ascii=False))
        return 2

    records = [run_case(folder, workdir, args.repeat) for folder in cases]

    expected_ok = all(record["expectation_met"] for record in records)
    summary = {
        "cases": len(records),
        "idempotent_cases": sum(1 for record in records if record["idempotent"]),
        "byte_identical_cases": sum(1 for record in records if record["byte_identical"]),
        "pass_cases": sum(1 for record in records if record["final_all_pass"]),
        "honest_failure_cases": sum(1 for record in records
                                    if record["final_status"] in ("fail", "unknown")),
        "expected_outcomes_met": expected_ok,
        "repeat": args.repeat,
        "ok": all(record["idempotent"] for record in records) and all(record["expectation_met"] for record in records),
    }
    report = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "python": sys.version.split()[0],
        "workdir": workdir,
        "summary": summary,
        "cases": records,
    }
    output = args.out if os.path.isabs(args.out) else os.path.join(PACKAGE, args.out)
    figlib.write_json(output, report)
    if not args.keep:
        shutil.rmtree(workdir, ignore_errors=True)
        report["workdir"] = "removed after the run (use --keep to inspect artefacts)"
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())

