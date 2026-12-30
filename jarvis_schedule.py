"""Reminders and timed tasks for Jarvis.

One list in schedule.json, looked at once a second by the loop in jarvis.py. Times are compared with the
wall clock, so whatever came due while the Mac slept or the service was down is handled right after.

An entry's status:
  waiting   its time has not come (or it is waiting for a free agent)
  working   a timed task: its agent is on it
  say       there is something to tell the owner: a reminder's words, or a task's result
  told      said aloud; waiting to see whether anyone answers
  unheard   nobody answered (and notify_command was run, if there is one); Jarvis is told with the next message, then it is dropped
Finished entries are removed. A repeating entry stays "waiting" and puts out a one-time copy each time.
"""
import datetime as dt
import json
import os
import re
import subprocess
import threading
import time

RETRY_SECONDS = 600         # not answered: say it once more after this long
ANSWER_SECONDS = 45         # how long after it was said an answer still counts as "it was heard"
TRIES = 2                   # times it is said aloud before notify_command is run
LATE_SECONDS = 300          # later than this, the time it was due is said too
NIGHT = (22, 7)             # task results and overdue reminders wait for morning, unless Jarvis was talked to lately
AWAKE_SECONDS = 2700        # "lately"
MAX_RUNS = 2                # a task cut off by a restart is started once more, not forever
REPEATS = ("daily", "weekdays", "weekly")


def parse_when(when, now=None):
    """'2030-01-02 08:20' (local time) or '+20' (minutes from now) -> epoch seconds. Raises ValueError."""
    now = time.time() if now is None else now
    s = str(when).strip()
    m = re.fullmatch(r"\+\s*(\d+(?:\.\d+)?)\s*(?:m|min|minutes?)?", s)
    if m:
        return now + float(m.group(1)) * 60
    d = dt.datetime.fromisoformat(s)
    if not re.search(r"\d:\d\d", s):
        raise ValueError("no time of day")
    return d.timestamp()        # a time with no zone is this Mac's local time


def next_time(due, repeat, now):
    """The next occurrence after `now`, at the same time of day (daylight saving included)."""
    d = dt.datetime.fromtimestamp(due)
    while True:
        d += dt.timedelta(days=7 if repeat == "weekly" else 1)
        if d.timestamp() > now and not (repeat == "weekdays" and d.weekday() > 4):
            return d.timestamp()


def spoken_time(t, now=None):
    d, today = dt.datetime.fromtimestamp(t), dt.datetime.fromtimestamp(time.time() if now is None else now).date()
    days = (d.date() - today).days
    day = {0: "today", 1: "tomorrow", -1: "yesterday"}.get(days) or d.strftime("%A" if 0 < days < 7 else "%A, %B %-d")
    return f"{day} at {d.strftime('%-I:%M %p')}"


def pinger(command):
    """What sends a missed reminder to the owner's phone: notify_command from config.json, given the text on stdin.
    None when it is not set; missed reminders are then only told with the next message."""
    if not command:
        return None

    def ping(text):
        subprocess.run(command, shell=True, input=text, text=True, timeout=60, check=True, capture_output=True)
    return ping


