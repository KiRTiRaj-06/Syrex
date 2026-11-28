"""Offline microphone transcription and Windows speech synthesis."""
from __future__ import annotations

import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

from core import ROOT, Cancelled, JarvisError

PACKAGES = ROOT / ".voice_packages"
MODEL_PATH = ROOT / ".voice_models" / "vosk-model-small-en-us-0.15"
if str(PACKAGES) not in sys.path:
    sys.path.insert(0, str(PACKAGES))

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


class Listener:
    def __init__(self):
        self.model = None

    def prepare(self):
        try:
            import vosk
            import sounddevice
        except ImportError as exc:
            raise JarvisError("Voice setup is needed. Run Setup voice.cmd, then restart Jarvis.") from exc
        if not (MODEL_PATH / "ready").exists():
            raise JarvisError("The offline voice model is missing. Run Setup voice.cmd first.")
        if self.model is None:
            vosk.SetLogLevel(-1)
            self.model = vosk.Model(str(MODEL_PATH))
        return vosk, sounddevice

    def listen(self, cancel, finish, notify=lambda kind, text: None, max_seconds=20):
        """Listen once; close the microphone on every exit. No audio is saved."""
        if cancel.is_set():
            raise Cancelled("Voice input cancelled.")
        vosk, sd = self.prepare()
        if cancel.is_set():
            raise Cancelled("Voice input cancelled.")
        frames = queue.Queue(maxsize=60)
        overflow = threading.Event()

        def callback(data, count, timestamp, status):
            if status:
                overflow.set()
            try:
                frames.put_nowait(bytes(data))
            except queue.Full:
                overflow.set()

        try:
            device = sd.query_devices(kind="input")
            rate = int(device["default_samplerate"])
            recognizer = vosk.KaldiRecognizer(self.model, rate)
            with sd.RawInputStream(samplerate=rate, blocksize=int(rate * 0.1),
                                   channels=1, dtype="int16", callback=callback):
                notify("listening", "Listening... Speak a command, then pause.")
                started = time.monotonic()
                previous = ""
                while time.monotonic() - started < max_seconds:
                    if cancel.is_set():
                        raise Cancelled("Voice input cancelled.")
                    if finish.is_set():
                        break
                    if overflow.is_set():
                        raise JarvisError("Microphone audio was interrupted. Please try again.")
                    try:
                        data = frames.get(timeout=0.1)
                    except queue.Empty:
                        continue
                    if recognizer.AcceptWaveform(data):
                        text = json.loads(recognizer.Result()).get("text", "").strip()
                        if text:
                            if cancel.is_set():
                                raise Cancelled("Voice input cancelled.")
                            return text
                    else:
                        partial = json.loads(recognizer.PartialResult()).get("partial", "")
                        if partial and partial != previous:
                            notify("partial", partial)
                            previous = partial
                if cancel.is_set():
                    raise Cancelled("Voice input cancelled.")
                text = json.loads(recognizer.FinalResult()).get("text", "").strip()
                if text:
                    return text
                raise JarvisError("I didn't catch any speech. Click Talk and try again closer to the microphone.")
        except sd.PortAudioError as exc:
            raise JarvisError("Microphone unavailable. Check your default input device and Windows microphone permissions.") from exc
