import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent

# processing のまま止まったレコードを error に戻すまでの分数(仕様書4.1)
DEFAULT_STUCK_TIMEOUT_MINUTES = 30


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Settings:
    db_path: Path
    inbox_dir: Path
    archive_dir: Path
    error_dir: Path
    output_dir: Path
    log_dir: Path
    discord_webhook_url: str
    stuck_timeout_minutes: int


def load_settings() -> Settings:
    load_dotenv(BASE_DIR / ".env")

    return Settings(
        db_path=Path(os.getenv("EXCEPTION_DB_PATH") or BASE_DIR / "data" / "exceptions.db"),
        inbox_dir=BASE_DIR / "inbox",
        archive_dir=BASE_DIR / "archive",
        error_dir=BASE_DIR / "error",
        output_dir=Path(os.getenv("EXCEPTION_OUTPUT_DIR") or BASE_DIR / "output"),
        log_dir=BASE_DIR / "logs",
        discord_webhook_url=os.getenv("DISCORD_WEBHOOK_URL", "").strip(),
        stuck_timeout_minutes=int(
            os.getenv("STUCK_TIMEOUT_MINUTES", DEFAULT_STUCK_TIMEOUT_MINUTES)
        ),
    )
