"""
Unit tests for transcript / SRT parsers and rebuilders.

These are the most fragile parts of the pipeline — if a regex breaks, the
translation and cleanup features silently return empty output to users.

Run with: pytest test_parsers.py
"""

from helpers import (
    parse_srt_content,
    parse_transcript_content,
    rebuild_srt_with_translations,
    rebuild_transcript_with_translations,
    replace_quotes_with_ukrainian,
    format_timestamp,
    create_srt_from_json,
)


# --- parse_srt_content ---

def test_parse_srt_basic():
    srt = (
        "1\n00:00:00,000 --> 00:00:02,500\nПривіт світ\n\n"
        "2\n00:00:02,500 --> 00:00:05,000\nДругий рядок\n"
    )
    entries = parse_srt_content(srt)
    assert len(entries) == 2
    assert entries[0]["index"] == 1
    assert entries[0]["timestamp"] == "00:00:00,000 --> 00:00:02,500"
    assert entries[0]["text"] == "Привіт світ"
    assert entries[1]["text"] == "Другий рядок"


def test_parse_srt_multiline_text():
    srt = "1\n00:00:00,000 --> 00:00:02,500\nРядок один\nРядок два\n"
    entries = parse_srt_content(srt)
    assert entries[0]["text"] == "Рядок один\nРядок два"


def test_parse_srt_empty_returns_empty():
    assert parse_srt_content("") == []


def test_parse_srt_skips_malformed_block():
    srt = (
        "not-a-number\n00:00:00,000 --> 00:00:01,000\ntext\n\n"
        "2\n00:00:01,000 --> 00:00:02,000\nok\n"
    )
    entries = parse_srt_content(srt)
    assert len(entries) == 1
    assert entries[0]["index"] == 2


def test_parse_srt_handles_extra_blank_lines():
    srt = "1\n00:00:00,000 --> 00:00:02,500\nHi\n\n\n\n2\n00:00:02,500 --> 00:00:05,000\nBye\n"
    entries = parse_srt_content(srt)
    assert len(entries) == 2


# --- parse_transcript_content ---

def test_parse_transcript_basic():
    txt = (
        "00:00:00,000 --> 00:00:10,000 - [speaker_0]\n\n"
        "Привіт, це тестовий текст.\n\n"
        "00:00:10,000 --> 00:00:20,000 - [speaker_1]\n\n"
        "Ще один сегмент.\n"
    )
    entries = parse_transcript_content(txt)
    assert len(entries) == 2
    assert entries[0]["header"] == "00:00:00,000 --> 00:00:10,000 - [speaker_0]"
    assert entries[0]["text"] == "Привіт, це тестовий текст."
    assert entries[1]["text"] == "Ще один сегмент."


def test_parse_transcript_multiline_body():
    txt = (
        "00:00:00,000 --> 00:00:10,000 - [speaker_0]\n\n"
        "Рядок один.\nРядок два.\n"
    )
    entries = parse_transcript_content(txt)
    assert len(entries) == 1
    assert "Рядок один." in entries[0]["text"]
    assert "Рядок два." in entries[0]["text"]


def test_parse_transcript_returns_empty_for_non_transponster_format():
    assert parse_transcript_content("just some plain text\nno headers here") == []


def test_parse_transcript_skips_empty_segments():
    txt = (
        "00:00:00,000 --> 00:00:10,000 - [speaker_0]\n\n\n"
        "00:00:10,000 --> 00:00:20,000 - [speaker_1]\n\n"
        "Only this one has text.\n"
    )
    entries = parse_transcript_content(txt)
    assert len(entries) == 1
    assert entries[0]["text"] == "Only this one has text."


# --- rebuilders ---

