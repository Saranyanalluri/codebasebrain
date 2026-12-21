"""Measure deterministic answer support on reviewed questions and source snapshots."""

import argparse
import json
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

from app.api.engine import EngineIndex
from app.api.schemas import QueryRequest
from app.index_repository import update_index
from tests.benchmark_incremental import stage_source


FLASK = "Does flask.app.Flask.full_dispatch_request call flask.app.Flask.dispatch_request"
REQUESTS = "What does requests.api.get return"
JINJA = "How does Jinja load a named template from an environment"
GNM = ("Does gnm.prediction.fitter.correspondences.LandmarkCorrespondences.from_gnm call "
       "gnm.shape.gnm_landmarks.load_landmarks")
OUTSIDE = "What will tomorrow's weather be in Mumbai"
# Manually reviewed expected text and file ranges are scoped to these definitions.
CASES = {
    "flask": (FLASK, "app.py", "Flask.full_dispatch_request", {
        "The static graph records flask.app.Flask.full_dispatch_request calls flask.app.Flask.dispatch_request.",
    }, ("Explain flask.app.Flask.recover_a_missing_database", "Explain dispatch_request",
        "Does flask.app.Flask.dispatch_request call flask.app.Flask.full_dispatch_request")),
    "requests": (REQUESTS, "api.py", "get", {
        "RETURN request('get', url, params=params, **kwargs)",
    }, ("Explain requests.api.get_a_currency_rate", "Explain request",
        "Does requests.api.request call requests.api.get")),
    "jinja": (JINJA, "environment.py", "Environment.get_template", {
        "IF isinstance(name, Template)", "RETURN name", "IF parent is not None",
        "name = self.join_path(name, parent)", "RETURN self._load_template(name, globals)",
    }, ("Explain jinja2.environment.Environment.generate_preview_image", "Explain __init__",
        "Does jinja2.environment.Environment.get_template always return an HTML string")),
    "gnm": (GNM, "gnm/prediction/fitter/correspondences.py", "LandmarkCorrespondences.from_gnm", {
        "The static graph records gnm.prediction.fitter.correspondences.LandmarkCorrespondences.from_gnm "
        "calls gnm.shape.gnm_landmarks.load_landmarks.",
    }, ("Explain gnm.shape.gnm_landmarks.load_live_gps", "Explain __init__",
        "Does gnm.shape.gnm_landmarks.load_landmarks call "
        "gnm.prediction.fitter.correspondences.LandmarkCorrespondences.from_gnm")),
}


def citation_matches(documents, citation):
    document = documents.get(citation["document_id"])
    if document is None or any(citation[key] != document.get(key) for key in ("file", "symbol_id", "qualified_name")):
        return False
    lines = document["text"].splitlines()
    start, stop = citation["line"] - document["line"], citation["end_line"] - document["line"]
    if not 0 <= start <= stop < len(lines):
        return False
    excerpt = "\n".join(lines[start:stop + 1])
    return excerpt.startswith(citation["excerpt"]) if citation["truncated"] else excerpt == citation["excerpt"]


def evaluate(directory, scenario):
    engine = EngineIndex(directory)
    question, file, symbol, facts, negative = CASES[scenario]
    case_rows = [("answerable", question, "answered"), ("unanswerable", negative[0], "abstained"),
                 ("ambiguous", negative[1], "abstained"), ("misleading", negative[2], "abstained"),
                 ("out_of_scope", OUTSIDE, "abstained"), ("partial", f"{question}? {negative[2]}", "partial")]
    rows = []
    timings = []
    for category, prompt, expected in case_rows:
        request = QueryRequest(question=prompt + "?")
        for _ in range(3):
            start = perf_counter()
            payload = engine.query(request)
            timings.append((perf_counter() - start) * 1000)
        supported = 0
        invalid_citations = 0
        citations = list(payload["citations"])
        for claim in payload["claims"]:
            citations.extend(claim["citations"])
            if claim["question"] == question and claim["text"] in facts and claim["citations"] and all(
                cite["file"] == file and cite["qualified_name"] == symbol for cite in claim["citations"]
            ):
                supported += 1
        invalid_citations = sum(not citation_matches(engine.documents, cite) for cite in citations)
        false_acceptance = any(claim["question"] != question for claim in payload["claims"])
        covered = {claim["text"] for claim in payload["claims"] if claim["question"] == question} >= facts
        row = {"case": category, "expected": expected, "observed": payload["evidence_status"],
               "supported": supported, "claims": len(payload["claims"]), "citations": len(citations),
               "invalid_citations": invalid_citations, "false_acceptance": false_acceptance, "covered": covered}
        if row["expected"] != row["observed"] or row["supported"] != row["claims"] or (
            category in {"answerable", "partial"} and not covered
        ):
            row["actual_claim_text"] = [claim["text"] for claim in payload["claims"]]
            row["unsupported"] = payload["unsupported"]
        rows.append(row)
    return rows, timings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in CASES:
        parser.add_argument("--" + name, type=Path)
    args = parser.parse_args()
    all_rows, all_times = [], []
    for scenario in CASES:
        original = getattr(args, scenario)
        if not original:
            continue
        with TemporaryDirectory(prefix="codebasebrain-evidence-") as temporary:
            directory = Path(temporary)
            source = directory / original.resolve().name
            stage_source(original, source)
            index = directory / "index"
            update_index(source, index)
            rows, times = evaluate(index, scenario)
            print(json.dumps({"repository": scenario, "cases": rows, "median_ms": round(median(times), 2)}), flush=True)
            all_rows.extend(rows)
            all_times.extend(times)
    if all_rows:
        print(json.dumps({
            "questions": len(all_rows), "supported_claims": sum(row["supported"] for row in all_rows),
            "emitted_claims": sum(row["claims"] for row in all_rows),
            "valid_citations": sum(row["citations"] - row["invalid_citations"] for row in all_rows),
            "emitted_citations": sum(row["citations"] for row in all_rows),
            "false_acceptances": sum(row["false_acceptance"] for row in all_rows),
            "questions_with_unsupported_parts": sum(row["expected"] != "answered" for row in all_rows),
            "correct_abstentions": sum(row["expected"] == row["observed"] == "abstained" for row in all_rows),
            "expected_abstentions": sum(row["expected"] == "abstained" for row in all_rows),
            "correct_status": sum(row["expected"] == row["observed"] for row in all_rows),
            "covered_answerable_parts": sum(row["covered"] and row["expected"] != "abstained" for row in all_rows),
            "expected_answerable_parts": sum(row["expected"] != "abstained" for row in all_rows),
            "median_ms": round(median(all_times), 2), "p95_ms": round(sorted(all_times)[(95 * len(all_times) - 1)//100], 2),
        }), flush=True)


if __name__ == "__main__":
    main()
