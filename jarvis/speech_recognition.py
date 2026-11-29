"""Whole-utterance offline Whisper recognition with microphone diagnostics."""
from __future__ import annotations

import json
import math
import os
import queue
import sys
import threading
import time
from pathlib import Path

from core import ROOT, Cancelled, SyrexError, route

PACKAGES = ROOT / ".speech_packages"
if str(PACKAGES) not in sys.path:
    sys.path.insert(0, str(PACKAGES))
MODEL_PATH = ROOT / ".voice_models" / "whisper-small"
SETTINGS_PATH = ROOT / "voice_settings.json"
DEFAULTS = {"microphone": "Default Windows microphone", "pause_seconds": 2.0,
            "manual_finish": False, "auto_send": False}


def load_settings():
    try:
        raw = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return dict(DEFAULTS)
        result = dict(DEFAULTS)
        if isinstance(raw.get("microphone"), str):
            result["microphone"] = raw["microphone"][:250]
        for name in ("manual_finish", "auto_send"):
            if isinstance(raw.get(name), bool):
                result[name] = raw[name]
        pause = raw.get("pause_seconds", 2.0)
        if isinstance(pause, (float, int)) and math.isfinite(pause):
            result["pause_seconds"] = min(4.0, max(1.0, float(pause)))
        return result
    except (OSError, ValueError):
        return dict(DEFAULTS)


def save_settings(settings):
    temporary = SETTINGS_PATH.with_suffix(".tmp")
    temporary.write_text(json.dumps(settings, indent=2), encoding="utf-8")
    temporary.replace(SETTINGS_PATH)


def audio_modules():
    try:
        import numpy as np
        import sounddevice as sd
        return np, sd
    except ImportError as exc:
        raise SyrexError("Voice upgrade is needed. Run Setup voice.cmd and restart SYREX.") from exc


def input_devices():
    _, sd = audio_modules()
    apis = sd.query_hostapis()
    found = []
    for index, device in enumerate(sd.query_devices()):
        if device["max_input_channels"] <= 0 or device["name"].startswith(("Microsoft Sound Mapper", "Primary Sound Capture")):
            continue
        label = f"{device['name']} [{apis[device['hostapi']]['name']}]"
        found.append({"label": label, "id": index})
    return found


def resolve_device(label):
    if label == DEFAULTS["microphone"]:
        return None
    matches = [device for device in input_devices() if device["label"] == label]
    if len(matches) != 1:
        raise SyrexError("The selected microphone is unavailable. Choose an input in Voice settings.")
    return matches[0]["id"]


def resample_audio(audio, rate):
    import numpy as np
    if rate == 16000:
        return np.ascontiguousarray(audio, dtype=np.float32)
    import av
    frame = av.AudioFrame.from_ndarray(np.asarray(audio, dtype=np.float32)[None, :], format="flt", layout="mono")
    frame.sample_rate = rate
    converter = av.AudioResampler(format="flt", layout="mono", rate=16000)
    frames = converter.resample(frame) + converter.resample(None)
    return np.concatenate([frame.to_ndarray().reshape(-1) for frame in frames]).astype(np.float32)


def speech_regions(audio):
    from faster_whisper.vad import get_speech_timestamps, VadOptions
    return get_speech_timestamps(audio, VadOptions(threshold=.45, min_speech_duration_ms=200,
                                                  min_silence_duration_ms=300, speech_pad_ms=100))


def pause_finished(regions, samples, pause_seconds):
    return bool(regions and (samples - regions[-1]["end"]) / 16000 >= pause_seconds)


def clean_voice_command(text):
    # Whisper supplies sentence punctuation; a period should not become part of a
    # page-find query. Preserve quoted literals, prompts and ordinary chat verbatim.
    if route(text)[0] in {"find_page", "search_site", "write_search"} and text.endswith("."):
        return text[:-1].rstrip()
    return text


