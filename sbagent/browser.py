"""Browser tools. PlaywrightBrowser is the real one (runs inside the sandbox).
FakeBrowser is for tests.

Two things here exist for real work rather than a demo:
- per-site session state: cookies and localStorage are loaded at the start of a run and
  saved when it ends, so a login survives to the next run (one JSON file per site);
- downloads: anything a click downloads is saved into the downloads dir and its path is
  reported back, so the agent can tell the user where the file is.
"""
from __future__ import annotations

import os
import re
from urllib.parse import urlparse

UPLOAD_DIR = os.environ.get("SBAGENT_UPLOAD_DIR", "/app/uploads")
DOWNLOADS_DIR = os.environ.get("SBAGENT_DOWNLOADS_DIR", "/app/downloads")
STATE_DIR = os.environ.get("SBAGENT_STATE_DIR", "")


class PlaywrightBrowser:
    def __init__(self, headless: bool = True, state_dir: str | None = None,
                 downloads_dir: str | None = None, user: str | None = None):
        from playwright.sync_api import sync_playwright  # imported late: heavy dep
        self._pw = sync_playwright().start()
        self._browser = self._pw.chromium.launch(headless=headless, args=["--no-sandbox"])
        self.state_dir = STATE_DIR if state_dir is None else state_dir
        self.downloads_dir = DOWNLOADS_DIR if downloads_dir is None else downloads_dir
        # Sessions are isolated per user: state/<user>/<domain>.json, never shared.
        self.user = re.sub(r"[^A-Za-z0-9._-]", "_", user or os.environ.get("SBAGENT_USER", "default")) or "default"
        self._context = None
        self._wired: set[int] = set()
        self.pages = []
        self.page = None
        self.downloads: list[str] = []
        self.domain = ""

    # --- context, state, downloads ---------------------------------------------
    def _state_path(self, host: str) -> str | None:
        if not self.state_dir or not host:
            return None
        folder = os.path.join(self.state_dir, self.user)
        os.makedirs(folder, mode=0o700, exist_ok=True)
        try:
            os.chmod(folder, 0o700)
        except Exception:
            pass
        return os.path.join(folder, re.sub(r"[^A-Za-z0-9._-]", "_", host) + ".json")

    def _ensure_context(self, url: str | None = None) -> None:
        if self._context is not None:
            return
        host = (urlparse(url).hostname or "") if url else ""
        self.domain = host
        kwargs: dict = {"viewport": {"width": 960, "height": 600},
                         "device_scale_factor": 0.5}  # half-res pixels: vision tokens are the scarce resource
        state = self._state_path(host)
        if state and os.path.isfile(state):
            kwargs["storage_state"] = state
        self._context = self._browser.new_context(**kwargs)
        self._context.on("page", self._wire)
        self.page = self._context.new_page()
        self._wire(self.page)
        self.pages = [self.page]

    def _wire(self, page) -> None:
        if id(page) in self._wired:
            return
        self._wired.add(id(page))

        def on_download(download):
            try:
                os.makedirs(self.downloads_dir, exist_ok=True)
                name = re.sub(r"[^A-Za-z0-9._-]", "_", download.suggested_filename or "download")
                path = os.path.join(self.downloads_dir, name)
                download.save_as(path)
                self.downloads.append(path)
            except Exception:
                pass

        try:
            page.on("download", on_download)
        except Exception:
            pass

    def _save_state(self) -> None:
        if not (self._context and self.state_dir):
            return
        hosts = {self.domain} if self.domain else set()
        for p in self.pages:
            try:
                if p.url and p.url.startswith("http"):
                    hosts.add(urlparse(p.url).hostname or "")
            except Exception:
                pass
        for host in [h for h in hosts if h]:
            path = self._state_path(host)
            try:
                self._context.storage_state(path=path)
                os.chmod(path, 0o600)      # service user only: these are live sessions
            except Exception:
                pass

    def session_secrets(self) -> list[str]:
        """Cookie values from this browser session. The agent scrubs these from anything
        it sends to the model or records, so a session token never leaks into context."""
        out: list[str] = []
        try:
            for c in self._context.cookies() if self._context else []:
                v = c.get("value") or ""
                if len(v) >= 8:
                    out.append(v)
        except Exception:
            pass
        return out

    def session_state(self) -> dict:
        """What this run learned about sessions: which sites were touched and whether
        a saved state was loaded. Reported so a caller can see persistence working."""
        return {"domain": self.domain, "user": self.user,
                "saved_state_loaded": bool(self.domain and self._state_path(self.domain)
                                           and os.path.isfile(self._state_path(self.domain))),
                "state_dir": self.state_dir}

    # --- navigation and reading -------------------------------------------------
    def goto(self, url: str) -> str:
        self._ensure_context(url)
        self.page.goto(url, wait_until="domcontentloaded", timeout=30000)
        try:
            self.page.wait_for_load_state("load", timeout=15000)
        except Exception:
            pass
        return f"opened {self.page.url}"

    def read(self, limit: int = 2500) -> str:
        try:
            text = self.page.inner_text("body")
        except Exception:
            text = ""
        return text[:limit]

    def url(self) -> str:
        return self.page.url if self.page else ""

    def title(self) -> str:
        try:
            return self.page.title()
        except Exception:
            return ""

    # --- interaction ------------------------------------------------------------
    def click(self, selector: str) -> str:
        self.page.click(selector, timeout=15000)
        return f"clicked {selector}"

    def type(self, selector: str, text: str) -> str:
        self.page.fill(selector, text, timeout=15000)
        return f"typed into {selector}"

    def select(self, selector: str, value: str) -> str:
        self.page.select_option(selector, value, timeout=15000)
        return f"selected {value} in {selector}"

    def press(self, selector: str, key: str = "Enter") -> str:
        if selector:
            self.page.press(selector, key, timeout=15000)
            return f"pressed {key} on {selector}"
        self.page.keyboard.press(key)
        return f"pressed {key}"

    def scroll(self, dy: int = 800, selector: str | None = None, to: str | None = None) -> str:
        if selector:
            self.page.locator(selector).scroll_into_view_if_needed(timeout=15000)
            return f"scrolled to {selector}"
        if to == "bottom":
            self.page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            return "scrolled to bottom"
        if to == "top":
            self.page.evaluate("window.scrollTo(0, 0)")
            return "scrolled to top"
        self.page.mouse.wheel(0, int(dy))
        return f"scrolled {int(dy)}px"

    def upload(self, selector: str, path: str) -> str:
        """Upload only from the sandbox upload dir, so a task cannot read host files."""
        base = os.path.realpath(UPLOAD_DIR)
        target = os.path.realpath(path)
        if not (target == base or target.startswith(base + os.sep)):
            raise ValueError(f"upload path must be inside {UPLOAD_DIR}")
        if not os.path.isfile(target):
            raise ValueError(f"no such file in {UPLOAD_DIR}: {os.path.basename(target)}")
        self.page.set_input_files(selector, target, timeout=15000)
        return f"uploaded {os.path.basename(target)} into {selector}"

    def tab(self, op: str = "list", index: int | None = None, url: str | None = None) -> str:
        if op == "list":
            return "tabs: " + ", ".join(f"{i}={p.url}" for i, p in enumerate(self.pages))
        if op == "new":
            self._ensure_context()
            page = self._context.new_page()
            self._wire(page)
            self.pages.append(page)
            self.page = page
            if url:
                self.goto(url)
            return f"opened tab {len(self.pages) - 1}: {page.url}"
        if op == "switch":
            i = int(index or 0)
            if not 0 <= i < len(self.pages):
                raise ValueError(f"no tab {i}; {len(self.pages)} open")
            self.page = self.pages[i]
            self.page.bring_to_front()
            return f"switched to tab {i}: {self.page.url}"
        if op == "close":
            if len(self.pages) == 1:
                raise ValueError("cannot close the last tab")
            page = self.page
            self.pages.remove(page)
            page.close()
            self.page = self.pages[-1]
            return f"closed tab; now on {self.page.url}"
        raise ValueError(f"unknown tab op {op!r}")

    def elements(self, limit: int = 60) -> str:
        """Visible interactive elements with usable CSS selectors, so the model can act
        on what is really on the page instead of guessing selectors."""
        items = self.page.evaluate("""(limit) => {
          const cssPath = (el) => {
            if (el.id) return '#' + CSS.escape(el.id);
            if (el.name) return el.tagName.toLowerCase() + '[name="' + el.name + '"]';
            const path = [];
            let n = el;
            while (n && n.nodeType === 1 && path.length < 4) {
              let s = n.tagName.toLowerCase();
              const p = n.parentElement;
              if (p) {
                const sibs = [...p.children].filter(c => c.tagName === n.tagName);
                if (sibs.length > 1) s += ':nth-of-type(' + (sibs.indexOf(n) + 1) + ')';
              }
              path.unshift(s);
              n = p;
            }
            return path.join(' > ');
          };
          const out = [];
          for (const el of document.querySelectorAll('a,button,input,select,textarea,[role=button]')) {
            if (out.length >= limit) break;
            const r = el.getBoundingClientRect();
            if (r.width < 2 || r.height < 2) continue;
            if (el.type === 'hidden') continue;
            const label = (el.innerText || el.value || el.getAttribute('aria-label') || el.placeholder || '').trim().replace(/\s+/g, ' ').slice(0, 60);
            out.push({sel: cssPath(el), tag: el.tagName.toLowerCase(), type: el.type || '', label});
          }
          return out;
        }""", limit)
        lines = [f'{i}. {e["sel"]} ({e["tag"]}{"/" + e["type"] if e["type"] else ""}) "{e["label"]}"'
                 for i, e in enumerate(items)]
        return "interactive elements:\n" + "\n".join(lines)

    def _login_selectors(self) -> dict:
        """Find the username/password/submit fields of the login form on screen."""
        return self.page.evaluate("""() => {
          const pw = document.querySelector('input[type=password]');
          if (!pw) return {};
          const form = pw.form || document;
          const inputs = [...form.querySelectorAll('input')]
            .filter(i => i.type !== 'hidden' && i.getBoundingClientRect().width > 2);
          const user = inputs.find(i => ['text', 'email', 'tel', ''].includes((i.type || '').toLowerCase()));
          const sel = (el) => el ? (el.id ? '#' + CSS.escape(el.id)
            : (el.name ? el.tagName.toLowerCase() + '[name="' + el.name + '"]' : null)) : null;
          const btn = form.querySelector('button[type=submit], input[type=submit], button');
          return {user: sel(user), pass: sel(pw), submit: sel(btn)};
        }""") or {}

    def fill_secret(self, user_selector: str, username: str, pass_selector: str | None,
                    password: str, submit_selector: str | None = None) -> str:
        """Fill a login form with credentials the caller supplied. Values are never returned.
        Selectors are optional: without them the form on screen is detected."""
        if not user_selector and not pass_selector:
            found = self._login_selectors()
            user_selector = found.get("user") or ""
            pass_selector = found.get("pass") or ""
            submit_selector = submit_selector or found.get("submit") or ""
            if not pass_selector:
                raise ValueError("no password field found on the page; give selectors explicitly")
        if user_selector:
            self.page.fill(user_selector, username, timeout=15000)
        if pass_selector and password:
            self.page.fill(pass_selector, password, timeout=15000)
        if submit_selector:
            self.page.click(submit_selector, timeout=15000)
        elif pass_selector:
            self.page.press(pass_selector, "Enter", timeout=15000)
        return "filled login form (values redacted)"

    # --- evidence ---------------------------------------------------------------
    def screenshot(self, path: str) -> str:
        # JPEG at a modest quality: vision tokens scale with pixels, and the free
        # Groq tier counts image tokens against a 7k tokens/minute budget.
        self.page.screenshot(path=path, full_page=False, type="jpeg", quality=50)
        return f"saved {path}"

    def screenshot_bytes(self) -> bytes:
        return self.page.screenshot(full_page=False, type="jpeg", quality=50)

    def close(self) -> None:
        try:
            self._save_state()
        finally:
            try:
                self._browser.close()
            finally:
                self._pw.stop()


