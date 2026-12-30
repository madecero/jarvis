#!/bin/bash
# Stops Jarvis and takes away what install.sh and `jarvis on` put outside this folder.
#   ./uninstall.sh          keeps your settings, voiceprint and conversations in ~/.jarvis
#   ./uninstall.sh --data   deletes that whole folder. Workspaces and notes vaults kept elsewhere are not touched.
CODE="$(cd "$(dirname "$0")" && pwd -P)"
export JARVIS_HOME="${JARVIS_HOME:-$HOME/.jarvis}"
for l in local.jarvis.voice local.jarvis.notes local.jarvis.review; do
  launchctl bootout "gui/$(id -u)/$l" 2>/dev/null
  rm -f "$HOME/Library/LaunchAgents/$l.plist"
done
[ "$(readlink "$HOME/.local/bin/jarvis")" = "$CODE/jarvis" ] && rm "$HOME/.local/bin/jarvis"
if [ "${1:-}" = "--data" ]; then
  # only ever a folder that is plainly Jarvis's own
  if [ -f "$JARVIS_HOME/config.json" ] && [ -d "$JARVIS_HOME/logs" ] && [ "$JARVIS_HOME" != "$HOME" ]; then
    echo "It holds:"; ls "$JARVIS_HOME"
    read -r -p "Delete $JARVIS_HOME, with your settings, voiceprint, conversations, and everything else in it? Type yes: " a
    [ "$a" = yes ] && rm -rf "$JARVIS_HOME" && echo "Deleted $JARVIS_HOME."
  else echo "$JARVIS_HOME does not look like Jarvis's folder, so it was left alone."; fi
else echo "Your data is still in $JARVIS_HOME."; fi
echo "Claude Code keeps its own transcripts of these sessions in ~/.claude/projects. Look there if you want those gone too."
echo "Jarvis is removed. You can delete $CODE. The speech recognition model stays in ~/.cache/huggingface."
