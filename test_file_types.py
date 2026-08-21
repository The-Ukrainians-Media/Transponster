"""Which uploads the bot agrees to transcribe.

This gate is the first thing every file meets, and when it says no the user
gets a flat refusal — so a wrong no is expensive. It went wrong once already:
WhatsApp voice notes arrive as .opus with no audio mimetype and were turned
away as "не аудіо і не відео".
"""
import unittest

from helpers import SUPPORTED_EXTENSIONS, file_too_large, is_audio_or_video


def slack_file(name, mimetype="application/octet-stream", **over):
    """A file payload shaped the way Slack sends one."""
    info = {"name": name, "mimetype": mimetype, "filetype": "binary", "size": 1024}
    info.update(over)
    return info


class AcceptsMediaTest(unittest.TestCase):
    def test_whatsapp_voice_note(self):
        # Slack shows these as "Binary": no mimetype help, extension only.
        self.assertTrue(is_audio_or_video(
            slack_file("WhatsApp Audio 2026-08-20 at 13.41.16.opus")))

    def test_telegram_voice_note(self):
        self.assertTrue(is_audio_or_video(slack_file("voice_message.oga")))

    def test_extension_case_is_ignored(self):
        self.assertTrue(is_audio_or_video(slack_file("VOICE.OPUS")))

    def test_every_supported_extension_is_accepted(self):
        # Guards the list itself: dropping an entry must fail loudly here.
        for ext in SUPPORTED_EXTENSIONS:
            self.assertTrue(is_audio_or_video(slack_file(f"інтерв'ю{ext}")), ext)

    def test_mimetype_alone_is_enough(self):
        # Anything Slack labels as media passes even on an unlisted extension.
        self.assertTrue(is_audio_or_video(slack_file("recording.weird", "audio/mpeg")))
        self.assertTrue(is_audio_or_video(slack_file("clip.weird", "video/mp4")))

    def test_missing_mimetype_falls_through_to_extension(self):
        self.assertTrue(is_audio_or_video({"name": "ep17.mp3"}))


class RefusesNonMediaTest(unittest.TestCase):
    def test_documents_are_refused(self):
        for name in ["нотатки.pdf", "розшифровка.docx", "дані.xlsx", "photo.jpg"]:
            self.assertFalse(is_audio_or_video(slack_file(name)), name)

    def test_extension_must_be_at_the_end(self):
        # "opusculum.docx" contains "opus" — matching loosely would accept it.
        for name in ["opusculum.docx", "mp3-плеєр.txt", "про .wav файли.pdf"]:
            self.assertFalse(is_audio_or_video(slack_file(name)), name)

    def test_nameless_payload_is_refused_not_fatal(self):
        self.assertFalse(is_audio_or_video({}))


class SizeLimitTest(unittest.TestCase):
    def test_under_the_limit_passes(self):
        self.assertFalse(file_too_large({"size": 999 * 1_000_000}))

    def test_over_the_limit_is_caught(self):
        self.assertTrue(file_too_large({"size": 1001 * 1_000_000}))

    def test_missing_size_is_not_too_large(self):
        self.assertFalse(file_too_large({}))


if __name__ == "__main__":
    unittest.main()
