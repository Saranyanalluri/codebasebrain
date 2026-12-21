"""Create bounded Python snapshots without executing imported repositories."""

from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import re
import shutil
import signal
import stat
import subprocess
import tarfile
from threading import Event
import time

from app.api.errors import ApiProblem, JobCancelled
from app.api.schemas import GitHubSource, LocalSource, safe_parts
from app.api.settings import Settings


SKIP_DIRECTORIES = {"__pycache__", "venv", "node_modules"}


@dataclass
class PythonDiagnostics:
    discovered: int = 0
    accepted: int = 0
    excluded: Counter[str] = field(default_factory=Counter)
    failed: Counter[str] = field(default_factory=Counter)
    examples: list[tuple[str, str, str]] = field(default_factory=list)

    def reject(self, outcome, reason, path):
        (self.excluded if outcome == "excluded" else self.failed)[reason] += 1
        # Reserve space for failures even when every earlier entry was excluded.
        if outcome == "failed" or len(self.examples) < 12:
            self.examples.append((outcome, path[:300], reason))

    def report(self):
        return {
            "discovered": self.discovered,
            "accepted": self.accepted,
            "excluded": sum(self.excluded.values()),
            "failed": sum(self.failed.values()),
            "exclusion_reasons": dict(self.excluded),
            "failure_reasons": dict(self.failed),
            "examples": self.examples,
        }


