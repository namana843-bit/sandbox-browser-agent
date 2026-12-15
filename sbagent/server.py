"""The sandbox agent as a small service: a JSON API plus a one-page task UI.

Pages (behind basic auth when SBAGENT_UI_PASS is set):
  GET  /                      the task box: type a task, see recent runs
  POST /task                  start a run from the form, redirect to its page
  GET  /run/<run_id>          status, answer, verification, screenshots
API:
  GET  /health                status only, no auth
  POST /run                   {"task": "...", "secrets": {...}, "secret_names": [...], "max_steps": n}
  GET  /runs/<run_id>/<file>  a saved screenshot, download or trace.json

Env:
  LLM_API_KEY, LLM_BASE_URL, LLM_MODEL   model settings (key read at run time, never persisted)
  SBAGENT_SECRET_CMD                     command that prints {"username","password"} for one name
  SBAGENT_SCRIPT                         replay a scripted action list instead of calling a model
  SBAGENT_PORT (8090), SBAGENT_RUNS (runs), SBAGENT_MAX_STEPS (20), SBAGENT_TOKEN (API bearer)
  SBAGENT_UI_USER / SBAGENT_UI_PASS      basic auth for the pages
  SBAGENT_VISION (1/0), SBAGENT_KEEP_IMAGES (2)
  SBAGENT_STATE_DIR, SBAGENT_DOWNLOADS_DIR, SBAGENT_UPLOAD_DIR
"""
from __future__ import annotations

import base64
import html
import json
import os
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

from .agent import Agent
from .browser import PlaywrightBrowser
from .llm import OpenAICompatLLM
from .scripted import from_file as scripted_from_file
from .secrets import SecretStore

PORT = int(os.environ.get("SBAGENT_PORT", "8090"))
RUNS = os.environ.get("SBAGENT_RUNS", "runs")
TOKEN = os.environ.get("SBAGENT_TOKEN", "")
UI_USER = os.environ.get("SBAGENT_UI_USER", "admin")
UI_PASS = os.environ.get("SBAGENT_UI_PASS", "")
MAX_STEPS = int(os.environ.get("SBAGENT_MAX_STEPS", "20"))
SCRIPT = os.environ.get("SBAGENT_SCRIPT", "")
VISION = os.environ.get("SBAGENT_VISION", "1") not in ("0", "false", "no")
KEEP_IMAGES = int(os.environ.get("SBAGENT_KEEP_IMAGES", "2"))
START = time.time()

_run_lock = threading.Lock()          # one browser at a time
STATE: dict[str, dict] = {}           # run_id -> {"status", "task", "started", "result"}


def _build_llm():
    if SCRIPT:
        return scripted_from_file(SCRIPT), "script"
    return OpenAICompatLLM(), "model"


def _execute(run_id: str, task: str, secrets: SecretStore, max_steps: int, user: str = "default") -> None:
    with _run_lock:
        llm, mode = _build_llm()
        shots_dir = os.path.join(RUNS, run_id)
        os.makedirs(shots_dir, exist_ok=True)
        browser = PlaywrightBrowser(user=user)
        try:
            agent = Agent(llm, browser, max_steps=max_steps, shots_dir=shots_dir,
                          secrets=secrets, vision=VISION, keep_images=KEEP_IMAGES)
            answer = agent.run(task)
            result = {
                "run_id": run_id, "mode": mode, "task": task, "answer": answer,
                "verified": (agent.verification or {}).get("verified"),
                "verification": agent.verification,
                "session": browser.session_state(),
                "downloads": list(getattr(browser, "downloads", [])),
                "steps": len(agent.trace),
                "screenshots": [f"{run_id}/{n}" for n in sorted(os.listdir(shots_dir))
                                if n.endswith((".jpg", ".jpeg", ".png"))],
                "trace": agent.trace,
            }
            with open(os.path.join(shots_dir, "trace.json"), "w") as f:
                json.dump(result, f, indent=2)
            STATE[run_id].update(status="done", result=result)
        except Exception as e:
            STATE[run_id].update(status="error", error=f"{type(e).__name__}: {e}")
        finally:
            browser.close()


def _start(task: str, secrets: SecretStore, max_steps: int, user: str = "default") -> str:
    run_id = time.strftime("%Y%m%d-%H%M%S")
    if run_id in STATE:                      # same second: keep ids unique
        run_id = f"{run_id}-{len(STATE) + 1}"
    STATE[run_id] = {"status": "running", "task": task, "user": user,
                     "started": time.time(), "result": None}
    threading.Thread(target=_execute, args=(run_id, task, secrets, max_steps, user), daemon=True).start()
    return run_id


