import io
import threading
import unittest
from unittest.mock import patch

from core import Applications, Assistant, Cancelled, JarvisError, open_url, parse_feed, route, search


class Commands(unittest.TestCase):
    def test_natural_commands(self):
        cases = {
            "Jarvis, could you please open Chrome?": ("open", "Chrome"),
            "I want you to open Notepad": ("open", "Notepad"),
            "Search on Google for astronomy": ("search", "astronomy"),
            "open browser and search for Python tutorials": ("search", "Python tutorials"),
            "Search the web for C++ & Python": ("search", "C++ & Python"),
            "give me the latest technology news": ("news", "technology"),
            "news about space exploration": ("news_search", "space exploration"),
            "what is happening in the world": ("news", "world"),
            "Explain gravity": ("chat", "Explain gravity"),
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(route(text), expected)

    @patch("core.open_url")
    def test_search_encodes_query(self, browser):
        search("C++ & $(whoami)")
        self.assertIn("q=C%2B%2B+%26+%24%28whoami%29", browser.call_args.args[0])

    def test_reject_executable_url(self):
        for url in ("file:///C:/Windows/notepad.exe", "javascript:alert(1)", "https://"):
            with self.assertRaises(JarvisError):
                open_url(url)

    @patch("core.os.startfile")
    def test_only_discovered_app_can_launch(self, launch):
        apps = Applications()
        apps.apps = {"Notepad": "safe-app-id"}
        apps.launch("notepad & del C:\\test")
        launch.assert_not_called()
        apps.launch("Notepad")
        launch.assert_called_once_with("shell:AppsFolder\\safe-app-id")

    @patch("core.os.startfile")
    def test_ambiguous_app_does_not_launch(self, launch):
        apps = Applications()
        apps.apps = {"Visual Studio": "one", "Visual Studio Code": "two"}
        reply = apps.launch("visual")
        launch.assert_not_called()
        self.assertIn("Several apps", reply.text)

    def test_feed_filters_bad_links_and_duplicates(self):
        feed = b'''<rss><channel>
        <item><title>A &amp; B</title><link>https://bbc.com/a</link><pubDate>Fri, 27 Nov 2026 10:00:00 GMT</pubDate></item>
        <item><title>Duplicate</title><link>https://bbc.com/a</link></item>
        <item><title>Bad</title><link>file:///test.exe</link></item>
        <item><title>Missing date</title><link>https://bbc.com/b</link></item>
        </channel></rss>'''
        items = parse_feed(feed)
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0][0], "A & B")
        self.assertEqual(items[1][2], "Publication time unavailable")

    @patch("core.urllib.request.build_opener")
    def test_stream_and_memory(self, opener):
        opener.return_value.open.return_value = io.BytesIO(
            b'{"message":{"content":"Hello "}}\n{"message":{"content":"there"},"done":true}\n')
        assistant = Assistant()
        tokens = []
        reply = assistant.chat("Hi", threading.Event(), tokens.append)
        self.assertEqual(reply.text, "Hello there")
        self.assertEqual(tokens, ["Hello there"])
        self.assertEqual(len(assistant.history), 2)

    @patch("core.urllib.request.build_opener")
    def test_internal_notes_are_not_displayed_or_saved(self, opener):
        opener.return_value.open.return_value = io.BytesIO(
            b'{"message":{"content":"Internal notes</think>Final answer"},"done":true}\n')
        assistant = Assistant()
        visible = []
        assistant.chat("Hi", threading.Event(), visible.append)
        self.assertEqual(visible, ["Final answer"])
        self.assertEqual(assistant.history[-1]["content"], "Final answer")

    @patch("core.urllib.request.build_opener")
    def test_incomplete_stream_is_not_saved(self, opener):
        opener.return_value.open.return_value = io.BytesIO(b'{"message":{"content":"partial"}}\n')
        assistant = Assistant()
        with self.assertRaises(JarvisError):
            assistant.chat("Hi", threading.Event())
        self.assertEqual(assistant.history, [])

    @patch("core.open_url")
    def test_cancel_prevents_actions(self, browser):
        cancel = threading.Event()
        cancel.set()
        with self.assertRaises(Cancelled):
            Assistant().respond("search for cats", cancel)
        browser.assert_not_called()


if __name__ == "__main__":
    unittest.main()
