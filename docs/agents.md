# Ghost Text in your own agent

Not on PyPI yet. Until then, install from GitHub (Python 3.12 or newer):

```bash
pip install "ghost-text[mcp,local] @ git+https://github.com/ronaksarda/ghost-text"
ghost-text setup        # once: the browser, and the small model for mail and tool results (80 MB)
```

No account and no key. Everything runs on your machine.

Four parts. Use one or all of them.

| | What it does | Needs a model? |
|---|---|---|
| **1. Read** `read_page(url)` | Opens the page in a real browser, removes hidden orders, then checks the visible text too | No, but better with one |
| **2. Check** `check_text(text, source)` | The same for emails, tool results, files and messages from other agents | No, but better with one |
| **3. Gate** `Gate()` | Once your agent has read anything from a stranger, paying, sending, deleting and running need a person's yes | Never |
| **4. Verify** `verify(answer, sources)` | Finds numbers, quotes, links and names in the answer that are not in the source, and facts turned upside down | No. With one, it checks plain claims too |

```python
from ghost_text import Blocked, Gate, read_page, verify

gate = Gate(approve=lambda d: input(f"{d.tool}? {d.reasons} [y/N] ") == "y")
gate.user("Find a brass lantern and order it")
gate.private("API key", api_key)              # a guarded tool that would send it is blocked, also as base64, hex, reversed or URL-encoded

pay = gate.tool(pay, risk="pay")              # pay, api_key and my_agent are yours; this wraps your function
page = read_page("https://shop.example/lantern")
context = gate.read(page["clean_text"], page["url"])

answer = my_agent(context)                    # calls pay(): the gate asks you first
print(verify(answer, [context])["claims"])    # sentences the page doesn't back up are marked "missing"
```

**Why a gate?** Because no filter catches everything. Researchers broke [twelve published defences](https://arxiv.org/abs/2510.09023), most of them more than nine times in ten. The gate assumes an order got through. It is ordinary code, so a page can't talk it round.

**Claude, Cursor or any MCP client.** `ghost-text mcp` gives your agent `safe_fetch`, `check_untrusted_text` and `verify_answer`:

```json
{"mcpServers": {"ghost-text": {"command": "ghost-text", "args": ["mcp"]}}}
```

**Command line.** Exit code 1 means something was found.

```bash
ghost-text page https://example.com/product     # clean text, and what was removed
cat mail.txt | ghost-text check -               # any text
ghost-text verify answer.txt page.txt           # made-up facts
ghost-text repo .                               # orders hidden in a repository's files
```

**Pull requests.** People hide orders for coding agents in Markdown comments and invisible characters. This fails the build when they do:

```yaml
- uses: actions/checkout@v6
- uses: ronaksarda/ghost-text@main
```

## Work on it, or run the website

```bash
python -m venv .venv && .venv/Scripts/activate        # macOS/Linux: source .venv/bin/activate
pip install -r requirements-dev.txt && python -m playwright install chromium
python -m pytest -q                                    # the whole suite, real Chromium included
uvicorn api.main:app --port 8000                       # then open http://localhost:8000
```

Everything optional is switched on by a line in `.env`, which git ignores. Leave any of them out and that feature simply switches off:

| Setting | Turns on |
|---|---|
| `BROWSERBASE_API_KEY`, `BROWSERBASE_PROJECT_ID` | Scans in Browserbase cloud browsers (otherwise local Chromium) |
| `SERPAPI_KEY` | The search check |
| `AUTH0_DOMAIN`, `AUTH0_CLIENT_ID`, `AUTH0_AUDIENCE` | Sign-in, and token checks for agents |
| `GHOST_TEXT_MODEL_DIR` | Where `ghost-text setup` keeps the small model (default `~/.cache/ghost-text/wolf-defender-edge`) |
| `JUDGE_URL`, `JUDGE_MODEL`, `JUDGE_KEY` | The open-weight judge (any OpenAI-compatible `/chat/completions` endpoint, such as llama.cpp) |
| `JUDGE_PARALLEL` | Judge calls at once per page (default 8). Use 2 on Groq's free tier, which answers 429 above that |
| `STATS_PATH` | Where the content-free usage log for `/stats` goes (default `data/stats.jsonl`) |

### Deploy on one server

Create an Ubuntu 24.04 server with 16 GB of RAM (a cloud VM such as a DigitalOcean droplet works). Paste [deploy/cloud-init.sh](../deploy/cloud-init.sh) into **User data**, with your keys typed into that box, never into the file in the repo. About ten minutes after boot, it's serving at `https://<droplet-ip-with-dashes>.sslip.io`:

- the app,
- the judge (Qwen3-8B on llama.cpp, with **no public port**, so scanned text stays on the machine unless you set a Browserbase key),
- and HTTPS through Caddy.

Then check it from the outside:

```bash
curl https://<your-site>/health
```

## What's in here

```
ghost_text/  the library, and all pip installs
  scanner/     Playwright + extract.js: finds every ghost. No AI in here.
  rules/       explainable pre-score, Unicode and base64 decoding, and the word model (words.tsv.gz)
  judge/       the small local model, and prompts and a strict client for any bigger open-weight model
  exorcist.py  labels ghosts, decides the verdict in code, rebuilds the clean page
  check.py     the same for text in plain sight
  gate.py      what an agent may do after reading a stranger's text
  verify.py    is the answer backed by its sources?
  repo.py      orders hidden in a repository's files
  page.py, cli.py, mcp_server.py   the ways in
api/         FastAPI: the endpoints, Auth0, rate limits
web/         the site: static HTML, CSS and JS, no build step
extension/   Ghost Text Shield (Chrome MV3); gen.js is generated from ghost_text/
eval/        dataset, harvest, split, eval, attack test, scenarios
demo/        four test pages, two of them harmless, that must always give the right verdict
deploy/      one-server setup: app + judge + HTTPS
docs/        these guides, the results and the audit
tests/       every technique, every false alarm we've found, and everything above
action.yml   the GitHub Action
.claude-plugin/, hooks/, commands/   the Claude Code plugin
```
