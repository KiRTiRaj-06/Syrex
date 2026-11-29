"""Offline microphone transcription and Windows speech synthesis."""
from __future__ import annotations

import os
import re
import subprocess
import threading
from pathlib import Path

from core import ROOT, Cancelled, SyrexError

# Input is data passed over stdin, never interpolated into this PowerShell program.
SPEAK_SCRIPT = """$ErrorActionPreference = 'Stop'
[Console]::InputEncoding = [System.Text.UTF8Encoding]::new()
$message = [Console]::In.ReadToEnd()
Add-Type -AssemblyName System.Speech
$speaker = [System.Speech.Synthesis.SpeechSynthesizer]::new()
try {
    $speaker.SetOutputToDefaultAudioDevice()
    $speaker.Speak($message)
} finally { $speaker.Dispose() }
"""


def speech_text(text):
    text = re.sub(r"```[\s\S]*?```", " Code is shown in the conversation. ", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"[*#`]+", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > 1600:
        text = text[:1600].rsplit(" ", 1)[0] + ". The rest is shown in the conversation."
    return text


class Speaker:
    def __init__(self):
        self.lock = threading.Lock()
        self.process = None
        self.generation = 0

    def stop(self):
        with self.lock:
            self.generation += 1
            if self.process and self.process.poll() is None:
                self.process.terminate()
                try:
                    self.process.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait(timeout=1)

    def speak(self, text, done=lambda error: None):
        self.stop()
        text = speech_text(text)
        with self.lock:
            generation = self.generation

        def run():
            error = None
            process = None
            try:
                with self.lock:
                    if generation != self.generation:
                        return
                    process = subprocess.Popen(
                        [str(Path(os.environ['WINDIR']) / 'System32' / 'WindowsPowerShell' / 'v1.0' / 'powershell.exe'),
                         "-NoProfile", "-NonInteractive", "-Command", SPEAK_SCRIPT],
                        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                        creationflags=subprocess.CREATE_NO_WINDOW)
                    self.process = process
                _, stderr = process.communicate(text.encode("utf-8"), timeout=240)
                if process.returncode:
                    error = "Windows could not speak the reply. Check your audio output device."
            except (OSError, subprocess.SubprocessError):
                error = "Speech playback failed. Check your Windows audio output device."
            finally:
                if process is not None and process.poll() is None:
                    process.kill()
                    process.wait()
                with self.lock:
                    current = generation == self.generation
                if current:
                    done(error)
        threading.Thread(target=run, daemon=True).start()



from speech_recognition import Listener
