---
description: Bring back files that a command deleted or overwrote
---

1. Run this to see the copies, newest first:

```
CLAUDE_PLUGIN_DATA="${CLAUDE_PLUGIN_DATA}" sh "${CLAUDE_PLUGIN_ROOT}/hooks/run.sh" undo
```

2. Ask the user which one they want, unless they already said so or there is only one.
3. Run the same command again with its name at the end (`undo NAME`, or `undo last`), and tell the user what came back.
