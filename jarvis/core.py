"""Local desktop assistant. All executable actions use explicit, constrained tools."""
from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MODEL = "qwen3:4b"
OLLAMA = "http://127.0.0.1:11435"
FEEDS = {
    "world": "https://feeds.bbci.co.uk/news/world/rss.xml",
    "technology": "https://feeds.bbci.co.uk/news/technology/rss.xml",
    "business": "https://feeds.bbci.co.uk/news/business/rss.xml",
    "india": "https://feeds.bbci.co.uk/news/world/asia/india/rss.xml",
}
SYSTEM = """You are SYREX, a helpful local Windows assistant. Answer clearly and honestly.
You answer from a downloaded model's learned knowledge; it may be outdated or wrong.
You have no live web access in this conversation. Never invent current news, prices,
weather, sports scores, citations, or claims of having opened apps or performed actions.
For fresh information, suggest 'news', 'news technology', or 'search for <question>'.
Only the separate command handler can perform actions. Do not output shell commands
as though they have been executed. Keep answers concise unless asked for detail."""


class SyrexError(Exception):
    pass


class Cancelled(SyrexError):
    pass


@dataclass
class Reply:
    text: str
    links: list[tuple[str, str]] | None = None


def request_json(path: str, payload=None, timeout=5):
    data = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request(OLLAMA + path, data=data,
                                     headers={"Content-Type": "application/json"})
    # Local model traffic must not use a system HTTP proxy.
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
        request, timeout=timeout
    ) as response:
        return json.load(response)


def model_names():
    return [m["name"] for m in request_json("/api/tags").get("models", [])]


def open_url(url: str):
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise SyrexError("Only valid HTTP and HTTPS websites can be opened.")
    if not webbrowser.open(url, new=2):
        raise SyrexError("Windows could not open your default browser.")


class Applications:
    def __init__(self):
        self.apps: dict[str, str] = {}

    def discover(self):
        # This script is fixed; no user or model text is interpolated into PowerShell.
        script = ("[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new(); "
                  "Get-StartApps | Select-Object Name,AppID | ConvertTo-Json -Compress")
        try:
            result = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=25, creationflags=subprocess.CREATE_NO_WINDOW, check=True,
            )
            records = json.loads(result.stdout.strip() or "[]")
            if isinstance(records, dict):
                records = [records]
            self.apps = {a["Name"]: a["AppID"] for a in records if a.get("AppID")}
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            raise SyrexError("Could not read installed apps. Try refreshing the app list.") from exc
        return sorted(self.apps, key=str.casefold)

    def launch(self, name: str):
        name = name.strip().casefold()
        aliases = {"chrome": "google chrome", "edge": "microsoft edge",
                   "vscode": "visual studio code", "vs code": "visual studio code"}
        name = aliases.get(name, name)
        if name in ("browser", "web browser", "the browser", "my browser"):
            open_url("https://www.google.com")
            return Reply("Sent an open request to your default browser.")
        if name in ("file explorer", "explorer", "files"):
            subprocess.Popen([str(Path(os.environ["WINDIR"]) / "explorer.exe")])
            return Reply("Sent an open request to File Explorer.")
        matches = [n for n in self.apps if n.casefold() == name]
        if not matches:
            matches = [n for n in self.apps if name in n.casefold()]
        if not matches:
            return Reply(f"I couldn't find '{name}'. Use the Applications panel to see installed apps.")
        if len(matches) > 1:
            return Reply("Several apps match. Ask me to open one by its full name:\n" +
                         "\n".join(sorted(matches)[:15]))
        chosen = matches[0]
        # Launch only an AppID discovered from Windows, never arbitrary command text.
        os.startfile("shell:AppsFolder\\" + self.apps[chosen])
        return Reply(f"Sent an open request to {chosen}.")


def search(query: str, news=False):
    query = query.strip()
    if not query:
        return Reply("What would you like to search for? Try: search for the James Webb telescope")
    params = {"q": query}
    if news:
        params["tbm"] = "nws"
    url = "https://www.google.com/search?" + urllib.parse.urlencode(params)
    open_url(url)
    return Reply(f"Opened {'news ' if news else ''}search results for: {query}", [("Search results", url)])


def parse_feed(data: bytes, limit=6):
    root = ET.fromstring(data)
    articles = []
    seen = set()
    for item in root.findall("./channel/item"):
        title = (item.findtext("title") or "").strip()
        url = (item.findtext("link") or "").strip()
        parsed = urllib.parse.urlsplit(url)
        if not title or parsed.scheme != "https" or not parsed.hostname or url in seen:
            continue
        stamp = (item.findtext("pubDate") or "").strip()
        try:
            date = parsedate_to_datetime(stamp)
            if date.tzinfo is None:
                date = date.replace(tzinfo=timezone.utc)
            stamp = date.astimezone().strftime("%d %b %Y, %I:%M %p %Z")
        except (ValueError, TypeError, OverflowError):
            stamp = "Publication time unavailable"
        articles.append((title, url, stamp))
        seen.add(url)
        if len(articles) >= limit:
            break
    return articles


