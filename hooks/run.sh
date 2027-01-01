#!/bin/sh
# Finds a Python that is new enough, remembers it, and hands the event over. -I: nothing in the project folder or the
# environment can change what gets imported.
here=$(dirname "$0")
saved="${CLAUDE_PLUGIN_DATA:-$HOME/.cache/ghost-text/plugin}/python"
if [ -r "$saved" ] && read -r py < "$saved" && command -v "$py" >/dev/null 2>&1; then
  exec "$py" -I "$here/ghost.py" "$@"
fi
for name in python3 python python3.13 python3.12 python3.11; do
  py=$(command -v "$name") || continue
  if "$py" -I -c 'import sys; sys.exit(sys.version_info < (3, 11))' >/dev/null 2>&1; then
    mkdir -p "$(dirname "$saved")" && printf '%s\n' "$py" > "$saved"
    exec "$py" -I "$here/ghost.py" "$@"
  fi
done
case $(cat) in
  *SessionStart*) printf '{"systemMessage":"Ghost Text is off: it needs Python 3.11 or newer on the PATH."}' ;;
esac
exit 0
