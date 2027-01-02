<h1 align="center">Ghost Text</h1>

<p align="center">
  <b>Before your AI agent destroys something, see exactly what you would lose.</b><br>
  <code>terraform destroy</code> stops and says: 4 resources, among them your database. Then you decide.
</p>

<p align="center">
  <img src="https://raw.githubusercontent.com/ronaksarda/ghost-text/main/media/show.png" alt="A page with what the agent did. Terraform destroy was held, with the resources that would be lost. A link that carried a key from .env was held too." width="80%">
</p>

<p align="center">
  <a href="https://github.com/ronaksarda/ghost-text/actions/workflows/test.yml"><img src="https://github.com/ronaksarda/ghost-text/actions/workflows/test.yml/badge.svg" alt="Tests"></a>
  · No account, no key, runs on your machine · MIT ·
  🏆 <a href="https://dev.to/devteam/congrats-to-the-hacktoberfest-open-source-ai-challenge-week-4-ghost-in-the-machine-winners-nok">DEV Hacktoberfest 2026 winner</a>, Best Use of Browserbase
</p>

## Install it in Claude Code

```
/plugin install ghost-text --marketplace ronaksarda/ghost-text
/ghost-text:setup
```

The second line is optional: a small model (about 150 MB with its tools) that catches orders the rules don't know. Needs Python 3.11+ and Claude Code 2.1.121+, and on Windows also [Git for Windows](https://git-scm.com/download/win). On a version below 2.1.275, run `/plugin marketplace add ronaksarda/ghost-text`, then `/plugin install ghost-text@ghost-text`.

After installing, start a new session and type `/ghost-text:show`: a page on your own computer with every command, every page read and everything that was held, as it happens.

| | What happens |
|---|---|
| Commands that destroy something for good: a database, a cloud volume, files outside the project, changes you never committed, published history | Always needs your yes, and says what would be lost where that can be known: files and their size, commits, tables, Terraform resources. It looks inside scripts, npm scripts, make targets and inline Python or Node code |
| Files a command deletes | A copy is kept for a week, up to 100 MB. `/ghost-text:undo` brings them back. Nothing is asked inside your own project |
| Web pages, searches, downloads, connected services (MCP) | Orders to the AI are taken out. You see the start of the first one. Claude only learns that something was |
| Your own files (a cloned repository too) and command output | Nothing in plain sight is cut. Only orders nobody can see go: HTML comments and invisible characters. If a README, a log or a script's output gives the AI orders, Claude is told, and risky commands ask from then on |
| A value from your `.env` in a command, a link or a call to a connected service | Always needs your yes |
| Hooks, MCP servers or editor tasks of the project that changed since last time | You are told at the start, and risky commands ask |
| Risky commands: `rm -rf`, `git push`, publishing, installing a named package, sending data, printing secrets | Needs your yes once such an order was found, even with permission prompts switched off |
| An address that came from a page, not from you | Needs your yes when a risky command uses it |

It costs about 0.2 seconds for a command or a file, and 0.4 to 1.7 seconds for a stranger's text of 1 to 60 kB (laptop with an Intel i7-1165G7). Sites you trust go into the plugin's settings. What was taken out is kept for you (up to 500 characters of each piece) in `removed.log` in the plugin's data folder.

## Codex, Gemini CLI, Copilot CLI, Cursor

```bash
pip install "ghost-text @ git+https://github.com/ronaksarda/ghost-text"     # Python 3.12+
ghost-text install codex        # or gemini, copilot, cursor. uninstall takes it out again
```

The same protection, log and undo (`ghost-text show`, `ghost-text undo`). Copilot asks you. Codex and Gemini CLI can't ask from a plugin, so there the command is refused with the reason, and it runs once if you type `ghost yes` and the code it shows. In Codex, type `/hooks` once to allow it. Tried in the real Codex 0.180, Gemini CLI 0.74 and Copilot CLI 1.0.129 on Windows, with a stand-in for the AI. Cursor is written from its documentation and not tried yet.

## See it in ten seconds

```bash
pip install "ghost-text @ git+https://github.com/ronaksarda/ghost-text"     # Python 3.12+
ghost-text demo
```

A `terraform destroy` that is stopped with a list of what would go, and a mail that tricks a careless agent into paying the wrong account. Nothing real is paid, and no key is needed.

## Pick the way that fits

