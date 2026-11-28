"""Install offline voice dependencies and the small English recognizer locally."""
import importlib.util
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MODEL_NAME = "vosk-model-small-en-us-0.15"


def setup():
    packages = ROOT / ".voice_packages"
    sys.path.insert(0, str(packages))
    if any(importlib.util.find_spec(name) is None for name in ("vosk", "sounddevice")):
        subprocess.run([sys.executable, "-m", "pip", "install", "--target", str(packages),
                        "-r", str(ROOT / "requirements-voice.txt")], check=True)
    models = ROOT / ".voice_models"
    destination = models / MODEL_NAME
    if not (destination / "ready").exists():
        models.mkdir(exist_ok=True)
        archive = models / (MODEL_NAME + ".zip")
        print("Downloading the offline English voice model (about 40 MB)...", flush=True)
        request = urllib.request.Request(f"https://alphacephei.com/vosk/models/{MODEL_NAME}.zip")
        with urllib.request.urlopen(request, timeout=60) as response, archive.open("wb") as output:
            while data := response.read(1024 * 1024):
                output.write(data)
        with zipfile.ZipFile(archive) as bundle:
            for member in bundle.infolist():
                if not (models / member.filename).resolve().is_relative_to(models.resolve()):
                    raise RuntimeError("Unsafe archive path")
            bundle.extractall(models)
        if not (destination / "am" / "final.mdl").exists():
            raise RuntimeError("The voice model archive was incomplete.")
        (destination / "ready").write_text(MODEL_NAME, encoding="utf-8")
        archive.unlink()
    print("Offline voice is ready. Restart Jarvis to use Talk and spoken replies.", flush=True)


if __name__ == "__main__":
    setup()