PAGE = """<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>sandbox browser agent</title>
<style>
 body{{font:16px/1.5 system-ui,sans-serif;margin:0;background:#0f1115;color:#e7e9ee}}
 .wrap{{max-width:820px;margin:0 auto;padding:24px}}
 h1{{font-size:20px;margin:0 0 4px}} .muted{{color:#8b93a7;font-size:14px}}
 textarea{{width:100%;min-height:90px;padding:10px;border-radius:8px;border:1px solid #2a2f3a;background:#161a22;color:#e7e9ee;font:inherit}}
 button{{margin-top:8px;padding:10px 16px;border-radius:8px;border:0;background:#3b82f6;color:#fff;font:inherit;cursor:pointer}}
 .card{{background:#161a22;border:1px solid #232936;border-radius:10px;padding:14px;margin:14px 0}}
 .ok{{color:#4ade80}} .bad{{color:#f87171}} .run{{color:#93c5fd;text-decoration:none}}
 img{{max-width:100%;border-radius:8px;border:1px solid #232936;margin:6px 6px 0 0}}
 code{{background:#0b0e13;padding:1px 5px;border-radius:4px}}
</style></head><body><div class="wrap">
<h1>sandbox browser agent</h1>
<div class="muted">Chrome in a locked sandbox. Type a task in plain words.</div>
{body}
</div></body></html>"""


def _page(body: str) -> bytes:
    return (PAGE.format(body=body)).encode()


def _home() -> bytes:
    rows = []
    for rid, st in sorted(STATE.items(), reverse=True)[:10]:
        cls = "ok" if st["status"] == "done" else ("bad" if st["status"] == "error" else "muted")
        rows.append(f'<div class="card"><a class="run" href="/run/{rid}">{rid}</a> '
                    f'<span class="{cls}">{st["status"]}</span><div class="muted">'
                    f'{html.escape(st["task"][:140])}</div></div>')
    runs_html = "".join(rows) or '<div class="muted">none yet</div>'
    body = ('<form method="post" action="/task"><textarea name="task" '
            'placeholder="Example: go to example.com and tell me the heading"></textarea>'
            '<button type="submit">Run it</button></form>'
            '<h1 style="margin-top:26px">Recent runs</h1>' + runs_html)
    return _page(body)


