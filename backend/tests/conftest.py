"""Shared fixtures. Tests never read the developer's .env and never contact the Anthropic API."""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

# Make sure no real key can leak into tests through the environment.
os.environ.pop("ANTHROPIC_API_KEY", None)
os.environ.pop("ANTHROPIC_BASE_URL", None)
os.environ["DAA_DISABLE_DOTENV"] = "1"

import httpx

from app.data.database import WorkspaceDatabase
from app.data.ingestion import Limits, ParsedCsv, UploadedFile, parse_files

# E-commerce fixture collection (tests and evals only; not part of the application).
FIXTURES = Path(__file__).resolve().parent / "fixtures"
ECOMMERCE = FIXTURES / "ecommerce"
GROUND_TRUTH = FIXTURES / "ground_truth.json"


def ecommerce_files() -> list[UploadedFile]:
    return [UploadedFile(p.name, p.read_bytes()) for p in sorted(ECOMMERCE.glob("*.csv"))]


async def upload_ecommerce(client: httpx.AsyncClient) -> httpx.Response:
    """Create a workspace from the fixture CSVs through the regular upload endpoint."""
    files = [("files", (f.name, f.data, "text/csv")) for f in ecommerce_files()]
    return await client.post("/api/workspaces", files=files)


@pytest.fixture
def load_db() -> Iterator[
    Callable[[list[UploadedFile]], tuple[WorkspaceDatabase, list[ParsedCsv]]]
]:
    opened: list[WorkspaceDatabase] = []

    def _load(files: list[UploadedFile]) -> tuple[WorkspaceDatabase, list[ParsedCsv]]:
        parsed = parse_files(files, Limits())
        db = WorkspaceDatabase()
        db.load_tables(parsed)
        db.harden()
        opened.append(db)
        return db, parsed

    yield _load
    for db in opened:
        db.close()


def csv_file(name: str, text: str, encoding: str = "utf-8") -> UploadedFile:
    return UploadedFile(name, text.encode(encoding))
