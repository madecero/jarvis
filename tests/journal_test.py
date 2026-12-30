"""Agent sessions close by themselves, are kept in the journal, and can be found and picked up again."""
import json, pathlib, tempfile, time

import common
from common import ok

common.setup()
import jarvis as J

tmp = pathlib.Path(tempfile.mkdtemp())
J.state.clear()
J.save_state = lambda: None
J.CONTROL_SOCK = tmp / "control.sock"
J.JOURNAL_DIR = tmp / "journal"
logged = []
J.log = lambda m: logged.append(m)
now = time.time()


def rec(n, title, ws, status, mins_ago, result, **k):
    return {"id": f"agent-{n}", "n": n, "title": title, "workspace": ws, "task": f"task for {title}", "depth": "quick", "status": status,
            "started": now - mins_ago * 60 - 60, "ended": now - mins_ago * 60, "result": result, "announced": True, **k}


J.state.update({"sessions": {"jarvis": "front-1", **{f"agent-{n}": f"conv-{n}" for n in range(1, 8)}}, "next_agent": 7, "agents": [
    rec(1, "Wednesday calendar", "bakery", "finished", 15, "I added two meetings for tomorrow: a tasting at nine and a flour delivery at nine thirty."),
    rec(2, "Disk space", "general", "finished", 3, "About half of it is free."),
    rec(3, "Supplier email", "bakery", "waiting for an answer", 15, "Want me to delete the draft?"),
    rec(4, "Old question", "general", "waiting for an answer", 70, "Should I go on?"),
    rec(5, "Deep research", "general", "working", 30, None),
    rec(6, "Unheard result", "general", "finished", 30, "Not read out yet.", announced=False),
    rec(7, "Mic check", "general", "finished", 200, "Input level is fine."),
]})
J.state["agents"][4]["ended"] = None


class FakeOut:
    def __init__(self, samplerate, **k): self.sr = samplerate
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def write(self, x): time.sleep(len(x) / self.sr / 20)


J.sd.OutputStream = FakeOut
j = J.Jarvis(speak=False, dry=True)
j.agents["agent-5"]["status"] = "working"      # a restart marks working ones interrupted; put it back for the test
sent, told = [], []
j.front.send = lambda text: sent.append(text)
j.front.reset = lambda: None
j.front.busy = lambda: False


class FakeSess:
    def __init__(self, a): self.a = a
    def send(self, text): told.append((self.a["id"], text))
    def interrupt(self): return False


j._agent_session = lambda a: FakeSess(a)
journal = lambda: [json.loads(l) for f in sorted(J.JOURNAL_DIR.glob("*.jsonl")) for l in f.read_text().splitlines()]

print("== 1. sessions close by themselves when the work is done")
j._close_done()
open_now = sorted(a["n"] for a in j.agents.values())
ok("finished 15 and 200 minutes ago: closed", 1 not in open_now and 7 not in open_now)
ok("finished 3 minutes ago: still open", 2 in open_now)
ok("asked a question 15 minutes ago: still open", 3 in open_now)
ok("its question unanswered for 70 minutes: closed", 4 not in open_now)
ok("still working: left alone", 5 in open_now)
ok("result not yet read out: left alone", 6 in open_now)
e1 = next(e for e in journal() if e["n"] == 1)
ok("the journal keeps what was asked, what it said, and its conversation", e1["task"] == "task for Wednesday calendar" and "tasting at nine" in e1["result"] and e1["conversation"] == "conv-1" and e1["why"] == "work done")
ok("closed sessions are off the saved-conversation list", "agent-1" not in J.state["sessions"] and "agent-2" in J.state["sessions"])
ok("status shows only what is open", "Wednesday calendar" not in j.op_status() and "Disk space" in j.op_status())

print("== 2. recall draws on the journal")
r = j.op_recall("calendar tomorrow")
ok("found by topic words, with what it said", 'Agent 1 "Wednesday calendar"' in r and "flour delivery" in r)
ok("unrelated sessions are not returned", "Mic check" not in r)
ok("an empty query lists the recent ones", all(t in j.op_recall("") for t in ("Wednesday calendar", "Mic check", "Old question")))
ok("no match says so", j.op_recall("zebra giraffe").startswith("Nothing in the journal"))

print("== 3. a follow-up reopens a closed session with its memory")
r = j.op_tell_agent("Wednesday calendar", "Also add lunch at noon.")
a = j.agents.get("agent-1")
ok("reopened by title", a is not None and a["status"] == "working" and told[-1][0] == "agent-1" and "Also add lunch at noon." in told[-1][1])
ok("its saved conversation is back, so it resumes", J.state["sessions"].get("agent-1") == "conv-1")
ok("the follow-up is added to its record", "Also add lunch at noon." in a["log"][-1]["text"])
r = j.op_tell_agent("agent 7", "What was the level?")
ok("reopened by number", "agent-7" in j.agents and told[-1][0] == "agent-7")
ok("stop and end do not reopen closed ones", j.op_end_agent("old question").startswith("FAILED") and "agent-4" not in j.agents)
ok("an unknown name still fails", j.op_tell_agent("zebra", "hi").startswith("FAILED"))

print("== 4. ending by request, and the sessions list")
a["status"], a["ended"] = "finished", time.time()
r = j.op_end_agent("wednesday calendar")
ok("ended on request and journaled again", r.startswith("Ended 1") and "agent-1" not in j.agents and sum(e["n"] == 1 for e in journal()) == 2)
ok("the newest journal line carries the follow-up", "Also add lunch at noon." in [e for e in journal() if e["n"] == 1][-1]["log"][-1]["text"])
s = j.op_sessions()
ok("sessions lists open and lately closed", s.startswith("Open: ") and "Closed in the last day" in s and '"Wednesday calendar"' in s.split("Closed in the last day")[1])
ok("each closed session is listed once", s.split("Closed in the last day")[1].count('"Wednesday calendar"') == 1)
r = j.op_sessions(clear=True)
ok("sessions clear closes everything open, even working ones", "No agent sessions are open now" in r and not j.agents)

print("== 5. a fresh Jarvis conversation is told what is open and what closed lately")
j.front_fresh = True
j.route("jarvis", "what did the calendar agent say")
ok("note names lately closed sessions", sent[-1].startswith("[New conversation") and "Closed lately" in sent[-1] and '"Wednesday calendar"' in sent[-1])
