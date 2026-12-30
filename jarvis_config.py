"""Where Jarvis keeps things, and the settings of the person it works for.

The code runs from wherever it was cloned. Everything personal lives in one folder outside the clone, JARVIS_HOME
(~/.jarvis unless the environment says otherwise): settings, voiceprint, conversations, schedule, models and logs.

Only the standard library is used here, because every part of Jarvis imports this file.
"""
import json
import os
import shutil
from pathlib import Path

CODE = Path(__file__).resolve().parent
HOME = Path(os.environ.get("JARVIS_HOME") or Path.home() / ".jarvis").expanduser()
CONFIG_PATH = HOME / "config.json"
LOG_DIR = HOME / "logs"

DEFAULTS = {
    "owner": "the owner",           # what Jarvis calls the person it works for: a first name
    "about_owner": "",              # optional: a line or two worth knowing in every conversation ("they" is used unless this says otherwise)
    "wake_words": ["jarvis", "jarvus", "jarvas", "jarves", "jervis", "javis", "jarvice"],    # the name, and ways it is misheard
    "claude_bin": None,             # None = look for `claude` on the PATH and in the usual places
    # What agents may do without asking. Nobody can click a dialog when the request was spoken, so a blocked step is simply not done.
    # "auto" lets Claude Code judge each step; "bypassPermissions" is full access to this Mac.
    "permission_mode": "auto",
    "jarvis_model": "sonnet",
    "agent_quick_model": "sonnet",  # quick = someone is waiting on the answer
    "agent_deep_model": None,       # deep = runs in the background; None = Claude Code's own default model
    "max_agents": 4,                # agents working at the same time
    "agent_linger_seconds": 60,     # an agent's process is kept this long after an answer, so a follow-up goes straight in
    "resume_within_minutes": 180,   # an agent a restart cut off picks its work up again by itself if it was handed over this recently
    "fresh_after_minutes": 10,      # Jarvis's own conversation is closed after this long with nothing said to it (0 = never)
    "fresh_after_signoff_minutes": 2,   # ...and sooner once the owner has signed off
    "roster_hours": 24,             # a fresh conversation is told about sessions active or closed within this long
    "agent_close_minutes": 10,      # an agent session is closed this long after its work was done and heard (0 = never)
    "agent_question_minutes": 60,   # ...or this long when it ended on a question nobody answered
    "reopen_days": 14,              # a closed session can be picked up again, with its memory, for this long
    # Where agents run. An agent loads its own workspace's instructions and memory.
    #   dir            the folder it works in
    #   about          what belongs there; Jarvis routes requests by this
    #   no_connectors  true: none of the MCP servers or claude.ai connectors are loaded
    #   notes          the notes vault its sessions are filed in, or a list (the first is the usual home); see docs/notes.md
    #   private        true: what it says is never passed to notify_command
    "workspaces": {
        "general": {
            "dir": str(HOME / "general"),
            "about": "anything that belongs to no other workspace: web lookups, how-to and household questions, general research.",
            "no_connectors": True,
        },
    },
    "notes": {"enabled": False, "vaults": {}, "talks": []},      # docs/notes.md
    "review": {"enabled": False},                                # the nightly review; docs/configuration.md
    "notify_command": None,         # a shell command given the text on stdin when a reminder goes unanswered (a push to a phone, say)
    "whisper_model": "mlx-community/whisper-large-v3-turbo",
    "language": "en",
    "voice": "bm_george",           # a Kokoro voice, and the language it speaks
    "voice_lang": "en-gb",
    "voice_speed": 1.05,
    "followup_seconds": 8,          # after a reply, accept speech without the wake name for this long
    "question_seconds": 20,         # ...and this long when the reply ended with a question (a soft cue marks it)
    "voice_check": True,            # once a voice is enrolled, drop speech with no name that is clearly another voice
    "voice_model": str(HOME / "models" / "speaker-campplus-en.onnx"),
    "voice_reject": None,           # a match below this is another voice; None uses the value worked out at enrollment
    "voice_min_seconds": 1.5,       # shorter speech is too little to judge a voice by, so it is never dropped on voice alone
    "enroll_seconds": 20,           # how much speech enrollment collects
    "direct_followups": False,      # True: a follow-up with no name goes straight to the agent that just spoke
    "unfinished_seconds": 4,        # after a sentence that trails off ("..., and"), wait this long for the rest
    "working_cue_seconds": 6,       # soft tick this often while working in silence; 0 turns it off
    "end_silence": 0.9,             # seconds of quiet that end an utterance
    "max_utterance": 45,            # seconds
    "vad_threshold": 0.5,
    "echo_cancel": True,            # use the audio helper (macOS voice processing) so the owner can talk over Jarvis
    "yield_mic": True,              # let go of the microphone while another program records from it (a call), and come back after
    # System listeners, not calls. MediaRemoteUIService draws the menu-bar waveform from what a browser is playing.
    "mic_ignore": ["com.apple.CoreSpeech", "com.apple.corespeechd", "com.apple.Siri", "com.apple.assistantd",
                   "com.apple.MediaRemoteUIService", "com.apple.mediaremoted"],
    "mic_chime_seconds": 30,        # chime on coming back only after being away at least this long (a real call, not a blip)
    "mic_return_seconds": 4,        # the microphone must be free this long before Jarvis takes it back
    "barge_in": False,              # without echo cancelling: True only with headphones
    "talkover": True,               # speech without the name while Jarvis is talking counts when it is clearly the owner's voice
    "talkover_match": 0.5,          # how strong the voice match must be for that (1 is the same voice, 0 a different one)
    "talkover_min_seconds": 2.0,    # and how much speech there must be
    "talkover_recent_seconds": 180,     # and only this soon after the owner last spoke to Jarvis
}
PERMISSION_MODES = ("auto", "acceptEdits", "dontAsk", "bypassPermissions")
CLAUDE_PLACES = ("~/.local/bin/claude", "/opt/homebrew/bin/claude", "/usr/local/bin/claude", "~/.claude/local/claude")


