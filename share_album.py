"""Publish a local album to an automatically expiring S3 website."""

import argparse
import logging
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from boto3.exceptions import Boto3Error
from botocore.exceptions import BotoCoreError, ClientError
from PIL import Image, UnidentifiedImageError

from src.aws_manager import AwsManager
from src.config import Config
from src.gallery_generator import build_gallery
from src.scheduler import install_scheduler
from src.utils import bucket_name, configure_logging, discover_photos

LOG = logging.getLogger(__name__)


def main() -> int:
    """Validate, build, schedule cleanup, then publish the album."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--album-name", required=True, help="Lowercase album slug")
    parser.add_argument("--source-path", required=True, type=Path, help="Photo folder")
    args = parser.parse_args()
    try:
        configure_logging()
        config = Config.load()
        created = datetime.now(UTC)
        name = bucket_name(args.album_name, config.prefix, created)
        photos = discover_photos(args.source_path)
        with tempfile.TemporaryDirectory(prefix="photo-share-") as temp:
            output = Path(temp)
            originals = build_gallery(photos, args.album_name, created, output)
            manager = AwsManager(config)
            install_scheduler()
            LOG.info("Installed or refreshed hourly cleanup schedule")
            manager.create_bucket(name, created)
            try:
                manager.upload(name, output, originals)
            except (Boto3Error, BotoCoreError, ClientError, OSError) as exc:
                LOG.error(
                    "Upload failed; partial bucket %s remains under "
                    "lifecycle management",
                    name,
                )
                raise RuntimeError(f"Upload failed for bucket {name}: {exc}") from exc
            print(f"\nAlbum URL: {manager.website_url(name)}")
            print("Public HTTP link: anyone with the URL can view and download photos.")
            print(
                "Cleanup is scheduled hourly; expiration and deletion can be delayed."
            )
        return 0
    except (
        ValueError,
        RuntimeError,
        OSError,
        BotoCoreError,
        Boto3Error,
        ClientError,
        subprocess.SubprocessError,
        UnidentifiedImageError,
        Image.DecompressionBombError,
    ) as exc:
        LOG.exception("Could not publish album")
        print(f"Could not publish album: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
