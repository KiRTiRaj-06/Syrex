# SYREX desktop assistant

A Windows prototype with text and voice commands, application launching, browser
search, on-demand live news, and local knowledge answers. No paid API key is required.
The text interface uses Python's standard library; offline voice uses Whisper Small
through faster-whisper and sounddevice installed inside this project.

## Start

Double-click **Start SYREX.cmd** in this folder. Python 3.11+ with Tkinter is required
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
- `Open ChatGPT`, then `Open new chat`
- `Write prompt "What is the best AI today?"`, then `Send prompt`
- `Open new chat and write prompt "What is the best AI today?"`
- `Find on this page Claude`
- `Search this website for Claude description`
- `Type in the search bar Claude description`
- `What page is open`
- `Open browser and search for Python tutorials`
- `Search for black holes`
- `News`, `News India`, `News technology`, `News business`
- `News about space exploration` (opens browser news search)
- `Explain how a CPU works` (local model)
- `List apps` or `Help`

The Applications panel lists Start-menu apps; filter and double-click a name to
launch it. Names with multiple matches require a more specific command. Windows
receives an open request; Syrex cannot yet verify that an app reached a ready state.

## Browser control (one-time extension setup)

Click **Browser setup** in SYREX to build the locally paired extension and open the
step-by-step installation guide. Chrome, Edge and Brave use
`.browser_extension/chromium`; a development Firefox package is also generated at
`.browser_extension/firefox`, but has not been verified in the user's Firefox.
The Chromium extension is tested end-to-end in an isolated browser using fixture
pages, not a signed-in ChatGPT account. Actual websites may change their controls.

The extension must be enabled by the user in each browser to control existing tabs.
Keep SYREX running. The most recently focused linked browser is selected; **Use this
tab** in the extension popup makes the selection explicit. Each action binds to a
specific tab and URL; a changed page is rejected before applying the action.

ChatGPT prompts are drafted without submitting. Only **Send prompt** submits an
unchanged draft written by SYREX in the same tab. Existing unrelated drafts are not
overwritten. Sign-in, permission dialogs and CAPTCHAs require the user's interaction.
This first integration targets the ChatGPT website, not the native ChatGPT app.

**Find on this page** does a literal, case-insensitive search of visible text already
loaded in the main document, and returns short excerpts. It is not semantic page
question answering and does not search unloaded content, PDFs, or embedded frames.
**Search this website** fills an identifiable visible search field and submits its
form. If several fields match, click the intended search field and retry. Custom
search widgets without a form may need a manual Enter or Search click. Ordinary
**Search for ...** still opens a web search; say **Find ...** for the current page.

The bridge listens only on `127.0.0.1:11436`, requires a random pairing secret and
rejects ordinary webpage origins. Browsers cannot enqueue arbitrary commands.
There is no arbitrary script or shell execution API. The secret stays in the desktop
pairing file and extension background; it is not passed to webpage scripts.
The extension sends current-tab metadata and requested results to this local bridge.
It stores draft text only in browser session storage, not persistent storage. It does
not send page content to the local LLM or another AI service automatically. Explicit
website searches and ChatGPT submissions naturally go to the chosen website.

Do not share `.browser_token` or `.browser_extension`; both are excluded from Git.
Share source from `browser_extension` instead. Run `python build_browser_extension.py`
after source changes, then Reload the installed extension. The original `jarvis`
directory is retained so existing models and launcher paths continue working.

## Voice

The upgraded voice model is installed on this computer. For a fresh installation,
run **Setup voice.cmd** (internet needed for the approximately 484 MB model plus
dependencies), then restart SYREX. The pinned model weights are SHA-256 checked.
Dependencies live in `.speech_packages`; the model is `.voice_models/whisper-small`.
Whisper uses CPU int8 inference with up to four threads; the knowledge model can
continue using the GPU. Recognition requires no internet after setup.

1. Open **Voice settings** to choose the microphone you actually speak into.
   Headphones used for playback do not necessarily supply the input microphone.
2. Click **Talk** and wait for **Listening**. The bar above the voice controls shows
   microphone level, not a recognition-confidence score.
3. Speak a complete English command. By default, recording finishes about two
   seconds after detected speech ends; click **Done** to finish sooner.
4. The full phrase is transcribed locally and placed in the message box. Review or
   edit it, then press **Send**. Automatic execution is off by default. Enable
   **Run recognized commands automatically** in Voice settings if preferred.
5. **Stop** / Escape discards recording or transcription. During model inference,
   cancellation suppresses the result as soon as inference returns. **Speak replies**
   controls spoken output, and Stop also silences playback.

Voice settings also offers a 1–4 second pause tolerance and **Keep listening until
I click Done**, useful for longer prompts. All recordings are limited to 30 seconds.
Settings are saved in `voice_settings.json`; audio and transcripts are not saved.
The capture pipeline keeps the whole phrase, resamples when needed, applies bounded
level normalization, and rejects recordings without detected speech. It includes
recognition hints for names such as SYREX, ChatGPT, and Claude. Automatically added
sentence-ending periods are removed from unquoted page-find/search commands, while
prompt text is preserved.

Starting a new recording stops speech playback first. Audio is processed locally
in memory, never sent to a speech service. Executing a recognized web-search command
still sends its search terms to the chosen search provider. There is no wake word
or always-listening mode. Recognition can still make errors, particularly with noise,
accents, or unfamiliar names; review the transcript to correct them. Commands and
transcription currently use English. Spoken output uses the installed Windows voice.

If the microphone is unavailable, check the default input device and Windows
microphone access for desktop apps. Syrex does not change these settings.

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
constraints, URL encoding, RSS parsing, voice, cancellation, model responses and
the authenticated browser bridge. Network restrictions must allow loopback for
the bridge tests. `python verify_browser_integration.py` runs the opt-in headless
extension tests using the project-local Playwright package and Chromium installation.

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
- [Faster Whisper](https://github.com/SYSTRAN/faster-whisper)
- [Whisper Small model](https://huggingface.co/Systran/faster-whisper-small)
- [Windows speech synthesis](https://learn.microsoft.com/en-us/dotnet/api/system.speech.synthesis.speechsynthesizer)
