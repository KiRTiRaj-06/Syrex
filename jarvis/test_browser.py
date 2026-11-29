import json
import threading
import time
import unittest
import urllib.error
import urllib.request
from unittest.mock import Mock

from core import Assistant, Cancelled, Reply, SyrexError, route
from browser_bridge import BrowserBridge


class BrowserRouting(unittest.TestCase):
    def test_browser_commands_preserve_prompt(self):
        cases = {
            'SYREX, open ChatGPT': ('open_chatgpt', ''),
            'Open new chat': ('new_chat', ''),
            'write prompt "What is the best AI today?"': ('write_prompt', 'What is the best AI today?'),
            'right promt "a; $(command)"': ('write_prompt', 'a; $(command)'),
            'Open new chat and write prompt "Hello?"': ('new_chat_prompt', 'Hello?'),
            'Send the prompt': ('send_prompt', ''),
            'find on this page "Claude"': ('find_page', 'Claude'),
            'find Claude description': ('find_page', 'Claude description'),
            'search for Claude on this page': ('find_page', 'Claude'),
            'search this website for Claude description': ('search_site', 'Claude description'),
            'type in the search bar "Claude description"': ('write_search', 'Claude description'),
            'search the web for Claude description': ('search', 'Claude description'),
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(route(text), expected)

    def test_compound_request_drafts_but_does_not_send(self):
        browser = Mock()
        browser.perform.side_effect = [Reply('New chat'), Reply('Drafted')]
        Assistant(browser=browser).respond('Open new chat and write prompt "Hello"', threading.Event())
        self.assertEqual([c.args[0] for c in browser.perform.call_args_list], ['new_chat', 'write_prompt'])


class BrowserBridgeTests(unittest.TestCase):
    def setUp(self):
        self.bridge = BrowserBridge(port=0, token='a'*64)
        self.bridge.start()

    def tearDown(self):
        self.bridge.close()

    def request(self, path, data, token='a'*64, origin='chrome-extension://testextension'):
        headers = {'Content-Type': 'application/json', 'Authorization': 'Bearer '+token, 'Origin': origin}
        request = urllib.request.Request(f'http://127.0.0.1:{self.bridge.port}'+path,
            data=json.dumps(data).encode(), headers=headers)
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request,timeout=3) as response:
            return json.load(response)

    def register(self, name='browser-a', focus=1):
        self.bridge.handle('/poll', {'client_id':name, 'label':name, 'focused_at':focus,
            'tab':{'id':10, 'url':'https://example.com/', 'title':'Example'}})

    def start_action(self, cancel=None, timeout=2):
        result = []
        def run():
            try:
                result.append(self.bridge.perform('find_page','Claude',cancel or threading.Event(),timeout))
            except Exception as exc:
                result.append(exc)
        worker = threading.Thread(target=run)
        worker.start()
        deadline = time.monotonic()+1
        while not self.bridge.pending and time.monotonic()<deadline:
            time.sleep(.01)
        return worker, result

    def test_rejects_bad_token_and_webpage_origin(self):
        for token,origin in [('bad','chrome-extension://testextension'), ('a'*64,'https://evil.example')]:
            with self.assertRaises(urllib.error.HTTPError) as caught:
                self.request('/poll',{'client_id':'x'},token,origin)
            self.assertIn(caught.exception.code, (401,403))

    def test_full_authenticated_roundtrip(self):
        self.register()
        worker,result = self.start_action()
        task = self.request('/poll',{'client_id':'browser-a','tab':{'id':10,'url':'https://example.com/'}})['task']
        self.assertEqual(task['target']['id'],10)
        self.assertEqual(task['value'],'Claude')
        self.assertTrue(self.request('/authorize',{'client_id':'browser-a','id':task['id']})['allowed'])
        self.assertFalse(self.request('/authorize',{'client_id':'other','id':task['id']})['allowed'])
        self.request('/result',{'client_id':'browser-a','id':task['id'],'result':{'ok':True,'text':'Found Claude'}})
        worker.join(2)
        self.assertEqual(result[0].text,'Found Claude')

    def test_cancel_prevents_authorization(self):
        self.register()
        cancel = threading.Event()
        worker,result = self.start_action(cancel)
        task_id = next(iter(self.bridge.pending))
        cancel.set()
        self.assertFalse(self.bridge.handle('/authorize',{'client_id':'browser-a','id':task_id})['allowed'])
        worker.join(2)
        self.assertIsInstance(result[0],Cancelled)
        self.assertFalse(self.bridge.pending)

    def test_last_focused_browser_is_selected(self):
        self.register('older',1)
        self.register('recent',2)
        self.assertEqual(self.bridge.current_client()[0],'recent')

    def test_timeout_removes_action_without_retry(self):
        self.register()
        worker,result = self.start_action(timeout=.1)
        worker.join(2)
        self.assertIsInstance(result[0],SyrexError)
        self.assertFalse(self.bridge.pending)

    def test_web_client_cannot_enqueue_actions(self):
        with self.assertRaises(urllib.error.HTTPError):
            self.request('/command',{'client_id':'x','operation':'send_prompt'})
        self.assertFalse(self.bridge.pending)


if __name__ == '__main__':
    unittest.main()