class Schedule:
    def __init__(self, path, jarvis, log, owner="the owner", ping=None, private=()):
        self.path, self.j, self.log, self.owner, self.ping, self.private = path, jarvis, log, owner, ping, set(private)
        self.lock = threading.RLock()
        self.last_talk = 0.0        # when something was last said to Jarvis
        self.items, self.last_n = [], 0
        try:
            d = json.loads(path.read_text())
            self.items, self.last_n = d["items"], d["last"]
        except FileNotFoundError:
            pass
        except (ValueError, KeyError, TypeError) as e:
            log(f"schedule: could not read {path.name} ({e!r}); kept it as {path.name}.bad and started an empty list")
            path.replace(path.with_name(path.name + ".bad"))

    def save(self):
        tmp = self.path.with_name(self.path.name + ".tmp")
        with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
            json.dump({"last": self.last_n, "items": self.items}, f, indent=1)
        tmp.replace(self.path)      # never a half-written list

    # ---- what Jarvis asks for

    def add(self, kind, title, text, due, workspace="general", repeat="", depth="quick"):
        with self.lock:
            self.last_n += 1
            it = {"n": self.last_n, "kind": kind, "title": title, "text": text, "workspace": workspace, "due": due, "repeat": repeat or "",
                  "depth": depth, "status": "waiting", "created": time.time(), "tries": 0, "runs": 0, "next": 0, "agent": None, "say": None}
            self.items.append(it)
            self.save()
        self.log(f"schedule: added {self.line(it)}")
        return it

    def line(self, it):
        when = spoken_time(it["due"]) + (f", {it['repeat']}" if it["repeat"] else "")
        extra = {"waiting": "", "working": " [running now]", "say": " [came due, waiting to be read out]", "told": " [said, not answered yet]",
                 "unheard": " [said, never answered]"}[it["status"]]
        return f"{it['n']} \"{it['title']}\" ({it['kind']}{', ' + it['workspace'] if it['kind'] == 'task' else ''}): {when}{extra}"

    def listing(self):
        with self.lock:
            return "\n".join(self.line(i) for i in sorted(self.items, key=lambda i: i["due"])) or "Nothing is scheduled."

    def cancel(self, target):
        ref = str(target).lower().strip()
        with self.lock:
            if ref in ("all", "everything"):
                hits = list(self.items)
            else:
                num = re.fullmatch(r"(?:number |reminder |task |#)?(\d+)", ref)
                hits = [i for i in self.items if (i["n"] == int(num.group(1)) if num else ref and (ref in i["title"].lower() or i["title"].lower() in ref))]
                if len(hits) > 1:
                    return "NOT DONE: more than one matches. Ask which, then use its number:\n" + "\n".join(self.line(i) for i in hits)
            if not hits:
                return "FAILED: nothing scheduled matches that. Scheduled now:\n" + self.listing()
            for i in hits:
                self.items.remove(i)
                if i["status"] == "say":
                    self.j.drop_speech(self.key(i))
            self.save()
        self.log("schedule: cancelled " + ", ".join(f'{i["n"]} "{i["title"]}"' for i in hits))
        running = [i["title"] for i in hits if i["status"] == "working"]
        return "Cancelled: " + ", ".join(f'"{i["title"]}"' for i in hits) + "." + (
            f" Its agent is already working ({', '.join(running)}); use stop to halt that too." if running else "")

    # ---- once a second

    def tick(self):
        now = time.time()
        with self.lock:
            changed = False
            for it in list(self.items):
                changed |= bool(self._step(it, now))
            if changed:
                self.save()

    def _step(self, it, now):
        st = it["status"]
        if st == "waiting":
            if now < it["due"]:
                return False
            if it["repeat"]:
                self.items = [i for i in self.items if i.get("parent") != it["n"] or i["status"] == "working"]     # yesterday's, never heard
                self.last_n += 1
                self.items.append({**it, "n": self.last_n, "parent": it["n"], "repeat": ""})
                it["due"] = next_time(it["due"], it["repeat"], now)
                return True
            if it["kind"] == "reminder":
                it.update(status="say", say=it["text"])
                return True
            if not self.j.agent_free():
                return False
            it["runs"] += 1
            it.update(status="working", agent=self.j.start_timed(it, now))
            return True
        if st == "working":
            if self.j.agent_working(it["agent"]):
                return False
            if self.j.agent_cut_off(it["agent"]) and it["runs"] < MAX_RUNS:     # the service restarted under it
                self.log(f"schedule: task {it['n']} was cut off by a restart; starting it again")
                it["status"] = "waiting"
            elif self.j.agent_cut_off(it["agent"]):
                it.update(status="say", say=f"The timed task {it['title']} was cut off twice and did not finish.")
            else:               # it was stopped, or its session closed
                self.items.remove(it)
            return True
        if st == "say":
            if self.j.asleep:           # told to be quiet: the phone instead
                self.j.drop_speech(self.key(it))
                return self._to_phone(it)
            if now < it["next"] or self.j.away or self.j.is_queued(self.key(it)) or self._night(it, now):
                return False
            self.j.queue_speech(self.key(it), self._words(it, now))
            return False
        if st == "told" and now >= it["next"]:
            if it["tries"] >= TRIES:
                return self._to_phone(it)
            it["status"] = "say"
            return True
        return False

    def key(self, it):
        return it["agent"] if it["kind"] == "task" and it["agent"] else f"reminder-{it['n']}"

    def _night(self, it, now):
        h = dt.datetime.fromtimestamp(now).hour
        if not (h >= NIGHT[0] or h < NIGHT[1]) or now - self.last_talk < AWAKE_SECONDS:
            return False
        return it["kind"] == "task" or (it["tries"] == 0 and now - it["due"] > LATE_SECONDS)     # a reminder set for the night is said then

    def _words(self, it, now):
        said = it["say"].strip()
        if it["kind"] == "task":
            lead = f"{'Again, your' if it['tries'] else 'Your'} timed task, {it['title']}. "
        else:
            late = now - it["due"] > LATE_SECONDS and not it["tries"]
            lead = "Reminding you again. " if it["tries"] else f"A reminder that was due {spoken_time(it['due'], now)}. " if late else "Here's your reminder. "
        return lead + said + ("" if said.endswith("?") else (" " if said[-1:] in ".!" else ". ") + "Got it?")

    def _to_phone(self, it):
        it["status"] = "unheard"
        if not self.ping:
            return True
        if it["workspace"] in self.private:     # what this workspace says stays on this Mac
            text = "A reminder or timed result is waiting at your Mac. Ask the voice assistant for it."
        elif it["kind"] == "task":
            text = f"Your timed task \"{it['title']}\" has a result: {it['say'][:600]}"
        else:
            text = f"Reminder (due {spoken_time(it['due'])}): {it['say'][:600]}"

        def run():
            try:
                self.ping(text)
                self.log(f"schedule: no answer to {it['n']} \"{it['title']}\"; ran notify_command")
            except Exception as e:
                self.log(f"schedule: notify_command failed for {it['n']} \"{it['title']}\": {type(e).__name__}")    # never log the command: it may hold a key
        threading.Thread(target=run, daemon=True).start()
        return True

    # ---- what the rest of Jarvis reports

    def result(self, agent, text):
        """An agent finished. True if it was a timed task, whose result is then delivered from here."""
        with self.lock:
            for it in self.items:
                if it["status"] == "working" and it["agent"] == agent:
                    it.update(status="say", say=text or f"The timed task {it['title']} hit a problem and stopped.")
                    self.save()
                    return True
        return False

    def owns(self, agent):
        with self.lock:
            return any(i["agent"] == agent and i["status"] in ("working", "say") for i in self.items)

    def said(self, key):
        """The speech for `key` ended, in full or because it was cut off."""
        with self.lock:
            for it in self.items:
                if it["status"] == "say" and self.key(it) == key:
                    it["tries"] += 1
                    it.update(status="told", next=time.time() + (RETRY_SECONDS if it["tries"] < TRIES else ANSWER_SECONDS * 2))
                    it["told_at"] = time.time()
                    self.save()
                    what = f"the result of the timed task, agent \"{it['title']}\"" if it["kind"] == "task" else f"the reminder \"{it['title']}\""
                    self.j._note(f"Just read aloud to {self.owner}: {what}: {it['say']}")
                    return

    def owner_spoke(self):
        """Something was said to Jarvis. Whatever was read out moments ago has been heard."""
        self.last_talk = now = time.time()
        with self.lock:
            heard = [i for i in self.items if i["status"] == "told" and now - i["told_at"] < ANSWER_SECONDS]
            if heard:
                self.items = [i for i in self.items if i not in heard]
                self.save()
                self.log("schedule: answered " + ", ".join(f'{i["n"]} "{i["title"]}"' for i in heard))

    def unheard_notes(self):
        """For the next message to Jarvis: what was said to an empty room."""
        with self.lock:
            missed = [i for i in self.items if i["status"] == "unheard" or (i["status"] == "told" and time.time() - i["told_at"] >= ANSWER_SECONDS)]
            if missed:
                self.items = [i for i in self.items if i not in missed]
                self.save()
        return [f"Said aloud earlier and never answered, so it was probably missed. Say it briefly now, after dealing with this message: "
                f"{i['kind']} \"{i['title']}\", due {spoken_time(i['due'])}: {i['say'][:700]}" for i in missed]
