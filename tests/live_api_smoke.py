"""Run the repository workflow over loopback HTTP with a real Uvicorn socket."""

import argparse
import json
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from threading import Thread
import time

import httpx
import uvicorn

from app.api.main import create_app
from app.api.settings import Settings


def request(client, method, path, expected=200, **kwargs):
    response = client.request(method, path, **kwargs)
    if response.status_code != expected:
        raise RuntimeError(f"{method} {path}: expected {expected}, got {response.status_code} {response.text}")
    return response.json() if response.content else None


def workflow(client, source, question):
    deadline = time.monotonic() + 12
    while True:
        try:
            request(client, "GET", "/ready")
            break
        except httpx.ConnectError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.05)
    base = "/api/v1"
    request(client, "GET", "/health")
    openapi = request(client, "GET", "/openapi.json")
    assert f"{base}/repositories/{{repo_id}}/query" in openapi["paths"]
    repo = request(client, "POST", f"{base}/repositories", 201, json={"name": "Flask smoke", "source": source})
    path = f"{base}/repositories/{repo['id']}"
    job = request(client, "POST", f"{path}/jobs", 202)
    statuses = [(job["status"], job["progress"])]
    deadline = time.monotonic() + 185
    while job["status"] in {"queued", "running", "cancelling"}:
        if time.monotonic() >= deadline:
            raise RuntimeError("Index job did not reach a terminal status.")
        job = request(client, "GET", f"{base}/jobs/{job['id']}")
        status = (job["status"], job["progress"])
        if status != statuses[-1]:
            statuses.append(status)
        if job["status"] in {"queued", "running", "cancelling"}:
            time.sleep(0.1)
    if job["status"] != "succeeded":
        raise RuntimeError(f"Indexing failed: {job}")
    repository = request(client, "GET", path)
    answer = request(client, "POST", f"{path}/query", json={"question": question})
    assert answer["index_job_id"] == job["id"] and answer["answer"] and answer["citations"]
    citation = answer["citations"][0]
    if answer["primary_citation_document_id"] is not None:
        assert citation["document_id"] == answer["primary_citation_document_id"]
        assert f"{citation['file']}:{citation['line']}" in answer["answer"]
    cited_source = request(
        client, "GET", f"{path}/symbols/{citation['document_id']}/source",
        params={"index_job_id": job["id"]},
    )
    assert cited_source == citation
    graph = request(client, "GET", f"{path}/graph", params={"symbol_id": citation["symbol_id"]})
    assert graph["nodes"] and graph["index_job_id"] == job["id"]
    symbols = request(client, "GET", f"{path}/symbols", params={"q": citation["qualified_name"]})
    assert any(item["symbol_id"] == citation["symbol_id"] for item in symbols["items"])
    request(client, "DELETE", path, 204)
    request(client, "GET", path, 404)
    print(json.dumps({
        "source_kind": source["kind"],
        "progress": statuses,
        "documents": repository["document_count"],
        "graph_edges": repository["edge_count"],
        "citation": f"{citation['file']}:{citation['line']}-{citation['end_line']}",
        "neighbor_edges": graph["total_edges"],
        "deleted": True,
    }))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local-root", type=Path, default=Path("data/repositories"))
    parser.add_argument("--local-path", default="flask/src/flask")
    parser.add_argument("--github")
    parser.add_argument("--subdirectory")
    parser.add_argument("--question", default="How does Flask dispatch an incoming HTTP request?")
    args = parser.parse_args()
    source = (
        {"kind": "github", "url": args.github, "subdirectory": args.subdirectory}
        if args.github else {"kind": "local", "path": args.local_path}
    )
    with TemporaryDirectory() as workspace, socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        address, port = listener.getsockname()
        app = create_app(Settings(data_dir=Path(workspace), local_root=args.local_root, log_level="WARNING"))
        server = uvicorn.Server(uvicorn.Config(app, host=address, port=port, log_level="warning", lifespan="on"))
        thread = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        try:
            with httpx.Client(base_url=f"http://{address}:{port}", timeout=5, trust_env=False) as client:
                workflow(client, source, args.question)
        finally:
            server.should_exit = True
            thread.join(15)
            if thread.is_alive():
                raise RuntimeError("Uvicorn did not shut down.")
        assert not any((Path(workspace) / "work").iterdir()), "Indexing workspace was retained."
        assert not any((Path(workspace) / "indexes").iterdir()), "Deleted index was retained."


if __name__ == "__main__":
    main()
