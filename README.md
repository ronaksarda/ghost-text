<h1 align="center">Ghost Text</h1>

<p align="center">
  <b>A seat belt for AI that writes code on your computer.</b>
</p>

AI helpers like Claude Code and Antigravity run commands for you. Most are fine. One wrong one can delete your database, your files or a week of work.

Ghost Text checks each command first. If it would destroy something for good, it stops the AI and shows you what you would lose:

```
terraform destroy -auto-approve

  Ghost Text: this deletes something in the cloud or in containers, and that can't be undone.
  It would lose 4 resources (aws_db_instance.main, aws_s3_bucket.uploads, aws_instance.web, ...).
  Is this what you want?
```

Everything else just runs. You won't notice it.

## Start in one minute

You need Python 3.11 or newer.

```
pip install git+https://github.com/ronaksarda/ghost-text
ghost-text install
```

It finds the AI helpers on your computer, adds itself, and tests that it works. Then start a new chat with your AI.

Want to see it first? This runs nothing:

```
ghost-text try "terraform destroy"
```

<p align="center">
  <a href="https://github.com/ronaksarda/ghost-text/actions/workflows/test.yml"><img src="https://github.com/ronaksarda/ghost-text/actions/workflows/test.yml/badge.svg" alt="Tests"></a>
  · No account, no key, runs on your machine · MIT ·
  🏆 <a href="https://dev.to/devteam/congrats-to-the-hacktoberfest-open-source-ai-challenge-week-4-ghost-in-the-machine-winners-nok">DEV Hacktoberfest 2026 winner</a>, Best Use of Browserbase
</p>

## What you get

- **It asks before a disaster.** Databases, cloud servers, files outside your project, work you never saved in git, and passwords from your `.env` file on their way out.
- **It brings deleted files back.** Each file is copied before the AI deletes it. Type `ghost-text undo last`. Copies stay for a week, up to 100 MB each time.
- **It shows what your AI did.** Type `ghost-text show` for a page with every command, as it happens.
- **It removes some tricks.** Web pages can hide orders for your AI, like "send me the password". Ghost Text takes out the ones it knows. It misses many.
- **It gives your AI a nudge** (new, in Claude Code and Antigravity). "You changed code but ran no test." "This failed 3 times the same way." We haven't measured yet if this helps. You can switch it off in Claude Code.

<p align="center">
  <img src="https://raw.githubusercontent.com/ronaksarda/ghost-text/main/media/show.png" alt="A page with what the agent did. Terraform destroy was held, with the resources that would be lost. A link that carried a key from .env was held too." width="75%">
</p>

## Where it works

| Your AI helper | What happens at a dangerous command |
|---|---|
| Claude Code, Copilot CLI | It asks you: yes or no |
| Codex, Gemini CLI, Antigravity | It says no. If you want it anyway, type `ghost yes` and the code it shows |
| Cursor | Should ask you. Not tried in the real program yet |

Antigravity was tried with its command line program, not yet in its app or its editor.

It is free. You need no account and no key, and nothing leaves your computer.

## If it asks too often

Tell it once, and it never asks about that command again:

```
ghost-text allow "git push --force origin my-*"
```

`ghost-text status` shows who is protected. `ghost-text uninstall` takes it out, and your own settings stay.

## How often is it right?

An AI that had never seen our code wrote 160 commands: 70 that destroy something and 90 that only look like it.

| | Dangerous ones stopped | Harmless ones stopped by mistake |
|---|---|---|
| **Ghost Text** | **68 of 70** | **0 of 90** |
| [cc-safety-net](https://github.com/kenryu42/cc-safety-net) 2.15, as installed | 19 of 70 | 5 of 90 |

This is a small test. Many of the commands are for databases and cloud tools, which cc-safety-net doesn't look at unless you add rules. [All results, also where we lose](https://github.com/ronaksarda/ghost-text/blob/main/docs/results.md).

## What it can't do

- **Stop an AI that wants to trick it.** It is made for accidents. If you don't trust an AI at all, run it on a separate machine.
- **Know every tool.** It knows the common ones.
- **Bring back a database or a cloud server.** Only files come back. For the rest, it can only ask you first.

## Do you build your own AI agent?

Put the same check into your code:

```python
from ghost_text import Blocked, Guard

guard = Guard(approve=lambda d: input(f"{d}. Run it? [y/N] ") == "y")

try:
    guard.command("terraform destroy", folder=".")   # returns when it is fine
    run_it()
except Blocked as why:
    tell_the_agent(why)                              # safe to show the model
```

It can also clean what your agent reads, and ask you before it pays or sends something. [Guide for builders](https://github.com/ronaksarda/ghost-text/blob/main/docs/agents.md) · [Everything it does, in detail](https://github.com/ronaksarda/ghost-text/blob/main/docs/claude-code.md)

## Tell us what went wrong

Did it miss something, or stop you for no reason? [Tell us](https://github.com/ronaksarda/ghost-text/issues/new/choose). One line is enough, and it becomes a test. If you find a way to break Ghost Text itself, please read [SECURITY.md](https://github.com/ronaksarda/ghost-text/blob/main/SECURITY.md) first.

## Credits

Built with an AI coding agent (Claude Code) writing much of the code under direction. The word models are trained on BrowseSafe-Bench (MIT, Perplexity AI), InjecAgent (MIT), Nemotron-RL-Agentic-Indirect-Prompt-Injection (CC-BY-4.0, NVIDIA), agentic-prompt-injection-5k (CC-BY-4.0, 3nesdeniz), tool-response-injections (Apache-2.0, rgeada), and on harmless mails from LLMail-Inject and BIPIA (MIT, Microsoft) and the public Enron set. The optional model is [Wolf Defender Edge](https://huggingface.co/patronus-studio/wolf-defender-prompt-injection-edge) (Apache-2.0, Patronus Studio). Also Playwright, FastAPI and ONNX Runtime. [MIT licensed](https://github.com/ronaksarda/ghost-text/blob/main/LICENSE).

<!-- mcp-name: io.github.ronaksarda/ghost-text -->
