"""Credentials for a single run.

Values live in memory only: never written to disk, the trace, logs or the model
context. They arrive either inline in the run request (the caller got them from
the vault) or from a provider command that prints JSON for one name:

    SBAGENT_SECRET_CMD="/usr/local/bin/vault-bridge get"

so a real vault bridge can be plugged in without the agent ever storing a password
in its own config, .env or database.
"""
from __future__ import annotations

import json
import os
import shlex
import subprocess


class SecretStore:
    def __init__(self, inline: dict | None = None, provider_cmd: str | None = None):
        self._inline = {k: dict(v) for k, v in (inline or {}).items()}
        self._cmd = provider_cmd if provider_cmd is not None else os.environ.get("SBAGENT_SECRET_CMD", "")
        self._seen: list[str] = []

    def names(self) -> list[str]:
        return sorted(self._inline)

    def get(self, name: str) -> dict:
        if name in self._inline:
            cred = self._inline[name]
        elif self._cmd:
            proc = subprocess.run(shlex.split(self._cmd) + [name], capture_output=True, text=True, timeout=30)
            if proc.returncode != 0:
                raise KeyError(f"secret provider failed for {name!r}: {proc.stderr.strip()[:200]}")
            cred = json.loads(proc.stdout or "{}")
        else:
            raise KeyError(f"no secret named {name!r} for this run")
        out = {"username": str(cred.get("username", "")), "password": str(cred.get("password", ""))}
        self._seen.extend(v for v in out.values() if v)
        return out

    def redact(self, value):
        """Strip any known secret value out of anything we are about to record."""
        as_text = value if isinstance(value, str) else json.dumps(value)
        for v in self._seen:
            if len(v) >= 4:
                as_text = as_text.replace(v, "***")
        if isinstance(value, str):
            return as_text
        try:
            return json.loads(as_text)
        except Exception:
            return as_text

    def __repr__(self) -> str:
        return f"SecretStore(names={self.names()})"
