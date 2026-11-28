"""Manage a project-local Ollama runtime on a dedicated loopback port."""
import os
import shutil
import subprocess
import threading
import time

from core import ROOT, JarvisError, request_json
from pathlib import Path


def runtime_executable():
    portable = ROOT / ".runtime" / "ollama.exe"
    if portable.exists() and (ROOT / ".runtime" / "ready").exists():
        return portable
    installed = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe"
    if installed.exists():
        return installed
    found = shutil.which("ollama")
    return Path(found) if found else None


class LocalRuntime:
    def __init__(self):
        self.process = None
        self.lock = threading.Lock()
        self.closed = False

    def start(self):
        with self.lock:
            if self.closed:
                raise JarvisError("Jarvis is closing.")
            try:
                request_json("/api/tags", timeout=1)
                return
            except OSError:
                pass
            executable = runtime_executable()
            if executable is None:
                raise JarvisError("Local AI setup is needed.")
            env = os.environ.copy()
            env.update(OLLAMA_HOST="127.0.0.1:11435", OLLAMA_MODELS=str(ROOT / ".models"),
                       OLLAMA_NO_CLOUD="1")
            if self.process is None or self.process.poll() is not None:
                with (ROOT / "ollama.log").open("ab") as log:
                    self.process = subprocess.Popen([str(executable), "serve"], env=env,
                        stdout=log, stderr=log, creationflags=subprocess.CREATE_NO_WINDOW)
            for _ in range(40):
                try:
                    request_json("/api/tags", timeout=1)
                    return
                except OSError:
                    if self.process.poll() is not None:
                        break
                    time.sleep(0.25)
            raise JarvisError("Local AI could not start. See ollama.log in the Jarvis folder.")

    def close(self):
        with self.lock:
            self.closed = True
            if self.process is not None and self.process.poll() is None:
                # Also stop model runner children, without touching another Ollama instance.
                subprocess.run([str(Path(os.environ["WINDIR"]) / "System32" / "taskkill.exe"),
                                "/PID", str(self.process.pid), "/T", "/F"],
                               capture_output=True, timeout=10,
                               creationflags=subprocess.CREATE_NO_WINDOW)
                try:
                    self.process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self.process.kill()

