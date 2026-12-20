"""Serve an isolated authenticated API for the browser suite."""

import argparse
from pathlib import Path
from secrets import token_urlsafe
from shutil import copytree
from tempfile import TemporaryDirectory

import uvicorn

from app.api.main import create_app
from app.api.settings import Settings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8100)
    args = parser.parse_args()
    with TemporaryDirectory() as temporary:
        root = Path(temporary)
        source = root / "sources"
        copytree(Path(__file__).parent / "fixtures/browser", source / "browser-fixture")
        settings = Settings(
            data_dir=root / "catalog",
            local_root=source,
            auth_enabled=True,
            auth_secret=token_urlsafe(32),
            log_level="WARNING",
        )
        uvicorn.run(create_app(settings), host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