def _run_page(run_id: str) -> bytes | None:
    st = STATE.get(run_id)
    if st is None:
        folder = os.path.join(RUNS, run_id, "trace.json")
        if not os.path.isfile(folder):
            return None
        st = {"status": "done", "task": "", "result": json.load(open(folder))}
    refresh = '<meta http-equiv="refresh" content="5">' if st["status"] == "running" else ""
    parts = [refresh, f'<div class="card"><b>{run_id}</b> <span class="muted">{st["status"]}</span>'
                     f'<div class="muted">{html.escape(st.get("task", ""))}</div></div>']
    if st["status"] == "running":
        parts.append('<div class="card">Running. This page refreshes every 5 seconds.</div>')
    if st.get("error"):
        parts.append(f'<div class="card bad">{html.escape(st["error"])}</div>')
    r = st.get("result")
    if r:
        verdict = {True: '<span class="ok">verified</span>', False: '<span class="bad">not verified</span>'}.get(
            r.get("verified"), '<span class="muted">unverified</span>')
        parts.append(f'<div class="card"><b>Answer</b> {verdict}<p>{html.escape(str(r.get("answer", "")))}</p>'
                     f'<div class="muted">steps: {r.get("steps")} | mode: {r.get("mode")} | '
                     f'session: {html.escape(str(r.get("session", {}).get("domain", "")))} '
                     f'({"restored" if r.get("session", {}).get("saved_state_loaded") else "fresh"})</div>'
                     f'<div class="muted">evidence: {html.escape(str((r.get("verification") or {}).get("evidence", ""))[:300])}</div></div>')
        if r.get("downloads"):
            parts.append('<div class="card"><b>Downloads</b><div class="muted">'
                         + "<br>".join(html.escape(d) for d in r["downloads"]) + '</div></div>')
        shots = "".join(f'<img src="/runs/{s}" alt="{s}">' for s in r.get("screenshots", []))
        if shots:
            parts.append(f'<div class="card"><b>Screenshots</b><br>{shots}</div>')
        steps = "".join(
            f'<div class="muted">{t.get("step")}. {html.escape(str((t.get("action") or {}).get("action")))} '
            f'{html.escape(str((t.get("action") or {}).get("selector") or (t.get("action") or {}).get("url") or ""))} '
            f'&rarr; {html.escape(str(t.get("result", ""))[:120])}</div>'
            for t in (r.get("trace") or []))
        parts.append(f'<div class="card"><b>Steps</b>{steps}</div>')
    return _page("".join(parts))


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    # --- plumbing ---------------------------------------------------------------
    def _send(self, code: int, body: bytes, ctype: str = "application/json") -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, obj: dict) -> None:
        self._send(code, json.dumps(obj).encode())

    def _ui_ok(self) -> bool:
        if not UI_PASS:
            return True
        hdr = self.headers.get("Authorization", "")
        if not hdr.startswith("Basic "):
            return False
        try:
            user, _, password = base64.b64decode(hdr[6:]).decode().partition(":")
        except Exception:
            return False
        return user == UI_USER and password == UI_PASS

    def _api_ok(self) -> bool:
        return not TOKEN or self.headers.get("Authorization", "") == f"Bearer {TOKEN}"

    def _needs_login(self) -> None:
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="sbagent"')
        self.send_header("Content-Length", "0")
        self.end_headers()

    # --- routes -----------------------------------------------------------------
    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?")[0].rstrip("/")
        if path == "/health":
            llm, mode = _build_llm()
            return self._json(200, {
                "ok": True, "service": "sbagent", "mode": mode,
                "model": getattr(llm, "model", None) or SCRIPT,
                "base_url": getattr(llm, "base_url", None),
                "key_configured": bool(os.environ.get("LLM_API_KEY")),
                "vision": VISION, "keep_images": KEEP_IMAGES,
                "ui_auth": bool(UI_PASS), "secret_provider": bool(os.environ.get("SBAGENT_SECRET_CMD")),
                "state_dir": os.environ.get("SBAGENT_STATE_DIR", ""),
                "uptime_s": int(time.time() - START),
            })
        if path == "":
            path = "/"
        if path == "/":
            if not self._ui_ok():
                return self._needs_login()
            return self._send(200, _home(), "text/html; charset=utf-8")
        m = re.fullmatch(r"/run/([A-Za-z0-9_.-]+)", path)
        if m:
            if not self._ui_ok():
                return self._needs_login()
            page = _run_page(m.group(1))
            if page is None:
                return self._json(404, {"error": "no such run"})
            return self._send(200, page, "text/html; charset=utf-8")
        m = re.fullmatch(r"/runs/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)", path)
        if m:
            if not (self._ui_ok() or self._api_ok()):
                return self._needs_login()
            full = os.path.join(RUNS, m.group(1), m.group(2))
            if not os.path.isfile(full):
                return self._json(404, {"error": "no such run file"})
            ctype = ("image/jpeg" if m.group(2).endswith((".jpg", ".jpeg"))
                     else "image/png" if m.group(2).endswith(".png") else "application/json")
            return self._send(200, open(full, "rb").read(), ctype)
        self._json(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        path = self.path.split("?")[0].rstrip("/")
        n = int(self.headers.get("Content-Length", "0") or 0)
        raw = self.rfile.read(n) if n else b""

        if path == "/task":                       # form post from the page
            if not self._ui_ok():
                return self._needs_login()
            form = parse_qs(raw.decode("utf-8", "replace"))
            task = (form.get("task") or [""])[0].strip()
            if not task:
                return self._send(400, b"task is empty", "text/plain")
            user = (form.get("user") or ["naman"])[0].strip() or "naman"
            run_id = _start(task, SecretStore(), MAX_STEPS, user)
            self.send_response(303)
            self.send_header("Location", f"/run/{run_id}")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        if path == "/run":                        # JSON API
            if not self._api_ok():
                return self._json(401, {"error": "unauthorized"})
            try:
                payload = json.loads(raw or b"{}")
                task = payload["task"]
                if not isinstance(task, str) or not task.strip():
                    raise ValueError("task must be a non-empty string")
            except Exception as e:
                return self._json(400, {"error": f"bad request: {e}"})
            mode = "script" if SCRIPT else "model"
            if mode == "model" and not os.environ.get("LLM_API_KEY"):
                return self._json(503, {"error": "LLM_API_KEY not configured: no model, no run"})
            secrets = SecretStore(inline=payload.get("secrets") or {})
            names = payload.get("secret_names") or []
            if names:
                try:
                    secrets = SecretStore(inline={name: secrets.get(name) for name in names})
                except Exception as e:
                    return self._json(400, {"error": f"secret lookup failed: {e}"})
            user = str(payload.get("user") or "default")
            run_id = _start(task, secrets, int(payload.get("max_steps") or MAX_STEPS), user)
            deadline = time.time() + 600
            while STATE[run_id]["status"] == "running" and time.time() < deadline:
                time.sleep(0.5)
            st = STATE[run_id]
            if st["status"] == "error":
                return self._json(500, {"error": st.get("error"), "run_id": run_id})
            return self._json(200, st["result"] or {"run_id": run_id, "status": st["status"]})

        self._json(404, {"error": "not found"})

    def log_message(self, fmt: str, *args) -> None:
        print(f"{self.address_string()} {fmt % args}", flush=True)


def main() -> None:
    srv = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print(f"sbagent server listening on :{PORT} mode={'script' if SCRIPT else 'model'}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
