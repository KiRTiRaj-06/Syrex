"""Syrex desktop UI with optional offline voice input and spoken replies."""
import os
import queue
import subprocess
import threading
import tkinter as tk
from tkinter import messagebox, ttk
from tkinter.scrolledtext import ScrolledText

from core import Assistant, Cancelled, SyrexError, MODEL, ROOT, model_names, open_url
from local_runtime import LocalRuntime
from voice import Listener, Speaker
from browser_bridge import BrowserBridge
from speech_recognition import load_settings, save_settings, input_devices

BG = "#0c1220"
PANEL = "#141e30"
INK = "#e2eaf7"
MUTED = "#a1b1c9"
ACCENT = "#64dfcf"


class SyrexWindow:
    def __init__(self, root):
        self.root = root
        self.browser = BrowserBridge()
        self.assistant = Assistant(browser=self.browser)
        self.runtime = LocalRuntime()
        self.events = queue.Queue()
        self.cancel = threading.Event()
        self.busy = False
        self.streamed = False
        self.job = 0
        self.link_count = 0
        self.listener = Listener()
        self.voice_settings = load_settings()
        self.voice_dialog = None
        self.speaker = Speaker()
        self.listening = False
        self.speaking = False
        self.listen_id = 0
        self.speech_id = 0
        self.listen_cancel = threading.Event()
        self.listen_finish = threading.Event()
        self.browser_tick = 0
        root.title("SYREX · Your desktop assistant")
        root.geometry("1100x760")
        root.minsize(850, 600)
        root.configure(bg=BG)
        root.protocol("WM_DELETE_WINDOW", self.close)
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TCombobox", fieldbackground=PANEL, foreground=INK)

        sidebar = tk.Frame(root, bg=PANEL, width=250, padx=22, pady=24)
        sidebar.pack(side="left", fill="y")
        sidebar.pack_propagate(False)
        self.label(sidebar, "S Y R E X", font=("Segoe UI", 23, "bold"), fg=ACCENT).pack(anchor="w")
        self.label(sidebar, "DESKTOP ASSISTANT / V0.4", font=("Segoe UI", 8), fg=MUTED).pack(anchor="w", pady=(3, 24))
        self.label(sidebar, "QUICK ACTIONS", fg=MUTED).pack(anchor="w", pady=(0, 10))
        for label, command in [("Open browser", "open browser"), ("World headlines", "news"),
                               ("Technology news", "news technology"), ("What can I ask?", "help")]:
            self.button(sidebar, label, lambda c=command: self.submit(c)).pack(fill="x", pady=4)
        self.label(sidebar, "APPLICATIONS", fg=MUTED).pack(anchor="w", pady=(24, 10))
        self.app_filter = tk.StringVar()
        app_entry = tk.Entry(sidebar, textvariable=self.app_filter, bg=BG, fg=INK,
                             insertbackground=INK, relief="flat", font=("Segoe UI", 10))
        app_entry.pack(fill="x", ipady=7)
        self.app_filter.trace_add("write", self.filter_apps)
        self.app_list = tk.Listbox(sidebar, bg=PANEL, fg=INK, selectbackground="#2c5261",
                                   relief="flat", borderwidth=0, font=("Segoe UI", 10), height=10)
        self.app_list.pack(fill="both", expand=True, pady=8)
        self.app_list.bind("<Double-Button-1>", self.open_selected)
        self.button(sidebar, "Open selected app", self.open_selected).pack(fill="x", pady=4)
        self.button(sidebar, "Refresh applications", self.discover).pack(fill="x", pady=4)

        main = tk.Frame(root, bg=BG, padx=26, pady=24)
        main.pack(side="right", fill="both", expand=True)
        main.columnconfigure(0, weight=1)
        main.rowconfigure(4, weight=1)
        self.label(main, "What shall we do?", bg=BG, font=("Segoe UI", 24, "bold")).grid(row=0, column=0, sticky="w")
        self.label(main, "Local knowledge. Useful actions. Fresh headlines.", bg=BG, fg=MUTED).grid(row=1, column=0, sticky="w", pady=(5, 14))
        controls = tk.Frame(main, bg=BG)
        controls.grid(row=2, column=0, sticky="ew", pady=(0, 14))
        self.ai_status = self.label(controls, "Checking local AI…", bg=BG, fg=ACCENT)
        self.ai_status.pack(side="left")
        self.button(controls, "Check AI", self.check_ai).pack(side="right", padx=(6, 0))
        self.button(controls, "Set up local AI", self.setup).pack(side="right")
        browser_bar = tk.Frame(main, bg=BG)
        browser_bar.grid(row=3, column=0, sticky="ew", pady=(0, 10))
        self.browser_status = self.label(browser_bar, "Browser link · Starting...", bg=BG, fg=MUTED)
        self.browser_status.pack(side="left")
        self.button(browser_bar, "Browser setup", self.browser_setup).pack(side="right")
        self.chat = ScrolledText(main, bg=PANEL, fg=INK, insertbackground=INK, relief="flat",
                                 wrap="word", height=10, padx=18, pady=18, font=("Segoe UI", 11), state="disabled")
        self.chat.grid(row=4, column=0, sticky="nsew")
        self.chat.tag_configure("speaker", foreground=ACCENT, font=("Segoe UI", 10, "bold"))
        self.chat.tag_configure("muted", foreground=MUTED)
        self.append("SYREX\n", "speaker")
        self.append("Ready when you are. Try ‘open Notepad’, ‘search for astronomy’, or ‘news’.\n\n"
                    "Click Talk, speak a complete English command, then pause or click Done. Review the transcript in the message box and press Send. Voice settings lets you choose a microphone or enable automatic sending.\n\n")
        self.status = self.label(main, "Ready · Type a message or click Talk", bg=BG, fg=MUTED)
        self.status.grid(row=5, column=0, sticky="w", pady=(12, 8))
        compose = tk.Frame(main, bg=BG)
        compose.grid(row=6, column=0, sticky="ew")
        self.input = tk.Entry(compose, bg=PANEL, fg=INK, insertbackground=INK,
                              relief="flat", font=("Segoe UI", 12))
        self.input.pack(side="left", fill="x", expand=True, ipady=12)
        self.input.bind("<Return>", lambda _: self.submit())
        self.send = self.button(compose, "Send", self.submit)
        self.send.pack(side="left", padx=(8, 0), ipady=5)
        self.stop = self.button(compose, "Stop", self.stop_reply)
        self.stop.pack(side="left", padx=(8, 0), ipady=5)
        self.stop.configure(state="disabled")
        self.mic_level = ttk.Progressbar(main, mode="determinate", maximum=100)
        self.mic_level.grid(row=7, column=0, sticky="ew", pady=(6, 0))
        voice_bar = tk.Frame(main, bg=BG)
        voice_bar.grid(row=8, column=0, sticky="ew", pady=(10, 0))
        self.talk = self.button(voice_bar, "Talk", self.toggle_listening)
        self.talk.pack(side="left")
        self.voice_button = self.button(voice_bar, "Voice settings", self.open_voice_settings)
        self.voice_button.pack(side="left", padx=(6, 0))
        self.speak_enabled = tk.BooleanVar(value=True)
        tk.Checkbutton(voice_bar, text="Speak replies", variable=self.speak_enabled,
                       command=self.toggle_speech, bg=BG, fg=INK, selectcolor=PANEL,
                       activebackground=BG, activeforeground=INK,
                       font=("Segoe UI", 10)).pack(side="left", padx=6)
        self.button(voice_bar, "Clear", self.clear).pack(side="right")
        root.bind("<Escape>", lambda _: self.stop_reply())
        self.names = []
        self.input.focus_set()
        self.discover()
        self.check_ai()
        self.background(self.browser.start, "browser_started")
        self.background(self.listener.prepare, "voice_ready")
        self.root.after(50, self.poll)

    def label(self, parent, text, **kwargs):
        defaults = dict(bg=PANEL, fg=INK, font=("Segoe UI", 10))
        defaults.update(kwargs)
        return tk.Label(parent, text=text, **defaults)

    def button(self, parent, text, command):
        return tk.Button(parent, text=text, command=command, bg="#22334b", fg=INK,
                         activebackground="#30556a", activeforeground="white", relief="flat",
                         borderwidth=0, padx=12, pady=8, font=("Segoe UI", 10), cursor="hand2")

    def append(self, text, tag=None):
        self.chat.configure(state="normal")
        self.chat.insert("end", text, tag or ())
        self.chat.configure(state="disabled")
        self.chat.see("end")

    def background(self, function, kind):
        def run():
            try:
                self.events.put((kind, function()))
            except Exception as exc:
                self.events.put((kind + "_error", str(exc)))
        threading.Thread(target=run, daemon=True).start()

    def discover(self):
        self.background(self.assistant.apps.discover, "apps")

    def check_ai(self):
        self.ai_status.configure(text="Checking local AI…")
        def check():
            self.runtime.start()
            return model_names()
        self.background(check, "models")

    def filter_apps(self, *_):
        self.app_list.delete(0, "end")
        query = self.app_filter.get().casefold()
        for name in self.names:
            if query in name.casefold():
                self.app_list.insert("end", name)

    def open_selected(self, *_):
        selected = self.app_list.curselection()
        if selected:
            self.submit("open " + self.app_list.get(selected[0]))

    def setup(self):
        try:
            os.startfile(str(ROOT / "Setup local AI.cmd"))
        except OSError as exc:
            messagebox.showerror("Local AI setup", str(exc))

    def browser_setup(self):
        try:
            from build_browser_extension import build
            build()
            os.startfile(str(ROOT / "Browser setup.html"))
        except OSError as exc:
            messagebox.showerror("Browser setup", str(exc))

    def open_voice_settings(self):
        if self.busy or self.listening:
            return
        if self.voice_dialog is not None and self.voice_dialog.winfo_exists():
            self.voice_dialog.lift()
            return
        dialog = self.voice_dialog = tk.Toplevel(self.root)
        dialog.title("SYREX · Voice settings")
        dialog.geometry("650x440")
        dialog.resizable(False, False)
        dialog.configure(bg=PANEL)
        dialog.transient(self.root)
        body = tk.Frame(dialog, bg=PANEL, padx=22, pady=20)
        body.pack(fill="both", expand=True)
        self.label(body, "Offline voice · Whisper", font=("Segoe UI", 17, "bold"), fg=ACCENT).pack(anchor="w")
        self.label(body, "Microphone").pack(anchor="w", pady=(16, 4))
        microphone = tk.StringVar(value=self.voice_settings["microphone"])
        self.microphone_box = ttk.Combobox(body, textvariable=microphone, state="readonly",
                                          values=[microphone.get()], width=75)
        self.microphone_box.pack(fill="x")
        self.label(body, "Choose the input you speak into. Headphones may still use the laptop mic.",
                   fg=MUTED, font=("Segoe UI", 9)).pack(anchor="w", pady=(5, 12))
        self.label(body, "Pause before finishing (seconds)").pack(anchor="w")
        pause = tk.DoubleVar(value=self.voice_settings["pause_seconds"])
        tk.Scale(body, variable=pause, from_=1, to=4, resolution=.5, orient="horizontal",
                 bg=PANEL, fg=INK, highlightthickness=0, troughcolor=BG, length=350).pack(anchor="w")
        manual = tk.BooleanVar(value=self.voice_settings["manual_finish"])
        automatic = tk.BooleanVar(value=self.voice_settings["auto_send"])
        for label, variable in [("Keep listening until I click Done (up to 30 seconds)", manual),
                                ("Run recognized commands automatically", automatic)]:
            tk.Checkbutton(body, text=label, variable=variable, bg=PANEL, fg=INK,
                           activebackground=PANEL, activeforeground=INK, selectcolor=BG,
                           font=("Segoe UI", 10)).pack(anchor="w", pady=3)
        self.label(body, "Leave automatic sending off to review and correct misheard words.",
                   fg=MUTED, font=("Segoe UI", 9)).pack(anchor="w", pady=8)

        def save():
            updated = {"microphone": microphone.get(), "pause_seconds": pause.get(),
                       "manual_finish": manual.get(), "auto_send": automatic.get()}
            try:
                save_settings(updated)
            except OSError as exc:
                messagebox.showerror("Voice settings", str(exc), parent=dialog)
                return
            self.voice_settings = updated
            dialog.destroy()
        self.button(body, "Save", save).pack(anchor="e")
        self.background(input_devices, "microphones")

    def submit(self, text=None):
        if self.busy or self.listening:
            return
        text = (text if text is not None else self.input.get()).strip()
        if not text:
            return
        if len(text) > 16000:
            messagebox.showinfo("Message too long", "Please keep messages under 16,000 characters.")
            return
        self.input.delete(0, "end")
        self.stop_audio()
        self.busy, self.streamed = True, False
        self.job += 1
        job = self.job
        self.cancel = threading.Event()
        cancel = self.cancel
        self.send.configure(state="disabled")
        self.talk.configure(state="disabled")
        self.voice_button.configure(state="disabled")
        self.stop.configure(state="normal")
        self.status.configure(text="Working…")
        self.append("YOU\n", "speaker")
        self.append(text + "\n\n")
        self.append("SYREX\n", "speaker")

        def work():
            try:
                reply = self.assistant.respond(text, cancel,
                    lambda token: self.events.put(("token", (job, token))))
                self.events.put(("reply", (job, reply)))
            except Exception as exc:
                message = str(exc) if isinstance(exc, (SyrexError, OSError)) else "An unexpected error occurred. Please try again."
                self.events.put(("error", (job, message)))
        threading.Thread(target=work, daemon=True).start()

    def stop_reply(self):
        self.stop_audio()
        if self.listening:
            self.listen_cancel.set()
            self.status.configure(text="Cancelling voice request...")
            self.talk.configure(state="disabled")
            return
        if not self.busy:
            self.status.configure(text="Ready · Type a message or click Talk")
            return
        self.cancel.set()
        self.status.configure(text="Stopping… Waiting for the current request to return.")
        self.stop.configure(state="disabled")

    def finish(self):
        self.busy = False
        self.send.configure(state="normal")
        self.stop.configure(state="disabled")
        self.talk.configure(state="normal")
        self.voice_button.configure(state="normal")
        self.status.configure(text="Ready · Type a message or click Talk")
        self.input.focus_set()

    def stop_audio(self):
        self.speech_id += 1
        self.speaker.stop()
        self.speaking = False
        if not self.busy and not self.listening:
            self.stop.configure(state="disabled")

    def toggle_speech(self):
        if not self.speak_enabled.get():
            self.stop_audio()
            if not self.busy and not self.listening:
                self.status.configure(text="Spoken replies off")

    def speak_reply(self, text):
        if not self.speak_enabled.get():
            return
        self.speech_id += 1
        speech_id = self.speech_id
        self.speaking = True
        self.stop.configure(state="normal")
        self.status.configure(text="Speaking... Click Stop to silence.")
        self.speaker.speak(text, lambda error: self.events.put(("speech_done", (speech_id, error))))

    def toggle_listening(self):
        if self.busy:
            return
        if self.listening:
            self.listen_finish.set()
            self.talk.configure(state="disabled")
            self.status.configure(text="Finishing voice input...")
            return
        self.stop_audio()
        self.listening = True
        self.listen_id += 1
        listen_id = self.listen_id
        cancel = self.listen_cancel = threading.Event()
        finish = self.listen_finish = threading.Event()
        self.send.configure(state="disabled")
        self.voice_button.configure(state="disabled")
        self.mic_level["value"] = 0
        self.talk.configure(text="Done", state="normal")
        self.stop.configure(state="normal")
        self.status.configure(text="Preparing offline microphone input...")
        settings = dict(self.voice_settings)

        def work():
            try:
                text = self.listener.listen(cancel, finish,
                    lambda kind, text: self.events.put(("voice_update", (listen_id, kind, text))),
                    settings=settings)
                self.events.put(("voice_done", (listen_id, text, None)))
            except Exception as exc:
                self.events.put(("voice_done", (listen_id, "", str(exc))))
        threading.Thread(target=work, daemon=True).start()

    def voice_done(self, listen_id, text, error):
        if listen_id != self.listen_id:
            return
        self.listening = False
        self.talk.configure(text="Talk", state="normal")
        self.send.configure(state="normal")
        self.stop.configure(state="disabled")
        self.voice_button.configure(state="normal")
        self.mic_level["value"] = 0
        if self.listen_cancel.is_set():
            self.status.configure(text="Voice input cancelled")
            return
        if error:
            self.append(error + "\n\n", "muted")
            self.status.configure(text="Voice input stopped · See message above")
            return
        self.input.delete(0, "end")
        self.input.insert(0, text)
        self.input.focus_set()
        self.input.icursor(0)
        if self.voice_settings["auto_send"]:
            self.submit(text)
        else:
            self.status.configure(text="Voice captured · Review or edit the message, then press Send")

    def link(self, label, url):
        self.link_count += 1
        tag = f"link{self.link_count}"
        self.chat.tag_configure(tag, foreground=ACCENT, underline=True)
        self.chat.tag_bind(tag, "<Button-1>", lambda _, u=url: self.visit(u))
        self.append(label + "\n", tag)

    def visit(self, url):
        try:
            open_url(url)
        except (SyrexError, OSError) as exc:
            messagebox.showerror("Open website", str(exc))

    def poll(self):
        try:
            while True:
                kind, value = self.events.get_nowait()
                if kind == "apps":
                    self.names = value
                    self.filter_apps()
                elif kind == "apps_error":
                    self.append(value + "\n\n", "muted")
                elif kind == "models":
                    self.ai_status.configure(text=f"Local AI ready · {MODEL}" if MODEL in value else "Local AI · Model needs setup")
                elif kind == "models_error":
                    self.ai_status.configure(text="Local AI · Setup needed")
                elif kind == "browser_started_error":
                    self.append(value + "\n\n", "muted")
                elif kind == "voice_ready_error":
                    self.append("Voice: " + value + "\n\n", "muted")
                elif kind == "microphones":
                    if self.voice_dialog is not None and self.voice_dialog.winfo_exists():
                        labels = ["Default Windows microphone"] + [d["label"] for d in value]
                        if self.voice_settings["microphone"] not in labels:
                            labels.append(self.voice_settings["microphone"])
                        self.microphone_box.configure(values=labels)
                elif kind == "microphones_error":
                    self.append("Microphone list unavailable: " + value + "\n\n", "muted")
                elif kind == "voice_update":
                    listen_id, update, text = value
                    if listen_id == self.listen_id and self.listening and not self.listen_cancel.is_set():
                        if update == "level":
                            self.mic_level["value"] = text
                        else:
                            self.status.configure(text=text[:85])
                            if update == "transcribing":
                                self.talk.configure(state="disabled")
                                self.mic_level["value"] = 0
                elif kind == "voice_done":
                    self.voice_done(*value)
                elif kind == "speech_done":
                    speech_id, error = value
                    if speech_id == self.speech_id:
                        self.speaking = False
                        if not self.busy and not self.listening:
                            self.stop.configure(state="disabled")
                            self.status.configure(text="Ready · Type a message or click Talk")
                        if error:
                            self.append(error + "\n\n", "muted")
                elif kind in ("token", "reply", "error"):
                    job, payload = value
                    if job != self.job:
                        continue
                    if kind == "token":
                        if not self.cancel.is_set():
                            self.streamed = True
                            self.append(payload)
                    elif kind == "reply":
                        if self.cancel.is_set():
                            self.append("\nStopped. An action already sent to Windows cannot be undone.\n\n", "muted")
                        else:
                            if not self.streamed:
                                self.append(payload.text)
                            self.append("\n\n")
                            for label, url in payload.links or []:
                                self.link(label, url)
                            if payload.links:
                                self.append("\n")
                        self.finish()
                        if not self.cancel.is_set():
                            self.speak_reply(payload.text)
                    else:
                        self.append("\n" + payload + "\n\n", "muted")
                        self.finish()
        except queue.Empty:
            pass
        self.browser_tick += 1
        if self.browser_tick % 20 == 0:
            self.browser_status.configure(text=self.browser.status())
        self.root.after(50, self.poll)

    def clear(self):
        if self.busy or self.listening:
            return
        self.stop_audio()
        self.assistant.history.clear()
        self.chat.configure(state="normal")
        self.chat.delete("1.0", "end")
        self.chat.configure(state="disabled")
        self.append("Conversation cleared.\n\n", "muted")
        self.status.configure(text="Ready · Type a message or click Talk")

    def close(self):
        self.cancel.set()
        self.listen_cancel.set()
        self.speaker.stop()
        self.root.destroy()
        self.browser.close()
        self.runtime.close()


if __name__ == "__main__":
    root = tk.Tk()
    SyrexWindow(root)
    root.mainloop()
