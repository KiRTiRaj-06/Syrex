import json
import threading
import unittest
from unittest.mock import Mock, patch

from core import Cancelled, JarvisError
from voice import Listener, Speaker, SPEAK_SCRIPT, speech_text


class VoiceTests(unittest.TestCase):
    def test_speech_formatting_and_limit(self):
        result = speech_text('**Hello** [world](https://example.com) ```print("secret")```')
        self.assertIn("Hello world", result)
        self.assertNotIn("secret", result)
        self.assertNotIn("https://", result)
        self.assertTrue(speech_text("long " * 500).endswith("shown in the conversation."))

    def test_pre_cancelled_listener_never_opens_microphone(self):
        listener = Listener()
        cancel = threading.Event()
        cancel.set()
        with patch.object(listener, "prepare") as prepare:
            with self.assertRaises(Cancelled):
                listener.listen(cancel, threading.Event())
            prepare.assert_not_called()

    def make_audio(self, listener, cancel=None, silence=False):
        vosk, audio = Mock(), Mock()
        audio.PortAudioError = type("PortAudioError", (Exception,), {})
        audio.query_devices.return_value = {"default_samplerate": 16000}
        recognizer = vosk.KaldiRecognizer.return_value
        recognizer.AcceptWaveform.return_value = True
        recognizer.Result.return_value = json.dumps({"text": "open notepad"})
        recognizer.FinalResult.return_value = json.dumps({"text": ""})
        stream = Mock()

        def open_stream(**kwargs):
            stream.__enter__ = Mock(return_value=stream)
            stream.__exit__ = Mock(return_value=False)
            if cancel:
                cancel.set()
            if not silence:
                kwargs["callback"](b"\x00" * 3200, 1600, None, False)
            return stream
        audio.RawInputStream.side_effect = open_stream
        return vosk, audio, stream

    def test_transcription_closes_microphone(self):
        listener = Listener()
        vosk, audio, stream = self.make_audio(listener)
        with patch.object(listener, "prepare", return_value=(vosk, audio)):
            result = listener.listen(threading.Event(), threading.Event())
        self.assertEqual(result, "open notepad")
        stream.__exit__.assert_called_once()

    def test_cancel_during_capture_discards_command(self):
        listener = Listener()
        cancel = threading.Event()
        vosk, audio, stream = self.make_audio(listener, cancel=cancel)
        with patch.object(listener, "prepare", return_value=(vosk, audio)):
            with self.assertRaises(Cancelled):
                listener.listen(cancel, threading.Event())
        stream.__exit__.assert_called_once()

    def test_silence_never_creates_command(self):
        listener = Listener()
        vosk, audio, stream = self.make_audio(listener, silence=True)
        with patch.object(listener, "prepare", return_value=(vosk, audio)):
            with self.assertRaises(JarvisError):
                listener.listen(threading.Event(), threading.Event(), max_seconds=0)
        stream.__exit__.assert_called_once()

    @patch("voice.subprocess.Popen")
    def test_speech_passes_untrusted_text_as_data(self, popen):
        process = popen.return_value
        process.communicate.return_value = (None, b"")
        process.returncode = 0
        process.poll.return_value = 0
        finished = threading.Event()
        text = 'hello; $(Write-Output hacked)'
        Speaker().speak(text, lambda error: finished.set())
        self.assertTrue(finished.wait(2))
        args = popen.call_args.args[0]
        self.assertEqual(args[-1], SPEAK_SCRIPT)
        self.assertNotIn(text, args)
        self.assertEqual(process.communicate.call_args.args[0], text.encode())

    @patch("voice.subprocess.Popen")
    def test_stopping_speech_terminates_owned_player(self, popen):
        process = popen.return_value
        process.poll.return_value = None
        speaker = Speaker()
        speaker.process = process
        speaker.stop()
        process.terminate.assert_called_once()


if __name__ == "__main__":
    unittest.main()
