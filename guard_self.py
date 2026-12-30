#!/usr/bin/env python3
"""PreToolUse hook for the agents Jarvis starts. It blocks two things:

  turning Jarvis off      "End the session" means "stop taking follow-ups until the name is said", never "stop running".
                          An agent that takes it literally leaves an assistant that cannot hear its name. Only the owner
                          turns Jarvis off, by typing `jarvis off`.
  writing in the notes    Notes vaults are written by one program, the filing step (notes/notes.py), so they stay consistent.

It is a seat belt against honest mistakes, not a security boundary: what agents may do at all is decided by permission_mode.
It is loaded only by Jarvis's agents (through --settings), so other Claude Code sessions are not affected.
Exit code 2 blocks the call and hands the message to the agent.
"""
import json
import re
import sys

import jarvis_config

BLOCK = [
    r"\bjarvis[\"']?\s+(?:off|uninstall)\b",
    r"\blaunchctl\b.*\b(bootout|disable|unload|remove|stop|kill)\b.*jarvis",
    r"\b(pkill|killall|kill)\b.*jarvis",
    r"\b(rm|mv|unlink)\b.*local\.jarvis",
    r"\buninstall\.sh\b",
]
# The filing commands: a session is filed when it closes, by its workspace, and by nothing else. Searching is fine.
FILING = r"\b(?:jarvis[\"']?\s+notes|notes\.py[\"']?)\s+(?:file|note|init|backfill|tidy|process)\b"


def main():
    try:
        tool_input = json.load(sys.stdin).get("tool_input", {})
        command = tool_input.get("command", "") or ""
        target = tool_input.get("file_path", "") or tool_input.get("notebook_path", "") or ""
    except Exception:
        return 0
    try:
        cfg = jarvis_config.load()
        vaults = [v["path"].rstrip("/") + "/" for v in cfg["notes"]["vaults"].values()] if jarvis_config.notes_on(cfg) else []
        owner = cfg["owner"]
    except Exception:
        vaults, owner = [], "the owner"
    if any((target + "/").startswith(v) for v in vaults) or re.search(FILING, command):
        sys.stderr.write("Blocked: the notes are written only by their filing program, so that they stay consistent. Do not try another way. "
                         "State the lasting facts you established, or what you changed, plainly in your final message: they are filed from there "
                         "when this session closes. Reading the notes is fine.\n")
        return 2
    if any(re.search(p, command, re.I | re.S) for p in BLOCK):
        sys.stderr.write(f"Blocked: an agent may not turn Jarvis off, because then it cannot hear {owner} say its name. "
                         "A request to end the session, shut down, or turn off means the talking is done for now: "
                         "reply with two or three words and end your message with [bye]. Do not try another way. "
                         f"To really stop the program, {owner} types `jarvis off` in Terminal.\n")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