def headlines(category="world"):
    request = urllib.request.Request(FEEDS[category], headers={"User-Agent": "SyrexDesktop/0.1"})
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            data = response.read(2_000_001)
        if len(data) > 2_000_000:
            raise SyrexError("The news feed was unexpectedly large. Please try again later.")
        articles = parse_feed(data)
    except (OSError, urllib.error.URLError, ET.ParseError) as exc:
        raise SyrexError("I couldn't fetch live news. Check your internet connection and try again.") from exc
    if not articles:
        raise SyrexError("The publisher returned no usable headlines. Please try again later.")
    now = datetime.now().astimezone().strftime("%d %b %Y, %I:%M %p %Z")
    body = [f"BBC News · {category.title()}\nFetched {now}\nPublisher updates may be delayed."]
    links = []
    for number, (title, url, published) in enumerate(articles, 1):
        body.append(f"{number}. {title}\nPublished: {published}")
        links.append((f"{number}. {title}", url))
    return Reply("\n\n".join(body), links)


def route(text: str):
    """Conservative explicit commands keep model output away from executable actions."""
    clean = text.strip()
    clean = re.sub(r"^(?:hey\s+)?(?:syrex|sy\s+rex|jarvis)[,!:\s]+", "", clean, flags=re.I)
    clean = re.sub(r"^(?:i\s+want\s+(?:you\s+)?to|i(?:'d|\s+would)\s+like\s+(?:you\s+)?to)\s+", "", clean, flags=re.I)
    clean = re.sub(r"^(?:please\s+|(?:can|could|would)\s+you\s+)+", "", clean, flags=re.I)
    clean = re.sub(r"\s+please[.!?]*$", "", clean, flags=re.I)
    command = clean.rstrip(".!?").strip()
    def unquote(value):
        value = value.strip()
        if len(value) >= 2 and (value[0], value[-1]) in ((chr(34), chr(34)), ("'", "'"), ("“", "”")):
            value = value[1:-1]
        return value
    # Browser payloads use clean, rather than punctuation-stripped command, so a
    # dictated/typed prompt retains punctuation and quoted text exactly.
    match = re.fullmatch(r"(?:open|start|create)\s+(?:a\s+)?new\s+chat\s+(?:and|then)\s+(?:write|type|right)\s+(?:a\s+|the\s+)?(?:prompt|promt)\s*[:\s]\s*(.+)", clean, re.I)
    if match:
        return "new_chat_prompt", unquote(match[1])
    if re.fullmatch(r"(?:open|launch|start)\s+chat\s*gpt", command, re.I):
        return "open_chatgpt", ""
    if re.fullmatch(r"(?:open|start|create)\s+(?:a\s+)?new\s+chat(?:\s+in\s+chat\s*gpt)?", command, re.I):
        return "new_chat", ""
    match = re.fullmatch(r"(?:write|type|right)\s+(?:a\s+|the\s+)?(?:prompt|promt)\s*[:\s]\s*(.+)", clean, re.I)
    if match:
        return "write_prompt", unquote(match[1])
    if re.fullmatch(r"(?:send|submit)\s+(?:the\s+|my\s+)?prompt", command, re.I):
        return "send_prompt", ""
    if command.casefold() in ("what page is open", "which page is open", "current page", "show current page"):
        return "page_info", ""
    match = re.fullmatch(r"(?:search|look)\s+(?:this|the|current)\s+(?:website|site)\s+(?:for\s+)?(.+)", clean, re.I)
    if match:
        return "search_site", unquote(match[1])
    match = re.fullmatch(r"(?:type|write)\s+(?:in|into)\s+(?:the\s+)?search\s*(?:bar|box)\s*[:\s]\s*(.+)", clean, re.I)
    if match:
        return "write_search", unquote(match[1])
    match = re.fullmatch(r"(?:find|search)\s+(?:(?:on|in)\s+)?(?:this|the|current)\s+(?:web\s*)?page\s+(?:for\s+)?(.+)", clean, re.I)
    if not match:
        match = re.fullmatch(r"(?:find|search\s+for)\s+(.+?)\s+(?:on|in)\s+(?:this|the|current)\s+(?:web\s*)?page", clean, re.I)
    if not match:
        match = re.fullmatch(r"find\s+(.+)", clean, re.I)
    if match:
        return "find_page", unquote(match[1])
    match = re.fullmatch(r"(?:open|launch|start)\s+(.+)", command, re.I)
    if match:
        target = match[1].strip()
        combined = re.fullmatch(r"(?:the\s+|my\s+)?(?:browser|chrome|edge)\s+and\s+(?:search|look)\s+(?:for\s+)?(.+)", target, re.I)
        if combined:
            return "search", combined[1]
        return "open", target
    match = re.fullmatch(r"(?:search(?:\s+(?:(?:the|on)\s+)?(?:web|internet|google))?(?:\s+for)?|google|look\s+up)\s+(.+)", command, re.I)
    if match:
        return "search", match[1]
    if re.search(r"\bnews\b|\bheadlines\b|what(?:'s| is) happening (?:in|around) the world", command, re.I):
        category = next((c for c in FEEDS if re.search(r"\b" + c + r"\b", command, re.I)), None)
        if re.search(r"\btech\b", command, re.I):
            category = "technology"
        topic = re.search(r"\bnews\s+(?:about|on)\s+(.+)", command, re.I)
        if topic and topic[1].lower() not in FEEDS and topic[1].lower() != "tech":
            return "news_search", topic[1]
        return "news", category or "world"
    if command.casefold() in ("help", "what can you do", "commands"):
        return "help", ""
    if command.casefold() in ("list apps", "show apps", "applications"):
        return "apps", ""
    return "chat", text


