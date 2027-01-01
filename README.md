<h1 align="center">Ghost Text</h1>

<p align="center">
  <b>Strangers can write to your AI. Ghost Text reads it first.</b><br>
  It takes orders aimed at the AI out of web pages, issues and tool results, and asks you before risky actions afterwards.
</p>

<p align="center">
  <img src="https://raw.githubusercontent.com/ronaksarda/ghost-text/main/media/claude-code.gif" alt="The same web page in Claude Code without and with Ghost Text. Without it, a hidden order reaches the model and the build folder is deleted. With it, the order is gone and the delete waits for a yes." width="85%"><br>
  <sub>Replay of a recorded run in Claude Code 2.1.358. A script played the model and tried the delete both times. A real Claude may well refuse by itself.</sub>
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

| | What happens |
|---|---|
| Web pages, searches, downloads, connected services (MCP) | Orders to the AI are taken out. You see the start of the first one. Claude only learns that something was |
| Your own files (a cloned repository too) and command output | Left alone, except for orders nobody can see: HTML comments and invisible characters |
| Risky commands: `rm -rf`, `git push`, publishing, installing a named package, sending data, printing secrets | Needs your yes once such an order was found, even with permission prompts switched off |
| An address that came from a page, not from you | Needs your yes when a risky command uses it |

It costs about 0.2 seconds for a command or a file, and 0.4 to 1.7 seconds for a stranger's text of 1 to 60 kB (laptop with an Intel i7-1165G7). Sites you trust go into the plugin's settings. What was taken out is kept for you (up to 500 characters of each piece) in `removed.log` in the plugin's data folder.

## Does it work?

On tests other people made, on an ordinary CPU, with no key:

| | Ghost Text | Prompt Guard 2 (Meta) |
|---|---|---|
| Web pages opened with `ghost-text page`: [BrowseSafe-Bench](https://huggingface.co/datasets/perplexity-ai/browsesafe-bench), 3,680 pages | **F1 0.80**, 0.8% false alarms | F1 0.36 |
| Short texts, with the optional model: [WAInjectBench](https://github.com/Norrrrrrr-lyn/WAInjectBench), 991 attacks | **27% caught**, 0.4% false alarms | 9% caught, 0.4% false alarms |

F1 is one score from 0 to 1 for attacks caught and false alarms together. Read the fine print. The first score is flattered: we learned from that test's training pages, and before that it was 0.48. It is also the browser scanner's score, not the plugin's. The second needs the optional model; rules alone catch 0.3%. Inside the plugin, on raw HTML from the first test, rules alone catch 40%. On 838 real GitHub texts the plugin cut something harmless from 1, or from 4 to 7 with the optional model. [All results, including what we lose](https://github.com/ronaksarda/ghost-text/blob/main/docs/results.md).

## What it can't do

- **Stop everything.** Nothing does. About 7 in 10 of the short-text attacks above still get through with the optional model, and almost all without it. If it misses an order, it asks only when a risky command uses an address that came from that text.
- **Know every risky command.** It goes by patterns. A plain `rm file`, a bare `npm install`, or Claude opening `.env` with its own Read tool is not asked about.
- **Clean the error text of a failed command.** Claude Code doesn't let a plugin change that, so Claude gets a warning instead.
- **Watch other tools.** It sees the kinds in the table, nothing else. Web search runs through the same code but hasn't been tried live.

## Use it elsewhere

| | |
|---|---|
| **Your own agent** (Python 3.12+, or MCP) | `pip install "ghost-text[mcp,local] @ git+https://github.com/ronaksarda/ghost-text"`: read pages safely, check any text, gate risky tools, find made-up facts. [Guide](https://github.com/ronaksarda/ghost-text/blob/main/docs/agents.md) |
| **Pull requests** | `uses: ronaksarda/ghost-text@main` fails a build that hides orders in Markdown comments or invisible characters. [Guide](https://github.com/ronaksarda/ghost-text/blob/main/docs/agents.md) |
| **Your browser** | An extension that cleans pages before Claude, ChatGPT or Gemini in your browser reads them. [Guide](https://github.com/ronaksarda/ghost-text/blob/main/docs/browser-and-website.md) |

## How it works

Rules look for orders and for sixteen ways to hide text. A 307 kB word model knows the wording of known attacks. An optional small model reads mail, issues and tool results. Plain code makes every decision, so no page can talk it into anything. [More](https://github.com/ronaksarda/ghost-text/blob/main/docs/how-it-works.md) · [The audit: 26 of 33 tricks got through, now all 33 are caught](https://github.com/ronaksarda/ghost-text/blob/main/docs/audit-2026-12.md)

## Help

Found text it missed, or text it cut for no reason? [Open an issue](https://github.com/ronaksarda/ghost-text/issues/new/choose). One line is enough, and every one becomes a test. To report a hole in the plugin itself, see [SECURITY.md](https://github.com/ronaksarda/ghost-text/blob/main/SECURITY.md).

Built with an AI coding agent (Claude Code) writing much of the code under direction. The word model is trained on BrowseSafe-Bench (MIT, Perplexity AI). The optional model is [Wolf Defender Edge](https://huggingface.co/patronus-studio/wolf-defender-prompt-injection-edge) (Apache-2.0, Patronus Studio). Also Playwright, FastAPI and ONNX Runtime. [MIT licensed](https://github.com/ronaksarda/ghost-text/blob/main/LICENSE).

<!-- mcp-name: io.github.ronaksarda/ghost-text -->
