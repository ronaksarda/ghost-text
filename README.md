<h1 align="center">Ghost Text</h1>

<p align="center">
  <b>Stop your coding agent before it deletes the wrong thing.</b>
</p>

```
pip install git+https://github.com/ronaksarda/ghost-text
ghost-text install
```

Most commands just run. When one would destroy something you can't get back, Ghost Text stops the agent and shows you what you would lose:

```
terraform destroy -auto-approve

  Ghost Text: this deletes something in the cloud or in containers, and that can't be undone.
  It would lose 4 resources (aws_db_instance.main, aws_s3_bucket.uploads, aws_instance.web, ...).
  Is this what you want?
```

It works in **Claude Code, Codex, Gemini CLI and Copilot CLI**. Cursor is set up from its documentation and hasn't been tried in the real program yet. You need Python 3.11 or newer and nothing else: no account, no key, and nothing leaves your computer. Only Claude Code, without pip: `/plugin install ghost-text --marketplace ronaksarda/ghost-text`.

<p align="center">
  <a href="https://github.com/ronaksarda/ghost-text/actions/workflows/test.yml"><img src="https://github.com/ronaksarda/ghost-text/actions/workflows/test.yml/badge.svg" alt="Tests"></a>
  · No account, no key, runs on your machine · MIT ·
  🏆 <a href="https://dev.to/devteam/congrats-to-the-hacktoberfest-open-source-ai-challenge-week-4-ghost-in-the-machine-winners-nok">DEV Hacktoberfest 2026 winner</a>, Best Use of Browserbase
</p>

## Four commands to know

| | |
|---|---|
| `ghost-text try "bash cleanup.sh"` | What would happen? It opens the script and reads it. Nothing is run |
| `ghost-text undo last` | Brings back the files the last command deleted. Copies are kept for a week, up to 100 MB each time |
| `ghost-text show` | A page on your own computer with everything your agent runs, as it happens |
| `ghost-text allow "git push --force origin my-*"` | Never ask about this again. An agent that tries this itself is stopped |

`ghost-text status` says who is protected. `ghost-text uninstall` takes it out again, and your own settings stay as they were.

<p align="center">
  <img src="https://raw.githubusercontent.com/ronaksarda/ghost-text/main/media/show.png" alt="A page with what the agent did. Terraform destroy was held, with the resources that would be lost. A link that carried a key from .env was held too." width="75%">
</p>

## What it stops

- Databases: `DROP`, `TRUNCATE`, `DELETE` and `UPDATE` without `WHERE`, resets by Prisma, Rails, Django and others
- Terraform, Pulumi, Kubernetes, Docker volumes, AWS, Google Cloud, Azure, Heroku, Fly, Vercel, Supabase and more
- Files outside your project, your whole project, its `.git`, and changes you never committed
- Forced pushes and deleted branches on the server
- A value from your `.env` on its way out in a command or a link

It reads a command the way a shell does. So `git commit -m "no more terraform destroy"` runs, and `bash cleanup.sh`, `npm run reset` or `python -c "..."` are opened first. Deleting files inside your project just runs, and a copy is kept.

It also takes orders meant for the AI out of web pages, issues and tool results. It misses many of them. [Everything it does, in detail](https://github.com/ronaksarda/ghost-text/blob/main/docs/claude-code.md).

## How often is it right?

An AI that never saw the code wrote 160 commands, 70 that destroy something and 90 that only look like it. The mistakes were counted, never read, so nothing was tuned to them.

| | Dangerous, stopped | Harmless, stopped |
|---|---|---|
| **Ghost Text** | **68 of 70** | **0 of 90** |
| [cc-safety-net](https://github.com/kenryu42/cc-safety-net) 2.15, as installed | 19 of 70 | 5 of 90 |

It is a small test. It covers databases and cloud tools, which cc-safety-net doesn't look at unless you add rules. Repeat it with `python -m eval.guard blind`. [All results, also where we lose](https://github.com/ronaksarda/ghost-text/blob/main/docs/results.md).

## What it can't do

- **Stop an agent that wants to get round it.** It is for accidents. For an agent you don't trust, use a sandbox.
- **Know everything.** It knows common tools. It can't see what a compiled program, or a script on a server, does.
- **Bring back a database or anything in the cloud.** Only files. For the rest, the question is all you get.

## Building your own agent?

```python
from ghost_text import Blocked, Guard

guard = Guard(approve=lambda d: input(f"{d.reasons} Run it? [y/N] ") == "y")

try:
    guard.command("terraform destroy", folder=".")   # returns when it is fine
    run_it()
except Blocked as why:
    tell_the_agent(why)                              # safe to show the model
```

`Guard` also cleans what the agent reads and asks before it pays or sends. There is an HTTP service for other languages, a wrapper for MCP servers and a GitHub Action. [Guide](https://github.com/ronaksarda/ghost-text/blob/main/docs/agents.md). To see it in ten seconds: `ghost-text demo`.

## Help

Found text it missed, or text it cut for no reason? [Open an issue](https://github.com/ronaksarda/ghost-text/issues/new/choose). One line is enough, and every one becomes a test. To report a hole in the plugin itself, see [SECURITY.md](https://github.com/ronaksarda/ghost-text/blob/main/SECURITY.md).

Built with an AI coding agent (Claude Code) writing much of the code under direction. The word models are trained on BrowseSafe-Bench (MIT, Perplexity AI), InjecAgent (MIT), Nemotron-RL-Agentic-Indirect-Prompt-Injection (CC-BY-4.0, NVIDIA), agentic-prompt-injection-5k (CC-BY-4.0, 3nesdeniz), tool-response-injections (Apache-2.0, rgeada), and on harmless mails from LLMail-Inject and BIPIA (MIT, Microsoft) and the public Enron set. The optional model is [Wolf Defender Edge](https://huggingface.co/patronus-studio/wolf-defender-prompt-injection-edge) (Apache-2.0, Patronus Studio). Also Playwright, FastAPI and ONNX Runtime. [MIT licensed](https://github.com/ronaksarda/ghost-text/blob/main/LICENSE).

<!-- mcp-name: io.github.ronaksarda/ghost-text -->
