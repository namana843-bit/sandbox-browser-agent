"""The agent loop.

The model replies with one JSON action per turn. After every step it gets a fresh
screenshot plus the result of its action, so it can see what the page actually looks
like instead of guessing from text. Alongside the screenshot it gets a short text
summary of the steps so far, so a task that spans several pages does not fall apart
when old screenshots drop out of context. When it says done, a verification step checks
the page for evidence before the answer is trusted.

Credentials never reach the model or the trace: the `login` action pulls them from the
run's SecretStore and the browser fills them directly.
"""
from __future__ import annotations

import base64
import json
import os
import re
import time

SYSTEM = """You are a browser agent working inside a locked-down sandbox. Do the user's task with the browser.
After every step you get a screenshot of the page, the result of your last action, and a short summary of the steps so far.

Reply with ONE JSON object per turn and nothing else:
{"action": "goto", "url": "https://..."}
{"action": "read"}                                  page text
{"action": "elements"}                              visible buttons/links/fields with usable CSS selectors
{"action": "click", "selector": "CSS selector"}
{"action": "type", "selector": "CSS selector", "text": "..."}
{"action": "select", "selector": "CSS selector", "value": "option value or label"}
{"action": "press", "selector": "CSS selector", "key": "Enter"}
{"action": "scroll", "dy": 800}                     or {"action":"scroll","selector":"CSS"} or {"action":"scroll","to":"bottom"}
{"action": "upload", "selector": "input[type=file]", "path": "/app/uploads/name.pdf"}
{"action": "tab", "op": "new|list|switch|close", "index": 0, "url": "..."}
{"action": "login", "secret": "name"}                fills the login form on screen from the secret
                                                    (selectors optional: user_selector, pass_selector, submit_selector)
{"action": "screenshot"}
{"action": "done", "answer": "final answer for the user, with the evidence the page shows"}

Rules:
- Read the page before acting when you are unsure what is on it; use elements when you
  need the real selector for a button, link or field.
- Never type a password or a card number yourself. Use the login action with the secret
  name you were given; the value is filled without ever being shown to you.
- If a click downloads a file, the result tells you where it was saved; mention it in the answer.
- Finish with done, and put what the page says as proof in the answer."""

BLOCKED = re.compile(r"(card[-_ ]?number|cvv|cvc|password|passwd|passcode)", re.I)
SUCCESS = re.compile(r"(success|logged in|welcome|thank you|received|confirm|submitted|sent|saved|complete)", re.I)
FAILURE = re.compile(r"(invalid|incorrect|failed|error|denied|wrong password|not found)", re.I)


def parse_action(text: str) -> dict:
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError("no JSON action in model reply")
    act = json.loads(m.group(0))
    if "action" not in act:
        raise ValueError("missing 'action'")
    return act


