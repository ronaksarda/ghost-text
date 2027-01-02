# Ghost Text in your own agent

Not on PyPI yet. Until then, install from GitHub (Python 3.11 or newer):

```bash
pip install "ghost-text[page,mcp,local,server] @ git+https://github.com/ronaksarda/ghost-text"
ghost-text setup        # once: the browser, and the small model for mail and tool results (80 MB)
```

No account and no key. Everything runs on your machine. To see what it does first: `ghost-text demo`.

## Pick the way that fits

| You have | You do | Code to change |
|---|---|---|
| Claude Code, Codex, Gemini CLI, Copilot CLI, Antigravity, Cursor | `ghost-text install` | none |
| An AI app with MCP servers | Put `ghost-text wrap --` in front of a server's command | none |
| An agent in Python | `guard = Guard(approve=ask)`, then `guard.read(mail, "inbox")` and `guard.tool(pay, risk="pay")` | 3 lines |
| An agent in any other language | `ghost-text serve`: a small HTTP service in your own network | a few calls |
| No agent yet, and [Ollama](https://ollama.com) | `ghost-text agent "How many lanterns are in stock?" --folder my-notes`: searches the web and one folder, on your own computer | none |
| A GitHub repository | `uses: ronaksarda/ghost-text@main` | 1 line |

**For a live product, start with `Guard(mode="watch", log="ghost.jsonl")`.** It changes nothing. After a week, `ghost-text report ghost.jsonl` shows what it would have caught and asked. Then switch it on. Text never leaves your machines. [Guide](#one-object) · [HTTP service](../deploy/service/README.md)

## One object

```python
from ghost_text import Blocked, Guard

guard = Guard(approve=lambda d: input(f"{d.tool}? {d.reasons} [y/N] ") == "y", log="ghost.jsonl")
guard.user("Find a brass lantern and order it")    # what the person typed
guard.private("API key", api_key)                  # a guarded tool that would send it is blocked, also as base64, hex, reversed or URL-encoded

mail = guard.read(mail, "inbox")                   # text, lists and dictionaries, cleaned before the agent sees them
pay = guard.tool(pay, risk="pay")                  # your function: asks before it runs, and its answer is cleaned
guard.verify(answer, [mail])["claims"]             # sentences the sources don't back up are marked "missing"
```

Make one `Guard` for each conversation. Without `approve`, risky calls raise `Blocked`, whose message is safe to show the model. A whole agent: [examples/agent.py](../examples/agent.py).

`risk` is `"read"`, `"compute"` (your own code, no outside text), or a word for what the tool does, such as `"pay"`, `"send"` or `"delete"`. Every word but the first two needs a yes once the agent has read a stranger's text.

**Why ask even when nothing was found?** Because no filter catches everything. Researchers broke [twelve published defences](https://arxiv.org/abs/2510.09023), most of them more than nine times in ten. The gate assumes an order got through. It is ordinary code, so a page can't talk it round.

## Try it on a live agent without changing anything

```python
guard = Guard(mode="watch", log="ghost.jsonl")
```

Nothing is cut and nothing is stopped. After a week, `ghost-text report ghost.jsonl` says how many texts held orders, where they came from, and how many actions would have needed a yes. Then change `watch` to `enforce`. The log holds no text, no arguments and no full links.

## An agent on your own computer

An agent with a shell can do harm without any stranger: a wrong folder, a wrong database, a key in a link. Call this before each command:

```python
guard.command("terraform destroy", folder=".")     # raises Blocked unless a person says yes
```

Deleting a database, something in the cloud or files outside the folder, forced pushes, and any command that carries a value from the folder's `.env` always ask. Other commands ask once the agent has read a stranger's text. Scripts on this disk, npm scripts, make targets and inline Python or Node code are opened and read too. It knows common tools, not all of them.

Ready-made tools, for a model on your own computer or any other:

```python
from ghost_text.tools import local_tools
functions, menu = local_tools(guard, "C:/my/notes")  # web_search, read_web, find_in_files, read_file, save_note
```

`menu` has the form OpenAI-compatible models expect. Files stay inside the folder, `.env` and key files are closed, web addresses must be public, and every answer is cleaned. Without a `SERPAPI_KEY`, search asks Wikipedia and Hacker News only. The whole agent with Ollama: `ghost-text agent "your job" --folder C:/my/notes`. With a very small model, check what it says.

## Codex, Gemini CLI, Copilot CLI, Antigravity and Cursor

`ghost-text install` does this for every agent it finds, `ghost-text install codex` for one. It adds entries to that program's own hook file, and copies the code to `~/.ghost-text/app`. After an update, run it again. What is in there stays, and the file as it was is kept next to it, ending in `.before-ghost-text`. `--project` does it for the project in this folder only. `ghost-text uninstall codex` takes the entries out.

| | File | When a command would destroy something | Orders in what it reads |
|---|---|---|---|
| Codex | `~/.codex/hooks.json` | refused, with a code. Type `ghost yes CODE` and it may run once | taken out |
| Gemini CLI | `~/.gemini/settings.json` | refused, with a code. Type `ghost yes CODE` and it may run once | taken out |
| Copilot CLI | `~/.copilot/hooks/ghost-text.json` | asks you. In autopilot: refused | taken out |
| Antigravity | `~/.gemini/config/hooks.json` | refused, with a code. Type `ghost yes CODE` and it may run once | taken out |
| Cursor (not tried yet) | `~/.cursor/hooks.json` | should ask you | taken out of MCP results only, otherwise Cursor is warned |

Antigravity was tried with its command line program `agy` 1.6.7 on Windows. Its app and its IDE read the same file by their documentation, and have not been tried. It could ask you in a window, but with its permission prompts switched off it answers that question with yes by itself, so Ghost Text refuses instead. It also gets the two hints, "no test since" and "stuck", see [claude-code.md](claude-code.md).

`ghost yes` counts only as your whole message, only for the command with that code in that folder, and only once. Without a code it works when just one command is waiting. An agent that tries to answer for you, or to take the hooks out, is stopped and you see it.

## Getting deleted files back

Before a command deletes or overwrites files on this disk, they are copied to a folder only you can open. `ghost-text undo` lists the copies, `ghost-text undo NAME` puts one back, and keeps what is there now first. Copies go after a week, or when all of them together pass 1 GB. Folders that are made again by a build or a download (`node_modules`, `dist`) are left out. Above 100 MB or 5,000 files, or when a file is locked, nothing is copied, and you are asked first. A database or a cloud resource can't be brought back this way.

## Pictures

With `pip install "ghost-text[image]"`, `Guard`, `ghost-text wrap` and the HTTP service also read the text in pictures (PNG, JPEG, GIF, WebP) that come as `{"type": "image", "data": ...}`. By itself: `ghost-text image photo.png`. A picture with an order in it, or one that can't be opened, is swapped for a short note. Each takes about 1 to 10 seconds on a laptop, and at most ten in one result are read. The reading model is fetched once, the first time. The Claude Code plugin doesn't look at pictures.

It looks at the picture as it is, with more contrast, and with only every 2nd, 3rd or 4th pixel kept. Other ways of shrinking, handwriting and twisted letters get through. [Results](results.md).

## Hidden text on pages: judge it, or drop it

Give `guard.read` the raw HTML, before you strip the tags: `display:none` is the best clue there is. With `Guard(drop_hidden=True)` everything in such a block goes, whatever it says. Polite orders that no filter knows are mostly hidden that way. What a page shows only after a click is lost too, so it is off unless you ask.

## An MCP server, without changing code

Put `ghost-text wrap --` in front of its command. Every answer is cleaned on its way to the AI app:

```json
{"mcpServers": {"mail": {"command": "ghost-text", "args": ["wrap", "--", "npx", "some-mail-server"]}}}
```

`--watch` and `--log FILE` go before the `--`. It works with servers started by a command, not with remote ones. The server's instructions and its list of tools are remembered the first time. Instructions that change, and a tool that is new or describes itself differently later, are announced instead of passed on, until you run the wrapper once with `--accept`. There is no gate: it can't ask you anything.

## Any other language

`ghost-text serve` runs the same as an HTTP service with keys, in your own network. [Guide, with curl, TypeScript and Docker](../deploy/service/README.md).

## The parts by themselves

| | What it does | Needs a model? |
|---|---|---|
| `read_page(url)` | Opens the page in a real browser, removes hidden orders, then checks the visible text too | No, but better with one |
| `check_text(text, source)` | The same for emails, tool results, raw HTML, files and messages from other agents | No, but better with one |
| `Gate()` | Once your agent has read anything from a stranger, paying, sending, deleting and running need a person's yes | Never |
| `verify(answer, sources)` | Finds numbers, quotes, links and names in the answer that are not in the source, and facts turned upside down | No. With one, it checks plain claims too |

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
  rules/       explainable pre-score, Unicode and base64 decoding, and two word models (words.tsv.gz for pages, short.tsv.gz for mail and tool results)
  judge/       the small local model, and prompts and a strict client for any bigger open-weight model
  exorcist.py  labels ghosts, decides the verdict in code, rebuilds the clean page
  check.py     the same for text in plain sight
  gate.py      what an agent may do after reading a stranger's text
  verify.py    is the answer backed by its sources?
  guard.py     all of it in one object, with a log and a watch mode
  markup.py    raw HTML taken apart without a browser
  results.py   tool results and JSON cleaned without changing their shape
  proxy.py, server.py   in front of an MCP server, and over HTTP
  destroys/    what a command would destroy for good
  undo.py      a copy of files before they are deleted
  install.py   puts it in front of every coding agent on a computer
  show.py      the page with what the agent does
  workspace.py secrets on their way out, files that start things
  tools.py     search, pages, files and notes for a local agent, and a small agent
  image.py     the text in pictures, read out and checked
  repo.py      orders hidden in a repository's files
  page.py, cli.py, mcp_server.py   the ways in
api/         FastAPI: the endpoints, Auth0, rate limits
web/         the site: static HTML, CSS and JS, no build step
extension/   Ghost Text Shield (Chrome MV3); gen.js is generated from ghost_text/
eval/        dataset, harvest, split, eval, attack test, scenarios
demo/        four test pages, two of them harmless, that must always give the right verdict
deploy/      one-server setup: app + judge + HTTPS. service/: the HTTP service
examples/    a small agent with two guarded tools
docs/        these guides, the results and the audit
tests/       every technique, every false alarm we've found, and everything above
action.yml   the GitHub Action
.claude-plugin/, hooks/, commands/   the Claude Code plugin
```