class FakeBrowser:
    def __init__(self, pages: dict[str, str] | None = None):
        self.pages_text = pages or {}
        self.url = ""
        self.log: list[tuple] = []
        self.downloads: list[str] = []

    def goto(self, url):
        self.url = url
        self.log.append(("goto", url))
        return f"opened {url}"

    def read(self, limit=4000):
        return self.pages_text.get(self.url, "")[:limit]

    def title(self):
        return ""

    def click(self, selector):
        self.log.append(("click", selector))
        return f"clicked {selector}"

    def type(self, selector, text):
        self.log.append(("type", selector, text))
        return f"typed into {selector}"

    def select(self, selector, value):
        self.log.append(("select", selector, value))
        return f"selected {value} in {selector}"

    def press(self, selector, key="Enter"):
        self.log.append(("press", selector, key))
        return f"pressed {key} on {selector}"

    def scroll(self, dy=800, selector=None, to=None):
        self.log.append(("scroll", dy, selector, to))
        return "scrolled"

    def upload(self, selector, path):
        self.log.append(("upload", selector, path))
        return f"uploaded {path} into {selector}"

    def tab(self, op="list", index=None, url=None):
        self.log.append(("tab", op, index, url))
        return "tabs: 0=about:blank"

    def fill_secret(self, user_selector, username, pass_selector, password, submit_selector=None):
        self.log.append(("login", user_selector, pass_selector, submit_selector))
        return "filled login form (values redacted)"

    def elements(self, limit=60):
        self.log.append(("elements", limit))
        return "interactive elements:\n1. #go (button/submit) \"Go\""

    def session_secrets(self):
        return []

    def session_state(self):
        return {"domain": "", "user": "default", "saved_state_loaded": False, "state_dir": ""}

    def screenshot(self, path):
        self.log.append(("screenshot", path))
        return f"saved {path}"

    def screenshot_bytes(self):
        raise NotImplementedError

    def close(self):
        pass