class Agent:
    def __init__(self, llm, browser, max_steps: int = 20, shots_dir: str = "runs",
                 secrets=None, vision: bool = True, verify: bool = True, keep_images: int = 2,
                 keep_notes: int = 6):
        self.llm, self.browser, self.max_steps, self.shots_dir = llm, browser, max_steps, shots_dir
        self.secrets = secrets
        self.vision = vision
        self.verify = verify
        self.keep_images = keep_images
        self.keep_notes = keep_notes
        self.trace: list[dict] = []   # run record: every step, replayable
        self.notes: list[str] = []    # short text summary of the run so far
        self.verification: dict | None = None
        self._last_image: bytes | None = None
        self._download_mark = 0

    # --- helpers ----------------------------------------------------------------
    def _url(self) -> str:
        u = getattr(self.browser, "url", "")
        return u() if callable(u) else u

    def _shot(self, step: int):
        """Save a screenshot for the record and return its bytes for the model."""
        os.makedirs(self.shots_dir, exist_ok=True)
        path = f"{self.shots_dir}/step{step}.jpg"
        try:
            data = self.browser.screenshot_bytes()
            with open(path, "wb") as f:
                f.write(data)
            return path, data
        except Exception:
            try:
                self.browser.screenshot(path)
            except Exception:
                return None, None
            return path, None

    def _user_msg(self, text: str, image: bytes | None) -> dict:
        if not image or not self.vision:
            return {"role": "user", "content": text}
        b64 = base64.b64encode(image).decode()
        return {"role": "user", "content": [
            {"type": "text", "text": text},
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
        ]}

    def _trim_images(self, msgs: list[dict]) -> None:
        """Keep the context small: only the newest few screenshots stay attached."""
        seen = 0
        for msg in reversed(msgs):
            if isinstance(msg.get("content"), list):
                seen += 1
                if seen > self.keep_images:
                    msg["content"] = [p for p in msg["content"] if p.get("type") != "image_url"]

    def _note(self, step: int, act: dict, result: str) -> str:
        target = act.get("selector") or act.get("url") or act.get("text") or act.get("secret") or ""
        line = f"{step + 1}. {act.get('action')} {str(target)[:40]} -> {' '.join(str(result).split())[:90]}"
        self.notes.append(line)
        return "\n".join(self.notes[-self.keep_notes:])

    # --- actions ----------------------------------------------------------------
    def _login(self, act: dict) -> str:
        name = act.get("secret") or act.get("site") or ""
        if self.secrets is None:
            raise ValueError("no credentials configured for this run")
        cred = self.secrets.get(name)
        return self.browser.fill_secret(
            act.get("user_selector", ""), cred.get("username", ""),
            act.get("pass_selector"), cred.get("password", ""),
            act.get("submit_selector"),
        )

    def _do(self, act: dict) -> str:
        a = act["action"]
        if a == "goto":
            return self.browser.goto(act["url"])
        if a == "read":
            return self.browser.read()
        if a == "elements":
            return self.browser.elements()
        if a == "click":
            return self.browser.click(act["selector"])
        if a == "type":
            if BLOCKED.search(act.get("selector", "")):
                return "refused: sensitive field - use the login action with a secret"
            return self.browser.type(act["selector"], act["text"])
        if a == "select":
            return self.browser.select(act["selector"], act["value"])
        if a == "press":
            return self.browser.press(act.get("selector", ""), act.get("key", "Enter"))
        if a == "scroll":
            return self.browser.scroll(act.get("dy", 800), act.get("selector"), act.get("to"))
        if a == "upload":
            return self.browser.upload(act["selector"], act["path"])
        if a == "tab":
            return self.browser.tab(act.get("op", "list"), act.get("index"), act.get("url"))
        if a == "login":
            return self._login(act)
        if a == "screenshot":
            path, _ = self._shot(len(self.trace))
            return f"saved {path}"
        raise ValueError(f"unknown action {a}")

    # --- verification -----------------------------------------------------------
    @staticmethod
    def _evidence_window(page_text: str, answer: str, size: int = 1400) -> str:
        """Pick the slice of the page most likely to prove the answer: the window with
        the most words the answer mentions. A whole page is too big to hand over, and
        the first 1500 characters are usually just navigation."""
        tokens = [t.strip(".,;:()[]\"'").lower() for t in answer.split()]
        tokens = [t for t in tokens if len(t) >= 3 and any(c.isalnum() for c in t)][:24]
        if not page_text or not tokens:
            return page_text[:size]
        low = page_text.lower()
        best, best_score = 0, -1
        step = max(1, size // 4)
        for start in range(0, max(1, len(page_text) - size + 1), step):
            window = low[start:start + size]
            score = sum(window.count(t) for t in tokens)
            if score > best_score:
                best, best_score = start, score
        return page_text[best:best + size]

    def _verify(self, task: str, answer: str) -> dict:
        """Check the page itself, then ask the model to confirm with evidence."""
        info: dict = {"url": None, "evidence": None, "model": None, "verified": None}
        try:
            url = self._url()
            page_text = " ".join(self.browser.read(8000).split())
            info["url"] = url
            info["evidence"] = self._evidence_window(page_text, answer)
            hit = SUCCESS.search(page_text)
            bad = FAILURE.search(page_text)
            info["signals"] = {"success": bool(hit), "failure": bool(bad),
                               "url_changed": bool(url and url != self._start_url)}
        except Exception as e:
            info["error"] = f"page check failed: {e}"

        if getattr(self.llm, "scripted", False):
            if info.get("signals", {}).get("failure"):
                info["verified"] = False
            elif info.get("signals", {}).get("success"):
                info["verified"] = True
            return info  # scripted runs judge from the page only; no model to ask

        try:
            prompt = (f"Task: {task}\nAgent's answer: {answer}\nPage URL now: {info['url']}\n"
                      f"Page text around the answer:\n{info['evidence'] or ''}\n\n"
                      "The screenshot of the page as it is now is attached. Is the task really done, "
                      "and does the page support the answer? "
                      'Reply with one JSON object: {"verified": true or false, "evidence": "what on the page proves it"}')
            messages = [{"role": "system",
                         "content": "You verify browser task results. Reply with one JSON object only."}]
            messages.append(self._user_msg(prompt, self._last_image))
            reply = self.llm.complete(messages)
            m = re.search(r"\{.*\}", reply, re.S)
            v = json.loads(m.group(0)) if m else {}
            info["model"] = {"verified": bool(v.get("verified")), "evidence": str(v.get("evidence", ""))[:300]}
            verified = bool(v.get("verified"))
            if info.get("signals", {}).get("failure") and not info.get("signals", {}).get("success"):
                verified = False   # the page itself says it failed
            info["verified"] = verified
        except Exception as e:
            info["model"] = {"verified": None, "evidence": f"verification unavailable: {e}"}
            if info.get("signals", {}).get("failure"):
                info["verified"] = False
            elif info.get("signals", {}).get("success"):
                info["verified"] = True
        return info

    # --- loop -------------------------------------------------------------------
    def run(self, task: str) -> str:
        self._start_url = self._url()
        msgs: list[dict] = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": task}]
        answer = None
        for step in range(self.max_steps):
            pending = list(getattr(self.browser, "downloads", [])[self._download_mark:])
            if pending:   # a download that finished after its step is still reported
                self._download_mark += len(pending)
                msgs.append({"role": "user", "content": f"downloaded: {', '.join(pending)}"})
            reply = self.llm.complete(msgs)
            try:
                act = parse_action(reply)
            except Exception as e:
                result = f"error: {e}. Reply with one JSON action object."
                self.trace.append({"step": step, "action": {"action": "error"}, "result": result,
                                   "t": time.time()})
                msgs.append({"role": "assistant", "content": reply})
                msgs.append({"role": "user", "content": f"result: {result}"})
                continue
            if act.get("action") == "done":
                self.trace.append(self._redact({"step": step, "action": act, "t": time.time()}))
                answer = str(act.get("answer", ""))
                break
            self._session_secrets = getattr(self.browser, "session_secrets", lambda: [])()
            before = len(getattr(self.browser, "downloads", []))
            try:
                result = self._do(act)
            except Exception as e:  # feed errors back so the model can recover
                result = f"error: {type(e).__name__}: {e}"
            new_files = list(getattr(self.browser, "downloads", [])[before:])
            if not new_files and act.get("action") in ("click", "press", "type"):
                for _ in range(10):   # a download starts asynchronously; give it a moment
                    time.sleep(0.3)
                    new_files = list(getattr(self.browser, "downloads", [])[before:])
                    if new_files:
                        break
            if new_files:
                self._download_mark = before + len(new_files)
                result = f"{result}; downloaded: {', '.join(new_files)}"
            path, image = self._shot(step)
            self._last_image = image or self._last_image
            record = {"step": step, "action": act, "result": str(result)[:300], "screenshot": path,
                      "downloads": new_files, "t": time.time()}
            self.trace.append(self._redact(record))
            progress = self._note(step, act, result)
            msgs.append({"role": "assistant", "content": reply})
            msgs.append(self._user_msg(self._scrub(f"result: {result}\n\nProgress so far:\n{progress}"), image))
            self._trim_images(msgs)
        else:
            answer = "stopped: step limit reached"

        if self.verify:
            self.verification = self._redact(self._verify(task, answer or ""))
        return answer or ""

    def _scrub(self, text: str) -> str:
        """Remove anything secret from text before it reaches the model or the record:
        values from the credential store and live session cookie values."""
        out = str(text)
        for value in getattr(self, "_session_secrets", []):
            if value and len(value) >= 8:
                out = out.replace(value, "***")
        if self.secrets is not None:
            out = self.secrets.redact(out)
        return out

    def _redact(self, obj):
        if isinstance(obj, str):
            return self._scrub(obj)
        if isinstance(obj, dict):
            return {k: self._redact(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [self._redact(v) for v in obj]
        return obj
