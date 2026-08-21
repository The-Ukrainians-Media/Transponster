"""Tests for building deliverables out of ElevenLabs word-level JSON.

create_transcript and create_srt_from_json sit between the STT response and
every file a user receives; parse_* must be able to read what they write,
because 🧹 and 🇬🇧 re-parse the bot's own output.
"""
import pytest

from helpers import (
    create_srt_from_json,
    create_transcript,
    get_thread_ts,
    parse_srt_content,
    parse_transcript_content,
)


def spoken(text, speaker="speaker_0", start=0.0, step=0.5):
    """Words with spacing tokens, the way ElevenLabs returns them."""
    words = []
    t = start
    for i, token in enumerate(text.split()):
        if i:
            words.append({"text": " ", "type": "spacing", "start": t, "end": t,
                          "speaker_id": speaker})
        words.append({"text": token, "type": "word", "start": t, "end": t + 0.4,
                      "speaker_id": speaker})
        t += step
    return words


# --- create_transcript ---

class TestCreateTranscript:
    def test_no_words_falls_back_to_plain_text(self):
        assert create_transcript({"words": [], "text": "просто текст"}) == "просто текст"
        assert create_transcript({}) == ""

    def test_single_speaker_single_block(self):
        out = create_transcript({"words": spoken("Привіт це тест")})
        assert out.startswith("00:00:00,000 --> ")
        assert "[speaker_0]" in out
        assert "Привіт це тест" in out

    def test_speaker_change_starts_new_block(self):
        words = spoken("Перша репліка", "speaker_0") + \
                spoken("Друга репліка", "speaker_1", start=5.0)
        out = create_transcript({"words": words})
        assert out.index("[speaker_0]") < out.index("[speaker_1]")
        assert "Перша репліка" in out
        assert "Друга репліка" in out

    def test_block_timestamps_span_the_segment(self):
        words = spoken("Одне два три", start=60.0)
        out = create_transcript({"words": words})
        assert out.startswith("00:01:00,000 --> 00:01:01,400")

    def test_quotes_become_ukrainian(self):
        words = spoken('вона сказала "так" і пішла')
        out = create_transcript({"words": words})
        assert "«так»" in out

    def test_output_parses_back(self):
        # The invariant the reaction features stand on.
        words = spoken("Перша репліка тут", "speaker_0") + \
                spoken("Відповідь співрозмовниці", "speaker_1", start=5.0)
        entries = parse_transcript_content(create_transcript({"words": words}))
        assert [e["text"] for e in entries] == \
            ["Перша репліка тут", "Відповідь співрозмовниці"]


# --- create_srt_from_json (default mode) ---

def words_only(text, start=0.0, step=0.5):
    return [w for w in spoken(text, start=start, step=step) if w["type"] == "word"]


class TestCreateSrtDefault:
    def test_flushes_on_sentence_end(self):
        srt = create_srt_from_json({"words": words_only("Привіт. Бувай.")})
        cues = parse_srt_content(srt)
        assert [c["text"] for c in cues] == ["Привіт.", "Бувай."]

    def test_flushes_on_max_chars(self):
        srt = create_srt_from_json(
            {"words": words_only("слово " * 30)}, max_chars=40)
        cues = parse_srt_content(srt)
        assert len(cues) > 1
        for c in cues:
            # one word of slack: the check runs after a word is appended
            assert len(c["text"]) <= 40 + len(" слово")

    def test_flushes_on_max_duration(self):
        # 12 words, 1s apart, no punctuation: must split by the 4s budget.
        srt = create_srt_from_json(
            {"words": words_only("а б в г ґ д е є ж з и і", step=1.0)},
            max_chars=1000, max_duration=4.0)
        assert len(parse_srt_content(srt)) > 1

    def test_trailing_words_are_not_lost(self):
        srt = create_srt_from_json({"words": words_only("хвіст без крапки")})
        assert "хвіст без крапки" in srt

    def test_indices_are_sequential(self):
        srt = create_srt_from_json({"words": words_only("Раз. Два. Три.")})
        assert [c["index"] for c in parse_srt_content(srt)] == [1, 2, 3]

    def test_quotes_become_ukrainian(self):
        srt = create_srt_from_json({"words": words_only('цитата "звідси" є')})
        assert "«звідси»" in srt

    def test_empty_input_is_empty_srt(self):
        assert create_srt_from_json({"words": []}).strip() == ""


# --- create_srt_from_json (polish mode, коротульки) ---

class TestCreateSrtPolish:
    def test_one_sentence_per_cue_no_final_periods(self):
        # Sentences long enough that neither is a "short tail" — those get
        # pulled into the previous cue by design (segment_words).
        srt = create_srt_from_json(
            {"words": words_only("Перше речення тут є довшим за інші. "
                                 "Друге речення теж вийшло довгим.")},
            polish=True)
        cues = parse_srt_content(srt)
        assert len(cues) == 2
        for c in cues:
            assert not c["text"].endswith(".")
            assert "\n" not in c["text"]  # Premiere wraps, not the bot

    def test_cue_never_ends_on_hanging_particle(self):
        srt = create_srt_from_json(
            {"words": words_only(
                "Ти з ним не стикаєшся не практикуєш бо часу на це просто немає")},
            max_chars=40, polish=True)
        for c in parse_srt_content(srt):
            assert c["text"].split()[-1] not in {"не", "бо", "або"}, c["text"]

    def test_editorial_text_rules_applied(self):
        srt = create_srt_from_json(
            {"words": words_only("Я раджу прочитати цю книгу всім людям")},
            polish=True)
        assert "книжку" in srt
        assert "книгу" not in srt


# --- get_thread_ts ---

class TestGetThreadTs:
    def test_public_share(self):
        info = {"shares": {"public": {"C1": [{"ts": "111.222"}]}}}
        assert get_thread_ts(info, "C1") == "111.222"

    def test_private_share(self):
        info = {"shares": {"private": {"C1": [{"ts": "333.444"}]}}}
        assert get_thread_ts(info, "C1") == "333.444"

    def test_other_channel_is_none(self):
        info = {"shares": {"public": {"C1": [{"ts": "111.222"}]}}}
        assert get_thread_ts(info, "C2") is None

    def test_no_shares_is_none(self):
        assert get_thread_ts({}, "C1") is None
