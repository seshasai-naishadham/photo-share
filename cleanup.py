"""Delete expired, tagged, empty album buckets owned by the active AWS account."""

import logging
import sys

from botocore.exceptions import BotoCoreError, ClientError

from src.aws_manager import AwsManager
from src.config import Config
from src.utils import configure_logging

LOG = logging.getLogger(__name__)


def main() -> int:
    """Run one cleanup pass, returning nonzero if any bucket fails."""
    try:
        configure_logging()
        failures = AwsManager(Config.load()).cleanup()
        if failures:
            LOG.error("Cleanup finished with %s failure(s)", failures)
            return 1
        LOG.info("Cleanup finished")
        return 0
    except (ValueError, OSError, BotoCoreError, ClientError) as exc:
        LOG.exception("Cleanup could not run")
        print(f"Cleanup could not run: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
