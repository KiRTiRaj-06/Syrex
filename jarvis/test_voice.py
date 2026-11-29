import json
import threading
import unittest
from unittest.mock import Mock, patch

from core import Cancelled, SyrexError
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

    def test_done_retains_audio_and_closes_microphone(self):
        import numpy as np
        listener = Listener()
        sd = Mock()
        sd.PortAudioError = type("PortAudioError", (Exception,), {})
        sd.query_devices.return_value = {"default_samplerate":16000}
        stream = Mock()
        stream.__enter__ = Mock(return_value=stream)
        stream.__exit__ = Mock(return_value=False)
        finish = threading.Event()
        def open_stream(**kwargs):
            kwargs["callback"](b"\x01\x00" * 1600,1600,None,False)
            finish.set()
            return stream
        sd.RawInputStream.side_effect = open_stream
        with patch.object(listener,"prepare",return_value=(np,sd)), patch.object(listener,"transcribe",return_value="Open Notepad") as transcribe:
            result=listener.listen(threading.Event(),finish)
        self.assertEqual(result,"Open Notepad")
        self.assertEqual(len(transcribe.call_args.args[0]),1600)
        stream.__exit__.assert_called_once()

    def test_cancel_during_capture_discards_command(self):
        import numpy as np
        listener=Listener()
        sd=Mock()
        sd.PortAudioError=type("PortAudioError",(Exception,),{})
        stream=Mock()
        stream.__enter__=Mock(return_value=stream)
        stream.__exit__=Mock(return_value=False)
        cancel=threading.Event()
        def open_stream(**kwargs):
            cancel.set()
            return stream
        sd.RawInputStream.side_effect=open_stream
        with patch.object(listener,"prepare",return_value=(np,sd)), patch.object(listener,"transcribe") as transcribe:
            with self.assertRaises(Cancelled):
                listener.listen(cancel,threading.Event())
            transcribe.assert_not_called()
        stream.__exit__.assert_called_once()

    def test_silence_never_reaches_transcription_model(self):
        import numpy as np
        listener=Listener()
        listener.model=Mock()
        with patch.object(listener,"prepare",return_value=(np,Mock())), patch("speech_recognition.speech_regions",return_value=[]):
            with self.assertRaises(SyrexError):
                listener.transcribe(np.zeros(16000,dtype=np.float32),16000,threading.Event())
        listener.model.transcribe.assert_not_called()

    def test_short_pause_does_not_cut_off_utterance(self):
        from speech_recognition import pause_finished
        self.assertFalse(pause_finished([{"start":0,"end":16000}],32000,2.0))
        self.assertTrue(pause_finished([{"start":0,"end":16000}],48000,2.0))
        self.assertFalse(pause_finished([{"start":0,"end":16000},{"start":32000,"end":64000}],80000,2.0))

    def test_resampling_preserves_duration_and_signal(self):
        import numpy as np
        from speech_recognition import resample_audio
        signal=np.sin(np.arange(48000)*2*np.pi*440/48000).astype(np.float32)*.1
        result=resample_audio(signal,48000)
        self.assertEqual(len(result),16000)
        self.assertGreater(float(np.max(np.abs(result))),.09)

    def test_missing_selected_device_does_not_silently_switch(self):
        from speech_recognition import resolve_device
        with patch("speech_recognition.input_devices",return_value=[]):
            with self.assertRaises(SyrexError):
                resolve_device("Missing headset")

    def test_voice_punctuation_does_not_break_page_find(self):
        from speech_recognition import clean_voice_command
        self.assertEqual(clean_voice_command("Find on this page Claude."), "Find on this page Claude")
        self.assertEqual(clean_voice_command('Find on this page "Claude."'), 'Find on this page "Claude."')
        self.assertEqual(clean_voice_command("Write prompt Hello."), "Write prompt Hello.")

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
