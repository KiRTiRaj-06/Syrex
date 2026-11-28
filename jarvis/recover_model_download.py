"""Optional resumable fallback for the pinned Qwen3 4B model layer.

Use only if Ollama's native pull stalls. Downloads the same official registry blob
using Python HTTPS, validates each range, and verifies SHA-256 before installation.
"""
import concurrent.futures
import hashlib
import math
import time
import urllib.request

from core import ROOT

DIGEST = "3e4cb14174460404e7a233e531675303b2fbf7749c02f91864fe311ab6344e4f"
SIZE = 2497280480
CHUNK = 32 * 1024 * 1024
URL = "https://registry.ollama.ai/v2/library/qwen3/blobs/sha256:" + DIGEST
PARTS = ROOT / ".downloads" / "qwen3-4b"


def fetch(index):
    start = index * CHUNK
    end = min(SIZE, start + CHUNK) - 1
    expected = end - start + 1
    destination = PARTS / f"{index:03d}.part"
    if destination.exists() and destination.stat().st_size == expected:
        return expected
    for attempt in range(5):
        try:
            request = urllib.request.Request(URL, headers={"Range": f"bytes={start}-{end}"})
            with urllib.request.urlopen(request, timeout=45) as response:
                if response.status != 206 or response.headers.get("Content-Range") != f"bytes {start}-{end}/{SIZE}":
                    raise RuntimeError("The registry returned an unexpected range.")
                with destination.open("wb") as output:
                    remaining = expected
                    while remaining:
                        data = response.read(min(1024 * 1024, remaining))
                        if not data:
                            raise RuntimeError("The range transfer ended early.")
                        output.write(data)
                        remaining -= len(data)
            return expected
        except (OSError, RuntimeError):
            if attempt == 4:
                raise
            time.sleep(min(2 ** attempt, 8))


def main():
    target = ROOT / ".models" / "blobs" / ("sha256-" + DIGEST)
    if target.exists():
        with target.open("rb") as source:
            if hashlib.file_digest(source, "sha256").hexdigest() == DIGEST:
                print("Model layer already verified.", flush=True)
                return
    PARTS.mkdir(parents=True, exist_ok=True)
    count = math.ceil(SIZE / CHUNK)
    completed = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        for future in concurrent.futures.as_completed([pool.submit(fetch, i) for i in range(count)]):
            completed += future.result()
            print(f"Model layer: {completed / SIZE:.0%} ({completed / 1e6:.0f}/{SIZE / 1e6:.0f} MB)", flush=True)
    target.parent.mkdir(parents=True, exist_ok=True)
    assembling = target.with_suffix(".assembling")
    digest = hashlib.sha256()
    with assembling.open("wb") as output:
        for index in range(count):
            with (PARTS / f"{index:03d}.part").open("rb") as source:
                while data := source.read(1024 * 1024):
                    digest.update(data)
                    output.write(data)
    if digest.hexdigest() != DIGEST:
        assembling.unlink()
        # Remove these generated ranges so a retry cannot reuse corrupt data.
        for index in range(count):
            (PARTS / f"{index:03d}.part").unlink()
        raise RuntimeError("Model checksum mismatch; run recovery again to fetch fresh ranges.")
    assembling.replace(target)
    for index in range(count):
        (PARTS / f"{index:03d}.part").unlink()
    print("Model layer verified. Run setup_local.py to finish registration.", flush=True)


if __name__ == "__main__":
    main()
