import os
from dataclasses import dataclass
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class Settings:
    database: Path
    frontend: Path | None
    admin_password: str | None = None
    secure_cookies: bool = False

    @classmethod
    def from_environment(cls) -> "Settings":
        frontend = os.getenv("HIKING_FRONTEND_DIR", str(BACKEND_DIR.parent))
        database = os.getenv("HIKING_DB_PATH", str(BACKEND_DIR / "var" / "hiking.sqlite3"))
        return cls(
            Path(database), Path(frontend) if frontend else None,
            os.getenv("HIKING_ADMIN_PASSWORD"), os.getenv("HIKING_SECURE_COOKIES") == "1",
        )
