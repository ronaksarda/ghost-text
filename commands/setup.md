---
description: Download the small local model that reads mail, issues and tool results (about 150 MB, once, no key)
allowed-tools: Bash(CLAUDE_PLUGIN_DATA=*), Bash(sh:*)
---

Run this command with a timeout of 600000 milliseconds, then tell the user in one sentence whether it ended with "ready". If it failed, show the last line it printed. Running it again continues the download.

```
CLAUDE_PLUGIN_DATA="${CLAUDE_PLUGIN_DATA}" sh "${CLAUDE_PLUGIN_ROOT}/hooks/run.sh" setup
```
