"""Install locally hosted Whisper and project-local dependencies."""
import hashlib
import importlib.util
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REVISION = "536b0662742c02347bc0e980a01041f333bce120"
MODEL_SHA = "3e305921506d8872816023e4c273e75d2419fb89b24da97b4fe7bce14170d671"


def setup():
    packages = ROOT / ".speech_packages"
    sys.path.insert(0, str(packages))
    if any(importlib.util.find_spec(name) is None for name in ("faster_whisper", "sounddevice")):
        subprocess.run([sys.executable, "-m", "pip", "install", "--target", str(packages),
                        "-r", str(ROOT / "requirements-voice.txt")], check=True)
    target = ROOT / ".voice_models" / "whisper-small"
    target.mkdir(parents=True, exist_ok=True)
    for name in ("config.json", "tokenizer.json", "vocabulary.txt", "model.bin"):
        path = target / name
        if path.exists():
            if name != "model.bin":
                continue
            with path.open("rb") as source:
                if hashlib.file_digest(source, "sha256").hexdigest() == MODEL_SHA:
                    continue
        url = f"https://huggingface.co/Systran/faster-whisper-small/resolve/{REVISION}/{name}"
        temporary = path.with_suffix(path.suffix + ".download")
        print(f"Downloading {name} (Whisper model is about 484 MB)...", flush=True)
        with urllib.request.urlopen(url, timeout=60) as response, temporary.open("wb") as output:
            received = 0
            last = time.monotonic()
            while data := response.read(1024 * 1024):
                output.write(data)
                received += len(data)
                if time.monotonic() - last >= 5:
                    print(f"{name}: {received / 1e6:.0f} MB", flush=True)
                    last = time.monotonic()
        if name == "model.bin":
            with temporary.open("rb") as source:
                if hashlib.file_digest(source, "sha256").hexdigest() != MODEL_SHA:
                    raise RuntimeError("Voice model checksum mismatch. Run setup again.")
        temporary.replace(path)
    (target / "ready").write_text(REVISION, encoding="ascii")
    print("Whisper voice recognition is installed. Restart SYREX.", flush=True)


if __name__ == "__main__":
    setup()
