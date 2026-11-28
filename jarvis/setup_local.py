"""Install a checksum-verified portable runtime and download the local model."""
import hashlib
import json
import shutil
import sys
import time
import urllib.request
import zipfile

from core import MODEL, OLLAMA, ROOT, model_names
from local_runtime import LocalRuntime, runtime_executable

VERSION = "v0.40.19"
URL = f"https://github.com/ollama/ollama/releases/download/{VERSION}/ollama-windows-amd64.zip"
SHA256 = "0114b9f103d783b96f14390cf7f11d0fa360040b3ee9941f370fdee503cca308"


def setup():
    runtime = ROOT / ".runtime"
    downloads = ROOT / ".downloads"
    downloads.mkdir(exist_ok=True)
    archive = downloads / "ollama-windows-amd64.zip"
    existing = runtime_executable()
    if existing:
        print(f"Using installed runtime: {existing}", flush=True)
    else:
        if shutil.disk_usage(ROOT).free < 11 * 1024**3:
            raise RuntimeError("At least 11 GB of free disk space is needed for download and extraction.")
        if not archive.exists():
            print("Downloading official Ollama runtime (about 1.7 GB)…", flush=True)
            temporary = archive.with_suffix(".part")
            with urllib.request.urlopen(URL, timeout=60) as response, temporary.open("wb") as output:
                total = int(response.headers.get("Content-Length", 0))
                received, last = 0, 0
                while chunk := response.read(1024 * 1024):
                    output.write(chunk)
                    received += len(chunk)
                    if time.monotonic() - last >= 5:
                        print(f"Runtime: {received / 1e6:.0f} / {total / 1e6:.0f} MB", flush=True)
                        last = time.monotonic()
            temporary.replace(archive)
        print("Verifying runtime SHA-256…", flush=True)
        with archive.open("rb") as file:
            digest = hashlib.file_digest(file, "sha256").hexdigest()
        if digest != SHA256:
            archive.unlink()
            raise RuntimeError("Runtime checksum did not match. Run setup again to download a fresh copy.")
        print("Extracting runtime…", flush=True)
        runtime.mkdir(exist_ok=True)
        with zipfile.ZipFile(archive) as bundle:
            for member in bundle.infolist():
                destination = (runtime / member.filename).resolve()
                if not destination.is_relative_to(runtime.resolve()):
                    raise RuntimeError("Unsafe archive path.")
            bundle.extractall(runtime)
        (runtime / "ready").write_text(VERSION, encoding="utf-8")
        archive.unlink()

    service = LocalRuntime()
    try:
        service.start()
        if MODEL in model_names():
            print(f"{MODEL} is already installed.", flush=True)
            return
        print(f"Downloading {MODEL} (about 2.5 GB; interrupted downloads can resume)…", flush=True)
        request = urllib.request.Request(OLLAMA + "/api/pull",
            data=json.dumps({"model": MODEL, "stream": True}).encode(),
            headers={"Content-Type": "application/json"})
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        last, previous = 0, ""
        with opener.open(request, timeout=180) as response:
            for line in response:
                if not line.strip():
                    continue
                event = json.loads(line)
                if event.get("error"):
                    raise RuntimeError(event["error"])
                status = event.get("status", "")
                if status != previous or time.monotonic() - last >= 5:
                    total = event.get("total", 0)
                    progress = f" {event.get('completed', 0) / total:.0%}" if total else ""
                    print(status + progress, flush=True)
                    previous, last = status, time.monotonic()
        if MODEL not in model_names():
            raise RuntimeError("Model download did not complete. Run setup again to resume.")
        print("Local AI is ready. Open Jarvis and click Check AI.", flush=True)
    finally:
        service.close()


if __name__ == "__main__":
    try:
        setup()
    except (Exception, KeyboardInterrupt) as exc:
        print(f"Setup stopped: {exc}\nYou can run setup again to retry.", file=sys.stderr)
        sys.exit(1)
