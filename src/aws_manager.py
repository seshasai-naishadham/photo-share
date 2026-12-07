"""Create public album buckets and safely remove expired, empty buckets."""

import json
import logging
import mimetypes
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import quote

import boto3
from botocore.exceptions import BotoCoreError, ClientError

from src.config import Config

LOG = logging.getLogger(__name__)
TAG_MANAGED = "photo-share-managed"
TAG_EXPIRES = "photo-share-expires"
DASH_REGIONS = {
    "us-east-1",
    "us-west-1",
    "us-west-2",
    "eu-west-1",
    "ap-southeast-1",
    "ap-southeast-2",
    "ap-northeast-1",
    "sa-east-1",
}


class AwsManager:
    """Operations constrained to the active AWS account."""

    def __init__(self, config: Config) -> None:
        self.config = config
        session = boto3.Session(region_name=config.region)
        if session.get_partition_for_region(config.region) != "aws":
            raise ValueError("Only commercial AWS regions are supported")
        if config.region not in session.get_available_regions("s3"):
            raise ValueError(f"Unknown S3 region: {config.region}")
        self.s3 = session.client("s3")
        self.account = session.client("sts").get_caller_identity()["Account"]

    def website_url(self, bucket: str) -> str:
        """Return the regional S3 website endpoint."""
        separator = "-" if self.config.region in DASH_REGIONS else "."
        return (
            f"http://{bucket}.s3-website{separator}{self.config.region}.amazonaws.com/"
        )

    def create_bucket(self, bucket: str, created: datetime) -> None:
        """Create and configure a public, lifecycle-managed bucket."""
        args = {"Bucket": bucket}
        if self.config.region != "us-east-1":
            args["CreateBucketConfiguration"] = {
                "LocationConstraint": self.config.region
            }
        self.s3.create_bucket(**args)
        LOG.info("Created bucket %s", bucket)
        try:
            self.configure_bucket(bucket, created)
        except (BotoCoreError, ClientError):
            try:
                self.remove_empty_bucket(bucket)
                LOG.warning("Removed bucket %s after configuration failure", bucket)
            except (BotoCoreError, ClientError, RuntimeError):
                LOG.exception(
                    "Could not remove failed bucket %s; inspect it manually", bucket
                )
            raise

    def configure_bucket(self, bucket: str, created: datetime) -> None:
        """Configure a newly created bucket before uploading any content."""
        owner = {"Bucket": bucket, "ExpectedBucketOwner": self.account}
        expiry = created + timedelta(days=self.config.retention_days)
        self.s3.put_bucket_tagging(
            **owner,
            Tagging={
                "TagSet": [
                    {"Key": TAG_MANAGED, "Value": "true"},
                    {"Key": TAG_EXPIRES, "Value": expiry.isoformat()},
                ]
            },
        )
        self.s3.put_bucket_lifecycle_configuration(
            **owner,
            LifecycleConfiguration={
                "Rules": [
                    {
                        "ID": "expire-album",
                        "Status": "Enabled",
                        "Filter": {"Prefix": ""},
                        "Expiration": {"Days": self.config.retention_days},
                        "AbortIncompleteMultipartUpload": {
                            "DaysAfterInitiation": self.config.retention_days
                        },
                    }
                ]
            },
        )
        self.s3.put_public_access_block(
            **owner,
            PublicAccessBlockConfiguration={
                "BlockPublicAcls": True,
                "IgnorePublicAcls": True,
                "BlockPublicPolicy": False,
                "RestrictPublicBuckets": False,
            },
        )
        self.s3.put_bucket_website(
            **owner, WebsiteConfiguration={"IndexDocument": {"Suffix": "index.html"}}
        )
        policy = {
            "Version": "2012-10-17",
            "Statement": [
                {
                    "Sid": "PublicReadAlbum",
                    "Effect": "Allow",
                    "Principal": "*",
                    "Action": "s3:GetObject",
                    "Resource": f"arn:aws:s3:::{bucket}/*",
                }
            ],
        }
        self.s3.put_bucket_policy(**owner, Policy=json.dumps(policy))

    def upload(self, bucket: str, directory: Path, originals: dict[str, str]) -> None:
        """Upload generated files and set original filenames for downloads."""
        for path in sorted(p for p in directory.rglob("*") if p.is_file()):
            key = path.relative_to(directory).as_posix()
            content_type = mimetypes.guess_type(key)[0] or "application/octet-stream"
            if key.lower().endswith(".heic"):
                content_type = "image/heic"
            extra = {"ContentType": content_type}
            extra["ExpectedBucketOwner"] = self.account
            if key in originals:
                # Inline allows the lightbox to display the full original.
                extra["ContentDisposition"] = "inline; filename*=UTF-8''" + quote(
                    originals[key], safe=""
                )
            self.s3.upload_file(
                str(path),
                bucket,
                key,
                ExtraArgs=extra,
            )
            LOG.info("Uploaded %s to %s", key, bucket)

    def remove_empty_bucket(self, bucket: str) -> None:
        """Remove a newly created bucket only when it is still empty."""
        owner = {"Bucket": bucket, "ExpectedBucketOwner": self.account}
        objects = self.s3.list_objects_v2(**owner, MaxKeys=1)
        versions = self.s3.list_object_versions(**owner, MaxKeys=1)
        if (
            objects.get("KeyCount", 0)
            or versions.get("Versions")
            or versions.get("DeleteMarkers")
        ):
            raise RuntimeError(f"Refusing to delete non-empty bucket {bucket}")
        self.s3.delete_bucket(**owner)

    def cleanup(self, now: datetime | None = None) -> int:
        """Delete only expired, tagged, empty buckets; return the failure count."""
        now = now or datetime.now(UTC)
        failures = 0
        paginator = self.s3.get_paginator("list_buckets")
        for page in paginator.paginate():
            for entry in page.get("Buckets", []):
                bucket = entry["Name"]
                if not bucket.startswith("photos-"):
                    continue
                owner = {"Bucket": bucket, "ExpectedBucketOwner": self.account}
                try:
                    tags = self.s3.get_bucket_tagging(**owner)["TagSet"]
                    tags = {tag["Key"]: tag["Value"] for tag in tags}
                    if tags.get(TAG_MANAGED) != "true" or TAG_EXPIRES not in tags:
                        continue
                    expiry = datetime.fromisoformat(tags[TAG_EXPIRES])
                    if expiry.tzinfo is None:
                        raise ValueError("Expiry tag has no timezone")
                    if expiry > now:
                        continue
                    objects = self.s3.list_objects_v2(**owner, MaxKeys=1)
                    versions = self.s3.list_object_versions(**owner, MaxKeys=1)
                    if (
                        objects.get("KeyCount", 0)
                        or versions.get("Versions")
                        or versions.get("DeleteMarkers")
                    ):
                        LOG.info("Skipping non-empty bucket %s", bucket)
                        continue
                    self.s3.delete_bucket(**owner)
                    LOG.info("Deleted expired empty bucket %s", bucket)
                except ClientError as exc:
                    if exc.response["Error"]["Code"] == "NoSuchTagSet":
                        continue
                    failures += 1
                    LOG.exception("Cleanup failed for %s", bucket)
                except BotoCoreError:
                    failures += 1
                    LOG.exception("Cleanup failed for %s", bucket)
                except (ValueError, KeyError):
                    failures += 1
                    LOG.exception("Invalid cleanup metadata for %s", bucket)
        return failures
