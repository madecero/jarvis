"""Settings: what config.json may say, and that the optional parts leave no trace when they are off."""
import asyncio, importlib, json, os, plistlib, subprocess, sys
import common
from common import ok

common.setup()
import jarvis_config as C


def fails(**changes):
    p = common.TMP / "try.json"
    p.write_text(json.dumps({**common.CONFIG, **changes}))
    try:
        C.load(p)
    except C.ConfigError as e:
        return str(e)
    return ""


ok("a setting nobody knows is refused by name", "wakeword" in fails(wakeword="bob"))
ok("a permission mode that does not exist is refused", "permission_mode" in fails(permission_mode="yolo"))
ok("a workspace with no folder is refused", "needs a dir" in fails(workspaces={"x": {"about": "y"}}))
ok("a workspace that files into an unknown vault is refused", "'nowhere'" in fails(workspaces={"x": {"dir": "/tmp", "about": "y", "notes": "nowhere"}}))
W = common.CONFIG["workspaces"]
ok("a misspelled setting inside a workspace is refused, so a protection cannot be off by accident", "privat" in fails(workspaces={"x": {**W["side-job"], "privat": True}}))
ok("and so is a yes or no written as text", "no_connectors" in fails(workspaces={"x": {**W["general"], "no_connectors": "false"}}))
ok("a vault's settings are checked too", "presett" in fails(notes={"enabled": True, "vaults": {"work": {"path": "/tmp/x", "presett": "work"}, "side": {"path": "/tmp/y"}, "personal": {"path": "/tmp/z"}}}))
ok("wake words that would match ordinary speech are refused", all("wake_words" in fails(wake_words=w) for w in ("friday", [], ["a"], [""])) and not fails(wake_words=["friday"]))
ok("so is any other setting of the wrong kind", "talkover" in fails(talkover="false") and "end_silence" in fails(end_silence="1") and "vaults" in fails(notes={"vaults": None}) and not fails(notify_command=None, end_silence=1))
(common.TMP / "try.json").write_text("{ not json")
try:
    C.load(common.TMP / "try.json"); broken = ""
except C.ConfigError as e:
    broken = str(e)
ok("a broken file says so instead of being ignored", "not valid JSON" in broken)
d = C.load(common.TMP / "no-such-file.json")
ok("with no file: one workspace, agents in auto mode, notes and review off", list(d["workspaces"]) == ["general"] and d["permission_mode"] == "auto" and not C.notes_on(d) and not C.review_on(d))
ex = C.load(common.CODE / "config.example.json")
ok("the example file is valid, and its optional parts are off", ex["owner"] == "Sam" and not C.notes_on(ex) and not C.review_on(ex))


def tools():
    code = "import asyncio, jarvis_tools as T; print('|'.join(t.name + '~' + (t.description or '') for t in asyncio.run(T.server.list_tools())).replace(chr(10), ' '))"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=str(common.CODE), env={**os.environ, "JARVIS_SOCK": str(common.TMP / "s.sock")})
    return {t.split("~")[0]: t.split("~")[1] for t in out.stdout.strip().split("|")} if out.returncode == 0 else out.stderr


def prompts():
    code = ("import sys; sys.argv=['t']; import jarvis as J; seen=[]\n"
            "J.claude_argv = lambda name, *a, **k: seen.append(a) or ['claude']\n"
            "j = J.Jarvis(speak=False, dry=True); print(seen[0][1])")
    return subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=str(common.CODE)).stdout


on_tools, on_prompt = tools(), prompts()
common.setup(notes={"enabled": False, "vaults": common.CONFIG["notes"]["vaults"], "talks": ["personal"]}, review={"enabled": False})
off_tools, off_prompt = tools(), prompts()
ok("with notes and review on, their tools are offered and described", {"save_talk", "note_improvement", "morning_report"} <= set(on_tools) and "save_talk" in on_prompt and "note_improvement" in on_prompt)
ok("with them off, the tools do not exist", isinstance(off_tools, dict) and "start_agent" in off_tools and not {"save_talk", "note_improvement", "morning_report"} & set(off_tools))
ok("and Jarvis is not told about them", off_prompt and not any(w in off_prompt for w in ("save_talk", "note_improvement", "morning_report", "vault", "notes (pages")))
ok("the owner's name is filled in everywhere", "Sam's Mac" in off_prompt and "{owner}" not in off_prompt + on_prompt and not any("{owner}" in v for v in on_tools.values()))
ok("Jarvis is told not to guess he or she from a name", 'Call Sam "they"' in off_prompt)
ok("no placeholder is left in the instructions", not any(p in on_prompt + off_prompt for p in ("{workspaces}", "{extras}", "{ping}", "{recall_notes}", "{about_owner}")))
ok("each workspace is described to Jarvis", "- side-job: a side job" in off_prompt)

import setup_tools as S
jobs = S.wanted_jobs(C.load())
ok("only the voice job is wanted when the rest is off", list(jobs) == [S.VOICE])
common.setup()
jobs = S.wanted_jobs(C.load())
ok("and all three when it is on", list(jobs) == [S.VOICE, S.NOTES, S.REVIEW])
ok("the background job looks for Claude Code where it was found", S.wanted_jobs({**C.load(), "claude_bin": "/odd/place/claude"})[S.VOICE]["EnvironmentVariables"]["PATH"].startswith("/odd/place:")
   and S.wanted_jobs({**C.load(), "claude_bin": "claude"})[S.VOICE]["EnvironmentVariables"]["PATH"].startswith("/opt/"))
ok("the job files are valid and name this folder", all(str(common.CODE) in plistlib.dumps(j).decode() and j["EnvironmentVariables"]["JARVIS_HOME"] == str(common.HOME) for j in jobs.values()))
