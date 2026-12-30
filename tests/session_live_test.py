"""The same, with a real `claude` process (small model, about a minute): an agent that answers while a background task is
still running is kept, takes a message meanwhile, reports by itself when the task ends, and is then let go."""
import tempfile, time

import common
from common import ok

common.setup()
import jarvis as J

logged = []
J.log = lambda m: logged.append(m)
J.save_state = lambda: None
J.state.clear()
J.cfg["agent_linger_seconds"] = 6


class NoSpeaker:
    gen = 0


done, woke = [], []
s = J.Session("agent-live-test", "agent under test", J.claude_argv("Jarvis session test", "--permission-mode", "dontAsk", "--allowedTools", "Bash(sleep *)", "Bash(echo *)", model="haiku"),
              tempfile.mkdtemp(), NoSpeaker(), lambda s, said, err, stopped: done.append((said, err)), speaks=False, one_shot=True)
s.on_wake = lambda s: woke.append(time.time())
def until(cond, seconds):
    t0 = time.time()
    while not cond() and time.time() - t0 < seconds:
        time.sleep(0.2)
    return cond()

s.send("Use the Bash tool with run_in_background set to true to run exactly: sleep 25; echo done-sleeping. Then at once reply with the single word STARTED "
       "and end your turn; do not wait for it. Whenever you are later told that it finished, reply with the single word FINISHED. "
       "If I send you the word PING before then, reply with the single word PONG.")
ok("it answers while its background task is still running", until(lambda: done, 60) and "STARTED" in done[0][0] and not done[0][1])
pid = s.proc.pid
time.sleep(8)       # longer than the time a finished process is kept
ok("its process is kept, with its input open, because work is still running", s.proc.poll() is None and not s.closing and s.bg == 1)
s.send("PING")
ok("a message sent meanwhile is answered by the same process, which is not killed", until(lambda: len(done) >= 2, 40) and "PONG" in done[1][0] and s.proc.pid == pid and s.proc.poll() is None)
ok("when the task ends it goes on by itself and reports", until(lambda: len(done) >= 3, 60) and "FINISHED" in done[2][0] and woke)
ok("nothing was reported as a failure", not any(err for _, err in done) and not any("mid-task" in m or "had not exited" in m for m in logged))
ok("then, idle with nothing running, it is let go and exits", until(lambda: s.closing and s.proc.poll() is not None, 30))
n = len(done); s.send("Reply with the single word AGAIN.")
ok("a later message resumes the conversation in a new process", until(lambda: len(done) > n, 60) and "AGAIN" in done[-1][0] and s.proc.pid != pid and s.resumed)
s.shutdown()
