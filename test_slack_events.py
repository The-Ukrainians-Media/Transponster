"""Unit tests for the pure logic inside slack_events.py.

Everything here runs without Slack: async handlers get a fake client, the
transcriber is monkeypatched, and thread messages are plain dicts shaped the
way conversations_replies returns them.
"""
import asyncio
import os

# slack_events builds an AsyncApp at import time. Locally .env provides real
# tokens; these defaults keep the suite importable anywhere else.
os.environ.setdefault("SLACK_BOT_TOKEN", "xoxb-test")
os.environ.setdefault("SLACK_SIGNING_SECRET", "test-secret")

import pytest
import requests

import slack_events
from slack_events import (
    _extract_drive_file_id,
    find_drive_file_id,
    find_source_media,
    get_file_word,
    is_text_file,
    strip_derived_suffixes,
    transcribe_with_retries,
    warn_about_russian_drift,
)


class FakeSlackClient:
    """Captures chat_postMessage calls; that's all these paths need."""

    def __init__(self):
        self.messages = []

    async def chat_postMessage(self, **kwargs):
        self.messages.append(kwargs)
        return {"ok": True}


def media(name, mimetype="application/octet-stream", **over):
    f = {"name": name, "mimetype": mimetype, "id": f"F{name}"}
    f.update(over)
    return f


def thread(*file_lists):
    """Messages holding the given files, oldest first."""
    return [{"ts": str(i), "files": list(files)} for i, files in enumerate(file_lists)]


# --- strip_derived_suffixes ---

class TestStripDerivedSuffixes:
    def test_each_suffix(self):
        for suffix in ("-clean", "-eng", "-ukr"):
            assert strip_derived_suffixes(f"Interview{suffix}") == "Interview"

    def test_stacked_suffixes_any_order(self):
        assert strip_derived_suffixes("Interview-clean-eng") == "Interview"
        assert strip_derived_suffixes("Interview-eng-clean") == "Interview"
        assert strip_derived_suffixes("Interview-ukr-clean-eng") == "Interview"

    def test_match_is_case_insensitive_but_keeps_stem_case(self):
        assert strip_derived_suffixes("Interview-CLEAN") == "Interview"
        assert strip_derived_suffixes("РОЗМОВА-Eng") == "РОЗМОВА"

    def test_suffix_only_at_the_end(self):
        # "-clean" in the middle of a name is part of the name.
        assert strip_derived_suffixes("clean-eng-mix") == "clean-eng-mix"
        assert strip_derived_suffixes("pre-cleaning") == "pre-cleaning"

    def test_plain_stem_untouched(self):
        assert strip_derived_suffixes("розмова з Ясею") == "розмова з Ясею"


# --- small helpers ---

class TestGetFileWord:
    @pytest.mark.parametrize("count,expected", [
        (1, "файл"), (2, "файли"), (4, "файли"), (5, "файлів"),
        (11, "файлів"), (12, "файлів"), (21, "файл"), (22, "файли"),
        (100, "файлів"), (101, "файл"), (111, "файлів"),
    ])
    def test_ukrainian_plural(self, count, expected):
        assert get_file_word(count) == expected


class TestIsTextFile:
    def test_txt_and_md(self):
        assert is_text_file("розшифровка.txt")
        assert is_text_file("README.MD")

    def test_srt_is_not_a_text_file(self):
        # .srt goes through its own reaction paths, not the "ignore text" gate.
        assert not is_text_file("субтитри.srt")

    def test_media_is_not_a_text_file(self):
        assert not is_text_file("ep17.mp3")


class TestExtractDriveFileId:
    def test_file_url(self):
        url = "https://drive.google.com/file/d/1AbC_d-Ef/view?usp=sharing"
        assert _extract_drive_file_id(url) == "1AbC_d-Ef"

    def test_docs_url(self):
        url = "https://docs.google.com/document/d/xYz123/edit#heading=h.1"
        assert _extract_drive_file_id(url) == "xYz123"

    def test_garbage_is_none(self):
        assert _extract_drive_file_id("https://example.com/nothing-here") is None


# --- find_source_media ---

class TestFindSourceMedia:
    def test_exact_stem_match_among_many(self):
        msgs = thread([media("ep17.m4a"), media("ep18.m4a")])
        found, reason = find_source_media(msgs, "ep17")
        assert reason is None
        assert found["name"] == "ep17.m4a"

    def test_stem_match_is_case_insensitive(self):
        msgs = thread([media("Interview.M4A")])
        found, _ = find_source_media(msgs, "interview")
        assert found["name"] == "Interview.M4A"

    def test_single_candidate_wins_even_with_drifted_name(self):
        # Renamed transcript still resolves when the thread has one media file.
        msgs = thread([media("original-recording.mp3")], [media("notes.pdf", "application/pdf")])
        found, reason = find_source_media(msgs, "щось-зовсім-інше")
        assert reason is None
        assert found["name"] == "original-recording.mp3"

    def test_media_in_a_reply_is_found(self):
        # The media may itself be a reply, not the thread parent.
        msgs = thread([], [media("ep17.m4a")])
        found, _ = find_source_media(msgs, "ep17")
        assert found["name"] == "ep17.m4a"

    def test_ambiguous_refuses_to_guess(self):
        msgs = thread([media("a.mp3"), media("b.mp3")])
        found, reason = find_source_media(msgs, "неіснуючий-стем")
        assert found is None
        assert reason == "ambiguous"

    def test_no_media_at_all(self):
        msgs = thread([media("розшифровка.txt", "text/plain")])
        found, reason = find_source_media(msgs, "розшифровка")
        assert found is None
        assert reason == "no_media"


