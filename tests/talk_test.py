"""Jarvis keeps its direct talks, can recall them, and hands them on for filing (no model, no notes)."""
import json
import common
from common import ok

common.setup()
import jarvis as J

logged = []; J.log = lambda m: logged.append(m)
handed = []; J.notes_file = lambda entry: handed.append(entry)
ok("this is not the live Jarvis: its files are in a throwaway folder and it has no notes", not J.LIVE and str(common.TMP) in str(J.TALKS_DIR) and not J.notes_on())
j = J.Jarvis(speak=False, dry=True)

j._talk("asked", "What's the word on the invoice agent?"); j._talk("answered", "Asking it now.")
j._file_talk()
ok("a talk that only routed work is not kept", not handed and not J.TALKS_DIR.exists() and j.front_log == [])

j._talk("asked", "Tell me about the word serendipity.")
j._talk("answered", "Horace Walpole made up the word in 1754, from a fairy tale about three princes of Serendip who kept finding things they were not looking for.")
j._talk("asked", "Where was Serendip?")
j._talk("answered", "It is an old name for Sri Lanka.")
ok("the conversation so far survives a restart", J.state["front_log"] == j.front_log and len(j.front_log) == 4)
j._talk("asked", "Put your shoes on, we are late."); j.before, j.acted, j.front.spoke = ("jarvis", 0.0), False, True     # the tag itself counts as streamed text
j._done(j.front, "[ignore]", False, False)
ok("words that were not meant for Jarvis are not kept", len(j.front_log) == 4 and "shoes" not in str(J.state["front_log"]))
keep, j.front_log = j.front_log, list(j.front_log)
j._talk("asked", "Look up the ferry times."); j.before, j.acted = None, False; j._done(j.front, "[ignore]", False, False)
j._talk("asked", "And the train times."); j.before, j.acted, j.front.spoke = ("jarvis", 0.0), False, False; j._confirm("Looking now."); j._done(j.front, "[ignore]", False, False)
ok("a real request is kept, even when a stray ignore follows its hand-off", len(j.front_log) == 6)
j.front_log = keep; J.state["front_log"] = keep
r = j.op_recall("serendipity word")
ok("something said earlier in the same conversation can be asked about", "Earlier in this conversation" in r and "Walpole" in r)
r = j.op_save_talk()
ok("save now keeps it and hands it on, and the conversation goes on", handed and handed[-1]["kind"] == "talk" and handed[-1]["workspace"] == "jarvis" and len(j.front_log) == 4 and "Noted" in r)
j._talk("asked", "I like that word better than luck.")
j._talk("answered", "It does say that you were looking.")
j._file_talk()
ok("closing the conversation files it again under the same id, with the new lines", handed[-1]["id"] == handed[0]["id"] and len(handed[-1]["log"]) == 6 and j.front_log == [] and J.state["front_log"] == [])
lines = [json.loads(l) for f in J.TALKS_DIR.glob("*.jsonl") for l in f.read_text().splitlines()]
ok("it is written to the talks file, private to this account", len(lines) == 2 and oct(next(J.TALKS_DIR.glob("*.jsonl")).stat().st_mode)[-3:] == "600")
r = j.op_recall("serendipity Serendip")
ok("a later conversation can recall it, in both sides' words", "From talks with you directly" in r and "Sam said: Where was Serendip?" in r and "You said:" in r)
ok("the journal of agent sessions is not polluted by talks", j._journal(7) == [])
ok("something never said is not recalled", "talks with you" not in j.op_recall("zebra migration patterns"))
