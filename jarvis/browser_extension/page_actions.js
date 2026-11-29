/* Runs in an isolated extension world. Text is data, never evaluated as code. */
function syrexPageAction(operation, value, expectedUrl, previousDraft = null) {
  if (location.href !== expectedUrl) return {ok: false, text: "The page changed. Check the current tab and try again."};
  const visible = element => !!element && element.getClientRects().length > 0 &&
    getComputedStyle(element).visibility !== "hidden" && getComputedStyle(element).display !== "none" &&
    !element.disabled && !element.readOnly;
  const textOf = element => typeof element.value === "string" ? element.value : element.innerText;
  const normalize = text => String(text || "").replace(/\r\n/g, "\n").trim();
  const fill = (element, text) => {
    element.focus();
    if (element instanceof HTMLInputElement || element instanceof HTMLTextAreaElement) {
      const prototype = element instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
      Object.getOwnPropertyDescriptor(prototype, "value").set.call(element, text);
      element.dispatchEvent(new InputEvent("input", {bubbles: true, inputType: "insertText", data: text}));
      element.dispatchEvent(new Event("change", {bubbles: true}));
    } else {
      const range = document.createRange();
      range.selectNodeContents(element);
      const selection = window.getSelection();
      selection.removeAllRanges(); selection.addRange(range);
      if (!document.execCommand("insertText", false, text)) {
        return false;
      }
    }
    return normalize(textOf(element)) === normalize(text);
  };
  if (operation === "page_info") {
    return {ok: true, text: `Current page: ${document.title}\n${location.href}`};
  }
  if (["write_prompt", "send_prompt", "check_prompt"].includes(operation)) {
    if (!["chatgpt.com", "chat.openai.com"].includes(location.hostname)) {
      return {ok: false, text: "The active tab is not ChatGPT. Open ChatGPT first."};
    }
    const editors = [...document.querySelectorAll('#prompt-textarea, textarea[name="prompt-textarea"]')].filter(visible);
    if (editors.length !== 1 || (!editors[0].isContentEditable && !(editors[0] instanceof HTMLTextAreaElement))) {
      return {ok: false, text: "ChatGPT's prompt box is unavailable. Finish signing in or dismiss the page dialog yourself, then retry."};
    }
    const editor = editors[0];
    if (document.querySelector('[role="dialog"][aria-modal="true"], dialog[open]')) {
      return {ok: false, text: "A dialog is open in ChatGPT. Close it yourself, then retry."};
    }
    if (operation === "check_prompt") return {ok: true, text: "Prompt box ready."};
    if (operation === "write_prompt") {
      const existing = normalize(textOf(editor));
      if (existing && existing !== normalize(previousDraft)) {
        return {ok: false, text: "The prompt box already contains a draft. Clear it yourself before asking SYREX to write a new prompt."};
      }
      if (!fill(editor, value)) return {ok: false, text: "Could not verify the inserted prompt. Check the page before retrying."};
      return {ok: true, text: `Drafted in ChatGPT: ${value}\nSay 'send prompt' when you want to submit it.`, draft: value};
    }
    if (!previousDraft || normalize(textOf(editor)) !== normalize(previousDraft)) {
      return {ok: false, text: "There is no unchanged SYREX draft to send in this tab. Use 'write prompt ...' first."};
    }
    const buttons = [...document.querySelectorAll('button[data-testid="send-button"], button[aria-label="Send prompt"], button[aria-label="Send message"]')].filter(visible);
    if (buttons.length !== 1) return {ok: false, text: "The ChatGPT send button is unavailable. Check the page before sending."};
    buttons[0].click();
    return {ok: true, text: "Clicked Send for your drafted ChatGPT prompt. Check ChatGPT for its response.", sent: true};
  }
  if (operation === "find_page") {
    const query = normalize(value);
    if (!query) return {ok: false, text: "Tell me the text to find on this page."};
    const pageText = document.body?.innerText || "";
    const lower = pageText.toLocaleLowerCase();
    const needle = query.toLocaleLowerCase();
    const positions = [];
    let offset = 0, index;
    while ((index = lower.indexOf(needle, offset)) >= 0 && positions.length < 500) {
      positions.push(index); offset = index + needle.length;
    }
    if (!positions.length) return {ok: true, text: `No exact text match for '${query}' in the loaded page. Try a shorter phrase, or say 'search this website for ${query}'.`};
    window.getSelection()?.removeAllRanges();
    let highlighted = false;
    if (typeof window.find === "function") highlighted = window.find(query, false, false, true, false, false, false);
    const snippets = positions.slice(0, 3).map(i => pageText.slice(Math.max(0, i-70), i+query.length+140).replace(/\s+/g," "));
    return {ok: true, text: `Found ${positions.length === 500 ? "at least 500" : positions.length} text match(es) for '${query}' on ${document.title}.${highlighted ? " Selected a match in the browser." : ""}\n\n${snippets.join("\n\n")}`};
  }
  if (["search_site", "write_search"].includes(operation)) {
    const fields = [...document.querySelectorAll('input:not([type="password"]):not([type="hidden"]), [role="searchbox"]')]
      .filter(e => visible(e) && e.type !== "password" && (e instanceof HTMLInputElement || e.isContentEditable))
      .filter(e => e.type === "search" || e.getAttribute("role") === "searchbox" ||
        /\bsearch\b/i.test([e.name, e.id, e.getAttribute("placeholder"), e.getAttribute("aria-label")].join(" ")));
    const focused = fields.includes(document.activeElement) ? document.activeElement : null;
    const field = focused || (fields.length === 1 ? fields[0] : null);
    if (!field) return {ok: false, text: fields.length ? "Several search boxes are visible. Click the one you want, then retry." : "No visible website search box was found. Open the site's search box and retry, or use 'search the web for ...'."};
    if (!fill(field, value)) return {ok: false, text: "Could not verify the search text. Check the page before retrying."};
    if (operation === "write_search") return {ok: true, text: `Entered in the website search box: ${value}. It has not been submitted.`};
    const form = field.form || field.closest("form");
    if (!form) return {ok: true, text: `Entered '${value}' in the search box. This site's search control needs you to press Enter or click Search.`};
    form.requestSubmit();
    return {ok: true, text: `Submitted the website search for: ${value}`};
  }
  return {ok: false, text: "Unsupported page action."};
}