def test_rebuild_srt_preserves_indices_and_timestamps():
    entries = [
        {"index": 1, "timestamp": "00:00:00,000 --> 00:00:02,500", "text": "orig one"},
        {"index": 2, "timestamp": "00:00:02,500 --> 00:00:05,000", "text": "orig two"},
    ]
    translations = ["trans one", "trans two"]
    out = rebuild_srt_with_translations(entries, translations)
    assert "1\n00:00:00,000 --> 00:00:02,500\ntrans one" in out
    assert "2\n00:00:02,500 --> 00:00:05,000\ntrans two" in out


def test_rebuild_srt_falls_back_to_original_on_missing_translation():
    entries = [
        {"index": 1, "timestamp": "00:00:00,000 --> 00:00:02,500", "text": "orig one"},
        {"index": 2, "timestamp": "00:00:02,500 --> 00:00:05,000", "text": "orig two"},
    ]
    out = rebuild_srt_with_translations(entries, ["only one"])
    assert "only one" in out
    assert "orig two" in out


def test_rebuild_transcript_preserves_headers():
    entries = [
        {"header": "00:00:00,000 --> 00:00:10,000 - [speaker_0]", "text": "original"},
    ]
    out = rebuild_transcript_with_translations(entries, ["replaced"])
    assert "00:00:00,000 --> 00:00:10,000 - [speaker_0]" in out
    assert "replaced" in out
    assert "original" not in out


def test_parse_rebuild_roundtrip_srt():
    src = (
        "1\n00:00:00,000 --> 00:00:02,500\nOne\n\n"
        "2\n00:00:02,500 --> 00:00:05,000\nTwo\n"
    )
    entries = parse_srt_content(src)
    texts = [e["text"] for e in entries]
    out = rebuild_srt_with_translations(entries, texts)
    # Re-parsing the rebuild must yield identical entries
    reparsed = parse_srt_content(out)
    assert [e["text"] for e in reparsed] == texts
    assert [e["timestamp"] for e in reparsed] == [e["timestamp"] for e in entries]


def test_parse_rebuild_roundtrip_transcript():
    src = (
        "00:00:00,000 --> 00:00:10,000 - [speaker_0]\n\n"
        "Some text.\n\n"
        "00:00:10,000 --> 00:00:20,000 - [speaker_1]\n\n"
        "More text.\n"
    )
    entries = parse_transcript_content(src)
    out = rebuild_transcript_with_translations(entries, [e["text"] for e in entries])
    reparsed = parse_transcript_content(out)
    assert [e["text"] for e in reparsed] == [e["text"] for e in entries]
    assert [e["header"] for e in reparsed] == [e["header"] for e in entries]


# --- format_timestamp ---

def test_format_timestamp_zero():
    assert format_timestamp(0) == "00:00:00,000"


def test_format_timestamp_fractional():
    assert format_timestamp(1.5) == "00:00:01,500"


def test_format_timestamp_hours():
    assert format_timestamp(3661.123) == "01:01:01,123"


# --- replace_quotes_with_ukrainian ---

def test_quotes_alternate():
    assert replace_quotes_with_ukrainian('"hello" and "world"') == "«hello» and «world»"


def test_quotes_leave_apostrophes():
    out = replace_quotes_with_ukrainian("don't touch it")
    assert "don't touch it" == out


def test_quotes_various_unicode():
    out = replace_quotes_with_ukrainian("“hi”")
    assert out == "«hi»"


# --- create_srt_from_json (sanity on chunking) ---

def test_create_srt_flushes_on_sentence_end():
    words = [
        {"type": "word", "text": "Hi.", "start": 0.0, "end": 0.5},
        {"type": "word", "text": "Bye.", "start": 0.6, "end": 1.0},
    ]
    srt = create_srt_from_json({"words": words})
    assert "1\n" in srt
    assert "2\n" in srt


def test_create_srt_ignores_non_word_tokens():
    words = [
        {"type": "spacing", "text": " ", "start": 0.0, "end": 0.1},
        {"type": "word", "text": "Hi.", "start": 0.1, "end": 0.5},
    ]
    srt = create_srt_from_json({"words": words})
    assert "Hi." in srt
