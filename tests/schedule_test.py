"""Reminders and timed tasks: due, said, answered, repeated, and what reaches the phone."""
import time
import common
from common import ok

common.setup()
import jarvis_schedule as S


class FakeJarvis:
    asleep, away = False, None
    def __init__(self): self.queued, self.notes, self.started = [], [], []
    def agent_free(self): return True
    def agent_working(self, key): return True
    def agent_cut_off(self, key): return False
    def is_queued(self, key): return any(k == key for k, _ in self.queued)
    def queue_speech(self, key, text): self.queued.append((key, text))
    def drop_speech(self, key): self.queued = [x for x in self.queued if x[0] != key]
    def start_timed(self, it, now): self.started.append(it["title"]); return "agent-9"
    def _note(self, text): self.notes.append(text)


S.NIGHT = (25, 0)       # no quiet hours, whatever the time is when this runs
n, sent = 0, []


def new(**k):
    global n
    n += 1
    j = FakeJarvis()
    return j, S.Schedule(common.TMP / f"schedule-{n}.json", j, lambda m: None, "Sam", **k)


now = time.time()
ok("+20 is twenty minutes from now", abs(S.parse_when("+20", now) - now - 1200) < 1)
for bad in ("2030-01-02", "soon"):
    try: S.parse_when(bad); worked = True
    except ValueError: worked = False
    ok(f"{bad!r} is not a time", not worked)

j, s = new()
it = s.add("reminder", "Bank", "Call the bank.", now - 5)
s.tick(); s.tick()
ok("a reminder that is due is said once", len(j.queued) == 1 and "Call the bank. Got it?" in j.queued[0][1])
key = j.queued[0][0]; j.queued.clear(); s.said(key); s.owner_spoke()
ok("answering it takes it off the list", s.items == [] and "read aloud to Sam" in j.notes[0])

j, s = new(ping=sent.append)
s.add("reminder", "Oven", "Check the oven.", now - 5); s.tick(); s.tick(); key = j.queued.pop()[0]; s.said(key)
s.items[0]["next"] = 0; s.tick(); s.tick(); j.queued.clear(); s.said(key); s.items[0]["next"] = 0; s.tick(); time.sleep(0.2)
ok("one nobody answers is said twice, then sent to the phone", len(sent) == 1 and "Check the oven." in sent[0] and s.items[0]["status"] == "unheard")
ok("and told with the next message", "Check the oven." in s.unheard_notes()[0] and s.items == [])

sent.clear(); j, s = new(ping=sent.append, private={"side-job"}); j.asleep = True
s.add("reminder", "Secret", "The secret recipe.", now - 5, workspace="side-job"); s.tick(); s.tick(); time.sleep(0.2)
ok("a private workspace's words never leave the Mac", len(sent) == 1 and "recipe" not in sent[0])
j, s = new(); j.asleep = True
s.add("reminder", "Bins", "Bins out.", now - 5); s.tick(); s.tick()
ok("with no notify_command, it waits for the next message", s.items[0]["status"] == "unheard" and "Bins out." in s.unheard_notes()[0])

j, s = new()
s.add("task", "Invoices", "Check the invoices.", now - 5, repeat="daily"); s.tick(); s.tick()
ok("a repeating task runs now and stays set for its next day", j.started == ["Invoices"] and any(i["repeat"] == "daily" and i["due"] > now for i in s.items))
s.result("agent-9", "Two are open."); s.tick()
ok("its result is read out", any("Two are open." in t for _, t in j.queued))
ok("the list survives a restart", len(S.Schedule(s.path, FakeJarvis(), lambda m: None).items) == 2)
ping = S.pinger(f"cat > '{common.TMP}/pinged'"); ping("hello; rm -rf x")
ok("notify_command gets the text on stdin, never as part of the command", (common.TMP / "pinged").read_text() == "hello; rm -rf x" and S.pinger(None) is None)
