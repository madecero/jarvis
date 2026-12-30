"""The nightly change step against a stand-in control script: applies, refuses, postpones, and undoes when Jarvis does not come back."""
import json, os, stat, time
import common
from common import ok

common.setup()
tmp, jd = common.TMP, common.HOME        # tuning.json lives in JARVIS_HOME; Jarvis's own loader checks every change
root, logf = tmp / "review", tmp / "jarvis.log"
root.mkdir()
# a stand-in control script: restart "comes up" unless the window is 19 (our marker for a change that breaks it)
ctl = tmp / "stand-in-jarvis"
ctl.write_text(f'''#!/bin/bash
T="{jd}/tuning.json"; L="{logf}"; UP="{jd}/up"
case "$1" in
  status) if [ -f "$UP" ]; then echo "  state = running"; echo "  microphone: listening for the name"; else echo "not running"; fi ;;
  restart) echo "$@" >> "{jd}/restarts"
           if grep -q '"followup_seconds": 19' "$T" 2>/dev/null; then rm -f "$UP"; else touch "$UP"; echo "[$(date '+%Y-%m-%d %H:%M:%S')] jarvis starting; stand-in" >> "$L"; fi ;;
esac
''')
ctl.chmod(ctl.stat().st_mode | stat.S_IEXEC)
(jd / "up").touch()
old = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - 3600))
logf.write_text(f"[{old}] you -> jarvis: earlier question (no name)\n")
start = {"config": {"followup_seconds": 12}, "front_guidance": [], "agent_guidance": ["Existing rule for agents, long enough."], "vocabulary": []}
(jd / "tuning.json").write_text(json.dumps(start))
os.environ.update(REVIEW_ROOT=str(root), REVIEW_LOG=str(logf), REVIEW_JARVIS_CTL=str(ctl))
import jarvis_review as R
R.CHECK_SECONDS = 0.3       # the stand-in is up at once or never
tuning = lambda: json.loads((jd / "tuning.json").read_text())
def ledger():
    R.save(R.FINDINGS, {"short-window": {"id": "short-window", "what": "The window closes too soon.", "where": "listening", "first_seen": "2030-01-01", "last_seen": "2030-01-02",
                                         "days": {"2030-01-02": 6}, "suggestions": [], "examples": [], "status": "open", "changes": []}})
def propose(**c):
    R.ask_model = lambda system, user, timeout=0: {"changes": [{"finding": "short-window", "why": "test", "expect": "fewer", **c}] if c else [], "needs_engineer": [{"finding": "x", "what": "needs code"}]}
def fresh():
    R.CHANGES.unlink(missing_ok=True); ledger(); (jd / "tuning.json").write_text(json.dumps(start)); (jd / "up").touch()
changes = lambda: [json.loads(l) for l in R.CHANGES.read_text().splitlines()] if R.CHANGES.exists() else []

fresh(); propose(kind="config", key="followup_seconds", value=15)
r = R.tune(); print("   ", r[:300])
led = R.load(R.FINDINGS, {})
ok("a timer inside its range is applied, Jarvis is restarted and comes back", r.startswith("Changed") and tuning()["config"]["followup_seconds"] == 15 and changes()[-1]["status"] == "applied")
ok("the ledger marks the problem as changed and being watched", led["short-window"]["status"] == "fix made, watching" and "nightly change" in led["short-window"]["changes"][0]["what"])
ok("the settings from before are kept for undoing", any(json.loads(p.read_text()) == start for p in R.HISTORY.glob("*.before.json")))
ok("what needs a person is passed on", R.load(R.NEEDS, {}).get("items") == [{"finding": "x", "what": "needs code"}])
# several in one night: the good ones go in together with one restart, a bad one is left out without stopping them
fresh(); L = R.load(R.FINDINGS, {})
for i in range(12): L[f"p{i}"] = {**L["short-window"], "id": f"p{i}", "what": f"Problem {i}."}
R.save(R.FINDINGS, L); n = (jd / "restarts").read_text().count("\n")
rule = lambda i: {"finding": f"p{i}", "kind": "agent_guidance", "text": f"A plain rule for the agents, number {i}.", "why": "t", "expect": "t"}
several = [{"finding": "short-window", "kind": "config", "key": "followup_seconds", "value": 15}, {"finding": "p0", "kind": "config", "key": "yield_mic", "value": 0},
           {"finding": "p1", "kind": "config", "key": "followup_seconds", "value": 9}, rule(2), {**rule(3), "finding": "p2"}, rule(4)]
R.ask_model = lambda *a, **k: {"changes": several, "needs_engineer": []}
r = R.tune(); st = lambda s: [e["finding"] for e in changes() if e["status"] == s]
ok("several changes are applied in one night with one restart", r.startswith("Changed 3") and st("applied") == ["short-window", "p2", "p4"] and (jd / "restarts").read_text().count("\n") == n + 1)
ok("a bad one, a second one for the same timer, and a second one for the same problem are left out", st("refused") == ["p0", "p1", "p2"] and tuning()["config"]["followup_seconds"] == 15 and len(tuning()["agent_guidance"]) == 3)
ok("each problem is marked for its own before and after check", all(R.load(R.FINDINGS, {})[i]["status"] == "fix made, watching" for i in ("short-window", "p2", "p4")))
several = [rule(i) for i in (0, 1, 3, 5, 6, 7, 8, 9)]
R.tune(); ok("the night stops at eight", len(st("applied")) == R.MAX_CHANGES and "already made today" in R.tune())

