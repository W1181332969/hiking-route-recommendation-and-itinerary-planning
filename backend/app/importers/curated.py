import gzip
from pathlib import Path

from pydantic import TypeAdapter

from app.domain.route import Route


def load_curated(path: Path) -> list[Route]:
    data = path.read_bytes()
    if path.suffix == ".gz":
        data = gzip.decompress(data)
    return TypeAdapter(list[Route]).validate_json(data)