# What may be set inside a workspace, the notes and a vault, and the type it must have
WORKSPACE_KEYS = {"dir": str, "about": str, "no_connectors": bool, "private": bool, "notes": (str, list)}
NOTES_KEYS = {"enabled": bool, "vaults": dict, "talks": (str, list), "model": str, "eval_model": str, "max_pages_per_event": int}
VAULT_KEYS = {"path": str, "preset": str, "about": str, "types": dict, "style": str, "conversations": str,
              "keep": list, "never": list, "write": list, "libraries": dict}


# Settings that may be null, and what they are otherwise
OPTIONAL = {"claude_bin": str, "agent_deep_model": str, "notify_command": str, "voice_reject": (int, float)}


class ConfigError(Exception):
    """config.json cannot be used as it is. The message says what to change."""


def read_json(path, default):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return default


def find_claude(configured=None):
    if configured:
        return str(Path(configured).expanduser())
    found = shutil.which("claude")
    for p in CLAUDE_PLACES:
        found = found or (str(Path(p).expanduser()) if os.access(Path(p).expanduser(), os.X_OK) else None)
    return found or "claude"


def as_list(x):
    return [] if not x else [x] if isinstance(x, str) else list(x)


def known(given, keys, where):
    """A misspelled or mistyped setting must not pass silently: "privat": true would leave a workspace unprotected."""
    if not isinstance(given, dict):
        raise ConfigError(f"{where} must be an object, in braces")
    for k, v in given.items():
        if k.startswith("_"):
            continue
        if k not in keys:
            raise ConfigError(f"{where} has a setting Jarvis does not know: {k}")
        if not isinstance(v, keys[k]) or (isinstance(v, bool) and keys[k] is not bool):
            raise ConfigError(f"{where}: {k} has the wrong kind of value ({v!r})")


