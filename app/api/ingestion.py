"""Create bounded Python snapshots without executing imported repositories."""

from contextlib import contextmanager
from dataclasses import dataclass
import os
from pathlib import Path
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


@dataclass(frozen=True)
class JobBudget:
    settings: Settings
    workspace: Path
    cancelled: Event
    deadline: float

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


class Snapshot:
    def __init__(self, root: Path, budget: JobBudget):
        self.root = root
        self.budget = budget
        self.file_count = 0
        self.entry_count = 0
        self.total_bytes = 0

    def see_entry(self):
        self.budget.check()
        self.entry_count += 1
        if self.entry_count > self.budget.settings.max_entries:
            raise ApiProblem(413, "entry_limit", "Repository contains too many entries.")

    def add(self, parts, source, size):
        settings = self.budget.settings
        if self.file_count >= settings.max_files:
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
        self.file_count += 1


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
        if not snapshot.file_count:
            raise ApiProblem(422, "no_python_source", "No eligible Python files were found in the source.")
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
                    if excluded(parts):
                        continue
                    # DirEntry.stat can omit Windows file identity fields.
                    info = path.lstat()
                    if is_link(path, info):
                        continue
                    if stat.S_ISDIR(info.st_mode):
                        directories.append(path)
                    elif stat.S_ISREG(info.st_mode) and path.suffix == ".py":
                        with self.open_local(path, info) as source:
                            snapshot.add(safe_parts("/".join(parts)), source, info.st_size)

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
    def clone_archive(source: GitHubSource, budget):
        git = shutil.which("git")
        if not git:
            raise ApiProblem(503, "git_missing", "Git is required for GitHub ingestion.")
        env = {
            key: value for key, value in os.environ.items()
            if not key.upper().startswith(("GIT_", "SSH_"))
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
    def copy_archive(archive, prefix, snapshot):
        with tarfile.open(archive, mode="r|") as entries:
            for entry in entries:
                snapshot.see_entry()
                if not entry.isfile() or not entry.name.endswith(".py"):
                    continue
                try:
                    parts = safe_parts(entry.name)
                except ValueError as error:
                    raise ApiProblem(422, "unsafe_archive_path", "The Git snapshot contains an unsafe source path.") from error
                if len(parts) > len(prefix) and parts[:len(prefix)] == prefix and not excluded(parts):
                    with entries.extractfile(entry) as source:
                        snapshot.add(parts[len(prefix):], source, entry.size)
