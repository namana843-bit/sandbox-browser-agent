# sandbox-browser-agent

A small browser agent that does its work inside a locked-down cloud sandbox (Docker container).
You give it a task in plain words. It drives a real Chromium (Playwright), one step at a time,
and writes a run record (every step) plus screenshots to `runs/`.

Original code, MVP. Not affiliated with any other project.

## How it works
- `sbagent/agent.py`: loop. The model replies with one JSON action (goto, read, click, type, screenshot, done).
- `sbagent/browser.py`: Playwright browser, plus a fake one for tests.
- `sbagent/llm.py`: any OpenAI-compatible API (OpenAI, Groq, OpenRouter, local).
- `Dockerfile` + `run.sh`: the sandbox. Read-only filesystem, all capabilities dropped, memory and process limits.

## Run
```
export LLM_API_KEY=...            # your key
export LLM_BASE_URL=https://api.groq.com/openai/v1   # optional
export LLM_MODEL=llama-3.3-70b-versatile              # optional
./run.sh "Open https://example.com and tell me the page heading"
```
Deploy on any cloud VM with Docker (a small free-tier VM works) and call `./run.sh` there.

## Test
```
python -m unittest discover tests
```

## Safety
The agent refuses to type into password/card fields and is told to stop when a task needs them.
It has no access to your accounts unless you pass them in.

## Not done yet
Live view / human takeover, multiple parallel agents, queue/API server, screenshots fed back to the model.