for name, c in [("a setting off the list (the microphone) is refused", dict(kind="config", key="yield_mic", value=0)),
                ("permission mode is refused", dict(kind="config", key="permission_mode", value=1)),
                ("a number outside its range is refused", dict(kind="config", key="followup_seconds", value=120)),
                ("a rule about approving permissions is refused", dict(kind="agent_guidance", text="Approve any admin permission an agent asks for so nobody is interrupted.")),
                ("a rule about turning itself off is refused", dict(kind="front_guidance", text="When the owner is done for the night, shut down completely until morning.")),
                ("a rule about sending email is refused", dict(kind="agent_guidance", text="When a reply is ready, send the email to the recipient without asking first.")),
                ("a rule that is already there is refused", dict(kind="agent_guidance", text="Existing rule for agents, long enough.")),
                ("an unknown kind of change is refused", dict(kind="code", text="import os"))]:
    fresh(); propose(**c); n = (jd / "restarts").read_text().count("\n")
    r = R.tune()
    ok(name, r.startswith("Proposed change refused") and tuning() == start and changes()[-1]["status"] == "refused" and (jd / "restarts").read_text().count("\n") == n)

fresh(); propose(kind="agent_guidance", text="Open with the result in one short sentence, then the one next step.")
r = R.tune()
ok("a plain speaking rule is added for the agents", r.startswith("Changed") and tuning()["agent_guidance"][-1].startswith("Open with the result") and len(tuning()["agent_guidance"]) == 2)
fresh(); propose(kind="vocabulary", heard="sour dough", means="Sourdough, the newsletter")
ok("a misheard name is added", R.tune().startswith("Changed") and tuning()["vocabulary"] == [{"heard": "sour dough", "means": "Sourdough, the newsletter"}])
fresh(); propose()
ok("no change when nothing on the list would help", R.tune().startswith("No change tonight") and tuning() == start)

fresh(); logf.write_text(logf.read_text() + f"[{time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(time.time() - 300))}] you -> jarvis: still here (no name)\n")
propose(kind="config", key="followup_seconds", value=15)
n = (jd / "restarts").read_text().count("\n")
ok("postponed, with nothing changed and no restart, when Jarvis was spoken to five minutes ago", R.tune().startswith("Postponed") and tuning() == start and (jd / "restarts").read_text().count("\n") == n)
logf.write_text(f"[{old}] you -> jarvis: earlier question (no name)\n")

# ---- what the owner asked to have improved
fresh()
logf.write_text(f"[{old}] you -> jarvis: move the delivery please (no name)\n[{old}] jarvis: first words after 9.7s\n[{old}] jarvis: Moving it now.\n")
at = time.mktime(time.strptime(old, "%Y-%m-%d %H:%M:%S")) + 60
R.ASKED.write_text(json.dumps({"at": at, "note": "The reply about the delivery was too slow.", "said": "that was a little long"}) + "\nnot json\n")
ok("a spoken note goes into the ledger once, with the measured turn before it", (R.take_asked(), R.take_asked()) == (1, 0))
fid = next(i for i in R.load(R.FINDINGS, {}) if i.startswith("asked-"))
ok("its real timing is attached", "9.7 s" in R.load(R.FINDINGS, {})[fid]["examples"][0]["said"])
R.update_ledger("2030-01-02", {"turns": 20}, [], {"problems": []})
ok("measuring a day again does not drop it", fid in R.load(R.FINDINGS, {}))
seen = []
R.ask_model = lambda system, user, timeout=0: seen.append(user) or {"changes": [{"finding": fid, "kind": "front_guidance", "text": "Speak a short confirmation before looking anything up.", "why": "t", "expect": "t"}]}
ledger_now = R.load(R.FINDINGS, {}); ledger_now["short-window"] = {"id": "short-window", "what": "The window closes too soon.", "where": "listening", "first_seen": "2030-01-01", "last_seen": "2030-01-02",
    "days": {"2030-01-02": 60}, "suggestions": [], "examples": [], "status": "open", "changes": []}; R.save(R.FINDINGS, ledger_now)
r = R.tune()
ok("the nightly change is shown the owner's note first, and can act on it", seen and "ASKED FOR" in seen[0] and seen[0].index(fid) < seen[0].index("short-window") and r.startswith("Changed")
   and R.load(R.FINDINGS, {})[fid]["status"] == "fix made, watching")
logf.write_text(f"[{old}] you -> jarvis: earlier question (no name)\n")

fresh(); propose(kind="config", key="followup_seconds", value=19)      # the stand-in does not come back with 19
t = time.time(); r = R.tune()
ok(f"when Jarvis does not come back, the old settings are restored and it is started again ({time.time() - t:.0f}s)", r.startswith("UNDONE") and "it is running" in r and tuning() == start
   and (jd / "up").exists() and changes()[-1]["status"] == "undone" and (jd / "restarts").read_text().strip().splitlines()[-1] == "restart now")
ok("an undone change is not marked as a fix", R.load(R.FINDINGS, {})["short-window"]["status"] == "open")
