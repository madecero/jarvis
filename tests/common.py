"""Shared by the tests: a throwaway JARVIS_HOME with invented people, made before any of Jarvis's code is imported.

Nothing here can reach a real Jarvis: importing jarvis.py (instead of running it) gives it throwaway files of its own,
and JARVIS_HOME points at a temporary folder. Every test prints PASS or FAIL lines; tests/run.sh counts them."""
import json
import os
import pathlib
import subprocess
import sys
import tempfile

CODE = pathlib.Path(__file__).resolve().parent.parent
TMP = pathlib.Path(tempfile.mkdtemp(prefix="jarvis-test-"))
HOME = TMP / "home"
CONFIG = {
    "owner": "Sam",
    "workspaces": {
        "bakery": {"dir": str(TMP / "Bakery"), "about": "the bakery: orders, suppliers, its calendar.", "notes": ["work", "personal"]},
        "side-job": {"dir": str(TMP / "Side"), "about": "a side job whose content stays apart.", "notes": "side", "private": True},
        "general": {"dir": str(HOME / "general"), "about": "everything else.", "no_connectors": True, "notes": "personal"},
    },
    "notes": {"enabled": True, "talks": ["personal", "ideas"], "vaults": {
        "work": {"path": str(TMP / "Work Notes"), "preset": "work", "about": "Sam's bakery"},
        "side": {"path": str(TMP / "Side Notes"), "preset": "work", "about": "Sam's side job"},
        "personal": {"path": str(TMP / "Life Notes"), "preset": "personal"},
        "ideas": {"path": str(TMP / "Idea Notes"), "preset": "ideas"},
    }},
    "review": {"enabled": True},
}


def setup(**changes):
    """Write the settings (CONFIG with `changes` on top) and point everything at them."""
    HOME.mkdir(parents=True, exist_ok=True)
    (HOME / "config.json").write_text(json.dumps({**CONFIG, **changes}))
    os.environ.update(JARVIS_HOME=str(HOME), JARVIS_DATA=str(TMP / "data"))
    (TMP / "data").mkdir(exist_ok=True)
    for p in (CODE, CODE / "notes", CODE / "review"):
        if str(p) not in sys.path:
            sys.path.insert(0, str(p))
    sys.argv = ["test"]


def ok(name, cond):
    print(("PASS " if cond else "FAIL ") + name, flush=True)


def spoken_clip(text="Jarvis, what time is it in Tokyo?"):
    """A short recording made with the Mac's own voice, so that no recording of a person is kept here."""
    path = TMP / "clip.wav"
    subprocess.run(["/usr/bin/say", "-o", str(path), "--data-format=LEI16@24000", text], check=True)
    return str(path)
