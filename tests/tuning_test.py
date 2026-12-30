"""What the tuning file may and may not change, the words that wake Jarvis, talking over it, and the clipboard tool."""
import json, subprocess, threading, time, types
import common
from common import ok

common.setup()
import jarvis as J

logged = []
J.log = lambda m: logged.append(m)

# ---- the tuning file
J.TUNING_PATH = common.TMP / "tuning.json"
J.TUNING_PATH.write_text(json.dumps({"config": {"followup_seconds": 15, "question_seconds": 500, "yield_mic": False, "permission_mode": "x", "talkover_match": 0.1,
                                                "end_silence": "1.0", "voice_check": False, "mic_ignore": ["com.microsoft.teams2"], "talkover": True},
                                     "front_guidance": ["Keep it short."] * 30 + ["x" * 900], "agent_guidance": ["One.", "", 5],
                                     "vocabulary": [{"heard": "sour dough", "means": "Sourdough"}, {"heard": "", "means": "x"}, "junk"], "permission_mode": "plan", "wake_words": ["bob"]}))
t = J.load_tuning()
ok("a timer inside its range is taken", t["config"] == {"followup_seconds": 15})
ok("out-of-range numbers, wrong types, and every setting off the list are ignored (microphone, permissions, voice check)", set(t["config"]) == {"followup_seconds"})
ok("guidance is capped in count and length", len(t["front"]) == J.GUIDANCE_MAX and all(len(l) <= J.GUIDANCE_CHARS for l in t["front"]) and t["agent"] == ["One.", "5"])
ok("vocabulary keeps only whole entries", t["vocabulary"] == [("sour dough", "Sourdough")])
J.TUNING_PATH.write_text("{ not json")
ok("a broken file changes nothing", J.load_tuning() == {"config": {}, "front": [], "agent": [], "vocabulary": []})
J.TUNING_PATH.write_text(json.dumps({"config": {"followup_seconds": 15}, "front_guidance": [], "agent_guidance": ["Lead with the result, then one next step."],
                                     "vocabulary": [{"heard": "sour dough", "means": "Sourdough, the bakery's newsletter"}]}))
J.TUNING = J.load_tuning()
p = J.tuned("BASE", "agent"); f = J.tuned("BASE", "front")
ok("a rule reaches only the reader it is for, and misheard names reach both", "Lead with the result" in p and "Lead with the result" not in f and '"sour dough" = Sourdough' in p and '"sour dough" = Sourdough' in f)

# ---- words before the name
rest = lambda t: (lambda m: t[m.end():] if m else None)(J.WAKE_RE.match(t))
leads = ["Okay, ", "OK ", "O.K., ", "All right, ", "Alright ", "All right. ", "Alrighty, ", "Hey ", "Hey there, ", "Hello, ", "So, ", "Well, ", "Now, ", "Um, ", "Uh ", "Oh, ", "Hmm, ",
         "Good morning, ", "Good evening ", "Okay, so, ", "All right, um, ", "Okay, all right, hey ", "Excuse me, ", ""]
missed = [l for l in leads if rest(l + "Jarvis, what time is it?") != "what time is it?"]
ok(f"the name counts after the usual lead-ins (missed: {missed})", not missed)
talk = ["I told Jarvis about it.", "All right, let's ask Jarvis.", "It was all right, Jarvis did it.", "Is that all right with Jarvis?", "All right, everyone.", "Right, the Jarvis book",
        "And Jarvis told me so.", "But Jarvis can do that.", "Did Jarvis hear you?", "So I asked Jarvis.", "Well, that's what Jarvis is for.", "Now that Jarvis works, we can eat.", "Nowhere Jarvis",
        "Okay, tell Robin what Jarvis said.", "Hey, is Jarvis on?", "Thanks, Jarvis.", "No, Jarvis.", "Yes, Jarvis."]
woke = [t for t in talk if J.WAKE_RE.match(t)]
ok(f"mentioning the name in a sentence does not count (woke on: {woke})", not woke)
w = J.Jarvis.__new__(J.Jarvis); sentto = []
w.voice_hint, w.asleep, w.held, w.reply_to = "", False, None, "jarvis"
w.flock, w.voiceprint = threading.Lock(), types.SimpleNamespace(ready=lambda: False)
w.speaker = types.SimpleNamespace(audible=lambda: False, chime=lambda *a, **k: None)
w._dispatch = lambda target, cmd, window=None: sentto.append(cmd)
def hear(text, asked):
    sentto.clear(); w.asked, w.followup_until, w.transcribe = asked, time.monotonic() + 9, lambda pcm: text
    w.handle_utterance(b"\0" * 32000, time.monotonic()); return list(sentto)
