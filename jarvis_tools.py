#!/usr/bin/env python3
"""The tools Jarvis (the voice front end) can call. Jarvis has no other tools.

Each call is passed to the Jarvis service (jarvis.py) over a local socket; the service owns the agents. Which tools are
offered depends on config.json: the notes and review tools exist only when those parts are turned on.
"""
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Literal

from mcp.server.mcpserver import MCPServer

import jarvis_config

HOME = jarvis_config.HOME
cfg = jarvis_config.load()
OWNER = cfg["owner"]
SOCK = os.environ.get("JARVIS_SOCK") or str(HOME / "control.sock")     # the override is for tests
LIVE = Path(SOCK) == HOME / "control.sock"
# What the owner asked to have improved; the nightly review reads it. A test's own socket gets its own file.
REVIEW_DIR = HOME / "review" if LIVE else Path(SOCK).parent
Workspace = Literal[tuple(cfg["workspaces"])]
server = MCPServer("jarvis")


def tool(when=True):
    """Offer a function as a tool, with the owner's name in its description, if the part it belongs to is on."""
    def add(fn):
        fn.__doc__ = fn.__doc__.replace("{owner}", OWNER)
        return server.tool()(fn) if when else fn
    return add


def call(op, **args):
    try:
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(30)
            s.connect(SOCK)
            s.sendall((json.dumps({"op": op, **args}) + "\n").encode())
            data = b""
            while not data.endswith(b"\n"):
                chunk = s.recv(65536)
                if not chunk:
                    break
                data += chunk
        return json.loads(data)["text"]
    except Exception as e:
        return f"FAILED: the Jarvis service did not answer ({e!r}). Tell {OWNER} the hand-off did not go through."


@tool()
def start_agent(say: str, workspace: Workspace, title: str, task: str, depth: Literal["quick", "deep"] = "quick") -> str:
    """Start an agent on a new request, in the workspace the request belongs to. The agent loads that
    workspace's instructions, memory and connectors and starts with none of this conversation.
    `say` is spoken to {owner} the moment the call starts: one short sentence that says back what you
    understood and that it is underway, such as "Checking Wednesday's calendar now." It is your whole
    spoken reply for this turn, so give it first.
    `title` is one to three spoken words, such as "Tuesday calendar" or "Invoice follow-up".
    `task` is the complete request with all the context the agent needs.
    `depth` is "quick" when {owner} is waiting on the answer (a lookup, a small change) or "deep" for
    work that takes minutes or heavy thinking and runs in the background.
    The agent's final message is spoken to {owner} when it finishes; this returns right away."""
    return call("start_agent", say=say, workspace=workspace, title=title, task=task, depth=depth)


@tool()
def tell_agent(say: str, agent: str, message: str, title: str = "") -> str:
    """Send an existing agent {owner}'s answer, an addition to its task, or a follow-up question about
    what it did. The agent remembers its own work, whether it is still working, has finished, or its
    session was closed after the work was done (a closed session reopens by itself when you address it).
    `say` is spoken to {owner} the moment the call starts: one short sentence that says back what you
    understood and who is on it, such as "Asking the invoice agent to delete that draft." It is your
    whole spoken reply for this turn, so give it first.
    `agent` is its number or title. `message` is what to pass on, faithful to what was said.
    Pass `title` (one to three spoken words) only when the topic has moved on from the agent's current
    title; {owner} hears the title when the agent reports back."""
    return call("tell_agent", say=say, agent=agent, message=message, title=title)


@tool()
def schedule(say: str, kind: Literal["reminder", "task"], title: str, text: str, when: str,
             workspace: Workspace = jarvis_config.default_workspace(cfg),
             repeat: Literal["", "daily", "weekdays", "weekly"] = "", depth: Literal["quick", "deep"] = "quick") -> str:
    """Set a reminder, or a task to run at a later time and report on. Nothing goes on a calendar.
    `say` is spoken to {owner} the moment the call starts and is your whole spoken reply: it must name what
    and when, such as "I'll remind you tomorrow at three to call the bank."
    `kind` is "reminder" (words read out at that time) or "task" (an agent does work then and its result is read out).
    `title` is one to three spoken words. For a reminder, `text` is what to say, addressed to {owner} ("Call the bank
    about the transfer."). For a task, `text` is the complete request with all the context the agent needs, as in start_agent.
    `when` is local time as YYYY-MM-DD HH:MM, 24 hour, or +N for N minutes from now ("+20").
    `workspace` is where it belongs, for a reminder too. `repeat` is empty for once.
    If the result starts with FAILED, nothing was set: say so."""
    return call("schedule", say=say, kind=kind, title=title, text=text, when=when, workspace=workspace, repeat=repeat, depth=depth)


@tool()
def list_scheduled() -> str:
    """The reminders and timed tasks that are set, with their numbers and times."""
    return call("list_scheduled")


