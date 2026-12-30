"""An agent's process after it has answered: kept for follow-ups, not cut off while it still has work running, never
taken for a failure when Jarvis itself has to end it. Driven with a stand-in process; session_live_test.py uses a real one."""
import json, queue, subprocess, tempfile, time

import common
from common import ok

common.setup()
import jarvis as J

logged = []
J.log = lambda m: logged.append(m)
J.save_state = lambda: None
J.state.clear()
J.cfg["agent_linger_seconds"] = 0.4
procs = []


class Pipe:
    def __init__(self): self.lines, self.closed = [], False
    def write(self, x):
        if self.closed: raise ValueError("closed")
        self.lines.append(x)
    def flush(self): pass
    def close(self): self.closed = True


class FakeProc:
    """Stands in for one `claude` process. stuck: it does not exit when its input is closed (it still has work running)."""
    def __init__(self, stuck=False):
        self.q, self.stdin, self.stderr, self.code, self.stuck, self.killed = queue.Queue(), Pipe(), [], None, stuck, False
        self.pid = 1000 + len(procs); procs.append(self)
        self.stdout = iter(self.q.get, None)
    def emit(self, **m): self.q.put(json.dumps(m))
    def end(self, code=0): self.code = code; self.q.put(None)
    def poll(self): return self.code
    def wait(self, timeout=None):
        t0 = time.time()
        while self.code is None:
            if not self.stuck and self.stdin.closed: self.end(0)
            elif timeout is not None and time.time() - t0 >= min(timeout, 0.3): raise subprocess.TimeoutExpired("claude", timeout)
            else: time.sleep(0.01)
        return self.code
    def kill(self): self.killed = True; self.end(-9)
    def terminate(self): self.end(-15)


J.subprocess.Popen = lambda *a, **k: FakeProc()
class NoSpeaker:
    gen = 0


done, woke = [], []
turn = lambda p: p.emit(type="stream_event", event={"type": "message_start"})
result = lambda p, text, **k: p.emit(type="result", result=text, **k)
tasks = lambda p, n: p.emit(type="system", subtype="background_tasks_changed", tasks=[{"task_id": str(i)} for i in range(n)])
def new():
    s = J.Session(f"agent-{len(procs)}", "agent under test", ["claude"], tempfile.gettempdir(), NoSpeaker(), lambda s, said, err, stopped: done.append((said, err)), speaks=False, one_shot=True)
    s.on_wake = lambda s: woke.append(s.key)
    done.clear(); woke.clear(); logged.clear()
    return s
nap = lambda t=0.15: time.sleep(t)

# ---- an ordinary answer: the process is kept for a moment, then let go
s = new(); s.send("count the files"); p = procs[-1]; turn(p); result(p, "Twelve files."); nap()
ok("an answer is delivered, and the process is kept for a follow-up", done == [("Twelve files.", False)] and not p.stdin.closed and not s.closing)
s.send("and the folders?"); turn(p); result(p, "Three folders."); nap()
ok("a follow-up goes straight into the same process", len(procs) and procs[-1] is p and len(p.stdin.lines) == 2 and done[-1] == ("Three folders.", False) and not woke)
nap(0.6)
ok("with nothing more to do, its input is closed and it exits", p.stdin.closed and s.closing)
n = len(procs); s.send("one more thing"); nap()
ok("a later message starts a new process from the saved conversation", len(procs) == n + 1 and procs[-1].stdin.lines and not p.killed)

# ---- it answered, but left something running (a watch on a pull request's checks)
s = new(); s.send("merge when the checks pass"); p = procs[-1]; turn(p); tasks(p, 1); result(p, "Waiting on one check; I will go on when it passes."); nap(0.7)
ok("a process with work still running is not let go", not p.stdin.closed and not s.closing and s.bg == 1 and done == [("Waiting on one check; I will go on when it passes.", False)])
s.send("the answer is yes, close it after"); nap()
ok("and a message to it is delivered, not answered with a kill", procs[-1] is p and not p.killed and len(p.stdin.lines) == 2 and not any(e for _, e in done))
turn(p); result(p, "Understood."); tasks(p, 0); turn(p); result(p, "The check passed and the rules are on."); nap()
ok("when that work finishes it goes on by itself, and its report is delivered", [d[0] for d in done][-1] == "The check passed and the rules are on." and woke == [s.key])
nap(0.6)
ok("then it is let go", p.stdin.closed)

# ---- an empty result is not an answer
s = new(); s.send("why did you fail?"); p = procs[-1]; result(p, ""); nap()
ok("an empty result says nothing, so nothing is announced yet", done == [] and any("empty result" in m for m in logged))
turn(p); result(p, "The first message never reached me."); nap()
ok("when it goes on, the real answer is delivered once", done == [("The first message never reached me.", False)])
s = new(); s.send("status?"); p = procs[-1]; result(p, ""); nap(0.8)
ok("an empty result with nothing after it is reported as a problem, not left in silence", done == [("", True)] and p.stdin.closed)

# ---- the old way out: its input is already closed and it will not exit
s = new(); s.send("start the long job"); p = procs[-1]; p.stuck = True; turn(p); result(p, "Started."); nap(0.7)
ok("(set-up) its input is closed and the process is still there", s.closing and p.code is None)
done.clear(); n = len(procs); s.send("the answer was yes"); nap(0.3)
q = procs[-1]
ok("Jarvis ends it and delivers the message to a new process", p.killed and len(procs) == n + 1 and q is not p and any("the answer was yes" in l for l in q.stdin.lines))
ok("and that is not announced as the agent failing", done == [] and not any("mid-task" in m for m in logged))
turn(q); result(q, "Done, and it is closed."); nap()
ok("the answer to it arrives as usual", done == [("Done, and it is closed.", False)])

# ---- a process that really dies mid-task is still a failure
s = new(); s.send("do the thing"); p = procs[-1]; turn(p); p.end(1); nap()
ok("a process that dies mid-task is still reported", done == [("", True)] and any("mid-task" in m for m in logged))
