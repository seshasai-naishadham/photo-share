"""Tests for naming, generated content, scheduling, and safe cleanup."""

import json
import plistlib
from datetime import UTC, datetime, timedelta
from pathlib import Path
from subprocess import CalledProcessError, CompletedProcess
from unittest.mock import Mock

import pytest
from botocore.exceptions import EndpointConnectionError
from PIL import Image

from src import scheduler
from src.aws_manager import TAG_EXPIRES, TAG_MANAGED, AwsManager
from src.config import Config
from src.gallery_generator import build_gallery
from src.utils import bucket_name, discover_photos

NOW = datetime(2026, 12, 7, 12, 34, 56, tzinfo=UTC)


@pytest.mark.parametrize("loaded", [False, True])
def test_macos_scheduler_installs_and_refreshes_launch_agent(
    tmp_path, monkeypatch, loaded
):
    monkeypatch.setattr(scheduler.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(scheduler.shutil, "which", lambda _: "/bin/launchctl")
    monkeypatch.setattr(scheduler.os, "getuid", lambda: 501, raising=False)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(scheduler, "ROOT", tmp_path / "project with spaces")
    monkeypatch.setattr(scheduler.sys, "executable", "/path with spaces/python")
    run = Mock(return_value=CompletedProcess([], 0 if loaded else 1))
    monkeypatch.setattr(scheduler.subprocess, "run", run)

    scheduler.install_scheduler()

    agents = list((tmp_path / "Library" / "LaunchAgents").glob("*.plist"))
    assert len(agents) == 1
    with agents[0].open("rb") as agent_file:
        job = plistlib.load(agent_file)
    assert job["ProgramArguments"] == [
        "/path with spaces/python",
        str(scheduler.ROOT / "cleanup.py"),
    ]
    assert job["StartInterval"] == 3600
    assert job["RunAtLoad"] is True
    label = job["Label"]
    assert agents[0].stem == label
    assert [call.args[0][1] for call in run.call_args_list] == (
        ["print", "bootout", "bootstrap"] if loaded else ["print", "bootstrap"]
    )
    assert run.call_args.args[0] == [
        "/bin/launchctl",
        "bootstrap",
        "gui/501",
        str(agents[0]),
    ]


def test_macos_scheduler_surfaces_bootstrap_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(scheduler.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(scheduler.shutil, "which", lambda _: "/bin/launchctl")
    monkeypatch.setattr(scheduler.os, "getuid", lambda: 501, raising=False)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    run = Mock(
        side_effect=[CompletedProcess([], 1), CalledProcessError(1, "launchctl")]
    )
    monkeypatch.setattr(scheduler.subprocess, "run", run)
    with pytest.raises(CalledProcessError):
        scheduler.install_scheduler()


def test_bucket_names_are_valid_and_unique():
    first = bucket_name("goa-trip", "photos", NOW)
    second = bucket_name("goa-trip", "photos", NOW)
    assert first.startswith("photos-goa-trip-20261207-123456-")
    assert first != second
    assert len(first) <= 63


@pytest.mark.parametrize("name", ["Goa", "a_b", "-goa", "goa-", "a" * 28, ""])
def test_bucket_name_rejects_invalid_slugs(name):
    with pytest.raises(ValueError):
        bucket_name(name, "photos", NOW)


def test_prefix_must_stay_in_safe_namespace():
    with pytest.raises(ValueError):
        bucket_name("album", "notphotos", NOW)
    assert bucket_name("album", "photos-team", NOW).startswith("photos-team-")


def test_discovery_recurses_and_filters(tmp_path):
    (tmp_path / "nested").mkdir()
    (tmp_path / "nested" / "a.JPG").touch()
    (tmp_path / "b.heic").touch()
    (tmp_path / "ignored.txt").touch()
    assert [p.name for p in discover_photos(tmp_path)] == ["b.heic", "a.JPG"]
    with pytest.raises(ValueError):
        discover_photos(tmp_path / "missing")


def test_gallery_escapes_title_and_preserves_original(tmp_path):
    photo = tmp_path / "photo & test.png"
    Image.new("RGBA", (1000, 500), (30, 40, 50, 128)).save(photo)
    out = tmp_path / "output"
    out.mkdir()
    originals = build_gallery([photo], "<trip>", NOW, out)
    assert "&lt;trip&gt;" in (out / "index.html").read_text(encoding="utf-8")
    entries = json.loads((out / "gallery.json").read_text(encoding="utf-8"))
    assert entries[0]["name"] == photo.name
    assert (out / entries[0]["original"]).read_bytes() == photo.read_bytes()
    assert originals[entries[0]["original"]] == photo.name
    with Image.open(out / entries[0]["thumbnail"]) as thumb:
        assert max(thumb.size) <= 480


def make_manager():
    manager = AwsManager.__new__(AwsManager)
    manager.config = Config("ap-south-1", "photos", 2)
    manager.account = "123456789012"
    manager.s3 = Mock()
    return manager


def tagset(expiry):
    return {
        "TagSet": [
            {"Key": TAG_MANAGED, "Value": "true"},
            {"Key": TAG_EXPIRES, "Value": expiry.isoformat()},
        ]
    }


def test_cleanup_only_deletes_expired_empty_managed_bucket():
    manager = make_manager()
    buckets = ["unrelated", "photos-expired", "photos-busy", "photos-future"]
    manager.s3.get_paginator.return_value.paginate.return_value = [
        {"Buckets": [{"Name": name} for name in buckets]}
    ]

    def tags(Bucket, **kwargs):
        expiry = NOW + timedelta(days=1) if Bucket == "photos-future" else NOW
        return tagset(expiry)

    manager.s3.get_bucket_tagging.side_effect = tags
    manager.s3.list_objects_v2.side_effect = lambda Bucket, **kw: {
        "KeyCount": 1 if Bucket == "photos-busy" else 0
    }
    manager.s3.list_object_versions.return_value = {}
    assert manager.cleanup(NOW) == 0
    manager.s3.delete_bucket.assert_called_once_with(
        Bucket="photos-expired", ExpectedBucketOwner=manager.account
    )
    assert manager.s3.get_bucket_tagging.call_count == 3


def test_cleanup_skips_unmanaged_and_versioned_bucket():
    manager = make_manager()
    manager.s3.get_paginator.return_value.paginate.return_value = [
        {"Buckets": [{"Name": "photos-unmanaged"}, {"Name": "photos-versions"}]}
    ]
    manager.s3.get_bucket_tagging.side_effect = [{"TagSet": []}, tagset(NOW)]
    manager.s3.list_objects_v2.return_value = {"KeyCount": 0}
    manager.s3.list_object_versions.return_value = {"DeleteMarkers": [{"Key": "x"}]}
    assert manager.cleanup(NOW) == 0
    manager.s3.delete_bucket.assert_not_called()


def test_cleanup_reports_invalid_expiry():
    manager = make_manager()
    manager.s3.get_paginator.return_value.paginate.return_value = [
        {"Buckets": [{"Name": "photos-bad"}]}
    ]
    manager.s3.get_bucket_tagging.return_value = {
        "TagSet": [
            {"Key": TAG_MANAGED, "Value": "true"},
            {"Key": TAG_EXPIRES, "Value": "invalid"},
        ]
    }
    assert manager.cleanup(NOW) == 1
    manager.s3.delete_bucket.assert_not_called()


def test_cleanup_continues_after_connection_error():
    manager = make_manager()
    manager.s3.get_paginator.return_value.paginate.return_value = [
        {"Buckets": [{"Name": "photos-unreachable"}, {"Name": "photos-expired"}]}
    ]
    manager.s3.get_bucket_tagging.side_effect = [
        EndpointConnectionError(endpoint_url="https://s3.amazonaws.com"),
        tagset(NOW),
    ]
    manager.s3.list_objects_v2.return_value = {"KeyCount": 0}
    manager.s3.list_object_versions.return_value = {}
    assert manager.cleanup(NOW) == 1
    manager.s3.delete_bucket.assert_called_once_with(
        Bucket="photos-expired", ExpectedBucketOwner=manager.account
    )


def test_website_endpoint_region_formats():
    manager = make_manager()
    assert manager.website_url("photos-x") == (
        "http://photos-x.s3-website.ap-south-1.amazonaws.com/"
    )
    manager.config = Config("us-east-1", "photos", 2)
    assert manager.website_url("photos-x") == (
        "http://photos-x.s3-website-us-east-1.amazonaws.com/"
    )