class Assistant:
    def __init__(self, browser=None):
        self.apps = Applications()
        self.browser = browser
        self.history = []
        self.model = MODEL

    def respond(self, text: str, cancel: threading.Event, on_token=None):
        if cancel.is_set():
            raise Cancelled("Stopped.")
        action, value = route(text)
        browser_actions = {"open_chatgpt", "new_chat", "write_prompt", "send_prompt", "find_page",
                           "search_site", "write_search", "page_info", "new_chat_prompt"}
        if action in browser_actions:
            if self.browser is None:
                raise SyrexError("Browser control needs the SYREX desktop app and Browser Link extension.")
            if action == "new_chat_prompt":
                opened = self.browser.perform("new_chat", "", cancel)
                try:
                    drafted = self.browser.perform("write_prompt", value, cancel)
                except SyrexError as exc:
                    raise SyrexError(opened.text + "\nThe prompt was not confirmed: " + str(exc)) from exc
                return Reply(opened.text + "\n\n" + drafted.text)
            return self.browser.perform(action, value, cancel)
        if action == "open":
            return self.apps.launch(value)
        if action in ("search", "news_search"):
            return search(value, news=action == "news_search")
        if action == "news":
            return headlines(value)
        if action == "apps":
            return Reply("Installed applications:\n" + "\n".join(sorted(self.apps.apps)))
        if action == "help":
            return Reply("Try these commands:\n\nOpen Notepad\nOpen ChatGPT\nOpen new chat\nWrite prompt \"What is the best AI today?\"\nSend prompt\nFind on this page Claude\nSearch this website for Claude description\nType in the search bar Claude description\nSearch the web for Claude description\nWhat page is open\nNews India\nExplain how a CPU works\n\nEnable Browser Link once for browser actions. Prompts are drafted first; only 'send prompt' submits them. Page finding is a literal text search. Knowledge answers use your local model; news and websites need internet.")
        return self.chat(value, cancel, on_token)

    def chat(self, text: str, cancel: threading.Event, on_token=None):
        messages = [{"role": "system", "content": SYSTEM}, *self.history[-12:],
                    {"role": "user", "content": text + "\n/no_think"}]
        payload = {"model": self.model, "messages": messages, "stream": True,
                   "think": False, "options": {"num_ctx": 4096, "num_predict": 1200}}
        request = urllib.request.Request(OLLAMA + "/api/chat", data=json.dumps(payload).encode(),
                                         headers={"Content-Type": "application/json"})
        chunks = []
        done = False
        try:
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(request, timeout=90) as response:
                for line in response:
                    if cancel.is_set():
                        raise Cancelled("Stopped. The partial response was not saved to conversation memory.")
                    if not line.strip():
                        continue
                    event = json.loads(line)
                    if event.get("error"):
                        raise SyrexError(str(event["error"]))
                    token = event.get("message", {}).get("content", "")
                    chunks.append(token)
                    if event.get("done"):
                        done = True
                        break
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                raise SyrexError(f"The model {self.model} isn't installed. Use Set up local AI, then Check AI.") from exc
            raise SyrexError(f"The local AI service returned HTTP {exc.code}. Try restarting it.") from exc
        except (urllib.error.URLError, OSError) as exc:
            raise SyrexError("Local AI is unavailable. Use Set up local AI first. App commands, web search, and news work without it.") from exc
        except (ValueError, KeyError) as exc:
            raise SyrexError("The local model returned an invalid response.") from exc
        if cancel.is_set():
            raise Cancelled("Stopped.")
        if not done:
            raise SyrexError("The local model disconnected before completing its answer. Try again.")
        answer = "".join(chunks).strip()
        # Some Qwen runtime versions place reasoning in content even when think=False.
        # Buffer until completion so these internal notes never reach the UI/history.
        if "</think>" in answer:
            answer = answer.rsplit("</think>", 1)[1].strip()
        elif "<think>" in answer:
            raise SyrexError("The model did not finish its answer. Please try a shorter question.")
        if not answer:
            raise SyrexError("The model returned an empty answer. Please try again.")
        if on_token:
            on_token(answer)
        self.history.extend([{"role": "user", "content": text}, {"role": "assistant", "content": answer}])
        self.history = self.history[-12:]
        return Reply(answer)
