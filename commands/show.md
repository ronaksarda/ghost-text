---
description: Open a page that shows what the agent runs, reads and is held back from, as it happens
---

Run this command in the background (it never ends by itself), then tell the user the address it prints. It keeps running until it is stopped.

```
CLAUDE_PLUGIN_DATA="${CLAUDE_PLUGIN_DATA}" sh "${CLAUDE_PLUGIN_ROOT}/hooks/run.sh" show
```
