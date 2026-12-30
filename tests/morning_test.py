"""The morning summary and approvals, in a throwaway folder."""
import os, time
import common
from common import ok

common.setup()
os.environ.update(REVIEW_ROOT=str(common.TMP / "review"), REVIEW_LOG=str(common.TMP / "none.log"))
import jarvis_review as R

today = time.strftime("%Y-%m-%d")
F = lambda i, **k: {"id": i, "what": f"Problem {i}.", "where": "speed", "first_seen": today, "last_seen": today, "days": {today: 1}, "suggestions": ["Try it."], "examples": [], "status": "open", "changes": [], **k}
R.save(R.FINDINGS, {"a": F("a"), "b": F("b"), "c": F("c", status="verified", changes=[{"date": today, "what": "the window is longer"}], check={"days_after": 3})})
R.save(R.NEEDS, {"date": today, "items": [{"finding": "a", "what": "Add a profile."}, {"finding": "b", "what": "Learn supplier names."}]})
ok("says so when the review did not run", "has not finished" in R.morning())
R.save(R.NIGHTLY, {"date": today})
R.record({"status": "applied", "finding": "a", "what": "rule added: speak first", "why": "it was asked for"})
R.record({"status": "undone", "finding": "a", "what": "timer 19", "why": "it did not come back"})
m = R.morning()
ok("shows what improved, what was confirmed, and what was undone", all(x in m for x in ("Changed: rule added: speak first", "Confirmed by 3 days of use: the window is longer", "Tried and undone: timer 19")))
ok("lists approvals by number and says how to answer", "Number 1: Add a profile." in m and "Number 2: Learn supplier names." in m and "approve number 1" in m)
r = R.answer_approval(1, True)
ok("approving returns the whole task, for a workspace that exists", "Add a profile." in r and "start_agent with workspace general" in r and "review fixed a" in r and "without pushing" in r)
ok("declining drops it for good", R.answer_approval(2, False).startswith("Declined") and "supplier" not in R.approvals_text() and "approved, not finished" in R.approvals_text())
ok("a wrong number changes nothing", R.answer_approval(9, True).startswith("FAILED"))
led = R.load(R.FINDINGS, {}); led["a"]["status"] = "fix made, watching"; R.save(R.FINDINGS, led)
ok("done once the fix is recorded", R.approvals_text().startswith("Nothing") and "need your approval\n\n- Nothing." in R.morning())
led["a"]["status"] = "reopened"; R.save(R.FINDINGS, led)
ok("a problem that comes back is offered again under a new number", R.approvals_text().startswith("3. "))

# ---- measuring a day, from a log like the one jarvis.py writes
day = "2030-01-02"
R.LOG = common.TMP / "jarvis.log"
R.LOG.write_text("\n".join(f"[{day} {t}] {m}" for t, m in [
    ("09:00:00", "you -> jarvis: what is on for tomorrow"), ("09:00:01", "jarvis: first words after 0.6s"),
    ("09:00:01", 'jarvis -> new agent 4 "Tomorrow" (side-job, quick): look up tomorrow'), ("09:00:01", "agent 4 (side-job: Tomorrow): started pid=1 (new conversation)"),
    ("09:00:09", "agent 4 (side-job: Tomorrow): One delivery at ten."), ("09:00:20", "sound while speaking had no wake name: ignored (2.4s)"),
    ("09:00:30", "you -> jarvis: say that again (no name)"), ("09:00:31", "jarvis: first words after 0.5s"), ("09:00:31", "jarvis: One delivery at ten."),
    ("09:05:00", "you (typed, silent) -> jarvis: a test")]))
k, turns = R.measure(day)
ok("a day is measured: turns, time through an agent, repeats, dropped speech; typed tests are left out",
   k["turns"] == 2 and k["agent_median"] == 9 and k["repeats"] == 1 and k["dropped_while_speaking"] == 1 and turns[1]["dropped_before"] == 2.4)