# --- find_drive_file_id ---

class TestFindDriveFileId:
    @pytest.fixture(autouse=True)
    def mappings(self, monkeypatch):
        self.table = {}
        monkeypatch.setattr(slack_events, "get_drive_file_id", self.table.get)

    def test_preferred_file_id_short_circuits(self):
        self.table["Fpreferred"] = "drive-123"
        assert find_drive_file_id([], None, "Fpreferred") == "drive-123"

    def test_falls_back_to_scanning_thread(self):
        # Reaction landed on the media; the mapping hangs off the .txt.
        txt = media("ep17.txt", "text/plain", id="Ftxt")
        self.table["Ftxt"] = "drive-txt"
        msgs = thread([media("ep17.m4a")], [txt])
        assert find_drive_file_id(msgs, "ep17", None) == "drive-txt"

    def test_scan_strips_derived_suffixes(self):
        txt = media("ep17-clean.txt", "text/plain", id="Fclean")
        self.table["Fclean"] = "drive-clean"
        assert find_drive_file_id(thread([txt]), "ep17", None) == "drive-clean"

    def test_scan_skips_other_stems(self):
        txt = media("ep99.txt", "text/plain", id="Fother")
        self.table["Fother"] = "drive-other"
        assert find_drive_file_id(thread([txt]), "ep17", None) is None

    def test_nothing_found(self):
        assert find_drive_file_id(thread([media("ep17.m4a")]), "ep17", "Fmiss") is None


# --- transcribe_with_retries ---

def http_error(status_code):
    resp = requests.Response()
    resp.status_code = status_code
    return requests.exceptions.HTTPError(f"{status_code} error", response=resp)


class TestTranscribeWithRetries:
    @pytest.fixture(autouse=True)
    def fast_retries(self, monkeypatch):
        monkeypatch.setattr(slack_events, "RETRY_DELAY_SECONDS", 0)
        self.client = FakeSlackClient()

    def run(self, attempts, monkeypatch):
        """Feed transcription outcomes in order; exceptions raise, values return."""
        outcomes = iter(attempts)

        async def fake_run(local_path, language_code=None):
            outcome = next(outcomes)
            if isinstance(outcome, Exception):
                raise outcome
            return outcome

        monkeypatch.setattr(slack_events, "run_transcription", fake_run)
        return asyncio.run(transcribe_with_retries(
            "fake.mp3", "fake.mp3", "U123", "C123", "160.0", self.client))

    def test_success_first_try_is_silent(self, monkeypatch):
        result = self.run([{"text": "готово"}], monkeypatch)
        assert result == {"text": "готово"}
        assert self.client.messages == []

    def test_429_retries_and_tells_the_user(self, monkeypatch):
        result = self.run([http_error(429), {"text": "готово"}], monkeypatch)
        assert result == {"text": "готово"}
        assert len(self.client.messages) == 1
        assert "спробую ще раз" in self.client.messages[0]["text"]

    def test_500_is_retried_too(self, monkeypatch):
        result = self.run([http_error(503), {"text": "готово"}], monkeypatch)
        assert result == {"text": "готово"}

    def test_exhausted_retries_give_up_and_tag_the_user(self, monkeypatch):
        result = self.run([http_error(429), http_error(429)], monkeypatch)
        assert result is None
        assert "<@U123>" in self.client.messages[-1]["text"]

    def test_client_errors_are_not_retried(self, monkeypatch):
        # A 400 means the request itself is wrong — retrying can't help.
        with pytest.raises(requests.exceptions.HTTPError):
            self.run([http_error(400)], monkeypatch)
        assert self.client.messages == []


# --- warn_about_russian_drift ---

class TestWarnAboutRussianDrift:
    DRIFT = {"russian_chunks": 3, "ukrainian_chunks": 6, "ratio": 1 / 3, "first_start": 150.0}

    def warn(self, monkeypatch, detector, client=None):
        monkeypatch.setattr(slack_events, "detect_russian_drift", detector)
        client = client or FakeSlackClient()
        asyncio.run(warn_about_russian_drift(
            {"text": "..."}, {"id": "F1", "name": "ep17.m4a"}, "C123", "160.0", client))
        return client

    def test_posts_hint_with_filename_and_offset(self, monkeypatch):
        client = self.warn(monkeypatch, lambda result: self.DRIFT)
        assert len(client.messages) == 1
        text = client.messages[0]["text"]
        assert "`ep17.m4a`" in text
        assert "02:30" in text
        assert "flag-ua" in text

    def test_clean_result_stays_silent(self, monkeypatch):
        client = self.warn(monkeypatch, lambda result: None)
        assert client.messages == []

    def test_detector_crash_never_propagates(self, monkeypatch):
        def broken(result):
            raise RuntimeError("boom")
        client = self.warn(monkeypatch, broken)  # must not raise
        assert client.messages == []

    def test_slack_failure_never_propagates(self, monkeypatch):
        # Advisory feature: a failed post must not break transcript delivery.
        class ExplodingClient(FakeSlackClient):
            async def chat_postMessage(self, **kwargs):
                raise RuntimeError("slack down")
        self.warn(monkeypatch, lambda result: self.DRIFT, ExplodingClient())
