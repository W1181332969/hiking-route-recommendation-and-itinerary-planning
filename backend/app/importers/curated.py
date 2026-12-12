from pathlib import Path

from pydantic import TypeAdapter

from app.domain.route import Route


def load_curated(path: Path) -> list[Route]:
    return TypeAdapter(list[Route]).validate_json(path.read_bytes())