@dataclass(frozen=True)
class JobBudget:
    settings: Settings
    workspace: Path
    cancelled: Event
    deadline: float
    python: PythonDiagnostics = field(default_factory=PythonDiagnostics)
    previous_index: Path | None = None
    full_rebuild: bool = False

    def check(self):
        if self.cancelled.is_set():
            raise JobCancelled()
        if time.monotonic() >= self.deadline:
            raise ApiProblem(409, "job_timeout", "Indexing exceeded its time limit.")

    def check_disk(self):
        total = 0
        for root, _, files in os.walk(self.workspace):
            for name in files:
                try:
                    total += (Path(root) / name).lstat().st_size
                except FileNotFoundError:
                    continue
                if total > self.settings.max_job_bytes:
                    raise ApiProblem(413, "job_size_limit", "Indexing exceeded its disk limit.")

    def run(self, command, *, env=None):
        self.check()
        self.check_disk()
        windows = os.name == "nt"
        with subprocess.Popen(
            command, cwd=self.workspace, env=env, stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=not windows,
            creationflags=subprocess.CREATE_NO_WINDOW if windows else 0,
        ) as process:
            try:
                while process.poll() is None:
                    self.check()
                    self.check_disk()
                    self.cancelled.wait(0.1)
            finally:
                if process.poll() is None:
                    if windows:
                        taskkill = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/taskkill.exe"
                        try:
                            subprocess.run(
                                [str(taskkill), "/PID", str(process.pid), "/T", "/F"],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                timeout=5, creationflags=subprocess.CREATE_NO_WINDOW,
                            )
                        except (OSError, subprocess.TimeoutExpired):
                            pass
                        if process.poll() is None:
                            process.kill()
                    else:
                        try:
                            os.killpg(process.pid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
            self.check()
            self.check_disk()
            return process.returncode


def excluded(parts):
    return any(part.startswith(".") or part in SKIP_DIRECTORIES for part in parts)


def is_link(path, info):
    return stat.S_ISLNK(info.st_mode) or path.is_junction()


def git_changed_paths(data, prefix, old_paths, new_paths):
    fields = iter(data.decode("utf-8", errors="surrogateescape").rstrip("\0").split("\0") if data else [])
    scope = "/".join(prefix) + "/" if prefix else ""
    changed, renames = set(), []
    for status in fields:
        first = next(fields, "")
        second = next(fields, "") if status.startswith(("R", "C")) else first
        old = first[len(scope):] if first.startswith(scope) else ""
        new = second[len(scope):] if second.startswith(scope) else ""
        if old in old_paths:
            changed.add(old)
        if new in new_paths:
            changed.add(new)
        if status.startswith("R") and old in old_paths and new in new_paths:
            renames.append((old, new))
    return {"renames": renames, "changed_paths": sorted(changed)}


class Snapshot:
    def __init__(self, root: Path, budget: JobBudget):
        self.root = root
        self.budget = budget
        self.python = budget.python
        self.entry_count = 0
        self.total_bytes = 0

    def see_entry(self):
        self.budget.check()
        self.entry_count += 1
        if self.entry_count > self.budget.settings.max_entries:
            raise ApiProblem(413, "entry_limit", "Repository contains too many entries.")

    @contextmanager
    def copying(self, path):
        try:
            yield
        except ApiProblem as error:
            self.python.reject("failed", error.code, path)
            raise
        except OSError:
            self.python.reject("failed", "source_io_error", path)
            raise

    def add(self, parts, source, size):
        settings = self.budget.settings
        if self.python.accepted >= settings.max_files:
            raise ApiProblem(413, "file_count_limit", "Repository contains too many Python files.")
        if size > settings.max_file_bytes:
            raise ApiProblem(413, "file_size_limit", "A Python file exceeds the configured size limit.")
        if self.total_bytes + size > settings.max_source_bytes:
            raise ApiProblem(413, "source_size_limit", "The Python snapshot exceeds the configured size limit.")
        target = self.root.joinpath(*parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            with target.open("xb") as output:
                remaining = size
                while remaining:
                    self.budget.check()
                    data = source.read(min(remaining, 65536))
                    if not data:
                        raise ApiProblem(409, "source_changed", "A source file changed while it was being copied.")
                    output.write(data)
                    remaining -= len(data)
                if source.read(1):
                    raise ApiProblem(409, "source_changed", "A source file changed while it was being copied.")
        except FileExistsError as error:
            raise ApiProblem(422, "duplicate_source_path", "Source paths collide on this filesystem.") from error
        self.total_bytes += size
        self.python.accepted += 1


class Ingestion:
    def __init__(self, settings: Settings):
        self.settings = settings

    def validate(self, source):
        if isinstance(source, LocalSource):
            self.local_path(source)
        elif not self.settings.github_enabled:
            raise ApiProblem(403, "github_disabled", "GitHub ingestion is disabled.")

    def local_path(self, source):
        root = self.settings.local_root
        selected = root
        try:
            parts = safe_parts(source.path)
            if excluded(parts):
                raise ApiProblem(422, "unsafe_source_path", "Select a regular directory under the allowed source root.")
            for part in parts:
                selected = selected / part
                info = selected.lstat()
                if is_link(selected, info) or not stat.S_ISDIR(info.st_mode):
                    raise ApiProblem(422, "unsafe_source_path", "Select a regular directory under the allowed source root.")
            if root.resolve() != root or selected.resolve() != selected:
                raise ApiProblem(422, "unsafe_source_path", "Select a regular directory under the allowed source root.")
        except (FileNotFoundError, NotADirectoryError) as error:
            raise ApiProblem(404, "source_not_found", "Local source directory was not found.") from error
        except PermissionError as error:
            raise ApiProblem(403, "source_unreadable", "Local source directory cannot be read.") from error
        return selected

    def snapshot(self, source, budget):
        if isinstance(source, LocalSource):
            selected = self.local_path(source)
            snapshot = Snapshot(budget.workspace / "source" / selected.name, budget)
            self.copy_local(selected, snapshot)
        else:
            self.validate(source)
            prefix = safe_parts(source.subdirectory) if source.subdirectory else ()
            name = prefix[-1] if prefix else source.url.rsplit("/", 1)[-1].removesuffix(".git")
            snapshot = Snapshot(budget.workspace / "source" / name, budget)
            archive = self.clone_archive(source, budget)
            self.copy_archive(archive, prefix, snapshot)
            self.git_metadata(archive, prefix, snapshot)
        if not snapshot.python.accepted and budget.previous_index is None:
            raise ApiProblem(422, "no_python_source", "No eligible Python files were found in the source.")
        snapshot.root.mkdir(parents=True, exist_ok=True)
        budget.check_disk()
        return snapshot.root

    def copy_local(self, selected, snapshot):
        directories = [selected]
        while directories:
            directory = directories.pop()
            if directory.resolve() != directory:
                raise ApiProblem(422, "unsafe_source_path", "A local source directory changed during indexing.")
            with os.scandir(directory) as entries:
                for entry in entries:
                    snapshot.see_entry()
                    path = Path(entry.path)
                    parts = path.relative_to(selected).parts
                    relative = "/".join(parts)
                    # DirEntry.stat can omit Windows file identity fields.
                    info = path.lstat()
                    is_python = path.suffix == ".py" and not stat.S_ISDIR(info.st_mode)
                    if is_python:
                        snapshot.python.discovered += 1
                    if excluded(parts):
                        if is_python:
                            snapshot.python.reject("excluded", "ignored_path", relative)
                        continue
                    if is_link(path, info):
                        if is_python:
                            snapshot.python.reject("excluded", "non_regular_file", relative)
                        continue
                    if stat.S_ISDIR(info.st_mode):
                        directories.append(path)
                    elif is_python and stat.S_ISREG(info.st_mode):
                        with snapshot.copying(relative), self.open_local(path, info) as source:
                            try:
                                safe = safe_parts(relative)
                            except ValueError as error:
                                raise ApiProblem(422, "unsafe_source_path", "The source contains an unsafe Python path.") from error
                            snapshot.add(safe, source, info.st_size)
                    elif is_python:
                        snapshot.python.reject("excluded", "non_regular_file", relative)

    @staticmethod
    @contextmanager
    def open_local(path, info):
        if path.resolve() != path:
            raise ApiProblem(422, "unsafe_source_path", "A local source file changed during indexing.")
        flags = (
            os.O_RDONLY | getattr(os, "O_BINARY", 0)
            | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        )
        with os.fdopen(os.open(path, flags), "rb") as source:
            opened = os.fstat(source.fileno())
            if not stat.S_ISREG(opened.st_mode) or not os.path.samestat(info, opened):
                raise ApiProblem(409, "source_changed", "A local source file changed during indexing.")
            yield source

    @staticmethod
    def git_context(budget):
        git = shutil.which("git")
        if not git:
            raise ApiProblem(503, "git_missing", "Git is required for GitHub ingestion.")
        env = {
            key: value for key, value in os.environ.items()
            if not key.upper().startswith(("GIT_", "SSH_", "CODEBASEBRAIN_", "MYSQL_"))
        }
        env.update({
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_ALLOW_PROTOCOL": "https",
            "GIT_CEILING_DIRECTORIES": str(budget.workspace),
        })
        command = [
            git, "-c", "credential.helper=", "-c", "http.followRedirects=false",
            "-c", "protocol.allow=never", "-c", "protocol.https.allow=always",
        ]
        return command, env

    @staticmethod
    def clone_archive(source: GitHubSource, budget):
        command, env = Ingestion.git_context(budget)
        checkout = budget.workspace / "remote"
        if budget.run([
            *command, "clone", "--depth=1", "--single-branch", "--no-tags",
            "--no-checkout", "--no-recurse-submodules", "--template=", "--",
            source.url, str(checkout),
        ], env=env):
            raise ApiProblem(422, "clone_failed", "Could not clone the public GitHub repository.")
        archive = budget.workspace / "source.tar"
        if budget.run([
            *command, "-C", str(checkout), "archive", "--format=tar", f"--output={archive}", "HEAD",
        ], env=env):
            raise ApiProblem(422, "archive_failed", "Could not read the cloned Git snapshot.")
        return archive

    @staticmethod
    def git_metadata(archive, prefix, snapshot):
        from app.index_repository import read_manifest

        budget = snapshot.budget
        with tarfile.open(archive, mode="r|") as entries:
            entries.next()
            revision = entries.pax_headers.get("comment", "")
        if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", revision):
            return

        metadata = {"revision": revision, "renames": [], "changed_paths": [], "diff_available": False}
        previous = read_manifest(budget.previous_index)
        before = previous.get("revision") if previous else None
        if isinstance(before, str) and before != revision and re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", before):
            paths = {path.relative_to(snapshot.root).as_posix() for path in snapshot.root.rglob("*.py")}
            old = previous["files"].keys()
            if old or paths:
                command, env = Ingestion.git_context(budget)
                checkout = budget.workspace / "remote"
                git = [*command, "-C", str(checkout)]
                diff = budget.workspace / "git-changes"
                if budget.run([*git, "cat-file", "-e", f"{before}^{{commit}}"], env=env) == 0 or budget.run(
                    [*git, "fetch", "--depth=1", "--no-tags", "origin", before], env=env,
                ) == 0:
                    if budget.run([
                        *git, "diff", "--no-ext-diff", "--no-textconv", "--name-status", "-z",
                        "--find-renames", "-l200", f"--output={diff}", before, revision, "--",
                    ], env=env) == 0:
                        metadata.update(git_changed_paths(diff.read_bytes(), prefix, old, paths), diff_available=True)
        (budget.workspace / "git-metadata.json").write_text(json.dumps(metadata), encoding="utf-8")

    @staticmethod
    def copy_archive(archive, prefix, snapshot):
        found = not prefix
        with tarfile.open(archive, mode="r|") as entries:
            for entry in entries:
                snapshot.see_entry()
                parts = tuple(entry.name.split("/"))
                inside = len(parts) > len(prefix) and parts[:len(prefix)] == prefix
                found = found or inside or (entry.isdir() and parts == prefix)
                if entry.isdir() or not entry.name.endswith(".py"):
                    continue
                snapshot.python.discovered += 1
                with snapshot.copying(entry.name):
                    try:
                        parts = safe_parts(entry.name)
                    except ValueError as error:
                        raise ApiProblem(422, "unsafe_archive_path", "The Git snapshot contains an unsafe source path.") from error
                    if not inside:
                        snapshot.python.reject("excluded", "outside_subdirectory", entry.name)
                    elif excluded(parts):
                        snapshot.python.reject("excluded", "ignored_path", entry.name)
                    elif not entry.isfile():
                        snapshot.python.reject("excluded", "non_regular_file", entry.name)
                    else:
                        with entries.extractfile(entry) as source:
                            snapshot.add(parts[len(prefix):], source, entry.size)
        if not found:
            raise ApiProblem(
                422, "subdirectory_not_found",
                f"The Git snapshot has no directory named {'/'.join(prefix)}. Register the source with the correct subdirectory or leave it blank.",
            )
