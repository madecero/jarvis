"""Every hand-off is followed until its answer has been spoken: a request that overtakes an unanswered one, and work a restart cut off."""
import pathlib, tempfile, time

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
ask = lambda text, mins: {"t": now - mins * 60, "who": "asked", "text": text}
ans = lambda text, mins: {"t": now - mins * 60, "who": "answered", "text": text}


def rec(n, title, status, mins_ago, log, **k):
    return {"id": f"agent-{n}", "n": n, "title": title, "workspace": "general", "task": f"task for {title}", "depth": "deep", "status": status,
            "started": now - mins_ago * 60, "ended": None, "result": None, "announced": True, "log": log, **k}


J.state.update({"sessions": {"jarvis": "front-1", **{f"agent-{n}": f"conv-{n}" for n in range(1, 8)}}, "next_agent": 7, "agents": [
    rec(1, "Backup alerts", "working", 25, [ask("find out why the backup alerts fired", 25)]),                       # cut off by the restart, recent
    rec(2, "Old errand", "working", 400, [ask("sort the archive", 400)]),                                             # cut off long ago
    rec(3, "Twice unlucky", "working", 10, [ask("rename the files", 10)], resumed=True),                              # already picked up once
    rec(4, "All answered", "finished", 30, [ask("what is the date", 31), ans("The second.", 30)]),
    rec(5, "Timed check", "working", 5, [ask("the morning check", 5)]),                                                  # the schedule's own
    rec(6, "Question answered", "working", 12, [ask("first thing", 20), ans("Done with the first.", 15)]),            # working, nothing owed
    rec(7, "Cut off earlier", "interrupted", 500, [ask("an old one", 500)]),                                          # by an earlier restart: old news
]})
j = J.Jarvis(speak=False, dry=True)
told = []


class FakeSess:
    def __init__(self, a): self.a = a
    def send(self, text): told.append((self.a["id"], text))
    def interrupt(self): return False


j._agent_session = lambda a: FakeSess(a)
j.sched.owns = lambda key: key == "agent-5"
ok("a restart marks agents that were working as cut off", all(j.agents[f"agent-{n}"]["status"] == "interrupted" for n in (1, 2, 3, 5, 6, 7)) and "agent-7" not in j.just_cut)

j._resume_cut_off(wait=0)
said = {x[0]: x[1] for x in j.announcements}
ok("recent work a restart cut off is picked up again by itself, checking first what was already done",
   [i for i, _ in told] == ["agent-1"] and "check what you had already done" in told[0][1] and "do not restart it again" in told[0][1]
   and j.agents["agent-1"]["status"] == "working" and j.agents["agent-1"]["resumed"] is True)
ok("its answer will be announced by title, since nobody is waiting at the Mac any more", j.agents["agent-1"]["fg"] is False)
ok("work handed over long ago is not restarted: the owner is told, and decides", "agent-2" in said and "cut off when I restarted" in said["agent-2"] and j.agents["agent-2"]["status"] == "interrupted")
ok("work cut off a second time is not restarted again: the owner is told", "agent-3" in said and j.agents["agent-3"]["status"] == "interrupted")
ok("the schedule's own tasks are left to the schedule", "agent-5" not in said and j.agents["agent-5"]["status"] == "interrupted")
ok("an agent that owed no answer is left alone", "agent-6" not in said and "agent-4" not in said and not any(i == "agent-6" for i, _ in told))
ok("work cut off by an earlier restart is old news: nothing is said about it now", "agent-7" not in said)
n_said = len(j.announcements); j._resume_cut_off(wait=0)
ok("running it again changes nothing", len(j.announcements) == n_said and len(told) == 1)

# ---- a newer request overtakes one the agent has not answered
told.clear()
a = j.agents["agent-1"]
j._tell_agent(a, "From Jarvis: give a short status on this morning's items")
ok("a request that overtakes an unanswered one tells the agent to answer both", len(told) == 1 and "had not yet answered" in told[0][1] and "Never drop it silently" in told[0][1])


class S:        # what _done is given: the finished session
    key = "agent-1"


j.last_target = "agent-1"
j._done(S, "The alerts fired because the disk was full. Status: two items open.", False, False)
ok("an answer settles what was owed and clears the picked-up mark", j._open_asks(a) == [] and "resumed" not in a and a["status"] == "finished")
told.clear(); j._tell_agent(a, "From Jarvis: and close the first item")
ok("a request to an agent that has answered carries no reminder", len(told) == 1 and "had not yet answered" not in told[0][1])
b = j.agents["agent-2"]; told.clear(); j._tell_agent(b, "From Jarvis: pick that up again")
ok("picking up cut-off work when asked to works", told and b["status"] == "working" and "had not yet answered" not in told[0][1])