def load(path=None):
    """The settings in use: the defaults, with config.json on top. Raises ConfigError when the file is wrong."""
    path = Path(path or CONFIG_PATH)
    cfg = json.loads(json.dumps(DEFAULTS))
    try:
        user = json.loads(path.read_text())
    except FileNotFoundError:
        user = {}
    except (OSError, ValueError) as e:
        raise ConfigError(f"{path} is not valid JSON: {e}")
    if not isinstance(user, dict):
        raise ConfigError(f"{path} must hold a JSON object")
    unknown = [k for k in user if k not in DEFAULTS and not k.startswith("_")]
    if unknown:
        raise ConfigError(f"{path} has settings Jarvis does not know: {', '.join(unknown)}")
    for k, v in user.items():
        if k.startswith("_"):
            continue
        default = DEFAULTS[k]
        want = OPTIONAL[k] if k in OPTIONAL else (int, float) if isinstance(default, (int, float)) and not isinstance(default, bool) else type(default)
        if not (v is None and k in OPTIONAL) and (not isinstance(v, want) or (isinstance(v, bool) and want is not bool)):
            raise ConfigError(f"{k} has the wrong kind of value ({v!r}); the default is {json.dumps(default)}")
    # one letter, or nothing, would match ordinary speech and send it to Claude
    words = user.get("wake_words", DEFAULTS["wake_words"])
    if not words or not all(isinstance(w, str) and sum(c.isalpha() for c in w) >= 3 for w in words):
        raise ConfigError("wake_words must be a list of names, each with at least three letters")
    known(user.get("notes", {}), NOTES_KEYS, "notes")
    known(user.get("review", {}), {"enabled": bool}, "review")
    for k, v in user.items():
        if k in ("notes", "review"):
            cfg[k].update(v)
        elif not k.startswith("_"):
            cfg[k] = v          # "workspaces" replaces the default one, so the list is exactly what the file says
    if cfg["permission_mode"] not in PERMISSION_MODES:
        raise ConfigError(f"permission_mode must be one of {', '.join(PERMISSION_MODES)}")
    if not isinstance(cfg["workspaces"], dict) or not cfg["workspaces"]:
        raise ConfigError("at least one workspace is needed")
    for name, ws in cfg["workspaces"].items():
        if not name.replace("-", "").replace("_", "").isalnum() or name == "jarvis":
            raise ConfigError(f"workspace name {name!r}: use letters, digits, - and _ (and not \"jarvis\")")
        known(ws, WORKSPACE_KEYS, f"workspace {name!r}")
        if not ws.get("dir") or not ws.get("about"):
            raise ConfigError(f"workspace {name!r} needs a dir and an about")
        ws["dir"] = str(Path(ws["dir"]).expanduser())
        ws["notes"] = as_list(ws.get("notes"))
    n = cfg["notes"]
    n["talks"] = as_list(n["talks"])
    for name, vault in n["vaults"].items():
        known(vault, VAULT_KEYS, f"notes vault {name!r}")
        if not vault.get("path"):
            raise ConfigError(f"notes vault {name!r} needs a path")
        vault["path"] = str(Path(vault["path"]).expanduser())
    for where, names in [(f"workspace {w!r}", ws["notes"]) for w, ws in cfg["workspaces"].items()] + [("notes.talks", n["talks"])]:
        for v in names:
            if v not in n["vaults"]:
                raise ConfigError(f"{where} names a notes vault that is not in notes.vaults: {v!r}")
    cfg["claude_bin"] = find_claude(cfg["claude_bin"])
    cfg["voice_model"] = str(Path(cfg["voice_model"]).expanduser())
    return cfg


def notes_on(cfg):
    return bool(cfg["notes"]["enabled"] and cfg["notes"]["vaults"])


def review_on(cfg):
    return bool(cfg["review"]["enabled"])


def default_workspace(cfg):
    """Where something goes that names no workspace."""
    return "general" if "general" in cfg["workspaces"] else next(iter(cfg["workspaces"]))
