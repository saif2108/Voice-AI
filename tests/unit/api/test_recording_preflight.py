"""Filesystem checks do not create recordings or contact LiveKit."""

from xymphony_api.claims.call_recording import MediaSettings
from xymphony_api.claims.recording_check import inspect_storage


def test_unconfigured_is_honestly_unavailable():
    result = inspect_storage(MediaSettings())
    assert not result["private_root_valid"] and not result["egress_path_configured"]


def test_valid_root_does_not_prove_shared_mount_or_acl_or_create_files(tmp_path):
    result = inspect_storage(MediaSettings(root=tmp_path, egress_root="/out"))
    assert result["private_root_valid"] and result["egress_path_configured"]
    assert not result["shared_mount_verified"] and not result["private_acl_verified"]
    assert not list(tmp_path.iterdir())


def test_missing_directory_is_not_created(tmp_path):
    target = tmp_path / "not-provisioned"
    assert not inspect_storage(MediaSettings(root=target))["private_root_valid"]
    assert not target.exists()


def test_relative_path_is_invalid():
    assert not inspect_storage(MediaSettings(root="relative"))["private_root_valid"]
