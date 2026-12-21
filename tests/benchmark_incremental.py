"""Compare full and incremental indexes in fresh worker processes."""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

from app.impact_facts import CHANGES_FILE, FACTS_FILE
from app.index_repository import MANIFEST, update_index


SCENARIOS = {
    "flask": ("helpers.py", ("Flask.full_dispatch_request", "Flask.make_response")),
    "gnm": ("gnm/shape/gnm_landmarks.py", ("TrackTube.from_npz", "load_landmarks")),
}


def peak_rss_mib():
    if sys.platform != "win32":
        import resource
        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (2**20 if sys.platform == "darwin" else 1024)
    import ctypes
    from ctypes import wintypes

    class Counters(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("faults", wintypes.DWORD)] + [
            (name, ctypes.c_size_t) for name in ("peak", "working_set", "peak_paged", "paged",
                                                "peak_nonpaged", "nonpaged", "pagefile", "peak_pagefile")
        ]

    counters = Counters()
    counters.size = ctypes.sizeof(counters)
    current_process = ctypes.windll.kernel32.GetCurrentProcess
    current_process.restype = wintypes.HANDLE
    info = ctypes.windll.psapi.GetProcessMemoryInfo
    info.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
    if not info(current_process(), ctypes.byref(counters), counters.size):
        raise OSError("GetProcessMemoryInfo failed")
    return counters.peak / 2**20


def worker(source, output, previous, embeddings):
    started = time.perf_counter()
    documents, edges, stats = update_index(source, output, previous=previous, embeddings=embeddings)
    print(json.dumps({**stats, "documents": documents, "edges": edges,
                      "worker_seconds": round(time.perf_counter() - started, 3),
                      "peak_rss_mib": round(peak_rss_mib(), 1)}), flush=True)


def measure(source, output, previous, embeddings):
    command = [sys.executable, "-m", "tests.benchmark_incremental", "--worker", str(source), str(output)]
    if previous:
        command.extend(("--previous", str(previous)))
    if embeddings:
        command.append("--embeddings")
    started = time.perf_counter()
    process = subprocess.run(command, stdout=subprocess.PIPE, text=True, check=True, env={
        **os.environ, "HF_HUB_OFFLINE": "1", "OMP_NUM_THREADS": "4", "MKL_NUM_THREADS": "4",
        "TOKENIZERS_PARALLELISM": "false", "TRANSFORMERS_NO_ADVISORY_WARNINGS": "1",
    })
    return {**json.loads(process.stdout), "wall_seconds": round(time.perf_counter() - started, 3)}


def stage_source(source, target):
    for path in sorted(source.rglob("*.py")):
        relative = path.relative_to(source)
        if any(part.startswith(".") or part in {"__pycache__", "venv", "node_modules"} for part in relative.parts):
            continue
        if path.is_symlink() or not path.is_file():
            continue
        destination = target / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, destination)


def retrieval(index, expected):
    from app.hybrid_retriever import HybridRetriever

    retriever = HybridRetriever(use_semantic=False, index_dir=index)
    results = []
    for name in expected:
        found = retriever.search(f"Explain {name}", top_k=5)
        results.append([retriever.document_by_id[item["document_id"]]["qualified_name"] for item in found])
    return results


def seed_edits(source):
    (source / "phase7_old.py").write_text("def indexed_rename_fixture():\n    return 7\n", encoding="utf-8")
    (source / "phase7_deleted.py").write_text("def deleted_fixture():\n    return 1\n", encoding="utf-8")


def apply_edits(source, edited):
    (source / "phase7_old.py").rename(source / "phase7_renamed.py")
    (source / "phase7_deleted.py").unlink()
    with (source / edited).open("ab") as output:
        output.write(b"\n\ndef incremental_probe():\n    return 'controlled change'\n")
    module = (".".join(Path(edited).with_suffix("").parts))
    if (source / "__init__.py").exists():
        module = f"{source.name}.{module}"
    (source / "phase7_added.py").write_text(
        f"from {module} import incremental_probe\n\ndef call_incremental_probe():\n    return incremental_probe()\n",
        encoding="utf-8",
    )


def compare(scenario, original, workspace, embeddings):
    source = workspace / original.name
    stage_source(original, source)
    edited, symbols = SCENARIOS[scenario]
    baseline, incremental, full = [workspace / name for name in ("baseline", "incremental", "full")]
    seed_edits(source)
    initial_stats = measure(source, baseline, None, embeddings)
    print(f"{scenario} baseline: {json.dumps(initial_stats)}", flush=True)
    apply_edits(source, edited)
    incremental_stats = measure(source, incremental, baseline, embeddings)
    print(f"{scenario} incremental: {json.dumps(incremental_stats)}", flush=True)
    full_stats = measure(source, full, None, embeddings)
    print(f"{scenario} clean full: {json.dumps(full_stats)}", flush=True)
    for path in sorted(full.glob("*.json")):
        if path.name not in {MANIFEST, CHANGES_FILE, FACTS_FILE} and path.read_bytes() != (incremental / path.name).read_bytes():
            raise AssertionError(f"Artifacts differ for {scenario}: {path.name}")
    expected = (*symbols, "call_incremental_probe", "indexed_rename_fixture")
    rankings = retrieval(incremental, expected)
    if rankings != retrieval(full, expected):
        raise AssertionError(f"Retrieval results differ for {scenario}")
    hits = sum(name in found for name, found in zip(expected, rankings, strict=True))
    result = {"matching_json_artifacts": 5, "matching_rankings": len(expected),
              "recall_at_5": f"{hits}/{len(expected)}"}
    if embeddings:
        import numpy as np
        with np.load(incremental / "code_documents.embeddings.npz") as a, np.load(full / "code_documents.embeddings.npz") as b:
            np.testing.assert_allclose(a["embeddings"], b["embeddings"], atol=2e-6, rtol=1e-5)
            result["max_absolute_embedding_difference"] = float(np.max(np.abs(a["embeddings"] - b["embeddings"])))
    print(f"{scenario} parity: {json.dumps(result)}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--flask", type=Path)
    parser.add_argument("--gnm", type=Path)
    parser.add_argument("--worker", nargs=2, type=Path)
    parser.add_argument("--previous", type=Path)
    parser.add_argument("--embeddings", action="store_true")
    args = parser.parse_args()
    if args.worker:
        worker(*args.worker, args.previous, args.embeddings)
        return
    for scenario in SCENARIOS:
        original = getattr(args, scenario)
        if original:
            with TemporaryDirectory(prefix="codebasebrain-phase7-") as temp:
                compare(scenario, original.resolve(), Path(temp), args.embeddings)


if __name__ == "__main__":
    main()