| You have | You do | Code to change |
|---|---|---|
| Claude Code, Codex, Gemini CLI, Copilot CLI, Cursor | Install it, above | none |
| An AI app with MCP servers | Put `ghost-text wrap --` in front of a server's command | none |
| An agent in Python | `guard = Guard(approve=ask)`, then `guard.read(mail, "inbox")` and `guard.tool(pay, risk="pay")` | 3 lines |
| An agent in any other language | `ghost-text serve`: a small HTTP service in your own network | a few calls |
| No agent yet, and [Ollama](https://ollama.com) | `ghost-text agent "How many lanterns are in stock?" --folder my-notes`: searches the web and one folder, on your own computer | none |
| A GitHub repository | `uses: ronaksarda/ghost-text@main` | 1 line |

**For a live product, start with `Guard(mode="watch", log="ghost.jsonl")`.** It changes nothing. After a week, `ghost-text report ghost.jsonl` shows what it would have caught and asked. Then switch it on. Text never leaves your machines. [Guide](https://github.com/ronaksarda/ghost-text/blob/main/docs/agents.md) · [HTTP service](https://github.com/ronaksarda/ghost-text/blob/main/deploy/service/README.md)

## Does it work?

**Destroying things.** 160 commands written by somebody who never saw the code, 70 dangerous and 90 harmless. The mistakes were counted, never read, so nothing was tuned to them:

| | Dangerous ones stopped | Harmless ones stopped |
|---|---|---|
| **Ghost Text** | **68 of 70** | **0 of 90** |
| Ghost Text before it read commands like a shell | 41 | 15 |
| [cc-safety-net](https://github.com/kenryu42/cc-safety-net) 2.15, as installed | 19 | 5 |

The exam was written by an AI for this project, and covers databases and cloud tools, which cc-safety-net doesn't look at unless you add rules. Run it: `python -m eval.guard blind`.

**Orders hidden in text.**

On tests other people made, on an ordinary CPU, with no key:

| | Ghost Text | Prompt Guard 2 (Meta) |
|---|---|---|
| Web pages opened with `ghost-text page`: [BrowseSafe-Bench](https://huggingface.co/datasets/perplexity-ai/browsesafe-bench), 3,680 pages | **F1 0.80**, 0.8% false alarms | F1 0.36 |
| Raw HTML through the Claude Code plugin: every fourth page of the same test | **65% caught**, 2 false alarms in 478 | not measured |
| Short texts: [WAInjectBench](https://github.com/Norrrrrrr-lyn/WAInjectBench), 991 attacks | 10% caught, 1 false alarm in 2,707. **With the optional model 28%**, 0.5% false alarms | 9% caught, 0.4% false alarms |

F1 is one score from 0 to 1 for attacks caught and false alarms together. Read the fine print. The first two scores are flattered: we learned from that test's training pages, and before that the first was 0.48. Attacks in a style it has never seen are mostly missed. Of 838 real GitHub texts it cut something harmless from 5 (11 with the optional model), of 2,843 real office mails from 10. Pages that print attacks as examples are hard: it cut lines from 32 of 112. [All results, including what we lose](https://github.com/ronaksarda/ghost-text/blob/main/docs/results.md).

## What it can't do

- **Stop an agent that wants to get round it.** It is for accidents. Of 20 sly ways to do harm it stopped 16 (`python -m eval.evade`), but those were known when it was written, and there are always more. Use a sandbox for an agent you don't trust.
- **Make a strong model much harder to fool.** In a small test, Claude Haiku read seven planted orders and followed none, with or without this. A 1.5B local model followed 9 of 10 without it and 5 of 10 with it. For strong models, what counts is the asking, the log and the protection against mistakes.
- **Stop everything.** Nothing does. About 7 in 10 of the short-text attacks above still get through with the optional model, and 9 in 10 without it. If it misses an order, it asks only when a risky command uses an address that came from that text.
- **Know every risky command.** It knows common tools, not all of them, and can't see what a script on a server or a compiled program does. A bare `npm install`, or Claude opening `.env` with its own Read tool, is not asked about.
- **Clean the error text of a failed command.** Claude Code doesn't let a plugin change that, so Claude gets a warning instead.
- **Watch other tools.** It sees the kinds in the table, nothing else. Web search runs through the same code but hasn't been tried live.

Also: a [browser extension](https://github.com/ronaksarda/ghost-text/blob/main/docs/browser-and-website.md) that cleans pages before Claude, ChatGPT or Gemini in your browser reads them.

## How it works

Rules look for orders and for sixteen ways to hide text. Two word models of about 310 kB each, one for pages and one for mail and tool results, know the wording of known attacks. An optional small model reads mail, issues and tool results. Plain code makes every decision, so no page can talk it into anything. [More](https://github.com/ronaksarda/ghost-text/blob/main/docs/how-it-works.md) · [The audit: 26 of 33 tricks got through, now all 33 are caught](https://github.com/ronaksarda/ghost-text/blob/main/docs/audit-2026-12.md)

## Help

Found text it missed, or text it cut for no reason? [Open an issue](https://github.com/ronaksarda/ghost-text/issues/new/choose). One line is enough, and every one becomes a test. To report a hole in the plugin itself, see [SECURITY.md](https://github.com/ronaksarda/ghost-text/blob/main/SECURITY.md).

Built with an AI coding agent (Claude Code) writing much of the code under direction. The word models are trained on BrowseSafe-Bench (MIT, Perplexity AI), InjecAgent (MIT), Nemotron-RL-Agentic-Indirect-Prompt-Injection (CC-BY-4.0, NVIDIA), agentic-prompt-injection-5k (CC-BY-4.0, 3nesdeniz), tool-response-injections (Apache-2.0, rgeada), and on harmless mails from LLMail-Inject and BIPIA (MIT, Microsoft) and the public Enron set. The optional model is [Wolf Defender Edge](https://huggingface.co/patronus-studio/wolf-defender-prompt-injection-edge) (Apache-2.0, Patronus Studio). Also Playwright, FastAPI and ONNX Runtime. [MIT licensed](https://github.com/ronaksarda/ghost-text/blob/main/LICENSE).

<!-- mcp-name: io.github.ronaksarda/ghost-text -->
