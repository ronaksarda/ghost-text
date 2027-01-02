# What it does, in detail

Written for Claude Code. In Codex, Gemini CLI, Copilot CLI and Cursor it is the same code, with the differences in [agents.md](agents.md#codex-gemini-cli-copilot-cli-antigravity-and-cursor).

Needs Python 3.11+ and Claude Code 2.1.121+, and on Windows also [Git for Windows](https://git-scm.com/download/win). On a version below 2.1.275, run `/plugin marketplace add ronaksarda/ghost-text`, then `/plugin install ghost-text@ghost-text`.

In a session: `/ghost-text:show` opens the live page, `/ghost-text:undo` brings files back, `/ghost-text:report` adds up what happened. `/ghost-text:setup` is optional: a small model (about 150 MB with its tools) that catches hidden orders the rules don't know.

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
| Claude changed code and wants to stop without having run a test since | It is told once, with the project's own test command. Quiet when the project has no tests. Changes made by a shell command are not seen |
| The same command failed 3 times with the same error | Claude and you are told, once |

It costs about 0.2 seconds for a command or a file, and 0.4 to 1.7 seconds for a stranger's text of 1 to 60 kB (laptop with an Intel i7-1165G7). Sites you trust go into the plugin's settings. The last two rows can be switched off there, each by itself. Whether they help has not been measured yet. What was taken out is kept for you (up to 500 characters of each piece) in `removed.log` in the plugin's data folder.

## What it can't do

- **Stop an agent that wants to get round it.** It is for accidents. Of 20 sly ways to do harm it stopped 16 (`python -m eval.evade`), but those were known when it was written, and there are always more. Use a sandbox for an agent you don't trust.
- **Make a strong model much harder to fool.** In a small test, Claude Haiku read seven planted orders and followed none, with or without this. A 1.5B local model followed 9 of 10 without it and 5 of 10 with it. For strong models, what counts is the asking, the log and the protection against mistakes.
- **Stop everything.** Nothing does. About 7 in 10 of the short-text attacks above still get through with the optional model, and 9 in 10 without it. If it misses an order, it asks only when a risky command uses an address that came from that text.
- **Know every risky command.** It knows common tools, not all of them, and can't see what a script on a server or a compiled program does. A bare `npm install`, or Claude opening `.env` with its own Read tool, is not asked about.
- **Clean the error text of a failed command.** Claude Code doesn't let a plugin change that, so Claude gets a warning instead.
- **Watch other tools.** It sees the kinds in the table, nothing else. Web search runs through the same code but hasn't been tried live.

Also: a [browser extension](browser-and-website.md) that cleans pages before Claude, ChatGPT or Gemini in your browser reads them.

