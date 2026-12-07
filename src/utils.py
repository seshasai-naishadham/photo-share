"""Naming, file discovery, and logging utilities."""

import logging
import re
import uuid
from datetime import UTC, datetime
from pathlib import Path

from src.config import ROOT

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".heic"}
SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def bucket_name(album: str, prefix: str, now: datetime | None = None) -> str:
    """Build a globally unique, S3-compatible name from a strict lowercase slug."""
    if not re.fullmatch(r"photos(?:-[a-z0-9]+)*", prefix) or not SLUG.fullmatch(album):
        raise ValueError("Album name must be lowercase letters, digits and hyphens")
    timestamp = (now or datetime.now(UTC)).strftime("%Y%m%d-%H%M%S")
    name = f"{prefix}-{album}-{timestamp}-{uuid.uuid4().hex[:12]}"
    if len(name) > 63:
        raise ValueError("Album name and prefix are too long for an S3 bucket name")
    return name


def discover_photos(source: Path) -> list[Path]:
    """Find supported images recursively without following directory symlinks."""
    if not source.is_dir():
        raise ValueError(f"Folder does not exist or is not a directory: {source}")
    files = sorted(
        p
        for p in source.rglob("*")
        if p.is_file() and not p.is_symlink() and p.suffix.lower() in IMAGE_EXTENSIONS
    )
    if not files:
        raise ValueError(f"No supported photos found in {source}")
    return files


def configure_logging() -> None:
    """Log to both the terminal and the project log file."""
    log_dir = ROOT / "logs"
    log_dir.mkdir(exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[
            logging.FileHandler(log_dir / "app.log", encoding="utf-8"),
            logging.StreamHandler(),
        ],
    )
