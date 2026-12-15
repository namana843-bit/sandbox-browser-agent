"""Any OpenAI-compatible chat endpoint (OpenAI, NVIDIA NIM, Groq, OpenRouter, local vLLM...).

Vision: messages may carry OpenAI-style content parts, and every image goes out as a
base64 data URI. NVIDIA's endpoint (https://integrate.api.nvidia.com/v1) documents
exactly that shape for its vision models, and OpenAI and most gateways accept it too.
"""
import json
import os
import re
import time
import urllib.error
import urllib.request


class LLMError(RuntimeError):
    pass


class OpenAICompatLLM:
    def __init__(self, base_url=None, api_key=None, model=None, timeout=180, retries=4):
        self.base_url = (base_url or os.environ.get("LLM_BASE_URL", "https://api.openai.com/v1")).rstrip("/")
        self.api_key = api_key or os.environ.get("LLM_API_KEY", "")
        self.model = model or os.environ.get("LLM_MODEL", "gpt-4o-mini")
        self.timeout = timeout
        self.retries = retries
        # Free tiers rate-limit by tokens per minute, so leave a gap between calls.
        self.min_interval = float(os.environ.get("LLM_MIN_INTERVAL_S", "0"))
        self._last = 0.0

    def complete(self, messages: list[dict]) -> str:
        body = json.dumps({"model": self.model, "messages": messages,
                           "temperature": 0, "max_tokens": 900}).encode()
        last: Exception = LLMError("no attempt made")
        for attempt in range(self.retries + 1):
            if self.min_interval:
                wait = self.min_interval - (time.time() - self._last)
                if wait > 0:
                    time.sleep(wait)
            self._last = time.time()
            req = urllib.request.Request(
                f"{self.base_url}/chat/completions", data=body,
                headers={"Content-Type": "application/json",
                         "Authorization": f"Bearer {self.api_key}",
                         # Some gateways (Groq sits behind Cloudflare) reject urllib's default UA
                         "User-Agent": "sbagent/0.1"},
            )
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    data = json.load(r)
                return data["choices"][0]["message"]["content"] or ""
            except urllib.error.HTTPError as e:
                detail = e.read()[:300].decode("utf-8", "replace")
                last = LLMError(f"HTTP {e.code} from {self.base_url}/chat/completions: {detail}")
                if e.code in (400, 401, 403, 404, 413):  # auth/model/format: retrying will not help
                    break
                if e.code == 429:  # rate limited: wait the window out and try again
                    m = re.search(r"try again in ([0-9.]+)\s*s", detail)
                    wait = float(m.group(1)) + 1.5 if m else 15.0
                    if attempt < self.retries:
                        time.sleep(min(wait, 70))
            except Exception as e:  # timeouts, resets, bad JSON
                last = LLMError(f"{type(e).__name__}: {e}")
            time.sleep(1.5 * (attempt + 1))
        raise last
