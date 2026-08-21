"""Tests for the Slack→Drive mapping store.

If this file quietly loses data, 🧹 and 🇬🇧 keep working in Slack but stop
updating the Drive docx — a failure nobody notices until an editor opens an
outdated document.
"""
import json

import pytest

import file_mappings
from file_mappings import get_drive_file_id, save_file_mapping


@pytest.fixture(autouse=True)
def isolated_store(tmp_path, monkeypatch):
    monkeypatch.setattr(file_mappings, "MAPPINGS_FILE", str(tmp_path / "mappings.json"))
    return tmp_path / "mappings.json"


def test_roundtrip():
    save_file_mapping("F123", "drive-abc")
    assert get_drive_file_id("F123") == "drive-abc"


def test_missing_id_is_none():
    save_file_mapping("F123", "drive-abc")
    assert get_drive_file_id("F999") is None


def test_empty_store_is_none_not_error():
    assert get_drive_file_id("F123") is None


def test_new_mapping_keeps_existing_ones(isolated_store):
    save_file_mapping("F1", "drive-1")
    save_file_mapping("F2", "drive-2")
    assert get_drive_file_id("F1") == "drive-1"
    assert get_drive_file_id("F2") == "drive-2"
    # and the file itself holds both — save must read-modify-write, not clobber
    assert json.loads(isolated_store.read_text()) == {"F1": "drive-1", "F2": "drive-2"}


def test_remapping_overwrites():
    save_file_mapping("F1", "drive-old")
    save_file_mapping("F1", "drive-new")
    assert get_drive_file_id("F1") == "drive-new"


def test_corrupt_json_reads_as_empty_and_recovers(isolated_store):
    isolated_store.write_text("{не json")
    assert get_drive_file_id("F1") is None  # degrade, don't crash
    save_file_mapping("F1", "drive-1")      # next save rewrites the store
    assert get_drive_file_id("F1") == "drive-1"


def test_parent_directory_is_created(tmp_path, monkeypatch):
    nested = tmp_path / "data" / "deep" / "mappings.json"
    monkeypatch.setattr(file_mappings, "MAPPINGS_FILE", str(nested))
    save_file_mapping("F1", "drive-1")
    assert get_drive_file_id("F1") == "drive-1"
