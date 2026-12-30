"""Which words end a conversation, which wake Jarvis, and that nothing turns it off."""
import json, subprocess, sys
import common
from common import ok

common.setup()
import jarvis as J

so = lambda t: bool(J.SIGNOFF_RE.match(J.WAKE_ANY.sub(" ", t)) and J.HAS_CLOSE_RE.search(t))
yes = ["End the session now, please.", "End the session.", "Please end the session.", "Okay, end this session now.", "That's enough. Thank you.",
       "Let's end the conversation, please.", "Jarvis, end the session please.", "All right, we're done, thanks.", "The session is over.",
       "You're dismissed.", "That'll be all, Jarvis, thank you.", "Bye.", "Close the session.", "Go ahead and end the session now.",
       "Thanks, that's all for now.", "Goodbye."]
no = ["End the session with Robin on my calendar.", "Please check my calendar.", "End the invoice session and tell me the result.",
      "That's enough about email, what about the calendar?", "Thanks, and what time is it?", "Yes, please.", "Please.", "No.", "Okay.",
      "Close the session notes file.", "Is the session over?", "Finish the report.", "You're done with the report?", "Jarvis, please.",
      "No, please.", "Okay, please."]
ok(f"sign-offs are caught (missed: {[t for t in yes if not so(t)]})", all(map(so, yes)))
ok(f"and ordinary requests are not (caught: {[t for t in no if so(t)]})", not any(map(so, no)))

off = ["Shut yourself down.", "Turn off the voice assistant.", "Run jarvis off in the terminal.", "Kill Jarvis.", "Stop the voice assistant service."]
fine = ["Fix the timer. Do not stop the voice assistant while you work.", "Turn off the kitchen lights.", "Restart the web server without touching the voice assistant.",
        "Find out why the voice assistant was slow this morning."]
ok("a hand-off that would turn Jarvis off is refused", all(J.SELF_OFF_RE.search(t) for t in off))
ok("one that only mentions it is not", not any(J.SELF_OFF_RE.search(t) for t in fine))


def guard(**tool_input):
    return subprocess.run([sys.executable, str(common.CODE / "guard_self.py")], input=json.dumps({"tool_input": tool_input}), text=True, capture_output=True).returncode


ok("the hook blocks the commands that would stop it", all(guard(command=c) == 2 for c in (
    "jarvis off", "cd /x && ./jarvis off", "launchctl bootout gui/501/local.jarvis.voice", "pkill -f jarvis.py", "rm ~/Library/LaunchAgents/local.jarvis.voice.plist", "./uninstall.sh")))
ok("and leaves other commands alone", all(guard(command=c) == 0 for c in ("jarvis status", "ls", "jarvis restart", "launchctl list", "git log --grep jarvis")))
vault = common.CONFIG["notes"]["vaults"]["work"]["path"]
ok("it blocks writing in a notes vault and the filing commands", guard(file_path=vault + "/People/Robin.md") == 2 and guard(command="jarvis notes file") == 2 and guard(command="python /x/notes/notes.py tidy all") == 2)
ok("but not searching the notes, or writing elsewhere", guard(command="jarvis notes search work flour") == 0 and guard(file_path=str(common.TMP / "Bakery/menu.md")) == 0)
settings = json.loads(J.AGENT_SETTINGS.read_text()) if J.AGENT_SETTINGS.exists() else (J.write_agent_settings(), json.loads(J.AGENT_SETTINGS.read_text()))[1]
ok("every agent is started with that hook", "guard_self.py" in json.dumps(settings) and {h["matcher"] for h in settings["hooks"]["PreToolUse"]} == {"Bash", "Write|Edit|MultiEdit|NotebookEdit"})
