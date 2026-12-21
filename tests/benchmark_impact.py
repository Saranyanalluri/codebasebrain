"""Measure impact analysis against caller sets reviewed in source before execution."""

import argparse
import ast
import json
import os
from pathlib import Path
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

from app.api.ingestion import git_changed_paths
from app.impact_analysis import ImpactIndex
from app.index_repository import update_index
from tests.benchmark_incremental import peak_rss_mib, stage_source


# Each expected dependency is a (file, qualified definition) from a direct call
# site in the named revision. Flask also includes the caller of full_dispatch_request.
CASES = {
    "flask": ("app.py", "Flask.dispatch_request", 2, {
        ("app.py", "Flask.full_dispatch_request"), ("app.py", "Flask.wsgi_app"),
    }),
    "requests": ("api.py", "request", 1, {
        ("api.py", "get"), ("api.py", "head"), ("api.py", "options"), ("api.py", "post"),
        ("api.py", "put"), ("api.py", "patch"), ("api.py", "delete"),
    }),
    "gnm": ("gnm/shape/gnm_landmarks.py", "load_landmarks", 1, {
        ("gnm/shape/gnm_landmarks_test.py", "GNMLandmarksTest.test_load_landmarks_successful"),
        ("gnm/prediction/fitter/correspondences.py", "LandmarkCorrespondences.from_gnm"),
        ("gnm/prediction/fitter/correspondences_test.py", "LandmarkCorrespondencesTest.test_from_gnm_head_sparse_68"),
        ("gnm/shape/gnm_xnp.py", "GNM.vertices_and_landmarks"),
    }),
}

EXPANDED = {
    "flask": [("app.py", "Flask.preprocess_request", 2, {
        ("app.py", "Flask.full_dispatch_request"), ("app.py", "Flask.wsgi_app"),
    }), ("app.py", "Flask.full_dispatch_request", 2, {
        ("app.py", "Flask.wsgi_app"), ("app.py", "Flask.__call__"),
    })],
    "requests": [("sessions.py", "Session.request", 1, {
        ("sessions.py", f"Session.{verb}") for verb in ("get", "head", "options", "post", "put", "patch", "delete")
    } | {("api.py", "request")}), ("sessions.py", "Session.prepare_request", 1, {("sessions.py", "Session.request")})],
    "jinja": [("loaders.py", "split_template_path", 1, {
        ("loaders.py", "FileSystemLoader.get_source"), ("loaders.py", "PackageLoader.get_source"),
    })],
    "fastapi": [("routing.py", "get_request_handler", 1, {("routing.py", "APIRoute.get_route_handler")})],
    "gnm": [("gnm/prediction/predictors/trackers/tracker.py", "sort_track_tubes", 1, {
        ("gnm/prediction/predictors/trackers/tracker_test.py", "TrackerTest.test_sort_track_tubes"),
        ("gnm/prediction/predictors/trackers/tracker_test.py", "TrackerTest.test_sort_track_tubes_unsupported_order_raises"),
        ("gnm/prediction/predictors/trackers/confidence_tracker.py", "ConfidenceTracker.track_in_video"),
        ("gnm/prediction/predictors/trackers/landmark_tracker.py", "LandmarkTracker.track_in_video"),
    })],
}


def scenario_cases(scenario, expanded):
    return ([CASES[scenario]] if scenario in CASES else []) + (EXPANDED.get(scenario, []) if expanded else [])


def measure(index_dir, scenario, case):
    file, name, depth, expected = case
    start = time.perf_counter()
    index = ImpactIndex(index_dir)
    changes = index.changes(0, 100)
    target = next(row for row in changes["items"] if row["after"] and
                  (row["after"]["file"], row["after"]["qualified_name"]) == (file, name))
    if target["kind"] != "modified" or target["evidence"] != "git_diff":
        raise AssertionError("Controlled change was not detected")
    options = {"change_id": target["id"], "depth": depth, "relation": "callers", "limit": 100}
    result = index.analyze(**options)
    cold_ms = (time.perf_counter() - start) * 1000
    samples = []
    for _ in range(25):
        start = time.perf_counter()
        index.analyze(**options)
        samples.append((time.perf_counter() - start) * 1000)
    predicted = {(entry["symbol"]["file"], entry["symbol"]["qualified_name"]) for entry in result["affected"]}
    tp = len(expected & predicted)
    precision = tp / len(predicted) if predicted else 0.0
    recall = tp / len(expected)
    print(json.dumps({"case": scenario, "target": name, "changed_symbols": changes["total"], "true_positives": tp,
                      "expected": len(expected), "reported": len(predicted), "precision": precision, "recall": recall,
                      "missing": sorted(expected - predicted), "unexpected": sorted(predicted - expected),
                      "cold_ms": round(cold_ms, 2), "warm_median_ms": round(median(samples), 3),
                      "warm_p95_ms": round(sorted(samples)[23], 3),
                      "peak_rss_mib": round(peak_rss_mib(), 1)}), flush=True)


def edit_symbol(path, name):
    text = path.read_text(encoding="utf-8")
    definition = ast.parse(text)
    for part in name.split("."):
        definition = next(node for node in definition.body if getattr(node, "name", None) == part)
    first = definition.body[1] if ast.get_docstring(definition) is not None else definition.body[0]
    lines = text.splitlines(keepends=True)
    lines.insert(first.lineno - 1, " " * first.col_offset + "pass  # controlled source edit\n")
    path.write_text("".join(lines), encoding="utf-8")


def scenario_run(original, workspace, scenario, expanded):
    source = workspace / original.name
    stage_source(original, source)
    env = {name: value for name, value in os.environ.items() if not name.upper().startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)

    def git(*args):
        return subprocess.check_output(["git", "-c", "user.name=Benchmark", "-c", "user.email=test@example.invalid",
                                        "-c", "core.autocrlf=false", "-C", str(source), *args], env=env)

    git("init", "--initial-branch=main", "--template=")
    git("add", ".")
    git("commit", "-m", "Baseline source fixture")
    baseline, edited = workspace / "baseline", workspace / "edited"
    update_index(source, baseline, revision=git("rev-parse", "HEAD").decode().strip())
    selected = scenario_cases(scenario, expanded)
    for file, name, _, _ in selected:
        edit_symbol(source / file, name)
    paths = {path.relative_to(source).as_posix() for path in source.rglob("*.py")}
    metadata = git_changed_paths(git("diff", "--name-status", "-z", "HEAD"), (), paths, paths)
    update_index(source, edited, previous=baseline, git_renames=metadata["renames"],
                 git_paths=metadata["changed_paths"], git_diff_available=True)
    for index in range(len(selected)):
        command = [sys.executable, "-m", "tests.benchmark_impact", "--measure", scenario, str(edited), str(index)]
        if expanded:
            command.append("--expanded")
        yield json.loads(subprocess.check_output(command, text=True))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in CASES.keys() | EXPANDED.keys():
        parser.add_argument("--" + name, type=Path)
    parser.add_argument("--measure", nargs=3)
    parser.add_argument("--expanded", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.measure:
        scenario, directory, index = args.measure
        measure(Path(directory), scenario, scenario_cases(scenario, args.expanded)[int(index)])
        return
    rows = []
    order = tuple(dict.fromkeys((*CASES, *EXPANDED))) if args.expanded else CASES
    for scenario in order:
        original = getattr(args, scenario)
        if original:
            with TemporaryDirectory(prefix="codebasebrain-impact-") as temporary:
                for row in scenario_run(original.resolve(), Path(temporary), scenario, args.expanded):
                    print(json.dumps(row), flush=True)
                    rows.append(row)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