ok("as the answer to a question, 'all right' with the name is a yes", hear("All right, Jarvis.", True) == ["All right"] and hear("Okay Jarvis", True) == ["Okay"])
ok("otherwise the name alone waits for the request", hear("All right, Jarvis.", False) == [] and hear("Hey Jarvis", True) == [] and hear("All right, Jarvis, stop the timer", True) == ["stop the timer"])

# ---- talked-over speech
Svc = next(v for v in vars(J).values() if isinstance(v, type) and hasattr(v, "handle_utterance"))
class VP:
    def __init__(s, score): s.score = score
    def ready(s): return True
    def match(s, pcm): return s.score
    def reject_below(s): return 0.3
class Spk:
    def __init__(s): s.stopped = False
    def audible(s): return True
    def chime(s, *a): pass
    def say(s, *a): pass
class Fake:
    handle_utterance, _signed_off = Svc.handle_utterance, Svc._signed_off
    def __init__(s, text, score, recent=10, asleep=False):
        s.text, s.voiceprint, s.speaker, s.asleep = text, VP(score), Spk(), asleep
        s.last_turn_at = time.monotonic() - recent
        s.voice_hint, s.asked, s.followup_until, s.flock, s.held, s.reply_to = "", False, 0.0, threading.Lock(), None, "jarvis"
        s.sent, s.cut = None, False
    def transcribe(s, pcm): return s.text
    def interrupt_speech(s): s.cut = True
    def _dispatch(s, target, cmd, window=None): s.sent = (target, cmd, window is not None)
    def _sign_off(s, why): s.sent = ("signoff", why, False)
pcm = b"\0" * (J.SR * 2 * 4)
def run(text, score, spoken=3.0, **k):
    f = Fake(text, score, **k); f.handle_utterance(pcm, time.monotonic(), over=True, spoken=spoken); return f
f = run("No, I meant just tell the agent about the invoice.", 0.72)
ok("the owner's voice over Jarvis, mid-conversation: Jarvis stops and takes it as a turn it may decline", f.sent == ("jarvis", "No, I meant just tell the agent about the invoice.", True) and f.cut and "while you were still talking" in f.voice_hint)
ok("another voice over Jarvis is still ignored", run("Can I have a snack?", 0.18).sent is None)
ok("a weak match is still ignored", run("and then the weather tomorrow", 0.41).sent is None)
ok("too little speech is still ignored", run("yeah okay", 0.8, spoken=1.2).sent is None)
ok("the owner's voice but no conversation in the last three minutes is still ignored", run("So what do you want for dinner tonight?", 0.8, recent=600).sent is None)
ok("a hum is still ignored", run("Mm-hmm.", 0.8).sent is None)
ok("asleep stays asleep", run("Tell me the status again please.", 0.8, asleep=True).sent is None)
J.cfg["talkover"] = False
ok("the switch turns it off", run("No, I meant the other one entirely.", 0.8).sent is None)
J.cfg["talkover"] = True
f = run("Jarvis, stop.", 0.2)
ok("the name over speech works as before, from any voice", f.sent == ("jarvis", "stop", False) and f.cut)
ok("ignored sound now logs its voice match for tuning", any("ignored (" in l and "voice match 0.18" in l for l in logged))

# ---- clipboard
class C: op_copy_text = Svc.op_copy_text
_run, ran = subprocess.run, []       # stand-ins: a test leaves the clipboard and the screen alone
J.subprocess.run = lambda cmd, *a, **k: ran.append((cmd, k.get("input")))
r = C().op_copy_text("git status", 'x" & (do shell script "id") & "')
J.subprocess.run = _run
ok("exact text goes to the clipboard and Jarvis is told not to spell it", ran[0] == (["/usr/bin/pbcopy"], "git status") and "do not read it out or spell it" in r)
script = [ran[1][0][n + 1] for n, x in enumerate(ran[1][0]) if x == "-e"]
ok("the words in the banner are arguments, never part of the script", ran[1][0][-1].startswith('x" &') and "do shell script" not in " ".join(script))
ok("empty text is refused", C().op_copy_text("  ").startswith("FAILED"))
ok("the front has the tool and is told to use it", "def copy_text(" in (common.CODE / "jarvis_tools.py").read_text() and "- copy_text:" in J.JARVIS_PROMPT)
