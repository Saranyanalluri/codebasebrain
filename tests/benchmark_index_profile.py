"""Profile and compare the same edited snapshots in fresh indexing workers."""

import argparse
import cProfile
import hashlib
import json
import os
from pathlib import Path
import pstats
import shutil
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

from app.index_repository import update_index
from tests.benchmark_incremental import SCENARIOS, peak_rss_mib, stage_source


ARTIFACTS = ("symbols.json", "resolved_calls.json", "resolved_imports.json", "code_graph.json",
             "code_documents.json", "impact_facts.json", "index_manifest.json")
SCOPES = {"parse_source", "parse_module", "load_baseline", "change_records", "file_facts", "build_documents",
          "affected_files", "read_bytes", "read_text", "write", "write_artifact", "<built-in method _hashlib.openssl_sha256>"}


def worker(source, output, previous, profile, embeddings):
    args = {"previous": previous, "embeddings": embeddings}
    if profile:
        profiler = cProfile.Profile()
        documents, edges, stats = profiler.runcall(update_index, source, output, **args)
        profile_stats = pstats.Stats(profiler).stats
        stats["profile"] = [
            {"function": f"{Path(filename).name}:{function}", "calls": count, "self_s": round(own, 4),
             "cumulative_s": round(total, 4)}
            for (filename, _, function), (_, count, own, total, _) in sorted(profile_stats.items())
            if function in SCOPES or (Path(filename).name in {"module_graph.py", "encoder.py", "__init__.py"}
               and function in {"build", "dump", "dumps", "_iterencode", "_iterencode_dict", "_iterencode_list"})
        ]
    else:
        documents, edges, stats = update_index(source, output, **args)
    print(json.dumps({**stats, "documents": documents, "edges": edges, "peak_rss_mib": round(peak_rss_mib(), 2)}))


def measure(engine, source, output, previous=None, *, profile=False, embeddings=False):
    command = [sys.executable, "-P", str(Path(__file__).resolve()), "--worker", str(source), str(output)]
    if previous:
        command.extend(("--previous", str(previous)))
    if profile:
        command.append("--profile")
    if embeddings:
        command.append("--embeddings")
    env = {**os.environ, "PYTHONPATH": str(engine), "PYTHONHASHSEED": "0", "HF_HUB_OFFLINE": "1",
           "OMP_NUM_THREADS": "4", "MKL_NUM_THREADS": "4", "TOKENIZERS_PARALLELISM": "false"}
    start = time.perf_counter()
    stdout = subprocess.check_output(command, text=True, cwd=engine, env=env)
    return {**json.loads(stdout), "wall_seconds": round(time.perf_counter() - start, 4)}


def hashes(path):
    return {file: hashlib.sha256((path / file).read_bytes()).hexdigest() for file in ARTIFACTS}


def run(source, engine, baseline_engine, scope, repeats, profile, embeddings, source_files):
    from tests.benchmark_incremental import apply_edits, seed_edits

    results = {}
    engine_paths = {"current": engine}
    if baseline_engine:
        engine_paths["v1.3.0"] = baseline_engine
    vector_difference = None
    with TemporaryDirectory(prefix="codebasebrain-index-profile-") as temporary:
        root = Path(temporary)
        original = root / source.name
        prior = root / "prior"
        if source_files:
            for filename in source_files:
                target = original / filename
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source / filename, target)
        else:
            stage_source(source, original)
        seed_edits(original)
        initial = measure(baseline_engine or engine, original, prior, embeddings=embeddings)
        apply_edits(original, SCENARIOS[scope][0])
        expected = None
        expected_vectors = None
        for mode in ("full", "incremental"):
            for version, path in engine_paths.items():
                results[version, mode] = []
        for round_index in range(repeats):
            ordering = list(results)
            if round_index % 2:
                ordering.reverse()
            for version, mode in ordering:
                output = root / f"{version}-{mode}-{round_index}"
                row = measure(engine_paths[version], original, output, prior if mode == "incremental" else None,
                              embeddings=embeddings)
                fingerprints = hashes(output)
                if expected is None:
                    expected = fingerprints
                if expected != fingerprints:
                    raise AssertionError((version, mode, [key for key in expected if expected[key] != fingerprints[key]]))
                if embeddings:
                    import numpy as np

                    with np.load(output / "code_documents.embeddings.npz", allow_pickle=False) as cache:
                        vectors = cache["embeddings"]
                    if expected_vectors is None:
                        expected_vectors = vectors
                    np.testing.assert_allclose(vectors, expected_vectors, atol=2e-6, rtol=1e-5)
                    difference = float(np.max(np.abs(vectors - expected_vectors)))
                    vector_difference = max(vector_difference or 0.0, difference)
                results[version, mode].append(row)
                print(f"{scope} {version} {mode} {round_index + 1}: {row['wall_seconds']} s", file=sys.stderr, flush=True)
        profiles = {}
        if profile:
            for (version, mode) in results:
                output = root / f"profile-{version}-{mode}"
                profiles[version + "/" + mode] = measure(
                    engine_paths[version], original, output, prior if mode == "incremental" else None,
                    profile=True, embeddings=embeddings,
                )["profile"]
    return {"scope": scope, "source_files": source_files, "embeddings": embeddings, "prior": initial,
            "equivalent_artifacts": expected, "max_embedding_difference": vector_difference,
            "results": {version + "/" + mode: {"runs": rows, "median_wall_seconds": median(row["wall_seconds"] for row in rows),
                          "median_peak_rss_mib": median(row["peak_rss_mib"] for row in rows)}
                        for (version, mode), rows in results.items()}, "profiles": profiles}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", nargs=2, type=Path)
    parser.add_argument("--previous", type=Path)
    parser.add_argument("--flask", type=Path)
    parser.add_argument("--gnm", type=Path)
    parser.add_argument("--baseline-engine", type=Path)
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--profile", action="store_true")
    parser.add_argument("--embeddings", action="store_true")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--source-files", nargs="+", default=(), help="Limit the copied source files for a benchmark.")
    args = parser.parse_args()
    if args.worker:
        worker(*args.worker, args.previous, args.profile, args.embeddings)
        return
    if args.repeat < 1:
        parser.error("--repeat must be positive")
    if any(Path(name).is_absolute() or ".." in Path(name).parts for name in args.source_files):
        parser.error("--source-files requires paths within the source directory")
    engine = Path(__file__).resolve().parents[1]
    baseline = args.baseline_engine.resolve() if args.baseline_engine else None
    data = [run(path.resolve(), engine, baseline, name, args.repeat, args.profile, args.embeddings, args.source_files)
            for name in SCENARIOS if (path := getattr(args, name))]
    report = json.dumps(data, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(report, encoding="utf-8")
    else:
        print(report)


if __name__ == "__main__":
    main()
