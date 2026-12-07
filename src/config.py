"""Load and validate application configuration."""

import os
import re
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Config:
    """Settings shared by publishing and cleanup."""

    region: str
    prefix: str
    retention_days: int

    @classmethod
    def load(cls) -> "Config":
        """Read the project .env without overriding existing environment values."""
        load_dotenv(ROOT / ".env")
        region = os.getenv("AWS_REGION", "ap-south-1").strip()
        prefix = os.getenv("BUCKET_PREFIX", "photos").strip()
        try:
            retention = int(os.getenv("RETENTION_DAYS", "2"))
        except ValueError as exc:
            raise ValueError("RETENTION_DAYS must be a positive integer") from exc
        if not region or retention < 1:
            raise ValueError("AWS_REGION and a positive RETENTION_DAYS are required")
        if not re.fullmatch(r"photos(?:-[a-z0-9]+)*", prefix):
            raise ValueError("BUCKET_PREFIX must be photos or start with photos-")
        return cls(region, prefix, retention)
