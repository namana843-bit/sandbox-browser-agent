# Sandbox Browser Agent

A small browser agent that runs inside a Docker sandbox. You give it a task in plain
words. It drives a real Chromium with Playwright one action at a time, looks at a
screenshot after every step, and comes back with an answer it checked against the page
before trusting it.

Original code, written from scratch. Not affiliated with any other project.

## What it does

- **Vision loop.** The model replies with one JSON action per turn. After each action it
  gets the result, a fresh screenshot, and a short text summary of the steps so far, so a
  task that spans several pages does not fall apart when old screenshots drop out of context.
- **Verified answers.** When the model says it is done, the page is checked for evidence
  (success or failure wording, URL change) and the model has to confirm its answer with a
  quote from the page. Unverified answers are marked as such.
- **Saved sessions.** Cookies and localStorage are kept per user and per site, so a second
  run on the same site starts logged in. State files are `0600` inside a `0700` directory,
  and their contents never go to the model or the trace.
- **Downloads.** A click that downloads a file saves it to the downloads directory and the
  agent gets the path back, so it can mention the file in its answer.
- **One-run secrets.** Passwords arrive for a single run, from the run request or a vault
  command. They stay in memory, the model never sees them, and anything recorded is scrubbed.
- **Small service on top.** A one-page task UI behind basic auth, plus a JSON API.
- **Sandbox first.** The container runs read-only, without capabilities, with memory and
  process limits.

## How it works

| File | What it is |
| --- | --- |
| `sbagent/agent.py` | The loop: prompt, action parsing, execution, verification, run record |
| `sbagent/browser.py` | Playwright browser: actions, saved sessions, downloads, plus a fake browser for tests |
| `sbagent/llm.py` | Any OpenAI-compatible chat endpoint, with image input, retries and a rate-limit gap |
| `sbagent/secrets.py` | Per-run credentials in memory, with redaction of recorded output |
| `sbagent/server.py` | HTTP service: JSON API and the task page |
| `sbagent/scripted.py` | Replay a fixed action list instead of calling a model |
| `sbagent/cli.py` | Command line entry point |
| `Dockerfile`, `run.sh`, `docker-compose.yml` | The sandbox |

## Quick start

Local, no Docker:

```bash
pip install -r requirements.txt
python -m playwright install chromium
export LLM_BASE_URL=https://api.groq.com/openai/v1
export LLM_MODEL=qwen/qwen3.8-27b
export LLM_API_KEY=...          # read at run time, never written to a file
python -m sbagent "Open https://example.com and tell me the page heading"
```

The run record, with every step and its screenshot, lands in `runs/`.

In the sandbox:

```bash
docker build -t sbagent .
./run.sh "Open https://example.com and tell me the page heading"
```

Run a fixed action list with no model and no key:

```bash
./run.sh --script scripts/form.json "fill the practice form"
```

## The service and the task page

```bash
docker compose up -d --build
curl -s localhost:8090/health
```

Open `http://127.0.0.1:8090/` for the task page: type a task, press Run, and watch the
answer, the verification, the steps and the screenshots on the run page. The page and the
run pages ask for basic auth when `SBAGENT_UI_PASS` is set. `/health` is open so a
supervisor can check the service without a credential.

Keep the page on loopback. It can start runs and read screenshots, so it does not belong on
a public address.

JSON API:

```bash
curl -s -X POST localhost:8090/run -H 'Content-Type: application/json' \
  -d '{"task":"Open https://example.com and tell me the page heading"}'
```

```
GET  /health                service state, no auth
POST /run                   {"task", "secrets", "secret_names", "max_steps", "user"}
GET  /run/<run_id>          the run page: status, answer, verification, screenshots
GET  /runs/<run_id>/<file>  a saved screenshot, download or trace.json
POST /task                  form post from the task page
```

Runs are serialized: one browser at a time. `SBAGENT_TOKEN` adds a bearer check on `/run`.

## Settings

| Variable | Default | What it does |
| --- | --- | --- |
| `LLM_BASE_URL` | `https://api.openai.com/v1` | Any OpenAI-compatible endpoint |
| `LLM_MODEL` | `gpt-4o-mini` | Model name |
| `LLM_API_KEY` | none | Read at run time, never persisted |
| `LLM_MIN_INTERVAL_S` | `0` | Gap between model calls, for free tiers with token limits |
| `SBAGENT_MAX_STEPS` | `20` | Step cap per run |
| `SBAGENT_VISION` | `1` | `0` for text-only models |
| `SBAGENT_KEEP_IMAGES` | `2` | How many screenshots stay in context |
| `SBAGENT_SECRET_CMD` | none | Command that prints `{"username","password"}` for one secret name |
| `SBAGENT_USER` | `default` | Session folder for runs that do not name a user |
| `SBAGENT_STATE_DIR` | `state` | Saved sessions, one file per site |
| `SBAGENT_DOWNLOADS_DIR` | `downloads` | Where downloads are saved |
| `SBAGENT_UPLOAD_DIR` | `uploads` | The only directory uploads may come from |
| `SBAGENT_PORT` | `8090` | Service port |
| `SBAGENT_RUNS` | `runs` | Run records and screenshots |
| `SBAGENT_TOKEN` | none | Bearer token for `POST /run` |
| `SBAGENT_UI_USER`, `SBAGENT_UI_PASS` | `admin`, none | Basic auth for the pages; off when the password is empty |
| `SBAGENT_SCRIPT` | none | Serve a scripted action list instead of a model |

## Actions the model can take

| Action | What it does |
| --- | --- |
| `goto` | Open a URL |
| `read` | Page text |
| `elements` | Visible buttons, links and fields with usable CSS selectors |
| `click` | Click a selector |
| `type` | Fill a field (refuses password and card fields) |
| `select` | Choose a dropdown option |
| `press` | Press a key, for example Enter to submit |
| `scroll` | By pixels, to a selector, or to top or bottom |
| `upload` | Set a file input, from the upload directory only |
| `tab` | New, list, switch or close tabs |
| `login` | Fill a login form from a per-run secret, then submit |
| `screenshot` | Save a screenshot |
| `done` | Finish with an answer |

## Credentials

Passwords never live in this repo, its config or a database. They arrive for one run:

- inline in the run request, `{"task": ..., "secrets": {"name": {"username": ..., "password": ...}}}`,
  which is what a caller that read them from a vault sends, or
- from a provider command, `SBAGENT_SECRET_CMD="/usr/local/bin/vault-bridge get"`, which
  prints `{"username": ..., "password": ...}` for the name given as its argument.

Either way the values stay in process memory. The `login` action fills the form directly,
so the model never sees them, and anything the agent records is scrubbed of them.

## Tests

```bash
python -m unittest discover tests
```

The unit tests need no browser and no key. Two end-to-end scripts drive a real Chromium
against public practice pages (no account of anyone's is touched):

```bash
python -m tests.smoke_browser https://example.com
python -m tests.e2e_form
SBAGENT_SECRET_CMD="python -m tests.fake_vault" python -m tests.e2e_login
```

`tests/fake_vault.py` returns the practice site's own published demo credential, which is
what makes the login test runnable without a vault.

## Limits

- No CAPTCHA or two-factor handling, no queue, no live view or human takeover.
- One browser at a time; a run holds the lock until it finishes.
- No per-site skills, so sites with heavy bot detection will need work.
- Verification is a page-evidence check, not proof. Treat a run as evidence to look at, not
  as a guarantee.
- The task page is single-user basic auth over plain HTTP. Keep it on loopback.

## License

MIT, see `LICENSE`.