@tool()
def cancel_scheduled(target: str) -> str:
    """Take a reminder or timed task off the schedule. `target` is its number or title, or "all"."""
    return call("cancel_scheduled", target=target)


@tool(when=jarvis_config.review_on(cfg))
def morning_report(action: Literal["read", "approve", "decline"] = "read", number: int = 0) -> str:
    """What the nightly review changed about you, this voice assistant, and the numbered changes that wait for {owner}'s
    approval. Use "approve" or "decline" with the number when {owner} answers one ("approve number two"), and "read" when
    asked what is waiting, or when no number was given and you cannot tell which.
    Only a clear yes from {owner} to that item counts. After "approve", the result holds a task: hand it to start_agent word
    for word. After "decline", say in a few words that it is dropped."""
    args = ["morning"] if action == "read" else [action, str(number)]
    env = dict(os.environ) if LIVE else {**os.environ, "REVIEW_ROOT": str(REVIEW_DIR)}
    try:
        out = subprocess.run([sys.executable, str(jarvis_config.CODE / "review" / "jarvis_review.py"), *args],
                             capture_output=True, text=True, timeout=20, env=env)
        return out.stdout.strip() or f"FAILED: the list could not be read. Tell {OWNER}."
    except (subprocess.SubprocessError, OSError) as e:
        return f"FAILED: {e!r}. Tell {OWNER} it did not go through."


@tool(when=jarvis_config.review_on(cfg))
def note_improvement(note: str, they_said: str) -> str:
    """Record something {owner} wants improved about you, this voice assistant, for the review that runs every night
    and works on these first. Use it for "note this improvement", "that took too long", "you should have ...",
    "fix that about yourself", or the like about how you listen, answer, speak or route. Do not start or message an agent
    for it. Say in one short sentence that it is noted for tonight's review, and nothing more about it. If something else
    was asked for too, do that as well.
    `note` says what to improve and which exchange it is about, with what you know of what happened (what was asked, what
    you did, what was slow or wrong). `they_said` is {owner}'s own words.
    The review can change timers, wording and misheard names by itself; what needs new code it lists for approval, so never
    promise that it will be fixed by morning."""
    try:
        REVIEW_DIR.mkdir(parents=True, exist_ok=True)
        with open(os.open(REVIEW_DIR / "asked.jsonl", os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600), "a") as f:
            f.write(json.dumps({"at": time.time(), "note": " ".join(note.split())[:1200], "said": " ".join(they_said.split())[:600]}, ensure_ascii=False) + "\n")
    except OSError as e:
        return f"FAILED: it was not recorded ({e!r}). Tell {OWNER}."
    return "Recorded for tonight's review. Say so in a few words if you have not yet."


@tool()
def copy_text(text: str, label: str = "") -> str:
    """Put exact text on {owner}'s clipboard and show it in a banner on this Mac, to paste or read.
    Use this instead of spelling or reading out anything that has to be typed exactly: a command, a word in a command,
    a code, an address, a file path. `text` is the exact text. `label` is two or three words saying what it is.
    After it, say in one short sentence that it is on the clipboard."""
    return call("copy_text", text=text, label=label)


@tool(when=jarvis_config.notes_on(cfg))
def save_talk() -> str:
    """Note this conversation with {owner} now, without waiting for it to close: it is kept for recall, and a
    filing step puts what belongs there into the notes. Use it when asked to save, note or remember what you have
    just been talking about. Then say in a few words that it is noted."""
    return call("save_talk")


@tool()
def status() -> str:
    """The agent sessions open right now: which are working, which just finished, and what they reported.
    Sessions closed after their work was done are in the journal: see recall."""
    return call("status")


@tool()
def stop(target: str) -> str:
    """Cancel what an agent is doing right now. The agent stays open and can be told something else later.
    `target` is its number or title, or "all"."""
    return call("stop", target=target)


@tool()
def end_agent(target: str) -> str:
    """End an agent session you started, now: stops it if it is still working and closes it into the
    journal. Sessions also close by themselves about ten minutes after their work is done, so this is for
    when {owner} is done with a topic or tells you to end, close or wrap up a session.
    `target` is its number or title, or "all" for every open session.
    This never turns you off: you keep running and listening for your name."""
    return call("end_agent", target=target)


@tool()
def recall(query: str = "", days: int = 7) -> str:
    """Look in the journal of closed agent sessions (what each was asked, what it last said, and when), in earlier
    talks with you, and in {owner}'s notes if there are any.
    `query` is a few words about the topic ("calendar tomorrow", "invoice"); leave it empty for the most
    recent sessions. `days` is how far back to look. Use it when {owner} asks about earlier work you do
    not already know about, or to find which session a follow-up belongs to. A session it lists can be
    reopened with its full memory by calling tell_agent with its title or number."""
    return call("recall", query=query, days=days)


if __name__ == "__main__":
    server.run()
