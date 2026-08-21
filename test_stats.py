"""Tests for the SQLite usage-stats module."""
import pytest

import stats


@pytest.fixture(autouse=True)
def isolated_db(tmp_path, monkeypatch):
    """Fresh DB per test; the connection is cached per-thread, so reset it."""
    monkeypatch.setattr(stats, "DB_PATH", str(tmp_path / "stats.db"))
    if getattr(stats._local, "conn", None):
        stats._local.conn.close()
    stats._local.conn = None
    yield
    if getattr(stats._local, "conn", None):
        stats._local.conn.close()
    stats._local.conn = None


def record(**over):
    row = dict(user_id="U1", username="dani", channel_id="C1",
               filename="ep17.m4a", mode="txt_only", file_size=100,
               timestamp="2026-08-21T12:00:00")
    row.update(over)
    stats.record_transcription(**row)


def test_empty_db_reports_zero():
    stats.init_db()
    s = stats.get_stats()
    assert s["total_transcriptions"] == 0
    assert s["total_file_size_bytes"] == 0
    assert s["by_user"] == []


def test_counts_and_sizes_add_up():
    stats.init_db()
    record(file_size=100)
    record(file_size=250, filename="ep18.m4a")
    s = stats.get_stats()
    assert s["total_transcriptions"] == 2
    assert s["total_file_size_bytes"] == 350


def test_by_user_groups_nameless_rows_by_user_id():
    # Older rows have username='' — they must not collapse into one "" bucket.
    stats.init_db()
    record(user_id="U1", username="")
    record(user_id="U1", username="")
    record(user_id="U2", username="")
    s = stats.get_stats()
    counts = sorted(u["count"] for u in s["by_user"])
    assert counts == [1, 2]


def test_year_filter():
    stats.init_db()
    record(timestamp="2025-12-31T23:59:00")
    record(timestamp="2026-01-15T10:00:00")
    assert stats.get_stats(year=2026)["total_transcriptions"] == 1
    assert stats.get_stats(year=2025)["total_transcriptions"] == 1
    assert stats.get_stats()["total_transcriptions"] == 2


def test_by_month_and_mode():
    stats.init_db()
    record(timestamp="2026-08-01T10:00:00", mode="txt_only")
    record(timestamp="2026-08-15T10:00:00", mode="srt_only")
    record(timestamp="2026-07-01T10:00:00", mode="txt_only")
    s = stats.get_stats()
    assert {m["month"]: m["count"] for m in s["by_month"]} == {"2026-07": 1, "2026-08": 2}
    assert {m["mode"]: m["count"] for m in s["by_mode"]} == {"txt_only": 2, "srt_only": 1}


def test_record_failure_is_swallowed():
    # Stats are bookkeeping: a missing table must never break a transcription.
    record()  # no init_db() — INSERT hits a missing table, logged and dropped