class Listener:
    def __init__(self):
        self.model = None
        self.model_lock = threading.Lock()

    def prepare(self):
        np, sd = audio_modules()
        if not (MODEL_PATH / "ready").exists():
            raise SyrexError("The upgraded voice model is missing. Run Setup voice.cmd, then restart SYREX.")
        with self.model_lock:
            if self.model is None:
                from faster_whisper import WhisperModel
                self.model = WhisperModel(str(MODEL_PATH), device="cpu", compute_type="int8",
                                          cpu_threads=min(4, os.cpu_count() or 2), local_files_only=True)
                speech_regions(np.zeros(16000, dtype=np.float32))
        return np, sd

    def transcribe(self, audio, rate, cancel):
        if cancel.is_set():
            raise Cancelled("Voice input cancelled.")
        np, _ = self.prepare()
        audio = resample_audio(audio, rate)
        if len(audio) < 4000 or not speech_regions(audio):
            raise SyrexError("No clear speech detected. Check the mic level or select a closer microphone in Voice settings.")
        # Modest normalization helps quiet recordings without unlimited noise amplification.
        peak = float(np.max(np.abs(audio)))
        if peak > 0:
            audio = audio * min(4.0, .8 / peak)
        segments, _ = self.model.transcribe(audio, language="en", beam_size=5, temperature=0.0,
            condition_on_previous_text=False, vad_filter=True,
            vad_parameters={"threshold": .45, "min_speech_duration_ms": 200,
                            "min_silence_duration_ms": 500, "speech_pad_ms": 300},
            hotwords="SYREX, ChatGPT, Claude, Notepad, Google Chrome, Microsoft Edge, Brave",
            no_speech_threshold=.6, log_prob_threshold=-1.0)
        parts = []
        for segment in segments:
            if cancel.is_set():
                raise Cancelled("Voice input cancelled.")
            if segment.no_speech_prob > .6 and segment.avg_logprob < -1.0:
                continue
            parts.append(segment.text.strip())
        if cancel.is_set():
            raise Cancelled("Voice input cancelled.")
        text = " ".join(filter(None, parts)).strip()
        if not text:
            raise SyrexError("I couldn't transcribe that clearly. Try speaking a complete sentence closer to the microphone.")
        return clean_voice_command(text)

    def listen(self, cancel, finish, notify=lambda kind, text: None, max_seconds=30, settings=None):
        if cancel.is_set():
            raise Cancelled("Voice input cancelled.")
        settings = dict(settings or DEFAULTS)
        np, sd = self.prepare()
        if cancel.is_set():
            raise Cancelled("Voice input cancelled.")
        device_id = resolve_device(settings["microphone"])
        chunks = queue.Queue(maxsize=100)
        overflow = threading.Event()

        def callback(data, count, timestamp, status):
            if status:
                overflow.set()
            try:
                chunks.put_nowait(bytes(data))
            except queue.Full:
                overflow.set()

        try:
            device = sd.query_devices(device_id, "input")
            rate = 16000
            try:
                sd.check_input_settings(device=device_id, samplerate=rate, channels=1, dtype="int16")
            except sd.PortAudioError:
                rate = int(device["default_samplerate"])
            recordings = []
            with sd.RawInputStream(device=device_id, samplerate=rate, blocksize=int(rate * .05),
                                   channels=1, dtype="int16", callback=callback):
                notify("listening", "Listening... Speak naturally, then pause or click Done.")
                started = time.monotonic()
                next_check = .5
                captured_seconds = 0.0
                while time.monotonic() - started < max_seconds:
                    if cancel.is_set():
                        raise Cancelled("Voice input cancelled.")
                    if overflow.is_set():
                        raise SyrexError("Microphone audio was interrupted. Try again with fewer background apps running.")
                    if finish.is_set():
                        # Keep the last queued syllables when Done is clicked.
                        while not chunks.empty():
                            recordings.append(chunks.get_nowait())
                        break
                    try:
                        data = chunks.get(timeout=.1)
                    except queue.Empty:
                        continue
                    recordings.append(data)
                    block = np.frombuffer(data, dtype=np.int16).astype(np.float32) / 32768
                    captured_seconds += len(block) / rate
                    rms = float(np.sqrt(np.mean(block * block))) if len(block) else 0
                    db = 20 * math.log10(max(rms, 1e-6))
                    notify("level", max(0, min(100, (db + 60) / 60 * 100)))
                    if captured_seconds >= next_check:
                        if not settings["manual_finish"]:
                            audio = np.frombuffer(b"".join(recordings), dtype=np.int16).astype(np.float32) / 32768
                            converted = resample_audio(audio, rate)
                            regions = speech_regions(converted)
                            if pause_finished(regions, len(converted), settings["pause_seconds"]):
                                break
                        next_check = captured_seconds + .5
                # Include any buffered final audio at the recording time limit.
                while not chunks.empty():
                    recordings.append(chunks.get_nowait())
            if cancel.is_set():
                raise Cancelled("Voice input cancelled.")
            if not recordings:
                raise SyrexError("No audio captured. Click Talk and speak after Listening appears.")
            notify("transcribing", "Transcribing locally with Whisper...")
            audio = np.frombuffer(b"".join(recordings), dtype=np.int16).astype(np.float32) / 32768
            return self.transcribe(audio, rate, cancel)
        except sd.PortAudioError as exc:
            raise SyrexError("Microphone unavailable. Select a microphone in Voice settings and check Windows microphone access.") from exc
