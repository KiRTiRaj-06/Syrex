# Jarvis desktop assistant

A Windows prototype with text and voice commands, application launching, browser
search, on-demand live news, and local knowledge answers. No paid API key is required.
The text interface uses Python's standard library; optional offline voice uses Vosk
and sounddevice installed inside this project.

## Start

Double-click **Start Jarvis.cmd** in this folder. Python 3.11+ with Tkinter is required
(Python 3.13 and Tkinter are available on this computer).

For offline knowledge, double-click **Setup local AI.cmd** once. It reuses an
installed Ollama runtime when available, or downloads a SHA-256 verified portable
release, then downloads Qwen3 4B. Setup needs internet and about 2.5 GB of model
downloads (4.3 GB including the runtime). A portable install requires at least 11 GB
of free space during installation. Model files stay in `.models`; portable runtime
files stay in `.runtime`. Setup does not register
a Windows service or add a startup task. The app starts its runtime on
`127.0.0.1:11435` and stops a server it owns when you close it. If the app is already
open during setup, click **Check AI** after setup finishes.

## Commands

- `Open Notepad` or `Open Chrome`
- `Open browser and search for Python tutorials`
- `Search for black holes`
- `News`, `News India`, `News technology`, `News business`
- `News about space exploration` (opens browser news search)
- `Explain how a CPU works` (local model)
- `List apps` or `Help`

The Applications panel lists Start-menu apps; filter and double-click a name to
launch it. Names with multiple matches require a more specific command. Windows
receives an open request; Jarvis cannot yet verify that an app reached a ready state.

## Voice

Voice is set up on this computer. For a fresh installation, run **Setup voice.cmd**
once (internet required for approximately 55 MB of packages and model downloads),
then restart Jarvis. Dependencies are stored in `.voice_packages`, and the English
recognizer is stored in `.voice_models`. It uses the Windows default microphone
and default playback device.

1. Click **Talk** and wait for **Listening**.
2. Say an English command such as "open Notepad", then pause. The recognized text
   appears in the conversation and is submitted automatically.
3. Click **Done** to finish early, or **Stop** / Escape to discard the recording.
4. Leave **Speak replies** checked to hear responses. Uncheck it or click **Stop**
   to silence speech. Long replies are abbreviated aloud; the complete text remains
   visible.

Listening ends after one utterance or 20 seconds. Starting a new recording stops
speech playback first. Audio is processed locally in memory, never saved or sent
to a speech service. A recognized web-search command still sends its search terms
to your browser's search provider. There is no wake word or always-listening mode.
Recognition accuracy depends on accent, noise and microphone quality; use text to
correct a misheard command. The small recognition model currently supports English.
Spoken output uses the voice installed in Windows, whose language coverage can vary.

If the microphone is unavailable, check the default input device and Windows
microphone access for desktop apps. Jarvis does not change these settings.

## Behavior and limits

- App commands and local model answers work offline after setup. Browser searches
  and news require internet. The default browser controls its own privacy settings.
- BBC RSS headlines include publication time, retrieval time and clickable source
  links. They are fetched on request; this is not continuous breaking-news monitoring.
  A publisher may delay its feed. Topic-specific news opens search results rather
  than summarizing unread articles.
- The local model may make mistakes and its learned knowledge is not current news.
  It receives recent general-chat turns but cannot execute commands. Explicit app,
  search, and news commands use separate handlers. Command phrasing is currently
  English; general model answers can use other languages.
- Model answers appear when complete. The first question after launch can take
  longer while model weights load into GPU memory.
- Chat history is memory-only, limited to six recent exchanges. Clear conversation
  or closing the app removes it. Ollama writes operational logs to `ollama.log` and
  may create its normal local runtime identity files in the Windows user profile.
- Stop discards an in-progress answer when the next response arrives; an outstanding
  network read can take up to its timeout. It cannot undo an app or browser already
  opened. Closing the app stops its owned model service.
- Wake-word listening, arbitrary website interaction, persistent memory, automatic
  startup and background alerts are not implemented in this version.

## Checks

Run `python -m unittest -v` from this folder. Tests cover routing, app-launch
constraints, URL encoding, RSS parsing, cancellation and local-model streaming.

If the native model download repeatedly stalls, close setup and run
`python recover_model_download.py`, then `python setup_local.py`. The recovery
helper downloads the pinned Qwen3 4B model layer from the same official registry,
resumes completed ranges, and verifies SHA-256 before installing it. It can need
about 5 GB of temporary space in addition to an interrupted native download.

## References

- [Ollama Windows standalone runtime](https://docs.ollama.com/windows)
- [Ollama chat API](https://docs.ollama.com/api/chat)
- [Qwen3 4B model](https://ollama.com/library/qwen3:4b)
- [BBC world RSS](https://feeds.bbci.co.uk/news/world/rss.xml)
- [Vosk offline recognition models](https://alphacephei.com/vosk/models)
- [Windows speech synthesis](https://learn.microsoft.com/en-us/dotnet/api/system.speech.synthesis.speechsynthesizer)
