---
description: Download the small local model that reads mail, issues and tool results (about 150 MB, once, no key)
allowed-tools: Bash(sh:*)
---

Run this command with a timeout of 600000 milliseconds, then tell the user in one sentence whether it ended with "ready". If it failed, show the last line it printed. Running it again continues the download.

```
sh "${CLAUDE_PLUGIN_ROOT}/hooks/run.sh" setup
```
