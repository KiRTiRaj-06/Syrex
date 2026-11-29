"""Opt-in headless extension checks using generated pages, never user profiles.

Requires the project-local Playwright test package and Chromium installation.
All external page requests are fulfilled by fixtures; nothing is sent to ChatGPT.
"""
import asyncio
import json
import os
import secrets
import shutil
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / ".test_packages"))
os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(ROOT / ".browser_test" / "engines")

from playwright.async_api import async_playwright
from browser_bridge import BrowserBridge
from build_browser_extension import build
from core import Assistant, SyrexError

ARTICLE = """<!doctype html><title>AI guide</title><main>
<h1>AI guide</h1><p>Claude is an AI assistant. This Claude description is test content.</p>
<p hidden>Invisible secret words.</p>
<form id="search-form"><input type="search" placeholder="Search this website" name="q"><button>Search</button></form>
<script>window.searches=[];document.querySelector('form').addEventListener('submit',e=>{e.preventDefault();searches.push(document.querySelector('input').value)})</script>
</main>"""
CHAT = """<!doctype html><title>ChatGPT fixture</title><main>
<div id="prompt-textarea" contenteditable="true" role="textbox" style="border:1px solid;width:500px;min-height:80px"></div>
<button data-testid="send-button" aria-label="Send prompt">Send</button>
<script>window.sent=[];document.querySelector('button').onclick=()=>{sent.push(document.getElementById('prompt-textarea').innerText);document.getElementById('prompt-textarea').innerText='';}</script>
</main>"""


async def main():
    build()
    bridge = BrowserBridge(port=0, token=secrets.token_hex(32))
    bridge.start()
    test_root = ROOT / ".browser_test"
    extension = test_root / "extension"
    shutil.copytree(ROOT / ".browser_extension" / "chromium", extension, dirs_exist_ok=True)
    (extension / "config.js").write_text("globalThis.SYREX_CONFIG=" + json.dumps({
        "url": f"http://127.0.0.1:{bridge.port}", "token": bridge.token}) + ";", encoding="utf-8")
    assistant = Assistant(browser=bridge)

    async def command(text):
        reply = await asyncio.to_thread(assistant.respond, text, threading.Event())
        print(text + " -> " + reply.text[:180].replace("\n", " "), flush=True)
        return reply.text

    async def wait_tab(page):
        for _ in range(100):
            if any(c["tab"]["url"] == page.url for c in bridge.clients.values()):
                return
            await asyncio.sleep(.1)
        raise AssertionError("Extension did not report the selected tab: " + page.url)

    try:
        async with async_playwright() as playwright:
            context = await playwright.chromium.launch_persistent_context(
                str(test_root / f"profile-{time.time_ns()}"), channel="chromium", headless=True,
                args=[f"--disable-extensions-except={extension}", f"--load-extension={extension}"])
            async def fixture(route):
                url = route.request.url
                if url == (ROOT / "Browser setup.html").as_uri() or url.startswith(f"http://127.0.0.1:{bridge.port}"):
                    await route.continue_()
                elif url.startswith("https://chatgpt.com/"):
                    await route.fulfill(content_type="text/html", body=CHAT)
                else:
                    await route.fulfill(content_type="text/html", body=ARTICLE)
            await context.route("**/*", fixture)
            try:
                if not context.service_workers:
                    await context.wait_for_event("serviceworker")
                page = context.pages[0]
                await page.goto("https://syrex.test/article")
                await page.bring_to_front()
                await wait_tab(page)
                assert "AI guide" in await command("what page is open")
                assert "Found 2" in await command("find on this page Claude")
                assert "No exact" in await command("find on this page invisible secret")
                assert "No exact" in await command("find on this page absent phrase")
                await command('type in the search bar "Claude description"')
                assert await page.locator('input').input_value() == "Claude description"
                assert await page.evaluate("searches.length") == 0
                await command("search this website for Claude description")
                assert await page.evaluate("searches") == ["Claude description"]

                async with context.expect_page() as opened:
                    await command("open ChatGPT")
                chat = await opened.value
                await chat.wait_for_url("https://chatgpt.com/")
                await chat.wait_for_load_state()
                await wait_tab(chat)
                prompt = 'What is the best AI today?'
                await command(f'open new chat and write prompt "{prompt}"')
                assert await chat.locator('#prompt-textarea').inner_text() == prompt
                assert await chat.evaluate("sent.length") == 0
                await command("send prompt")
                assert await chat.evaluate("sent") == [prompt]
                try:
                    await command("send prompt")
                    raise AssertionError("A draft was submitted twice")
                except SyrexError:
                    print("Duplicate-send guard passed.", flush=True)

                await chat.locator('#prompt-textarea').fill("My personal draft")
                try:
                    await command('write prompt "Replacement"')
                    raise AssertionError("Overwrote an unrelated draft")
                except SyrexError:
                    assert await chat.locator('#prompt-textarea').inner_text() == "My personal draft"
                    print("Existing-draft guard passed.", flush=True)
                await chat.locator('#prompt-textarea').fill("")
                hostile = '<img src=x onerror=alert(1)>; $(whoami)'
                await command('write prompt "' + hostile + '"')
                assert await chat.locator('#prompt-textarea').inner_text() == hostile
                assert await chat.locator('#prompt-textarea img').count() == 0

                # Ensure mutations reject a page that navigates after task selection.
                worker = context.service_workers[0]
                active = await worker.evaluate("activeTab()")
                stale = {"target": {"id": active["id"], "url": "https://chatgpt.com/old"},
                         "operation": "write_prompt", "value": "Wrong page", "id": "stale"}
                result = await worker.evaluate("async task => {try {await runTask(task,'test');return 'unexpected';}catch(e){return e.message;}}", stale)
                assert "tab changed" in result
                print("Changed-tab guard passed.", flush=True)

                setup = await context.new_page()
                await setup.goto((ROOT / "Browser setup.html").as_uri())
                assert await setup.title() == "Connect your browser to SYREX"
                await setup.screenshot(path=str(test_root / "browser-setup.png"), full_page=True)
                print("All browser extension integration checks passed.", flush=True)
            finally:
                await context.close()
    finally:
        bridge.close()


if __name__ == "__main__":
    asyncio.run(main())
