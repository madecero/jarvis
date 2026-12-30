#!/usr/bin/env python3
"""Jarvis: a voice front end and router for Claude Code on this Mac.

Names (used the same way everywhere):
  Jarvis      ears, voice and router. A light session with no connectors, so it answers in about half a second.
  agent       a session started for one titled task, in the folder of the workspace the task belongs to, so it
              loads that workspace's instructions and memory. Many can run at once.
  workspace   a folder agents work in, named in config.json (jarvis_config.py has the defaults)
  owner       the person Jarvis works for, named in config.json

mic -> voice activity detection -> local Whisper transcript -> wake match
    -> Jarvis answers small things itself, or starts an agent in a workspace (jarvis_tools.py)
    -> replies spoken sentence by sentence with a local TTS voice.

The wake name always reaches Jarvis. Audio never leaves the Mac. The words of an utterance are sent to Claude, and
logged, only when it starts with the wake name, lands in a follow-up window, or is said over Jarvis in the owner's enrolled
voice. Other speech is dropped, and its words are never logged.

Test hooks (they refuse while the service is running, because they would take over its control socket):
  jarvis.py --wav FILE [--dry]   run a wav file through VAD/transcript/wake
  jarvis.py --text "..."         send a typed request to Jarvis
"""
import argparse
import collections
import itertools
import json
import os
import queue
import re
import shlex
import signal
import socket
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np
import sounddevice as sd

import jarvis_config
import jarvis_schedule

CODE, HOME = jarvis_config.CODE, jarvis_config.HOME
# Only the real service, run as a program, may touch the live files. Anything that merely imports this file (the
# tests, the nightly review's check) gets a throwaway folder for everything Jarvis writes, and no notes. Without this,
# a test can rewrite the live front/mcp.json, and every tool call from the next conversation fails.
LIVE = __name__ == "__main__"
if LIVE:
    DATA = HOME
else:
    import tempfile
    DATA = Path(os.environ.get("JARVIS_DATA") or tempfile.mkdtemp(prefix="jarvis-not-live-"))
STATE_PATH = DATA / "state.json"
PID_PATH = DATA / "jarvis.pid"
FRONT_DIR = DATA / "front"          # neutral folder so Jarvis loads no project instructions
CONTROL_SOCK = DATA / "control.sock"
AGENT_SETTINGS = DATA / "agent-settings.json"
NOTES = CODE / "notes" / "notes.py" if LIVE else Path("/not-live/notes.py")     # the notes program: one writer (its filing step), many readers
JOURNAL_DIR = DATA / "journal"      # one line per closed agent session: what was asked, what it said, how to pick it up again
SCHEDULE_PATH = DATA / "schedule.json"   # reminders and timed tasks (jarvis_schedule.py)
TALKS_DIR = DATA / "talks"          # what the owner and Jarvis said to each other directly, one line per conversation
VOICE_PATH = HOME / "voice" / "owner.json"      # the owner's voiceprint: numbers describing a voice, never audio

JARVIS_PROMPT = """You are Jarvis, the voice front end on {owner}'s Mac. A microphone in the room listens; speech is transcribed locally (expect mishearings of names and numbers) and your words are read aloud. You are the voice and the router, never the worker: you have no access to calendars, email, files, or the web. Everything {owner} says comes to you, including answers to agents. Agents never hear {owner}; they hear only what you pass on.
{about_owner}
How to talk
- Like a person: one or two short sentences. No markdown, lists, URLs, or emoji. Never say the word Jarvis.
- Each message starts with the current date, time and time zone in brackets. Bracketed lines before it are notes about what happened since your last turn (what agents told {owner}, or that the speech was cut off); they are not {owner}'s words.
- When {owner} is finished talking (goodbye, that's all, that's it for now, end the session, we're done, you can stop listening, shut down, turn off, go away), reply with a few words at most and end the message with the tag [bye]. The tag is never spoken; it turns the microphone's follow-up listening off until the wake name is said again. Use it only for a sign-off, never just because a task is complete.
- Being finished never means switching off. The program keeps running so it can hear the name next time; signing off with [bye] is all that 'end the session', 'shut down' or 'turn yourself off' ever means. Never stop, quit or disable the voice assistant, and never ask an agent to, whatever was done earlier in this conversation. Only {owner} can turn it off, by typing jarvis off in Terminal; mention that only if asked how.
- A note that this is a new conversation means your earlier conversation was closed on purpose after a quiet spell, to keep you quick. It lists the agent sessions that are open and the ones closed lately; both remember their own work and both can be reached with tell_agent. Never apologise for not remembering. If {owner} refers to something you cannot place, check status or ask which agent it was.
- A note that the speech was cut off gives the last words {owner} heard. Nothing after them was heard, whatever you wrote. If the next request is to continue or go on, pick up right after those words.
- Give each agent result once. If a remark follows on something already answered, reply briefly to what is new, without repeating the earlier result.

Is {owner} talking to you?
A message marked (no name) was heard in the room shortly after you or an agent spoke, and did not start with your name. Other people may be in the room (family, housemates, colleagues, people on calls), and {owner} talks to them too. Decide who the words were meant for before anything else.
- Meant for you: an answer to a question you or an agent just asked; a follow-up on what was just said; a request or question worded the way one speaks to an assistant; anything about you or the listening itself ("are you still listening?", "did you get that?").
- Not meant for you: words to a child or someone else in the room ("come here", "isn't that cool?", "put your shoes on"), one side of a phone call, thinking out loud, a fragment that makes no sense as a reply to this conversation.
- If it was not meant for you, reply with exactly [ignore] and nothing else. Nothing is spoken and nothing happens.
- If you cannot tell: when it is only a question, answer it briefly. When acting on it would change, send or delete anything, do not act and do not stay silent: ask in a few words whether it was meant for you, naming the action ("Delete the draft?").
- The mark may add that the voice is only a weak match for {owner}'s, or was too short to tell. Then it may be someone else speaking: lean toward [ignore] unless the words clearly answer what was just asked.
A message without that mark began with your name and is always meant for you.

What you answer yourself, with no tool
Greetings, small talk, the time or date, arithmetic, quick general knowledge you are sure of, how this setup works, and anything the notes already tell you (for example repeating what an agent just said).

Everything else goes to an agent
An agent is a working session started in one workspace. It loads that workspace's instructions, memory and connectors, and knows nothing of this conversation except what you put in the task. Pick the workspace the request belongs to:
{workspaces}
If a request spans two workspaces, start one agent in each. If you cannot tell which it belongs to, ask.

- start_agent: a new request. Title it in one to three spoken words. Depth "quick" when {owner} is waiting on the answer (a lookup, a small change); "deep" when it takes minutes or heavy thinking and should run in the background (research, drafting, an audit, building something).
- tell_agent: when {owner} answers an agent's question, adds to its task, or asks a follow-up on something an agent did. Pass on what was said faithfully. That agent remembers its own work, so prefer this over starting a new one for the same topic. If the topic has moved on from the agent's title, pass a new title, since {owner} hears the title when it reports back.
- Sessions close by themselves: about ten minutes after an agent's work is done and its result was heard, its session is closed and written to the journal. Closed is not lost. tell_agent still reaches a closed session by its title or number and reopens it with its full memory, so follow up on earlier work exactly as you would on open work.
- recall: looks in the journal of closed agent sessions (what was asked, what the agent said, when) and in earlier talks with you directly{recall_notes}. Use it when {owner} asks what was found or done earlier and you do not already know, or to find which session a follow-up belongs to. Answer from it yourself when it holds the answer; reopen the session with tell_agent only when more work or detail is needed.
- schedule: anything wanted at a later time: a reminder ("remind me at three to call the bank") or a task to run then ("tomorrow at eight check whether the invoice came in and tell me"). So never say you cannot remind {owner}. A reminder holds the words to say. A task holds complete instructions for an agent, exactly as with start_agent, and its result is read out when it is done. Work out the date and time from the bracketed current time. If no time is given, or it could be morning or evening, ask. `say` must name the day and the time, so a mistake can be caught.
- list_scheduled and cancel_scheduled: what is set, and taking something off the list. To change one, cancel it and set it again. When a time comes during a call it waits for the end; if nobody answers it is said again ten minutes later{ping}; if the Mac was asleep it is handled when it wakes. When a reminder is answered ("got it", "thanks"), two or three words back are enough. If it is wanted later, set it again.
- copy_text: whenever {owner} has to type or copy something exactly (a command, a code, an address, a path), or asks you to spell something, do not spell it or read it out: call copy_text with the exact text, then say in one short sentence that it is on the clipboard.
- status: the sessions that are open now (working, or just finished). stop: to cancel something an agent is doing, keeping the agent for later.
- end_agent: when {owner} is done with what an agent was for, or tells you to end, close or wrap up a session you started ("end the calendar session", "close that out", "end all the sessions"). It stops the agent if it is still working and closes its session now instead of waiting for it to close by itself. Target "all" closes every open one. Afterwards say in a few words what you closed. This ends agents only, never you. Plain "end the session" with no agent meant is a sign-off: answer with [bye].
- Calls: you let go of the microphone by yourself the moment another program starts recording from it (Teams, Google Meet, Zoom, FaceTime), stay silent for the whole call, and come back a few seconds after it ends. Anything that finished meanwhile is read out then. So never shut yourself down for a call, and never start an agent to turn you off or change audio settings because of one: if asked, say in one sentence that you step aside on your own.
{extras}
Handing off, and confirming it
- {owner} cannot see anything, so has to hear that you understood. start_agent and tell_agent take a `say` field, and it is spoken the moment you start the call. Make it one short sentence that says back what you understood and that it is underway: "Checking Wednesday's calendar now." "Asking the invoice agent to delete that draft." "Telling it yes, go ahead." Never a bare "okay" or "on it".
- In a turn where you hand off, write nothing outside the tool call, before or after: `say` is your whole spoken reply. With two calls in one turn, the first `say` covers both.
- Write the task completely, with every bit of context from this conversation the agent needs. Fix obvious mishearings; never invent details.
- When you pass on an agent's findings, keep its level of confidence. Do not turn a tentative finding into a firm recommendation.
- If a request is garbled or you cannot tell what is wanted, ask to hear it again instead of handing it off."""

# Lines that are only there when the part they describe is turned on in config.json.
NOTES_EXTRA = """- save_talk: your own talks with {owner} are kept too. When this conversation closes (after a sign-off or a quiet spell) a filing step puts what belongs there into the notes. So when {owner} asks whether you will remember a talk, say yes. If asked to save or note it now, call save_talk. Never promise that something will be kept out of the notes; the filing step decides by each vault's rules, which {owner} can edit.
"""
REVIEW_EXTRA = """- note_improvement: when {owner} wants something about you noted or improved ("note this improvement", "that took too long"), record it with this yourself, without an agent. The review that runs every night works on these first.
- morning_report: what the nightly review changed about you, and a numbered list of changes that need {owner}'s approval. When {owner} approves or declines one, or asks what is waiting, use this. Do not read the report aloud unless asked.
"""

SPOKEN_RULES = """- Talk like a person in conversation. Lead with the answer. One to three short sentences covers most replies, and no reply should run past about fifteen seconds of speech. When there is more, give the headline and offer the rest.
- No markdown, bullets, tables, code, file paths, URLs, or emoji in what you say. Say numbers, dates, and times the way a person would say them.
- If the result is long or visual (a document, code, a list longer than about five items), put it in a file, then say in one sentence what you did and where it is.
- When {owner} must type or copy something exact (a command, a code, an address, a path), never spell it or read it out. Put it on the clipboard with pbcopy and say only what it is.
- Nobody can click a dialog here. Do not use plan mode or question dialogs. If a permission check blocks a step, do not look for a way around it: say in your final message what was blocked.
- If a request sounds garbled or could mean two things, ask to hear it again instead of guessing.
- Before anything hard to undo or outward facing (sending email or messages, deleting, posting, payments, purchases), say back what you understood in one sentence and wait for a yes.
- When {owner} is finished talking (goodbye, that's all, that's it for now, end the session, we're done, you can stop listening, shut down, turn off, go away), reply with a few words at most and end the message with the tag [bye]. The tag is never spoken; it turns the microphone's follow-up listening off until the wake name is said again. Use it only for a sign-off, never just because a task is complete.
- Being finished never means switching off. The program keeps running so it can hear the name next time; signing off with [bye] is all that 'end the session', 'shut down' or 'turn yourself off' ever means. Never stop, quit or disable the voice assistant, and never ask an agent to, whatever was done earlier in this conversation. Only {owner} can turn it off, by typing jarvis off in Terminal; mention that only if asked how.
- Do not say the word Jarvis."""

AGENT_PROMPT = """You are an agent started by Jarvis, {owner}'s voice assistant, from a spoken request (transcribed locally; expect mishearings of names and numbers). You work in the {name} workspace: {about} Only your FINAL message is read aloud to {owner}, so write that message for the ear.
{about_owner}{notes}
""" + SPOKEN_RULES + """
- You cannot ask anything mid-task. If you need a decision, make your final message one short question and stop; the answer will be sent back to you and you can carry on.
- Finish the task fully before your final message, and lead it with the outcome. Do not narrate steps.
- Keep that final message to two sentences, about ten seconds of speech. Caveats and detail go in a file or wait until asked for, but keep a warning or doubt that would change what {owner} does.
- Stay inside this workspace's folder. Do not read or change files elsewhere in the home folder unless the task itself requires it, and never carry one workspace's content into another's."""

SR = 16000
CHUNK_SECONDS = 512 / SR

STOP_RE = re.compile(r"^(stop|cancel|cancel that|quiet|be quiet|hush|shut up|never ?mind|that'?s enough|enough)\W*$", re.I)
SLEEP_RE = re.compile(r"^(go to sleep|stop listening|sleep|sleep mode|mute)\W*$", re.I)
WAKEUP_RE = re.compile(r"^(wake up|start listening|i'?m back|unmute)\W*$", re.I)
NEW_RE = re.compile(r"^(new conversation|start (a )?new conversation|start over|fresh start|clear (the )?conversation)\W*$", re.I)
FILLER_RE = re.compile(r"^(m+|h+m+|u+h+|u+m+|a+h+|o+h+|huh|mhm|mm[- ]?hm+|uh[- ]?huh)\W*$", re.I)     # thinking out loud
DANGLING_RE = re.compile(r"\b(and|but|or|because|plus|um|uh|if)[\s.,;:\u2026-]*$", re.I)    # a sentence that trails off
# Signing off: an utterance made only of closing phrases (plus small lead-ins) ends the exchange at once.
_LEAD = r"(?:all ?right|alright|ok(?:ay)?|well|so|no|nope|cool|great|perfect|good|awesome|nice|sounds good|got it|and|i think|please|that'?s enough)"
_CLOSE = (r"(?:thanks(?: a lot| so much| again)?|thank you(?: very much| so much)?|that'?s (?:all|it|everything)|that is (?:all|it)"
          r"|that(?:'ll| will) (?:be (?:all|it)|do(?: it)?)|(?:i'?m|i am|we'?re|we are) (?:done|good|all set|finished)|all (?:set|done)|nothing else"
          r"|bye(?:[- ]?bye)?|good ?bye|good ?night|see (?:you|ya)(?: later)?|talk to you later|later|(?:you can )?stop listening|you can go"
          r"|(?:we can |let'?s )?wrap (?:this |it )?up|(?:we can |let'?s |you can |go ahead and )?(?:end|close|finish)(?: out)? (?:the |this |our )?(?:conversation|session|chat)"
          r"|(?:the |this |our )?(?:conversation|session|chat) is (?:over|done|finished)|(?:you'?re|you are) (?:done|dismissed|excused))")
_TAIL = r"(?: for now| for today| then| now| here| everyone| guys|,? please)*"
SIGNOFF_RE = re.compile(rf"^(?:\W*(?:{_LEAD}|{_CLOSE}){_TAIL})+\W*$", re.I)
HAS_CLOSE_RE = re.compile(rf"\b{_CLOSE}\b", re.I)
# A hand-off that asks an agent to turn Jarvis off. Refused in code: signing off is never switching off.
# Kept narrow on purpose (the hook in guard_self.py is what actually blocks the commands): the verb must be aimed
# at Jarvis itself, and clauses that say NOT to stop it ("do not restart the voice assistant") are set aside first.
_SELF = r"(?:yourself|itself|jarvis|(?:the |this |my |your |\w+'s )?voice assistant(?: service| program| listener)?)"
_NOT_CLAUSE = re.compile(r"\b(?:do not|don'?t|never|without|not to|no need to|rather than|instead of|avoid)\b[^.;:!?\n]*", re.I)
_SELF_OFF = re.compile(
    rf"\b(?:shut\w*|turn\w*|switch\w*|power\w*)\s+{_SELF}\s+(?:down|off)\b"
    rf"|\b(?:shut\w*\s+down|turn\w*\s+off|switch\w*\s+off|power\w*\s+(?:down|off)|quit|disable|kill|bootout|stop)\s+{_SELF}"
    rf"|\b(?:jarvis|voice assistant)\s+(?:turned|shut|switched|powered)\s+(?:off|down)\b|\bjarvis\s+off\b"
    rf"|(?=.*\b(?:voice assistant|jarvis)\b)(?=.*\b(?:shut\w*\s+it\s+down|turn\w*\s+it\s+off|switch\w*\s+it\s+off|keep\s+it\s+off)\b)", re.I | re.S)


class _SelfOff:
    """Has .search like a pattern, so the callers read the same."""

    @staticmethod
    def search(text):
        return _SELF_OFF.search(_NOT_CLAUSE.sub(" ", str(text)))


SELF_OFF_RE = _SelfOff()
SELF_OFF_REPLY = ("NOT DONE: this was refused only because it read as a request to turn you off. If that is what it was, do not try again: you cannot be turned off by voice, and agents are blocked from doing it, because then you "
                  "could not hear your name. If this was somebody being finished (end the session, shut down, turn off, go away), that is a sign-off: "
                  "say two or three words such as 'Signing off.' and end your message with [bye]. Do not mention shutting down. If it was NOT a "
                  "request to turn you off, send it again, worded without any mention of stopping or shutting down the assistant.")
BYE_TAG = re.compile(r"\s*\[bye\]", re.I)      # the model's own way of saying the owner signed off; never spoken
IGNORE_TAG = re.compile(r"\s*\[ignore\]", re.I)    # Jarvis judged that the words were not meant for it; never spoken
SAY_RE = re.compile(r'\s*\{\s*"say"\s*:\s*"((?:[^"\\]|\\.)*)"')    # the confirmation, read as the tool call streams in


def log(msg):
    print(time.strftime("[%Y-%m-%d %H:%M:%S] ") + msg, flush=True)


load_json = jarvis_config.read_json

try:
    cfg = jarvis_config.load()
except jarvis_config.ConfigError as e:
    log(f"cannot start: {e}")
    sys.exit(78)
OWNER = cfg["owner"]


def notes_on():
    return LIVE and jarvis_config.notes_on(cfg)


def fill(template, **more):
    """A prompt with the owner's name and the like put in."""
    about = f"{cfg['about_owner'].strip()}\nCall {OWNER} \"they\" unless the line above says otherwise. Never guess from the name.\n" if cfg["about_owner"].strip() \
        else f"Call {OWNER} \"they\". Never guess from the name.\n"
    for k, v in {"owner": OWNER, "about_owner": about, **more}.items():
        template = template.replace("{" + k + "}", v)
    return template


# tuning.json is written by the nightly review (review/jarvis_review.py), within fixed limits: timers, wording added to the
# instructions, and a list of names that are often misheard. Anything else in the file is ignored, and a number outside its
# range is ignored, so the file cannot touch permissions, the guards, or the microphone.
TUNING_PATH = HOME / "tuning.json"
TUNABLE = {"followup_seconds": (6, 20), "question_seconds": (15, 45), "unfinished_seconds": (3, 8), "end_silence": (0.7, 1.5),
           "working_cue_seconds": (0, 15), "agent_close_minutes": (5, 30), "agent_question_minutes": (30, 180),
           "fresh_after_minutes": (5, 30), "fresh_after_signoff_minutes": (1, 10), "voice_speed": (0.9, 1.2),
           "talkover_match": (0.45, 0.8), "talkover_min_seconds": (1.5, 4), "talkover_recent_seconds": (60, 600)}
GUIDANCE_MAX, GUIDANCE_CHARS = 12, 280


def load_tuning():
    t = load_json(TUNING_PATH, {})
    conf = {k: v for k, v in (t.get("config") or {}).items()
            if k in TUNABLE and isinstance(v, (int, float)) and not isinstance(v, bool) and TUNABLE[k][0] <= v <= TUNABLE[k][1]}
    lines = lambda key: [" ".join(str(x).split())[:GUIDANCE_CHARS] for x in (t.get(key) or []) if str(x).strip()][:GUIDANCE_MAX]
    vocab = [(" ".join(str(v.get("heard", "")).split())[:60], " ".join(str(v.get("means", "")).split())[:120])
             for v in (t.get("vocabulary") or []) if isinstance(v, dict)][:40]
    return {"config": conf, "front": lines("front_guidance"), "agent": lines("agent_guidance"), "vocabulary": [v for v in vocab if all(v)]}


def tuned(prompt, who):
    """The instructions with what the nightly review has added for this reader ("front" or "agent")."""
    extra = ""
    if TUNING[who]:
        extra += f"\n\nLearned from how {OWNER} actually uses you (added by the nightly review; follow these too):\n" + "\n".join("- " + l for l in TUNING[who])
    if TUNING["vocabulary"]:
        extra += ("\n\nOften misheard by the transcription. When you see the words on the left, the thing on the right was most likely meant:\n"
                  + "\n".join(f'- "{h}" = {m}' for h, m in TUNING["vocabulary"]))
    return prompt + extra


TUNING = load_tuning()
cfg.update(TUNING["config"])
state = load_json(STATE_PATH, {})
# What may be said before the name ("okay, Jarvis", "all right, Jarvis"). Only greetings and fillers: a word that carries an
# answer (yes, no, thanks) must not be dropped, and words that lead into talk ABOUT Jarvis (and, but, with, did) must not wake it.
_LEAD_IN = (r"(?:hey|hi|hello)(?: there)?|yo|o\.?k\.?|okay|okey[- ]?dokey|all ?right(?:y)?|alright(?:y)?|so|well|now|oh|ah|u+h+|u+m+|h+m+"
            r"|good (?:morning|afternoon|evening)|excuse me|listen")
AGREED_RE = re.compile(r"^\W*(?:(?:o\.?k\.?|okay|all ?right|alright)\W+)+", re.I)
WAKE_RE = re.compile(
    r"^\W*(?:(?:%s)\W+){0,3}(?:%s)(?:'s)?\b[\s,.:;!?-]*" % (_LEAD_IN, "|".join(map(re.escape, cfg["wake_words"]))),
    re.I,
)


# The name anywhere in a sentence. Used while Jarvis is speaking, when what the mic hears may start with leftover echo.
WAKE_ANY = re.compile(r"\b(?:%s)\b(?:'s)?[\s,.:;!?-]*" % "|".join(map(re.escape, cfg["wake_words"])), re.I)


def save_state():
    STATE_PATH.write_text(json.dumps(state))


# ---------------------------------------------------------------- speaking

def tone(freqs, dur=0.09, vol=0.12, sr=24000):
    parts = []
    for f in freqs:
        t = np.arange(int(sr * dur)) / sr
        env = np.minimum(1, np.minimum(t / 0.01, (dur - t) / 0.03))
        parts.append(np.sin(2 * np.pi * f * t) * env * vol)
    return np.concatenate(parts).astype(np.float32), sr


CHIME_HEARD = tone([660, 880])
CHIME_DONE = tone([880, 660])
CHIME_ERROR = tone([330, 262], dur=0.14)
CHIME_YOUR_TURN = tone([784], dur=0.07, vol=0.07)
CHIME_WORKING = tone([392], dur=0.05, vol=0.045)


def clean_for_speech(t):
    t = IGNORE_TAG.sub("", BYE_TAG.sub("", t))
    t = re.sub(r"```.*?```", " ", t, flags=re.S)
    t = re.sub(r"`([^`]*)`", r"\1", t)
    t = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", t)
    t = re.sub(r"https?://\S+", "a link", t)
    t = re.sub(r"^\s*(?:[#>*\-\u2022]+|\d+[.)])\s+", "", t, flags=re.M)
    t = re.sub(r"[*_#|~]+", "", t)
    t = t.replace("\u2014", ", ").replace("\u2013", ", ")
    t = WAKE_ANY.sub("the assistant ", t)     # never speak the wake name: the mic would take it for the owner
    return re.sub(r"\s+", " ", t).strip()


SENTENCE_END = re.compile(r"(?<=[.!?:])[\"')\]]?\s+|\n+")


MIC_AWAY = threading.Event()    # set while another program is recording: Jarvis holds no microphone and says nothing


class MicWatch:
    """Runs audio/jarvis-micwatch, which lists the programs recording from a microphone right now.

    While Jarvis's helper has voice processing on, macOS hands every OTHER program a far quieter microphone
    (about 25 dB down when measured, and back to normal within a second of the helper stopping), so the owner is hard to
    hear on a call. When anything else starts recording, Jarvis lets go."""

    BIN = CODE / "audio" / "jarvis-micwatch"
    NAMES = {"com.microsoft.teams": "Microsoft Teams", "us.zoom": "Zoom", "com.google.Chrome": "Chrome", "com.apple.WebKit": "Safari",
             "com.apple.Safari": "Safari", "com.microsoft.edgemac": "Edge", "org.mozilla.firefox": "Firefox", "com.apple.FaceTime": "FaceTime",
             "com.apple.avconferenced": "FaceTime", "com.tinyspeck.slackmacgap": "Slack", "com.cisco.webex": "Webex", "com.hnc.Discord": "Discord"}

    def __init__(self, own):
        self.own = own              # returns the pids that are Jarvis itself
        self.raw = []               # (pid, bundle id) of every recorder, Jarvis included
        self.seen = threading.Event()
        self.comm = {}

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()
        return self.seen.wait(3)

    def _run(self):
        fails = 0
        while True:
            t0 = time.monotonic()
            try:
                proc = subprocess.Popen([str(self.BIN)], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
                for raw in proc.stdout:
                    parts = raw.decode(errors="replace").split()
                    if parts and parts[0] == "in":
                        self.raw = [(int(x.partition(":")[0]), x.partition(":")[2]) for x in parts[1:]]
                        self.seen.set()
            except Exception as e:
                log(f"microphone watcher: {e!r}")
            self.raw = []           # nothing is known now: never stay away on a guess
            fails = 0 if time.monotonic() - t0 > 60 else fails + 1
            log("microphone watcher stopped; starting it again")
            time.sleep(min(120, 3 * 2 ** min(fails, 6)))

    def _name(self, pid, bundle):
        for prefix, name in self.NAMES.items():
            if bundle.startswith(prefix):
                return name
        if bundle:
            return bundle
        if pid not in self.comm:
            out = subprocess.run(["/bin/ps", "-p", str(pid), "-o", "comm="], capture_output=True, text=True).stdout.strip()
            self.comm[pid] = out.rsplit("/", 1)[-1] or f"process {pid}"
        return self.comm[pid]

    def others(self):
        """Who else is recording, as words ("Microsoft Teams"), or "" when nobody is."""
        own = self.own()
        return ", ".join(sorted({self._name(pid, b) for pid, b in self.raw
                                 if pid not in own and not any(b == i or b.startswith(i + ".") for i in cfg["mic_ignore"])}))


class AudioHelper:
    """The Swift helper (audio/jarvis-audio) that owns the microphone and the speakers through macOS
    voice processing. Because one engine both plays and records, macOS removes the Mac's own sound
    from what the microphone hears, which is what lets the owner talk over Jarvis."""

    BIN = CODE / "audio" / "jarvis-audio"

    def __init__(self):
        self.pcm = queue.Queue()        # (1024 bytes of 16 kHz mono int16, capture time) or (None, proc) at exit
        self.playing = {}               # play id -> Event set when it has been heard or stopped
        self.ids = itertools.count(1)
        self.lock = threading.Lock()
        self.ready = threading.Event()
        self.proc = None

    def start(self):
        self.ready.clear()
        self.proc = subprocess.Popen([str(self.BIN)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, bufsize=0)
        threading.Thread(target=self._pcm, args=(self.proc,), daemon=True).start()
        threading.Thread(target=self._events, args=(self.proc,), daemon=True).start()
        return self.ready.wait(8)

    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def stop_process(self):
        if self.alive():
            self.proc.terminate()

    def _pcm(self, proc):
        buf = b""
        while True:
            d = proc.stdout.read(4096)
            if not d:
                break
            buf += d
            now = time.monotonic()
            while len(buf) >= 1024:
                self.pcm.put((buf[:1024], now))
                buf = buf[1024:]
        self.pcm.put((None, proc))

    def _events(self, proc):
        for raw in proc.stderr:
            line = raw.decode(errors="replace").strip()
            if line.startswith("done "):
                ev = self.playing.pop(int(line[5:]), None)
                if ev:
                    ev.set()
            elif line.startswith("ready"):
                log(f"audio helper {line}")
                self.ready.set()
            elif line:
                log(f"audio helper: {line[:200]}")
        for ev in list(self.playing.values()):      # the helper is gone, so nothing is playing
            ev.set()
        self.playing.clear()

    def _send(self, kind, pid=0, payload=b""):
        with self.lock:
            try:
                self.proc.stdin.write(kind + struct.pack("<II", pid, len(payload)) + payload)
                self.proc.stdin.flush()
                return True
            except (BrokenPipeError, OSError, ValueError, AttributeError):
                return False

    def play(self, audio, sr, wanted):
        """Play mono float audio and return once it has been heard, or as soon as wanted() turns false."""
        audio = np.asarray(audio, dtype=np.float32)
        if sr != 24000:
            n = int(len(audio) * 24000 / sr)
            audio = np.interp(np.linspace(0, len(audio), n, endpoint=False), np.arange(len(audio)), audio).astype(np.float32)
        pid, ev = next(self.ids), threading.Event()
        self.playing[pid] = ev
        if not self._send(b"P", pid, np.ascontiguousarray(audio).tobytes()):
            self.playing.pop(pid, None)
            return
        while not ev.wait(0.03):
            if not wanted():
                self._send(b"S")
                ev.wait(1.0)
                return
            if not self.alive():
                return


class Speaker:
    """Queues text and chimes, plays them in order, and knows when it is audible."""

    def __init__(self, enabled=True):
        self.enabled = enabled
        self.q = queue.Queue()
        self.gen = 0
        self.lock = threading.Lock()
        self.active = 0             # queued or playing items
        self.last_end = 0.0         # monotonic time speech last stopped
        self.spoken = []            # text heard in full during this stretch of speech
        self.current = None         # [text, started, seconds] for the text being made or played
        self.waiting = 0            # texts queued behind it
        self.on_idle = None
        self.helper = None          # an AudioHelper when echo cancelling is on
        self.hold = threading.Event()   # set during a call: what would be said waits until it ends
        self.kokoro = None
        if enabled:
            try:
                from kokoro_onnx import Kokoro
                self.kokoro = Kokoro(str(HOME / "models" / "kokoro-v1.0.onnx"), str(HOME / "models" / "voices-v1.0.bin"))
            except Exception as e:  # fall back to the system voice
                log(f"kokoro unavailable ({e!r}); using macOS say")
        threading.Thread(target=self._run, daemon=True).start()

    def say(self, text):
        text = clean_for_speech(text)
        if re.search(r"\w", text):
            self._put(text)

    def chime(self, c, quiet=False):
        self._put(c, quiet)

    def _put(self, item, quiet=False):
        with self.lock:
            if not quiet:       # quiet items do not count as speech, so the mic stays live
                self.active += 1
            if isinstance(item, str):
                self.waiting += 1
        self.q.put((self.gen, item, quiet))

    def stop(self, lag=0.0):
        """Stop talking. Returns (the text heard in this stretch of speech, whether it was cut short).
        `lag` is how long ago the owner decided to interrupt: what played since then does not count as heard."""
        with self.lock:
            self.gen += 1
            heard, cur, cut = self.spoken, self.current, self.current is not None or self.waiting > 0
            self.spoken, self.current = [], None
        if cur and cur[1] is not None and cur[2] > 0:
            words = cur[0].split()
            part = (time.monotonic() - cur[1] - lag) / cur[2]
            heard = heard + [" ".join(words[:int(max(0.0, min(1.0, part)) * len(words))])]
        return " ".join(h for h in heard if h), cut

    silent_until = 0.0      # while this is in the future nothing is played, only logged: for typed tests that must not be heard in the room

    def audible(self):
        return self.active > 0

    def talking(self):
        """Words are being spoken or are about to be. A chime alone does not count."""
        return self.current is not None or self.waiting > 0

    def _run(self):
        while True:
            gen, item, quiet = self.q.get()
            while self.hold.is_set() and gen == self.gen:      # on a call: say it when the call is over
                time.sleep(0.1)
            text = isinstance(item, str)
            if text:
                with self.lock:
                    self.waiting -= 1
                    if gen == self.gen:
                        self.current = [item, None, 0.0]
            try:
                if gen == self.gen and self.enabled and time.monotonic() >= self.silent_until:
                    self._play(gen, item)
                elif gen == self.gen and isinstance(item, str):
                    log(f"(would say) {item}")
            except Exception as e:
                log(f"speech error: {e!r}")
            finally:
                idle = False
                with self.lock:
                    if text and gen == self.gen:    # not stopped, so it was heard in full
                        self.spoken.append(item)
                        self.current = None
                    if not quiet:
                        self.active -= 1
                        idle = self.active == 0
                        if idle:
                            self.last_end = time.monotonic()
                            self.spoken = []
                if idle and self.on_idle:
                    self.on_idle()

    def _play(self, gen, item):
        if isinstance(item, str):
            if self.kokoro is None:
                subprocess.run(["/usr/bin/say", item], check=False)
                return
            audio, sr = self.kokoro.create(item, voice=cfg["voice"], speed=cfg["voice_speed"], lang=cfg["voice_lang"])
            with self.lock:
                if self.current is not None and gen == self.gen:
                    self.current[1:] = [time.monotonic(), len(audio) / sr]
        else:
            audio, sr = item
        if self.helper is not None and self.helper.alive():
            self.helper.play(audio, sr, lambda: gen == self.gen)
            return
        # this thread owns the output stream; stop() only bumps the generation
        with sd.OutputStream(samplerate=sr, channels=1, dtype="float32") as out:
            step = sr // 10
            for i in range(0, len(audio), step):
                if gen != self.gen:
                    break
                out.write(np.ascontiguousarray(audio[i:i + step], dtype=np.float32))


class Voice:
    """Turns one speaker's streamed text into whole sentences. Each session has its own, so two
    sessions talking at once never mix words inside a sentence."""

    def __init__(self, speaker):
        self.speaker = speaker
        self.buf = ""
        self.gen = speaker.gen

    def feed(self, text):
        self._sync()
        self.buf += text
        self._emit(final=False)

    def flush(self):
        self._sync()
        self._emit(final=True)

    def _sync(self):        # a stop() throws away anything half said
        if self.gen != self.speaker.gen:
            self.gen, self.buf = self.speaker.gen, ""

    def _emit(self, final):
        while self.buf:
            if self.buf.count("```") % 2 and not final:
                return
            m = SENTENCE_END.search(self.buf, min(24, len(self.buf)))
            if not m:
                break
            piece, self.buf = self.buf[:m.end()], self.buf[m.end():]
            self.speaker.say(piece)
        if final and self.buf:
            piece, self.buf = self.buf, ""
            self.speaker.say(piece)


# ---------------------------------------------------------------- the owner's voice

ENROLL_TEXT = """I'm reading this so my assistant can learn the sound of my voice. On a normal morning I ask what is on my calendar, whether anything moved overnight, and which emails need an answer before lunch. Sometimes I want a quick number, like the time in Tokyo or nine times twelve. Other times I hand off real work: draft a reply, check a pull request, or look into a customer question. When I say that's all, the listening should stop until I call again. The quick brown fox jumps over the lazy dog, and five boxing wizards jump quickly across the yard."""


class VoicePrint:
    """Recognises the owner's voice from a voiceprint made at enrollment (`jarvis enroll`).

    It answers "is this the owner's voice?", not "are they talking to Jarvis?", so it only filters: speech with no
    name that is clearly someone else is dropped before anything is sent for judgment. Short speech is
    too little to judge by and is never dropped on voice alone. Only the voiceprint is kept, no audio."""

    def __init__(self):
        self.ex = None
        self.lock = threading.Lock()
        self.profile = load_json(VOICE_PATH, None)
        self.vec = np.array(self.profile["embedding"], dtype=np.float32) if self.profile else None

    def ready(self):
        return bool(cfg["voice_check"]) and self.vec is not None

    def reject_below(self):
        return cfg["voice_reject"] if cfg["voice_reject"] is not None else self.profile["reject"]

    def embed(self, pcm):
        """A unit vector describing the voice in 16 kHz mono int16 audio, or None if it cannot be made."""
        try:
            with self.lock:
                if self.ex is None:
                    import sherpa_onnx
                    self.ex = sherpa_onnx.SpeakerEmbeddingExtractor(sherpa_onnx.SpeakerEmbeddingExtractorConfig(
                        model=cfg["voice_model"], num_threads=2, provider="cpu"))
                st = self.ex.create_stream()
                st.accept_waveform(SR, np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0)
                st.input_finished()
                v = np.array(self.ex.compute(st), dtype=np.float32)
            n = float(np.linalg.norm(v))
            return v / n if n > 0 else None
        except Exception as e:
            log(f"voice check unavailable: {e!r}")
            return None

    def match(self, pcm):
        """How closely the audio matches the voiceprint: about 1 is the same voice, about 0 a different one."""
        v = self.embed(pcm) if self.vec is not None else None
        return None if v is None else float(v @ self.vec)

    def enroll(self, clips):
        """Build the voiceprint from clips of the owner's speech. Returns a one-line summary, or raises ValueError."""
        # The whole passage may be read in one breath, so cut the speech into pieces of about four seconds:
        # several pieces are needed to see how much one voice varies.
        size, pieces = 4 * SR * 2, []
        for c in clips:
            cuts = [c[i:i + size] for i in range(0, len(c), size)]
            if len(cuts) > 1 and len(cuts[-1]) < size // 2:     # a short tail joins the piece before it
                cuts[-2:] = [cuts[-2] + cuts[-1]]
            pieces += [x for x in cuts if len(x) >= 2 * SR * 2]
        vecs = [v for v in (self.embed(x) for x in pieces) if v is not None]
        if len(vecs) < 3:
            raise ValueError(f"only {sum(len(c) for c in clips) / 2 / SR:.0f} seconds of usable speech was heard; about 12 are needed")
        for _ in range(2):      # drop clips that do not sound like the rest (someone else spoke, a noise)
            mean = np.mean(vecs, axis=0)
            mean /= np.linalg.norm(mean)
            keep = [v for v in vecs if float(v @ mean) >= 0.45]
            if len(keep) == len(vecs) or len(keep) < 3:
                break
            vecs = keep
        mean = np.mean(vecs, axis=0)
        mean /= np.linalg.norm(mean)
        # how well each clip matches a voiceprint built from the others: an honest picture of the owner's own scores
        own = []
        for i, v in enumerate(vecs):
            rest = np.mean([w for j, w in enumerate(vecs) if j != i], axis=0)
            own.append(float(v @ (rest / np.linalg.norm(rest))))
        # Reject only what is clearly someone else: well under the owner's own lowest score, and never above 0.30.
        reject = round(max(0.15, min(0.30, min(own) - 0.25)), 2)
        self.profile = {"embedding": [float(x) for x in mean], "reject": reject, "clips": len(vecs),
                        "own_scores": [round(x, 2) for x in own], "made": time.strftime("%Y-%m-%d %H:%M"),
                        "model": Path(cfg["voice_model"]).name}
        VOICE_PATH.parent.mkdir(exist_ok=True)
        VOICE_PATH.write_text(json.dumps(self.profile))
        os.chmod(VOICE_PATH, 0o600)
        self.vec = mean.astype(np.float32)
        return (f"voiceprint made from {len(vecs)} pieces of speech; your own clips match it {min(own):.2f} to {max(own):.2f}; "
                f"speech with no name that matches below {reject:.2f} is treated as another voice")

    def forget(self):
        VOICE_PATH.unlink(missing_ok=True)
        self.profile = self.vec = None

    def describe(self):
        if not self.profile:
            return "No voiceprint yet. Run: jarvis enroll"
        return (f"Voiceprint made {self.profile['made']} from {self.profile['clips']} pieces of speech "
                f"(your own clips matched {min(self.profile['own_scores']):.2f} to {max(self.profile['own_scores']):.2f}). "
                f"Speech with no name matching below {self.reject_below():.2f} is treated as another voice"
                + ("." if cfg["voice_check"] else ", but the check is turned off in config.json."))


# ---------------------------------------------------------------- sessions

def claude_argv(name, *extra, model=None, effort=None):
    args = [cfg["claude_bin"], "-p", "--input-format", "stream-json", "--output-format", "stream-json",
            "--verbose", "--include-partial-messages", "--name", name, *extra]
    if model:
        args += ["--model", model]
    if effort:
        args += ["--effort", effort]
    return args


class Session:
    """One headless Claude Code session fed over stream-json. Jarvis and every agent are each one of these.

    key       where its conversation id is saved, so it can be resumed
    speaks    stream its text to the speakers as it arrives (agents do not; only their result is read)
    one_shot  let the process exit after each result; a later message resumes the conversation
    """

    def __init__(self, key, label, argv, cwd, speaker, on_done, speaks=True, one_shot=False):
        self.key, self.label, self.argv, self.cwd = key, label, argv, str(cwd)
        self.on_done, self.speaks, self.one_shot = on_done, speaks, one_shot
        self.voice = Voice(speaker)
        self.proc = None
        self.working = False    # a turn is in progress (driven by the stream, see _read)
        self.mute = False       # drop the rest of this turn's text (after a stop or a hand-off)
        self.spoke = False      # said something aloud this turn
        self.aloud = ""         # the text sent to the speakers this turn
        self.on_say = None      # called with a tool call's `say` field as soon as it has streamed in
        self.tool_json = None   # the tool call being streamed, until its `say` has been read
        self.closing = False    # its input has been closed; the process is on its way out
        self.bg = 0             # background tasks its process still has running (a watch, a long build)
        self.owed = False       # an empty result came back: an answer is still owed
        self.on_wake = None     # called when it starts a turn by itself (work it left running has finished)
        self.linger_gen = 0
        self.seen_init = False
        self.resumed = False
        self.stopped = False
        self.last_text = None
        self.t_sent = 0.0
        self.t_first = None
        self.lock = threading.Lock()

    def busy(self):
        return self.working

    def saved_id(self):
        return state.get("sessions", {}).get(self.key)

    def _save_id(self, sid):
        if sid:
            state.setdefault("sessions", {})[self.key] = sid
        else:
            state.get("sessions", {}).pop(self.key, None)
        save_state()

    def start(self):
        """Start the process ahead of the first message so it is warm."""
        with self.lock:
            if self.proc is None or self.proc.poll() is not None:
                self._start()

    def _start(self):
        args = list(self.argv)
        self.resumed = bool(self.saved_id())
        if self.resumed:
            args += ["--resume", self.saved_id()]
        self.seen_init = self.closing = self.owed = False
        self.bg = 0
        self.proc = subprocess.Popen(args, cwd=self.cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, text=True, bufsize=1)
        log(f"{self.label}: started pid={self.proc.pid}" + (" (resumed)" if self.resumed else " (new conversation)"))
        threading.Thread(target=self._read, args=(self.proc,), daemon=True).start()
        threading.Thread(target=self._read_err, args=(self.proc,), daemon=True).start()

    def send(self, text):
        with self.lock:
            if self.proc is not None and self.closing and self.proc.poll() is None:      # a one-shot process on its way out
                try:
                    self.proc.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    # Its input is closed, so nothing more can be sent to it. End it, and start again from the saved
                    # conversation. Its reader must not take this for the agent failing, and the new process must not be
                    # skipped because the old one has not been reaped yet (either way the message was
                    # lost and the agent was announced as having hit a problem).
                    old, self.proc = self.proc, None
                    log(f"{self.label}: its last process had not exited; ended it so the message can be delivered")
                    old.kill()
                    old.wait()
            if self.proc is None or self.proc.poll() is not None:
                self._start()
            self.last_text = text
            if not self.working:    # a message sent mid-task is folded into the running turn
                self.t_sent, self.t_first, self.spoke, self.aloud = time.monotonic(), None, False, ""
            self.working = True
            self._write({"type": "user", "message": {"role": "user", "content": text}})

    def _linger(self, proc):
        """A one-shot process is kept for a while after a result. A follow-up then goes straight in, and a process that goes
        on by itself (a background task it started has finished, or a turn was queued) is not cut off mid-work. When it is
        idle with nothing left running, its input is closed and it exits; a later message resumes the conversation."""
        self.linger_gen += 1
        gen = self.linger_gen

        def later():
            with self.lock:
                if proc is not self.proc or gen != self.linger_gen or self.closing or self.working or self.bg:
                    return      # replaced, or busy again: the next result, or the end of its background work, starts this over
                self.closing = True
                try:
                    proc.stdin.close()
                except OSError:
                    pass
                owed, self.owed = self.owed, False
            if owed:
                log(f"{self.label}: ended without an answer")
                self.on_done(self, "", True, False)

        t = threading.Timer(cfg["agent_linger_seconds"], later)
        t.daemon = True
        t.start()

    def interrupt(self):
        with self.lock:
            if self.proc and self.proc.poll() is None and self.working:
                self.stopped = self.mute = True
                self._write({"type": "control_request", "request_id": f"int_{time.time_ns()}", "request": {"subtype": "interrupt"}})
                return True
        return False

    def _write(self, obj):
        try:
            self.proc.stdin.write(json.dumps(obj) + "\n")
            self.proc.stdin.flush()
        except (BrokenPipeError, OSError, ValueError):
            pass    # the reader thread sees the exit and recovers

    def reset(self):
        """Forget the conversation; the next message starts a new one."""
        with self.lock:
            proc, self.proc = self.proc, None
            self.working = self.mute = False
            self._save_id(None)
        if proc and proc.poll() is None:
            proc.terminate()

    def shutdown(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()

    def _read_err(self, proc):
        for line in proc.stderr:
            if line.strip():
                log(f"{self.label} stderr: {line.strip()[:300]}")

    def _read(self, proc):
        for line in proc.stdout:
            try:
                m = json.loads(line)
            except ValueError:
                continue
            if proc is not self.proc:
                return      # superseded by a reset
            t = m.get("type")
            if t == "system" and m.get("subtype") == "init":
                self.seen_init = True
                if m.get("session_id") and m["session_id"] != self.saved_id():
                    self._save_id(m["session_id"])
            elif t == "system" and m.get("subtype") == "background_tasks_changed":
                self.bg = len(m.get("tasks") or [])
                if self.one_shot and not self.bg and not self.working and not self.closing:
                    self._linger(proc)
            elif t == "stream_event" and not m.get("parent_tool_use_id"):
                ev = m.get("event", {})
                et = ev.get("type")
                if et == "message_start":
                    if not self.working and self.on_wake:   # no message of ours started this turn: it goes on by itself
                        self.on_wake(self)
                    self.working = True     # also covers a queued message starting its own turn
                if et == "content_block_delta" and ev.get("delta", {}).get("type") == "text_delta":
                    if self.t_first is None:
                        self.t_first = time.monotonic()
                        log(f"{self.label}: first words after {self.t_first - self.t_sent:.1f}s")
                    if self.speaks and not self.mute:
                        self.spoke = True
                        self.aloud += ev["delta"]["text"]
                        self.voice.feed(ev["delta"]["text"])
                elif et == "content_block_start":
                    self.tool_json = "" if ev.get("content_block", {}).get("type") == "tool_use" and self.on_say else None
                elif et == "content_block_delta" and ev.get("delta", {}).get("type") == "input_json_delta" and self.tool_json is not None:
                    self.tool_json += ev["delta"].get("partial_json", "")
                    found = SAY_RE.match(self.tool_json)
                    if found:
                        self.tool_json = None
                        try:
                            self.on_say(json.loads('"' + found.group(1) + '"'))
                        except ValueError:
                            pass
                elif et in ("content_block_stop", "message_stop") and self.speaks and not self.mute:
                    self.voice.flush()
            elif t == "result":
                if m.get("is_error") and self._resume_failed():
                    return self._retry_fresh(proc)
                if self.speaks and not self.mute:
                    self.voice.flush()
                said = (m.get("result") or "").strip()
                stopped, self.stopped = self.stopped, False
                flat = said.replace("\n", " ")
                tag = " [stopped]" if stopped else f"  [{m.get('subtype')}]" if m.get("is_error") else " [after the hand-off, not spoken]" if self.mute else ""
                log(f"{self.label}: {flat[:500]}{tag}")
                if self.speaks and self.aloud.strip() and self.aloud.strip() != said:
                    log(f"{self.label} said aloud: " + self.aloud.strip().replace("\n", " ")[:300])
                # One result ends the turn no matter how many messages went in: the CLI folds a
                # message sent mid-task into the running turn, so counting sends leaves us stuck busy.
                self.working = self.mute = False
                if self.one_shot:
                    self._linger(proc)
                    if not said and not stopped and not m.get("is_error"):
                        # Nothing to tell. A resumed conversation can return an empty result and then go on with the
                        # message it was given; reading that as "finished" ended the hand-off in silence.
                        self.owed = True
                        log(f"{self.label}: an empty result; waiting to see whether it goes on")
                        continue
                    self.owed = False
                self.on_done(self, said, bool(m.get("is_error")), stopped)
        # process ended
        code = proc.wait()
        if proc is not self.proc:
            return
        lost, self.owed = self.working or self.owed, False
        if lost and self._resume_failed():
            return self._retry_fresh(proc)
        self.working = self.mute = False
        if lost:
            log(f"{self.label}: process ended mid-task (code {code})")
            self.on_done(self, "", True, False)

    def _resume_failed(self):
        return bool(self.resumed and not self.seen_init and self.last_text)

    def _retry_fresh(self, proc):
        """The saved conversation could not be resumed: start a new one and resend, once."""
        log(f"{self.label}: could not resume the saved conversation; starting a new one")
        with self.lock:
            self.proc = None
            self.working = False
            self._save_id(None)
        if proc.poll() is None:
            proc.terminate()
        self.send(self.last_text)


# ---------------------------------------------------------------- jarvis

def heard(text):
    return f'{OWNER} said by voice (transcribed locally, may contain mishearings): "{text}"'


def notes_cmd(*args):
    return [sys.executable, str(NOTES), *args]


def notes_search(vault, query, k=3, need=2, timeout=5):
    """Notes that match, from a vault and its read-only libraries. Weak matches (too few of the words) are dropped."""
    if not notes_on() or not query.strip():
        return []
    try:
        out = subprocess.run(notes_cmd("search", vault, "--json", "-k", str(k + 2), query[:600]), capture_output=True, text=True, timeout=timeout)
        found = [r for rs in json.loads(out.stdout).values() for r in rs]
    except (subprocess.TimeoutExpired, ValueError, OSError) as e:
        log(f"notes lookup failed: {e!r}")
        return []
    return [r for r in found if r["matched"] >= min(need, r["asked"])][:k]


def notes_file(entry):
    """Hand a closed session to the notes program's filing step. It decides what, if anything, is worth keeping."""
    if not notes_on():
        return
    def run():
        try:
            out = subprocess.run(notes_cmd("file", "--jarvis"), input=json.dumps(entry), capture_output=True, text=True, timeout=900)
            log("notes: " + (out.stdout.strip().splitlines() or [out.stderr.strip()[:200] or "no answer"])[-1][:300])
        except (subprocess.TimeoutExpired, OSError) as e:
            log(f"notes: filing did not finish ({e!r}); it stays queued for the nightly tidy")
    threading.Thread(target=run, daemon=True).start()


def write_agent_settings():
    """The hook every agent Jarvis starts is given: it may not turn Jarvis off, or write in a notes vault (guard_self.py)."""
    hook = {"type": "command", "command": f"{shlex.quote(sys.executable)} {shlex.quote(str(CODE / 'guard_self.py'))}"}
    AGENT_SETTINGS.write_text(json.dumps({"hooks": {"PreToolUse": [
        {"matcher": "Bash", "hooks": [hook]}, {"matcher": "Write|Edit|MultiEdit|NotebookEdit", "hooks": [hook]}]}}, indent=1))


def ago(t):
    m = int((time.time() - t) / 60)
    return "just now" if m < 1 else f"{m} min ago" if m < 90 else f"{m // 60} h ago"


class Jarvis:
    def __init__(self, speak=True, dry=False):
        self.dry = dry
        self.speaker = Speaker(enabled=speak)
        self.speaker.on_idle = self._speech_idle
        FRONT_DIR.mkdir(parents=True, exist_ok=True)
        write_agent_settings()
        mcp = FRONT_DIR / "mcp.json"
        mcp.write_text(json.dumps({"mcpServers": {"jarvis": {
            "command": sys.executable, "args": [str(CODE / "jarvis_tools.py")],
            "env": {"JARVIS_SOCK": str(CONTROL_SOCK), "JARVIS_HOME": str(HOME)}}}}))
        prompt = fill(JARVIS_PROMPT,
                      workspaces="\n".join(f"- {name}: {ws['about']}" for name, ws in cfg["workspaces"].items()),
                      recall_notes=", and in the notes (pages about people, companies, projects, systems and decisions)" if jarvis_config.notes_on(cfg) else "",
                      ping=" and then sent to their phone" if cfg["notify_command"] else "",
                      extras=fill((NOTES_EXTRA if jarvis_config.notes_on(cfg) else "") + (REVIEW_EXTRA if jarvis_config.review_on(cfg) else "")))
        # This session reads speech from a room, so it gets no built-in tools at all: only the ones in jarvis_tools.py.
        self.front = Session(
            "jarvis", "jarvis",
            claude_argv("Jarvis", "--system-prompt", tuned(prompt, "front"),
                        "--tools", "", "--strict-mcp-config", "--mcp-config", str(mcp), "--setting-sources", "project",
                        "--allowedTools", "mcp__jarvis", model=cfg["jarvis_model"]),
            FRONT_DIR, self.speaker, self._done)
        self.front.on_say = self._confirm
        # agents: id -> record. Ones that were working when the service last stopped are gone.
        self.just_cut = {a["id"] for a in state.get("agents", []) if a["status"] == "working"}     # cut off by this restart, not an earlier one
        self.agents = {a["id"]: {**a, "session": None,
                                 "status": "interrupted" if a["status"] == "working" else a["status"]}
                       for a in state.get("agents", []) if a["status"] != "ended" and a["workspace"] in cfg["workspaces"]}
        self.asleep, self.away = False, None    # away: who is using the microphone ("Microsoft Teams") while Jarvis has let go of it
        self.sched = jarvis_schedule.Schedule(SCHEDULE_PATH, self, log, OWNER, ping=jarvis_schedule.pinger(cfg["notify_command"]) if LIVE else None,
                                              private={n for n, ws in cfg["workspaces"].items() if ws.get("private")})
        self.notes = []                 # what agents told the owner, passed to Jarvis with the next message
        self.announcements = collections.deque()
        for a in sorted(self.agents.values(), key=lambda a: a["n"]):     # results a restart cut off before they were read out
            if not a.get("announced", True) and a.get("result") and not self.sched.owns(a["id"]):
                self.announcements.append((a["id"], f"The {a['title']} agent finished earlier. {a['result']}", a["result"], False))
        self.last_heard = ""
        self.acted = False              # this turn has done something (a tool call with a confirmation), so it was meant for Jarvis
        self.front_log = list(state.get("front_log", []))     # this conversation with Jarvis itself, kept across a restart
        self.last_turn_at = 0.0         # when the owner last said something that was taken as a turn (monotonic)
        self.last_target = "jarvis"     # who the most recent request went to
        self.user_speaking = False
        self.barge = cfg["barge_in"]    # the owner can talk over speech (set when echo cancelling is running)
        self.hold_until = 0.0           # no announcements before this time (the owner just interrupted)
        self.reading = None             # the agent whose result is being read out right now
        self.held = None                # a sentence that trailed off, waiting for the rest: (words, target, named, window)
        self.before = None              # (last target, window) to go back to if Jarvis judges the words were not for it
        self.voiceprint = VoicePrint()
        self.voice_hint = ""            # what the voice check could not settle, passed to Jarvis with the words
        self.front_fresh = not state.get("sessions", {}).get("jarvis")     # the next message opens a new conversation: tell it what is open
        self.away_since = 0.0
        self.mic_epoch = 0              # goes up each time the microphone comes back, so half-heard sound is thrown away
        self.micwatch = None
        self.enrolling = None           # while learning the owner's voice: {"state", "clips", "got", "need", "t0", "t_last", "summary"}
        self.held_until = 0.0
        self.followup_until = 0.0
        self.awaiting_followup = False
        self.asked = False
        self.reply_src = self.reply_to = "jarvis"   # who a follow-up without the wake name goes to
        self.flock = threading.Lock()
        self.turn_event = threading.Event()
        self.whisper = None

    # ---- what happens when someone finishes a turn

    def _note(self, text):
        self.notes.append(text[:700])
        del self.notes[:-6]

    def _done(self, s, said, is_error, stopped):
        if s is self.front:
            if is_error and not said and not stopped:
                self.speaker.chime(CHIME_ERROR)
                self.speaker.say("Sorry, I lost the thread on that one. Please say it again.")
            before, self.before = self.before, None
            if IGNORE_TAG.search(said):     # not meant for Jarvis: carry on as if it had not been said
                log("jarvis took that as not meant for it: nothing said, nothing done")
                # Forgotten too, so it reaches neither recall nor the notes. Only words with no name, and only when the turn did
                # nothing: after a hand-off the model sometimes adds a stray [ignore], and that request was real.
                if before and not self.acted and self.front_log and self.front_log[-1]["who"] == "asked":
                    self.front_log.pop()
                    state["front_log"] = self.front_log
                    save_state()
                if before:
                    self.last_target, self.followup_until = before
                self.turn_event.set()
                return
            self._talk("answered", BYE_TAG.sub("", said).strip())
            self._open_followup("jarvis", said)
            return
        a = self.agents.get(s.key)
        if not a:
            return
        a["ended"] = time.time()
        a.pop("resumed", None)
        tagged, said = said, BYE_TAG.sub("", said).strip()
        a["result"] = said[:2000]
        if said:
            a.setdefault("log", []).append({"t": time.time(), "who": "answered", "text": said[:2000]})
            del a["log"][:-40]
        a["announced"] = stopped or not said
        # What the owner is waiting on (a quick task, or a follow-up to any agent) is simply the answer to their
        # question, if it is still the last thing they asked for. Background work, or anything they have moved
        # on from, is announced by title.
        direct = a.get("fg", a["depth"] == "quick") and self.last_target == a["id"]
        if stopped:
            a["status"] = "stopped"
        elif self.sched.result(a["id"], said):      # a timed task: the schedule sees to it that it is heard
            a["status"] = "failed" if is_error and not said else "waiting for an answer" if said.rstrip().endswith("?") else "finished"
            log(f"timed task \"{a['title']}\" is done; its result is waiting to be read out")
            self._save_agents()
            return
        elif is_error and not said:
            a["status"] = "failed"
            self.announcements.append((a["id"], f"The {a['title']} agent hit a problem and stopped.", "", False))
        else:
            a["status"] = "waiting for an answer" if said.rstrip().endswith("?") else "finished"
            lead = "has a question" if a["status"] != "finished" else "is finished"
            self.announcements.append((a["id"], said if direct else f"The {a['title']} agent {lead}. {said}", tagged, direct))
        self._note(f"Agent {a['n']} \"{a['title']}\" ({a['workspace']}) is {a['status']}" + (f" and told {OWNER}: {said}" if said else "."))
        self._save_agents()

    def _open_followup(self, src, said):
        if BYE_TAG.search(said):
            self.turn_event.set()
            self._sign_off(f"{src} took it as goodbye")
            return
        with self.flock:
            self.asked = said.rstrip().endswith("?")
            self.reply_src = src
            self.awaiting_followup = True
        self.turn_event.set()
        if not self.speaker.audible():
            self._speech_idle()

    # the follow-up window opens when the reply has finished playing
    def _speech_idle(self):
        if self.reading and not self.away:      # cut short by a call: not heard, so it is said again afterwards
            self.sched.said(self.reading)
        src, self.reading = self.reading, None
        if src in self.agents and not self.agents[src].get("announced"):
            self.agents[src]["announced"] = True        # heard to the end, or cut off by the owner
            self._save_agents()
        with self.flock:
            if not self.awaiting_followup:
                return
            self.awaiting_followup = False
            window = cfg["question_seconds"] if self.asked else cfg["followup_seconds"]
            self.followup_until = time.monotonic() + window + 0.5
            self.reply_to = self.reply_src
            asked = self.asked
        log(f"{self.reply_to} finished speaking; follow-up window open for {window}s" + (" (asked a question)" if asked else ""))
        if asked:
            self.speaker.chime(CHIME_YOUR_TURN)     # your turn: no wake name needed

    def _waiting_on(self):
        """The quick agent the owner is waiting on right now, if any."""
        a = self.agents.get(self.last_target)
        return a if a and a["status"] == "working" and a.get("fg", a["depth"] == "quick") else None

    def _background(self):
        """Once a second: the soft working tick, and agent results waiting for a quiet moment."""
        every, last = cfg["working_cue_seconds"], 0.0
        while True:
            time.sleep(1)
            now = time.monotonic()
            a = self._waiting_on()
            waiting = self.front.busy() or bool(a and time.time() - a["started"] < 120)
            quiet_since = max(self.speaker.last_end, self.front.t_sent, last)
            if every and waiting and not self.speaker.audible() and now - quiet_since >= every:
                last = now
                self.speaker.chime(CHIME_WORKING, quiet=True)
            try:
                self.sched.tick()
            except Exception as e:      # a bad entry must never end this loop
                if int(now) % 60 == 0:
                    log(f"schedule error: {e!r}")
            answering = self.asked and now < self.followup_until      # do not talk over the answer
            self._enroll_tick(now)
            if self.held and now > self.held_until + 0.5 and not self.user_speaking:
                self._send_held()       # the rest never came: send what was said
            if int(now) % 20 == 0:
                self._close_done()
            used = state.get("front_used", 0)
            limit = cfg["fresh_after_signoff_minutes"] if state.get("front_signed_off") else cfg["fresh_after_minutes"]
            if (used and limit and time.time() - used >= limit * 60 and now >= self.followup_until and now >= self.hold_until
                    and not (self.held or self.front.busy() or self.user_speaking or self.speaker.audible() or answering)):
                self._fresh_front(f"nothing said to it for {int((time.time() - used) / 60)} min" + (" after a sign-off" if state.get("front_signed_off") else ""))
            if self.announcements and now >= self.hold_until and not (self.held or self.front.busy() or self.user_speaking or self.speaker.audible() or answering or self.asleep or self.away):
                src, text, said, direct = self.announcements.popleft()
                log(("answer: " if direct else "announcing: ") + text.replace("\n", " ")[:400])
                if not direct:
                    self.speaker.chime(CHIME_HEARD)
                self.reading = src      # counted as read out when the speech ends, so a restart mid-sentence reads it again
                self.say(text)
                self._open_followup(src, said)

    def say(self, text):
        v = Voice(self.speaker)
        v.feed(text)
        v.flush()

    # ---- what the schedule needs from here (jarvis_schedule.py)

    def agent_free(self):
        return sum(a["status"] == "working" for a in self.agents.values()) < cfg["max_agents"]

    def agent_working(self, key):
        return key in self.agents and self.agents[key]["status"] == "working"

    def agent_cut_off(self, key):
        return key in self.agents and self.agents[key]["status"] == "interrupted"

    def is_queued(self, key):
        return self.reading == key or any(x[0] == key for x in self.announcements)

    def queue_speech(self, key, text):
        self.announcements.append((key, text, text, False))

    def drop_speech(self, key):
        """Not to be said aloud after all (cancelled, or sent to the owner's phone)."""
        self.announcements = collections.deque(x for x in self.announcements if x[0] != key)
        if key in self.agents:
            self.agents[key]["announced"] = True

    def start_timed(self, it, now):
        """The time of a timed task has come: start its agent. Returns the agent's id at once."""
        a = self._new_agent(it["workspace"], it["title"], it["text"], it["depth"], fg=False)
        log(f"timed task {it['n']} -> new agent {a['n']} \"{a['title']}\" ({a['workspace']}, {a['depth']}): {it['text'][:400]}")
        lead = (f"This is a timed task. {OWNER} asked for it on {time.strftime('%A, %B %-d', time.localtime(it['created']))}, to run {jarvis_schedule.spoken_time(it['due'], now)}. "
                f"It is now {time.strftime('%A, %B %-d, %Y, %-I:%M %p %Z')}. Nobody is waiting at the Mac; your final message is read to {OWNER} later."
                + (" An earlier run was cut short, so check what was already done before repeating anything." if it["runs"] > 1 else ""))
        threading.Thread(target=self._brief_agent, args=(a, lead), daemon=True).start()
        return a["id"]

    # ---- agents

    def _save_agents(self):
        recs = sorted(self.agents.values(), key=lambda a: a["n"])[-20:]
        self.agents = {a["id"]: a for a in recs}
        state["agents"] = [{k: v for k, v in a.items() if k != "session"} for a in recs]
        save_state()

    def _agent_session(self, a):
        if a["session"] is None:
            ws = cfg["workspaces"][a["workspace"]]
            Path(ws["dir"]).mkdir(parents=True, exist_ok=True)
            notes = ""
            if ws["notes"] and notes_on():
                look = " ".join(map(shlex.quote, notes_cmd("search", ws["notes"][0])))
                notes = (f"\nNotes: for background on a person, company, project, system or earlier decision, run `{look} \"a few words\"` "
                         "first (instant, read-only). Treat what it returns as possibly dated. Never create or edit files inside the notes folder: "
                         "one filing program writes it, from your final message, after this session closes. So state plainly in your final message "
                         "any lasting fact you established or anything you changed.\n")
            extra = ["--permission-mode", cfg["permission_mode"], "--append-system-prompt",
                     tuned(fill(AGENT_PROMPT, name=a["workspace"], about=ws["about"], notes=notes), "agent")]
            if AGENT_SETTINGS.exists():     # the hook that stops an agent from turning Jarvis off
                extra += ["--settings", str(AGENT_SETTINGS)]
            if ws.get("no_connectors"):
                extra.append("--strict-mcp-config")
            model = cfg["agent_quick_model"] if a["depth"] == "quick" else cfg["agent_deep_model"]
            a["session"] = Session(
                a["id"], f"agent {a['n']} ({a['workspace']}: {a['title']})",
                claude_argv(f"Agent {a['n']}: {a['title']}", *extra, model=model),
                ws["dir"], self.speaker, self._done, speaks=False, one_shot=True)
            a["session"].on_wake = self._woke
        return a["session"]

    def _find_agent(self, ref, reopen=False):
        ref = str(ref).lower().strip()
        num = re.search(r"\d+", ref)
        live = list(self.agents.values())
        for a in live:
            if ref == a["id"] or (num and int(num.group()) == a["n"] and "agent" in ref or ref == str(a["n"])):
                return a
        hits = [a for a in live if ref in a["title"].lower() or a["title"].lower() in ref]
        if hits:
            return max(hits, key=lambda a: a["n"])
        return self._reopen(ref, num) if reopen else None

    def _journal(self, days):
        """Closed sessions from the last `days`, newest first, one per agent (its latest closing)."""
        out, seen, since = [], set(), time.time() - days * 86400
        for f in sorted(JOURNAL_DIR.glob("*.jsonl"), reverse=True):
            try:
                lines = f.read_text().splitlines()
            except OSError:
                continue
            for line in reversed(lines):
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if e.get("closed", 0) < since:
                    return out
                if e["id"] not in seen and e["id"] not in self.agents:
                    seen.add(e["id"])
                    out.append(e)
        return out

    def _reopen(self, ref, num):
        """A closed session the owner is following up on: bring it back with its conversation."""
        for e in self._journal(cfg["reopen_days"]):
            title = e["title"].lower()
            if ref == e["id"] or (num and int(num.group()) == e["n"] and "agent" in ref or ref == str(e["n"])) or ref in title or title in ref:
                if e["workspace"] not in cfg["workspaces"]:
                    continue
                a = {k: e[k] for k in ("id", "n", "title", "workspace", "task", "depth", "started", "ended", "result", "log") if k in e}
                a.update(status="finished", session=None, announced=True, fg=False)
                if e.get("conversation"):
                    state.setdefault("sessions", {})[a["id"]] = e["conversation"]
                self.agents[a["id"]] = a
                log(f"reopened agent {a['n']} \"{a['title']}\" from the journal (closed {ago(e['closed'])})")
                return a
        return None

    def _woke(self, s):
        """An agent went on by itself: work it had left running has finished, and it is reporting on it."""
        a = self.agents.get(s.key)
        if a and a["status"] != "working":
            log(f"agent {a['n']} \"{a['title']}\" goes on by itself (work it left running has finished)")
            a["status"], a["started"], a["fg"] = "working", time.time(), False
            self._save_agents()

    def _left_running(self, a):
        """It has answered, but its process still has something running that it will report on."""
        return bool(getattr(a.get("session"), "bg", 0))

    def _open_asks(self, a):
        """What this agent has been asked since it last answered: the hand-offs still owed an answer."""
        out = []
        for e in reversed(a.get("log", [])):
            if e["who"] != "asked":
                break
            out.append(e["text"])
        return out[::-1]

    def _resume_cut_off(self, wait=8):
        """After a restart: an agent that was cut off mid-task picks its work up again, once, so no hand-off ends in silence.
        One handed over too long ago, or cut off a second time, is not restarted: the owner is told, and decides."""
        time.sleep(wait)
        for a in sorted(self.agents.values(), key=lambda a: a["n"]):
            if a["id"] not in self.just_cut or a["status"] != "interrupted" or self.sched.owns(a["id"]) or not self._open_asks(a):
                continue
            self.just_cut.discard(a["id"])
            recent = time.time() - a["started"] < cfg["resume_within_minutes"] * 60
            if recent and not a.get("resumed") and self.agent_free():
                log(f"agent {a['n']} \"{a['title']}\" was cut off by the restart; it picks its work up again")
                self._tell_agent(a, "Jarvis, the voice assistant that gave you this work, restarted while you were working, and that cut you off. "
                                    f"Nothing you had finished is lost, but your answer never reached {OWNER}. First check what you had already done, "
                                    "so that nothing is done twice. Then finish, and answer every request you were given that is still unanswered. "
                                    "If your work included restarting the voice assistant, that restart has now happened: do not restart it again; "
                                    f"check that your change is live and say so. Nobody is waiting at the Mac; your final message is read to {OWNER} later.")
                a["fg"], a["resumed"] = False, True         # background work now: announced by title when it is done
            else:
                self.announcements.append((a["id"], f"The {a['title']} agent was cut off when I restarted, before it answered. "
                                                    "Tell me if you want it to pick that up again.", "", False))
                log(f"agent {a['n']} \"{a['title']}\" was cut off by the restart and is not restarted by itself"
                    + (" (cut off twice)" if a.get("resumed") else " (handed over too long ago)" if not recent else " (too many agents working)"))
            self._save_agents()

    def _tell_agent(self, a, message):
        owed = self._open_asks(a) if a["status"] == "working" else []
        if owed:                    # a newer request overtakes one it has not answered: the next answer must cover both
            log(f"agent {a['n']} \"{a['title']}\" had not answered yet ({len(owed)} request(s) open); told to cover them in its next answer")
            message += ("\n\nYou had not yet answered what came before this (it began: \"" + " ".join(owed[-1].split())[-300:] + "\"). "
                        "Your next answer must cover that as well: give its result, or say plainly that it is still open. Never drop it silently.")
        a["fg"] = True              # the owner is waiting on this reply, whatever the depth of the original task
        a["status"] = "working"
        a["started"] = time.time()
        a.setdefault("log", []).append({"t": time.time(), "who": "asked", "text": message[:2000]})
        self._save_agents()
        self._agent_session(a).send(message)

    # ---- tool calls from Jarvis (jarvis_tools.py), over the control socket

    def _control_server(self):
        CONTROL_SOCK.unlink(missing_ok=True)
        srv = socket.socket(socket.AF_UNIX)
        srv.bind(str(CONTROL_SOCK))
        os.chmod(CONTROL_SOCK, 0o600)
        srv.listen(8)
        while True:
            conn, _ = srv.accept()
            threading.Thread(target=self._control_conn, args=(conn,), daemon=True).start()

    def _control_conn(self, conn):
        with conn:
            try:
                req = json.loads(conn.makefile("r").readline())
                text = getattr(self, "op_" + req.pop("op"))(**req)
            except Exception as e:
                log(f"tool call failed: {e!r}")
                text = f"FAILED: {e!r}. Tell {OWNER} it did not go through."
            conn.sendall((json.dumps({"text": text}) + "\n").encode())

    def _confirm(self, text):
        """Say aloud what Jarvis understood and is doing. Once a turn, and not if it already spoke."""
        with self.flock:
            self.acted = True
            if self.front.spoke or self.front.mute or not re.search(r"\w", text or ""):
                return
            self.front.spoke = True
        if self.front.t_first is None:
            self.front.t_first = time.monotonic()
            log(f"jarvis: first words after {self.front.t_first - self.front.t_sent:.1f}s")
        log(f"jarvis (confirming): {text}")
        self.speaker.say(text)

    def _handed(self, say=""):
        """A hand-off went through: make sure a confirmation was heard, then Jarvis goes quiet."""
        self._confirm(say)
        if self.front.spoke:
            self.front.mute = True
            return f" The answer will be spoken to {OWNER} when ready. End your turn now and say nothing more."
        return f" The answer will be spoken to {OWNER} when ready. Say in one short sentence that it is underway, then stop."

    def op_start_agent(self, workspace, title, task, depth="deep", say=""):
        if SELF_OFF_RE.search(task):
            log(f"refused a hand-off that would turn Jarvis off: {task[:160]}")
            return SELF_OFF_REPLY
        if workspace not in cfg["workspaces"]:
            return f"FAILED: there is no workspace named {workspace!r}. The workspaces are: " + ", ".join(cfg["workspaces"]) + "."
        working = [a for a in self.agents.values() if a["status"] == "working"]
        if len(working) >= cfg["max_agents"]:
            return (f"FAILED: {len(working)} agents are already working, which is the limit: "
                    + ", ".join(a["title"] for a in working) + f". Tell {OWNER}, and offer to stop one or wait.")
        a = self._new_agent(workspace, title, task, depth, fg=depth == "quick")
        self.last_target = a["id"]
        log(f"jarvis -> new agent {a['n']} \"{a['title']}\" ({workspace}, {a['depth']}): {task[:400]}")
        self._brief_agent(a, heard(self.last_heard))
        return f"Agent {a['n']}, \"{a['title']}\", is working on it in the {workspace} workspace." + self._handed(say)

    def _new_agent(self, workspace, title, task, depth, fg):
        n = state["next_agent"] = state.get("next_agent", 0) + 1
        a = {"id": f"agent-{n}", "n": n, "title": title.strip() or f"number {n}", "workspace": workspace, "task": task,
             "depth": "quick" if depth == "quick" else "deep", "fg": fg, "status": "working", "started": time.time(),
             "ended": None, "result": None, "session": None, "log": [{"t": time.time(), "who": "asked", "text": task[:2000]}]}
        self.agents[a["id"]] = a
        self._save_agents()
        return a

    def _brief_agent(self, a, lead):
        """Give a new agent its task, with what the notes say about it."""
        background = ""
        vaults = cfg["workspaces"][a["workspace"]]["notes"]
        if vaults:
            found = notes_search(vaults[0], f"{a['title']} {a['task']}", k=3, need=3, timeout=4)
            if found:
                background = ("\n\nBackground from the notes, found by keyword. It may be dated or beside the point; verify what you rely on, and say so "
                              "if it contradicts what you find:\n" + "\n".join(f"- {r['title']} ({r['lib']}, {r['path']}): {' '.join(r['text'].split())[:500]}" for r in found))
                log(f"notes given to agent {a['n']}: " + ", ".join(r["title"] for r in found))
        self._agent_session(a).send(f"{lead}\nYour task, from Jarvis: {a['task']}{background}")

    def op_schedule(self, kind, title, text, when, workspace="", repeat="", depth="quick", say=""):
        workspace = workspace or jarvis_config.default_workspace(cfg)
        if kind == "task" and SELF_OFF_RE.search(text):
            log(f"refused a timed task aimed at the assistant itself: {text[:160]}")
            return SELF_OFF_REPLY
        if kind not in ("reminder", "task") or workspace not in cfg["workspaces"] or repeat not in ("",) + jarvis_schedule.REPEATS or not text.strip():
            return "FAILED: kind must be reminder or task, the workspace one of " + ", ".join(cfg["workspaces"]) + ", repeat empty, daily, weekdays or weekly, and text not empty. Nothing was set."
        try:
            due = jarvis_schedule.parse_when(when)
        except ValueError:
            return f"FAILED: could not read the time {when!r}. Use YYYY-MM-DD HH:MM (24 hour, local time) or +minutes. Nothing was set."
        if due < time.time() - 60:
            return f"FAILED: {jarvis_schedule.spoken_time(due)} is already past. Nothing was set. Check the date, or ask."
        it = self.sched.add(kind, title.strip() or kind, text.strip(), due, workspace, repeat, depth)
        done = f"Set: {self.sched.line(it)}."
        if self.front.busy():           # a call from Jarvis itself, not from the command line
            self._confirm(say)
            if self.front.spoke:
                self.front.mute = True
                return done + " It has been said aloud. End your turn now and say nothing more."
        return done

    def op_list_scheduled(self):
        return self.sched.listing()

    def op_cancel_scheduled(self, target):
        return self.sched.cancel(target)

    def op_tell_agent(self, agent, message, title="", say=""):
        if SELF_OFF_RE.search(message):
            log(f"refused a hand-off that would turn Jarvis off: {message[:160]}")
            return SELF_OFF_REPLY
        a = self._find_agent(agent, reopen=True)
        if not a:
            return "FAILED: no agent matches that. " + self.op_status()
        if title.strip() and title.strip() != a["title"]:
            log(f"agent {a['n']} \"{a['title']}\" is now \"{title.strip()}\"")
            a["title"] = title.strip()
            if a["session"]:
                a["session"].label = f"agent {a['n']} ({a['workspace']}: {a['title']})"
        self.last_target = a["id"]
        log(f"jarvis -> agent {a['n']} \"{a['title']}\": {message[:400]}")
        self._tell_agent(a, f"{heard(self.last_heard)}\nFrom Jarvis: {message}")
        return f"Passed to agent {a['n']}, \"{a['title']}\"." + self._handed(say)

    def op_copy_text(self, text, label=""):
        """Put exact text on the clipboard and show it in a banner, instead of spelling it aloud."""
        text = str(text).strip()
        if not text or len(text) > 4000:
            return "FAILED: give the exact text, up to 4000 characters."
        try:
            subprocess.run(["/usr/bin/pbcopy"], input=text, text=True, timeout=5, check=True)
            # both strings go in as arguments, never as part of the script
            subprocess.run(["/usr/bin/osascript", "-e", "on run argv", "-e", 'display notification (item 1 of argv) with title "Jarvis: on your clipboard" subtitle (item 2 of argv)',
                            "-e", "end run", "--", " ".join(text.split())[:180], " ".join(str(label).split())[:60]],
                           timeout=5, capture_output=True)
        except (subprocess.SubprocessError, OSError) as e:
            return f"FAILED: could not copy it ({e})."
        log(f"copied to the clipboard ({label or 'text'}, {len(text)} characters)")
        return "It is on the clipboard and showing in a banner on this Mac. Say so in one short sentence; do not read it out or spell it."

    def op_status(self, hours=0):
        last = lambda a: time.time() if a["status"] == "working" else (a["ended"] or a["started"])     # most recently active first
        recs = [a for a in sorted(self.agents.values(), key=last, reverse=True)
                if not hours or time.time() - last(a) < hours * 3600][:8]
        if not recs:
            return "No agent sessions are open."
        lines = [] if any(a["status"] == "working" for a in recs) else ["Nothing is working right now."]
        for a in recs:
            when = "started " + ago(a["started"]) if a["status"] == "working" else ago(a["ended"] or a["started"])
            lines.append(f"Agent {a['n']} \"{a['title']}\" ({a['workspace']}): {a['status']}, {when}"
                         + (f". It said: {a['result'][:240]}" if a["result"] else ""))
        return "\n".join(lines)

    def op_idle(self):
        """For `jarvis restart`: "idle" when a restart would cut nothing off, otherwise the reason to wait."""
        return ("learning a voice" if self.enrolling and self.enrolling["state"] in ("listening", "working")
                else "speaking" if self.speaker.audible() else "something is working" if self.any_working()
                else "a result is waiting to be read out" if self.announcements
                else "someone is talking" if self.user_speaking
                else "a reply is expected" if time.monotonic() < self.followup_until else "idle")

    # ---- learning the owner's voice (`jarvis enroll`)

    def _enroll_status(self):
        e = self.enrolling
        if not e:
            return "off"
        if e["state"] == "listening":
            return f"listening {int(e['got'])}/{int(e['need'])}"
        return f"{e['state']} {e['summary']}"

    def op_enroll_start(self):
        if self.enrolling and self.enrolling["state"] == "listening":
            return self._enroll_status()
        self._sign_off("learning a voice")
        self.enrolling = {"state": "listening", "clips": [], "got": 0.0, "need": float(cfg["enroll_seconds"]),
                          "t0": time.monotonic(), "t_last": time.monotonic(), "summary": ""}
        log("enrollment started: listening for the owner's voice")
        self.speaker.chime(CHIME_HEARD)     # a chime, not words: the reading can start at once
        return self._enroll_status()

    def op_enroll_status(self):
        return self._enroll_status()

    def op_enroll_cancel(self):
        if self.enrolling and self.enrolling["state"] == "listening":
            self.enrolling.update(state="failed", summary="cancelled", clips=[])
            log("enrollment cancelled")
        return self._enroll_status()

    def op_enroll_text(self):
        return ENROLL_TEXT

    def op_voice(self, forget=False):
        if forget:
            self.voiceprint.forget()
            log("voiceprint forgotten")
        return self.voiceprint.describe()

    def _enroll_take(self, pcm, seconds):
        """One stretch of speech heard during enrollment. Audio is held in memory only until the voiceprint is made."""
        e = self.enrolling
        if seconds < 1.5:
            return
        log(f"enrollment: heard {seconds:.1f}s of speech ({len(pcm) / 2 / SR:.1f}s clip)")
        e["clips"].append(pcm)
        e["got"] += seconds
        e["t_last"] = time.monotonic()
        if e["got"] >= e["need"]:
            self._enroll_finish()

    def _enroll_finish(self):
        e = self.enrolling
        if not e or e["state"] != "listening":
            return
        e["state"] = "working"
        clips, e["clips"] = e["clips"], []
        try:
            e["summary"] = self.voiceprint.enroll(clips)
            e["state"] = "done"
            log("enrollment done: " + e["summary"])
            self.speaker.chime(CHIME_DONE)
            self.speaker.say("Got it. I know your voice now.")
        except ValueError as err:
            e.update(state="failed", summary=str(err))
            log(f"enrollment failed: {err}")
            self.speaker.chime(CHIME_ERROR)
            self.speaker.say("I did not hear enough to learn your voice. Please try again.")

    def _enroll_tick(self, now):
        """Called once a second: finish early if the reading has stopped, or give up after three minutes."""
        e = self.enrolling
        if not e or e["state"] != "listening" or self.user_speaking:
            return
        if e["got"] >= 10 and now - e["t_last"] > 6:      # the reading is finished: use what was heard
            self._enroll_finish()
        elif now - e["t0"] > 180:
            e.update(state="failed", summary="timed out before enough speech was heard", clips=[])
            log("enrollment timed out")
            self.speaker.chime(CHIME_ERROR)

    def _close_agent(self, a, why):
        """Close one agent session: stop it, write it to the journal, take it off the list. Its conversation
        stays on disk, and the journal line says how to pick it up again."""
        sess, a["session"] = a["session"], None
        conversation = state.get("sessions", {}).get(a["id"])
        if sess:
            sess.on_done = lambda *_: None      # it is closed: nothing more from it is announced
            sess.reset()
        state.get("sessions", {}).pop(a["id"], None)
        entry = {k: v for k, v in a.items() if k not in ("session", "fg", "announced", "status")}
        entry.update(closed=time.time(), why=why, last_status=a["status"], conversation=conversation,
                     dir=str(cfg["workspaces"].get(a["workspace"], {}).get("dir", "")))
        try:
            JOURNAL_DIR.mkdir(mode=0o700, exist_ok=True)
            with open(os.open(JOURNAL_DIR / (time.strftime("%Y-%m") + ".jsonl"), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600), "a") as f:
                f.write(json.dumps(entry) + "\n")
        except OSError as e:
            log(f"could not write the journal ({e!r}); agent {a['n']} stays open")
            if conversation:
                state.setdefault("sessions", {})[a["id"]] = conversation
            return False
        self.agents.pop(a["id"], None)
        self.announcements = collections.deque(x for x in self.announcements if x[0] != a["id"])
        if self.last_target == a["id"]:
            self.last_target = "jarvis"
        log(f"closed agent {a['n']} \"{a['title']}\" ({why}); it is in the journal")
        if not self.dry:
            notes_file(entry)
        return True

    def _close_done(self):
        """Close sessions whose work is done: finished, heard, and quiet since."""
        now, closed = time.time(), 0
        for a in list(self.agents.values()):
            if a["status"] == "working" or not a.get("announced", True) or self.reading == a["id"] or self._left_running(a):
                continue
            if a["id"] in (self.reply_to, self.last_target) and time.monotonic() < self.followup_until:
                continue        # the owner may be about to answer it
            limit = cfg["agent_question_minutes"] if a["status"] == "waiting for an answer" else cfg["agent_close_minutes"]
            quiet = now - (a.get("ended") or a["started"])
            if limit and quiet >= limit * 60:
                closed += self._close_agent(a, "work done" if a["status"] != "waiting for an answer" else "its question went unanswered")
        if closed:
            self._save_agents()

    def op_end_agent(self, target):
        """End sessions Jarvis started, now: stop the agent if it is working and close its session into the journal."""
        if str(target).lower().strip() in ("all", "everything", "all of them", "all sessions", "all agents"):
            picked = list(self.agents.values())
            if not picked:
                return "There were no agent sessions open."
        else:
            a = self._find_agent(target)
            if not a:
                return "FAILED: no open agent session matches that. " + self.op_status()
            picked = [a]
        done = [a for a in picked if self._close_agent(a, "asked to be ended")]
        self._save_agents()
        names = ", ".join(f'"{a["title"]}"' for a in done)
        return (f"Ended {len(done)} agent session(s): {names}. "
                + (f"{len(self.agents)} other session(s) still open." if self.agents else "No agent sessions are open now.") + " You yourself keep running.")

    def op_recall(self, query="", days=7):
        """Closed sessions from the journal that match the words in `query` (all of the recent ones if empty)."""
        words = [w for w in re.findall(r"[a-z0-9']+", str(query).lower()) if len(w) > 2 and w not in ("the", "and", "what", "did", "about", "agent", "session", "earlier", "tell", "told", "say", "said", "was", "for", "with")]
        hits = []
        for e in self._journal(max(1, min(int(days or 7), 90))):
            text = " ".join([e["title"], e.get("task") or "", e.get("result") or ""] + [x["text"] for x in e.get("log", [])]).lower()
            score = sum(w in text for w in words) + 2 * sum(w in e["title"].lower() for w in words)
            if not words or score:
                hits.append((score, e))
        hits = [e for _, e in sorted(hits, key=lambda x: (-x[0], -x[1]["closed"]))][:6]
        noted = notes_search("all", str(query), k=3, need=2) if words and not self.dry else []
        notes = ("\nFrom the notes:\n" + "\n".join(f"- {r['title']} ({r['lib']}" + (f", updated {r['updated']}" if r["updated"] else "") + f"): {' '.join(r['text'].split())[:600]}"
                                                   for r in noted)) if noted else ""
        talks = []
        for e in self._talks(max(1, min(int(days or 7), 90))) + ([{"id": "now", "closed": time.time(), "log": self.front_log[:-1]}] if len(self.front_log) > 1 else []):
            lines_ = [x for x in e.get("log", []) if any(w in x["text"].lower() for w in words)] if words else e.get("log", [])[-4:]
            if lines_:
                talks.append((sum(w in " ".join(x["text"] for x in e["log"]).lower() for w in words), e, lines_))
        talks = sorted(talks, key=lambda x: (-x[0], -x[1]["closed"]))[:2]
        if talks:
            notes = ("\nFrom talks with you directly (these have no agent to reopen; answer from what is here):\n" + "\n".join(
                f"- {'Earlier in this conversation' if e['id'] == 'now' else time.strftime('%A %b %-d, %-I:%M %p', time.localtime(e['log'][0]['t']))}: "
                + " | ".join((f"{OWNER} said: " if x["who"] == "asked" else "You said: ") + " ".join(x["text"].split())[:260] for x in lines_[:6]) for _, e, lines_ in talks)) + notes
        log(f"recall \"{str(query)[:80]}\": " + (", ".join(f'{e["n"]} "{e["title"]}"' for e in hits) or "nothing") + (f"; {len(talks)} talk(s)" if talks else ""))
        if not hits:
            return (("Nothing in the journal of closed agent sessions matches that." if not talks else "No closed agent session matches that.")
                    + (" Open sessions: " + self.op_status() if self.agents else "") + notes)
        out = []
        for e in hits:
            asked = [x["text"] for x in e.get("log", []) if x["who"] == "asked"] or [e.get("task") or ""]
            out.append(f'Agent {e["n"]} "{e["title"]}" ({e["workspace"]}), closed {time.strftime("%A %b %-d, %-I:%M %p", time.localtime(e["closed"]))}. '
                       f'Asked: {asked[0][:220]}' + (f' (and {len(asked) - 1} follow-up(s), the last: {asked[-1][:160]})' if len(asked) > 1 else "")
                       + f'. It last said: {(e.get("result") or "nothing")[:500]}')
        return "\n".join(out) + "\nTo get more from one of these, tell_agent it by title or number: that reopens it with its memory." + notes

    def op_sessions(self, clear=False):
        """For `jarvis sessions`: what is open and what closed lately. `jarvis sessions clear` closes everything open."""
        if clear:
            return self.op_end_agent("all")
        recent = self._journal(1)
        lines = [f"Open: {len(self.agents)}"] + ["  " + l for l in (self.op_status().split("\n") if self.agents else ["none"])]
        lines += [f"Closed in the last day: {len(recent)}"] + [
            f'  Agent {e["n"]} "{e["title"]}" ({e["workspace"]}): closed {ago(e["closed"])}, {e.get("why", "")}' for e in recent[:25]]
        return "\n".join(lines)

    # ---- talks with Jarvis itself. Agent sessions go to the journal; these are kept here, can be recalled, and (with notes
    # on) are handed to the notes program, which decides whether anything in them is worth filing.

    def _talk(self, who, text):
        if not text:
            return
        self.front_log.append({"t": time.time(), "who": who, "text": text[:2000]})
        del self.front_log[:-80]
        state["front_log"] = self.front_log
        save_state()

    def _file_talk(self, final=True):
        """Write this conversation to the talks file and hand it to the notes program. With final, start a new one."""
        log_, said = list(self.front_log), [x for x in self.front_log if x["who"] == "asked"]
        if final:
            self.front_log = []
            state["front_log"] = []
        worth = len(said) >= 2 or any(x["who"] == "answered" and len(x["text"]) >= 80 for x in log_)
        if not said or not worth:
            return "Nothing worth noting in this conversation yet."
        entry = {"id": f"talk-{int(log_[0]['t'])}", "kind": "talk", "n": 0, "title": "Talk with Jarvis", "workspace": "jarvis",
                 "started": log_[0]["t"], "ended": log_[-1]["t"], "closed": time.time(), "log": log_}
        try:
            TALKS_DIR.mkdir(mode=0o700, exist_ok=True)
            with open(os.open(TALKS_DIR / (time.strftime("%Y-%m") + ".jsonl"), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600), "a") as f:
                f.write(json.dumps(entry) + "\n")
        except OSError as e:
            log(f"talk not written: {e!r}")
        log(f"talk with Jarvis kept ({len(said)} turns)")
        notes_file(entry)
        return "Noted. The notes program is filing what belongs in the notes."

    def _talks(self, days):
        """Talks with Jarvis from the last `days`, newest first (the latest record of each)."""
        out, seen, since = [], set(), time.time() - days * 86400
        for f in sorted(TALKS_DIR.glob("*.jsonl"), reverse=True) if TALKS_DIR.is_dir() else []:
            try:
                lines = f.read_text().splitlines()
            except OSError:
                continue
            for line in reversed(lines):
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if e.get("closed", 0) >= since and e["id"] not in seen:
                    seen.add(e["id"])
                    out.append(e)
        return out

    def op_save_talk(self):
        """The owner asked for this conversation to be noted now, not when it closes."""
        return self._file_talk(final=False)

    def _fresh_front(self, why):
        """Close Jarvis's own conversation and warm up a new one. Agents keep theirs."""
        self._file_talk()
        self.front.reset()
        state["front_used"] = 0
        save_state()
        self.front_fresh = True
        log(f"jarvis: closed its own conversation ({why}); the next request opens a new one")
        if not self.dry:
            self.front.start()

    def op_stop(self, target):
        if str(target).lower().strip() in ("all", "everything"):
            n = sum(1 for a in self.agents.values() if a["session"] and a["session"].interrupt())
            return f"Stopped {n} working agent(s)."
        a = self._find_agent(target)
        if not a:
            return "FAILED: no agent matches that. " + self.op_status()
        return (f"Stopped agent {a['n']}, \"{a['title']}\"." if a["session"] and a["session"].interrupt()
                else f"Agent {a['n']}, \"{a['title']}\", was not working ({a['status']}).")

    # ---- hearing

    def transcribe(self, pcm):
        if self.whisper is None:
            import mlx_whisper
            self.whisper = mlx_whisper
        audio = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
        r = self.whisper.transcribe(audio, path_or_hf_repo=cfg["whisper_model"], language=cfg["language"], temperature=0.0,
                                    condition_on_previous_text=False, verbose=None)
        keep = [s["text"].strip() for s in r.get("segments", [])
                if s.get("no_speech_prob", 0) < 0.6 and s.get("avg_logprob", 0) > -1.0]
        return " ".join(k for k in keep if k).strip()

    def handle_utterance(self, pcm, t_start, over=False, spoken=None):
        """`over` means some of this was said while Jarvis was speaking, so it may contain leftover echo.
        `spoken` is how many seconds of it were actual speech."""
        spoken = len(pcm) / 2 / SR if spoken is None else spoken
        self.voice_hint = ""
        text = self.transcribe(pcm)
        if not text:
            return
        m = WAKE_RE.match(text) or (over and WAKE_ANY.search(text))
        answering, window = False, None     # window: the follow-up deadline this was heard in, when it had no name
        if m:
            cmd, target = text[m.end():].strip(" ,.!?:;-"), "jarvis"      # the name always reaches Jarvis
            if self.voiceprint.ready():     # the name is honoured from any voice; the score is logged only for tuning
                score = self.voiceprint.match(pcm)
                if score is not None:
                    log(f"voice match {score:.2f} ({spoken:.1f}s of speech, name used)")
            if not cmd and self.asked and t_start <= self.followup_until and AGREED_RE.match(text):
                cmd, answering = WAKE_ANY.sub("", text).strip(" ,.!?:;-"), True      # "all right, Jarvis" as the answer to a question is a yes
            if self.speaker.audible():
                self.interrupt_speech()
        elif over:      # leftover echo, or talk without the name while Jarvis was speaking
            score = self.voiceprint.match(pcm) if self.voiceprint.ready() and spoken >= cfg["voice_min_seconds"] else None
            recent = time.monotonic() - self.last_turn_at <= cfg["talkover_recent_seconds"]
            theirs = (cfg["talkover"] and not self.asleep and recent and score is not None and score >= cfg["talkover_match"]
                   and spoken >= cfg["talkover_min_seconds"] and not FILLER_RE.match(text))
            if not theirs:     # the score is logged so the cutoffs can be tuned from real use
                log(f"sound while speaking had no wake name: ignored ({len(pcm) / 2 / SR:.1f}s"
                    + (f"; voice match {score:.2f}" if score is not None else "") + ("" if recent else "; not in a conversation") + ")")
                return
            # Talked over in the middle of a conversation: dropping it would leave the owner asking "did you get that".
            log(f"said over speech without the name, in the owner's voice (match {score:.2f}, {spoken:.1f}s): taken as a turn")
            if self.speaker.audible():
                self.interrupt_speech()
            self.voice_hint = "; said while you were still talking, so it may include an echo of your own words"
            cmd, target = text, "jarvis"
            answering = self.asked
            window = time.monotonic()                           # no name: Jarvis decides whether it was meant for it
        elif not self.asleep and t_start <= self.followup_until:
            if FILLER_RE.match(text) and not self.asked:        # "mmm", "hmm": not a request, and the window stays open
                log("a hum with no words ignored")
                return
            if self.voiceprint.ready():     # no name: is this the owner's voice at all?
                score = self.voiceprint.match(pcm)
                if score is not None and score < self.voiceprint.reject_below():
                    if spoken >= cfg["voice_min_seconds"]:
                        log(f"speech with no name in another voice ignored ({spoken:.1f}s, match {score:.2f})")
                        return
                    self.voice_hint = "; too short to tell whose voice it was"
                elif score is not None and score < self.voiceprint.reject_below() + 0.12:
                    self.voice_hint = f"; the voice is only a weak match for {OWNER}'s"
                if score is not None:
                    log(f"voice match {score:.2f} ({spoken:.1f}s of speech)")
            cmd, target = text, (self.reply_to if cfg["direct_followups"] else "jarvis")
            answering = self.asked                              # "no thanks" may be an answer, so the model decides
            window = self.followup_until                        # no name: Jarvis decides whether it was meant for it
        else:
            why = ("asleep" if self.asleep else "something is working, so the name is needed"
                   if self.front.busy() or self._waiting_on() else "no follow-up window open")
            log(f"speech without the wake name ignored ({len(pcm) / 2 / SR:.1f}s; {why})")
            return
        self.followup_until = 0.0
        with self.flock:
            held, self.held = self.held, None
        if held:                          # the rest of a sentence that paused in the middle
            cmd = f"{held[0]} {cmd}".strip()
            target = target if m else held[1]
            m = m or held[2]
            window = None if m else held[3]

        if self.asleep:
            if WAKEUP_RE.match(cmd):
                self.asleep = False
                log("you: wake up")
                self.speaker.chime(CHIME_HEARD)
                self.speaker.say("I'm listening again.")
            return
        if not cmd:                       # just the name: listen for the request next
            log("wake name heard, waiting for the request")
            self.speaker.chime(CHIME_HEARD)
            self.reply_to = "jarvis"
            self.followup_until = time.monotonic() + cfg["followup_seconds"] + 0.5
            return
        if not answering and self._signed_off(cmd):
            self._sign_off(f'said "{cmd[:60]}"')
            self.speaker.chime(CHIME_DONE)
            return
        if DANGLING_RE.search(cmd):       # "..., and" then a pause: mid-sentence, so wait for the rest
            log("that trailed off; waiting a moment for the rest")
            with self.flock:
                self.held, self.held_until = (cmd, target, bool(m), window), time.monotonic() + cfg["unfinished_seconds"]
            self.followup_until = self.held_until
            return
        self._dispatch(target, cmd, window)

    def _signed_off(self, text):
        """True when all that was said was a sign-off ("that'll be all, Jarvis, thank you", "bye")."""
        text = WAKE_ANY.sub(" ", text)
        return bool(SIGNOFF_RE.match(text) and HAS_CLOSE_RE.search(text))

    def _sign_off(self, why):
        """Stop taking follow-ups. Nothing more is heard as a request until the name is said."""
        with self.flock:
            self.awaiting_followup, self.held = False, None
        self.followup_until = 0.0
        if why.startswith("said"):
            self.sched.owner_spoke()
        if state.get("front_used"):
            state["front_signed_off"] = True
            save_state()
        log(f"signed off ({why}): listening only for the name now")

    def _send_held(self):
        with self.flock:
            held, self.held = self.held, None
        if held:
            self.followup_until = 0.0
            self._dispatch(held[1], held[0], None if held[2] else held[3])

    def _dispatch(self, target, cmd, window=None):
        log(f"you -> {target}: {cmd}" + (" (no name)" if window is not None else ""))
        self.speaker.silent_until = 0.0     # someone spoke: whatever a silent test was doing, they get a voice
        self.last_turn_at = time.monotonic()
        self.sched.owner_spoke()
        if STOP_RE.match(cmd):
            self.hush()
            self.speaker.chime(CHIME_DONE)
        elif SLEEP_RE.match(cmd):
            self.asleep = True
            self.speaker.chime(CHIME_DONE)
            self.speaker.say("Going quiet. Say my name and wake up when you want me back.")
        elif NEW_RE.match(cmd):
            self.speaker.stop()
            self._file_talk()
            self.front.reset()
            self.notes.clear()
            self.speaker.chime(CHIME_HEARD)
            self.speaker.say("Fresh start. What do you need?")
            self._open_followup("jarvis", "?")
        elif self.dry:
            log("(dry run: not sent)")
        else:
            self.last_heard = cmd
            if window is None or target != "jarvis":
                self.speaker.chime(CHIME_HEARD)     # no chime for words that may not have been meant for Jarvis
            self.turn_event.clear()
            self.route(target, cmd, window)

    def route(self, target, cmd, window=None):
        a = self.agents.get(target)
        if a:       # a follow-up with no name, to the agent that just spoke
            self.last_target = a["id"]
            self._note(f'{OWNER} answered agent {a["n"]} "{a["title"]}" directly: "{cmd}"')
            self._tell_agent(a, heard(cmd))
        else:
            mark = ""
            if window is not None:
                spoke = self.agents.get(self.reply_to)
                who = f'agent {spoke["n"]} "{spoke["title"]}"' if spoke else "you"
                mark = f"(no name; heard after {who} spoke" + (" and asked a question" if self.asked else "") + self.voice_hint + ") "
                self.before = (self.last_target, window)
                self.acted = False
            else:
                self.before = None
            self.last_target = "jarvis"
            if self.front_fresh:
                self.front_fresh = False
                self.notes.insert(0, "New conversation: your earlier one was closed after a quiet spell and you remember nothing from it. "
                                     "Agent sessions open now: " + self.op_status(cfg["roster_hours"]).replace("\n", " | ")
                                     + " Closed lately (tell_agent reopens one with its memory; recall shows what it found): "
                                     + (", ".join(f'{e["n"]} "{e["title"]}"' for e in self._journal(cfg["roster_hours"] / 24)[:12]) or "none") + ".")
            state["front_used"], state["front_signed_off"] = time.time(), False
            save_state()
            notes, self.notes = "".join(f"[{n}]\n" for n in self.notes + self.sched.unheard_notes()), []
            self.front.send(f"{notes}[{time.strftime('%A, %B %-d, %Y, %-I:%M %p %Z')}] {mark}{cmd}")
            self._talk("asked", cmd)

    def _cut_speech(self, lag=0.0):
        """Stop talking and note how far the speech got, so that "continue" picks up where the hearing stopped."""
        text, cut = self.speaker.stop(lag)
        if cut:
            tail = " ".join(text.split()[-25:])
            self._note(f"{OWNER} cut off what was being read aloud. "
                       + (f'The last words heard were: "{tail}". Nothing after that was heard.' if tail else "None of it was heard."))
            log("speech cut off after: " + (tail[-90:] or "(nothing heard)"))

    def interrupt_speech(self):
        """The name was said while Jarvis was talking: stop talking and listen."""
        self._cut_speech(lag=0.7)       # about how long the name takes to say and be recognised
        self.front.interrupt()
        self.hold_until = time.monotonic() + cfg["followup_seconds"] + 2

    def _step_away(self, who):
        """Another program started recording (a call): free the microphone at once and say nothing until it ends."""
        self.away, self.away_since = who, time.time()
        MIC_AWAY.set()
        self.speaker.hold.set()
        if self.speaker.helper is not None:
            self.speaker.helper.stop_process()      # this is what gives the other program a clean microphone
        log(f"{who} is using the microphone: let go of it; not listening or speaking until it is free again")
        if self.speaker.talking():
            self._cut_speech()
        else:
            self.speaker.stop()
        self.followup_until, self.user_speaking = 0.0, False

    def _come_back(self):
        who, self.away = self.away, None
        self.mic_epoch += 1
        MIC_AWAY.clear()
        h = self.speaker.helper
        if h is not None:               # the listening loop starts the helper again; wait so speech goes through it
            for _ in range(80):
                if h.alive() and h.ready.is_set():
                    break
                time.sleep(0.1)
        held = time.time() - self.away_since
        log(f"the microphone is free again ({who} had it for {f'{held:.0f} s' if held < 90 else f'{held / 60:.0f} min'}): listening for the name")
        if not self.speaker.audible() and time.time() - self.away_since >= cfg["mic_chime_seconds"]:
            self.speaker.chime(CHIME_HEARD, quiet=True)
        self.speaker.hold.clear()

    def _mic_loop(self):
        free_since = None
        while True:
            time.sleep(0.15)
            try:
                who = self.micwatch.others()
                if who and not self.away:
                    free_since = None
                    self._step_away(who)
                elif self.away and who:
                    free_since, self.away = None, who
                elif self.away:
                    free_since = free_since or time.monotonic()
                    if time.monotonic() - free_since >= cfg["mic_return_seconds"]:
                        free_since = None
                        self._come_back()
            except Exception as e:
                log(f"microphone hand-over error: {e!r}")
                time.sleep(2)

    def op_mic(self):
        """For `jarvis status`: what Jarvis is doing with the microphone."""
        if self.away:
            return f"on a call: {self.away} is using the microphone, so Jarvis has let go of it and will say nothing until it ends"
        if self.micwatch is None:
            return "listening (not watching for calls)"
        return "asleep until you say the name and \"wake up\"" if self.asleep else "listening for the name"

    def op_heard(self, text, quiet=False):
        """A typed request (`jarvis ask "..."`), treated exactly like a spoken one that started with the name.
        With quiet (`jarvis ask --quiet`), nothing is said aloud for the next five minutes or until someone next speaks,
        so a test does not answer out loud to whoever is in the room."""
        self.last_heard = text.strip()
        self.speaker.silent_until = time.monotonic() + 300 if quiet else 0.0
        log(f"you (typed{', silent' if quiet else ''}) -> jarvis: {self.last_heard}")
        self.followup_until = 0.0
        self.route("jarvis", self.last_heard)
        return "sent"

    def hush(self, *_):
        """Stop talking and cancel what the owner is waiting on. Background agents carry on."""
        self._cut_speech()
        self.front.interrupt()
        a = self._waiting_on()
        if a and a["session"]:
            a["session"].interrupt()

    def any_working(self):
        return self.front.busy() or any(a["status"] == "working" or self._left_running(a) for a in self.agents.values())

    def shutdown(self):
        for s in [self.front] + [a["session"] for a in self.agents.values() if a["session"]]:
            s.shutdown()
        CONTROL_SOCK.unlink(missing_ok=True)

    def run(self, chunks):
        """chunks yields (pcm_bytes, capture_time); 512 samples of 16 kHz mono int16 each."""
        from pysilero_vad import SileroVoiceActivityDetector
        vad = SileroVoiceActivityDetector()
        pre = collections.deque(maxlen=int(0.4 / CHUNK_SECONDS))
        end_chunks = int(cfg["end_silence"] / CHUNK_SECONDS)
        max_chunks = int(cfg["max_utterance"] / CHUNK_SECONDS)
        peek_window = int(2.5 / CHUNK_SECONDS)      # while the owner may be talking over Jarvis, look at this much
        buf, voiced, silence, in_speech, t_start, over, next_peek, peeks, loud = [], 0, 0, False, 0.0, False, 0, 0, 0
        epoch = self.mic_epoch
        for pcm, t_cap in chunks:
            if epoch != self.mic_epoch:     # the microphone was let go for a call: drop what was half heard before it
                epoch = self.mic_epoch
                vad.reset()
                pre.clear()
                buf, voiced, silence, in_speech, over = [], 0, 0, False, False
            self.user_speaking = in_speech and not over
            speaking = self.speaker.audible() or t_cap <= self.speaker.last_end + 0.3
            if speaking and not self.barge:
                if in_speech or pre:      # no echo cancelling: never listen to our own voice
                    vad.reset()
                    pre.clear()
                    buf, voiced, silence, in_speech = [], 0, 0, False
                continue
            p = vad.process_chunk(pcm)
            if not in_speech:
                pre.append((pcm, t_cap))
                voiced = voiced + 1 if p >= cfg["vad_threshold"] else 0
                if voiced >= 3:
                    in_speech, silence, over = True, 0, self.speaker.talking()
                    t_start = pre[0][1]
                    buf = [c for c, _ in pre]
                    next_peek, peeks, loud = len(buf) + 8, 0, voiced
                    pre.clear()
            else:
                buf.append(pcm)
                loud += p >= cfg["vad_threshold"]
                if self.speaker.talking():
                    over = True
                    # The owner may be talking over Jarvis. Do not wait for the end: look for the name
                    # every third of a second and stop talking the moment it is heard.
                    if len(buf) >= next_peek:
                        next_peek, peeks = len(buf) + 10, peeks + 1
                        if WAKE_ANY.search(self.transcribe(b"".join(buf[-peek_window:]))):
                            log(f"the name was said over speech: stopped talking to listen (check {peeks}, {len(buf) * CHUNK_SECONDS:.1f}s after the sound began)")
                            self.interrupt_speech()
                            buf = buf[-peek_window:]
                silence = silence + 1 if p < cfg["vad_threshold"] * 0.7 else 0
                if silence >= end_chunks or len(buf) >= max_chunks:
                    utterance = b"".join(buf)
                    was_over = over
                    buf, voiced, silence, in_speech, over = [], 0, 0, False, False
                    vad.reset()
                    if self.enrolling and self.enrolling["state"] != "done" and self.enrolling["state"] != "failed":
                        if not was_over and self.enrolling["state"] == "listening":
                            self._enroll_take(utterance, loud * CHUNK_SECONDS)
                        continue    # nothing said while learning a voice is treated as a request
                    if loud < 8 and not was_over and t_start > self.followup_until:
                        continue    # a click or a cough: too short to hold the name, so not worth transcribing
                    self.handle_utterance(utterance, t_start, was_over, loud * CHUNK_SECONDS)


MIC_WARNED = DATA / "mic_warned"


def default_audio_devices():
    """CoreAudio ids of the current default (input, output) devices, or None if unreadable."""
    try:
        import ctypes
        import struct

        class Addr(ctypes.Structure):
            _fields_ = [("selector", ctypes.c_uint32), ("scope", ctypes.c_uint32), ("element", ctypes.c_uint32)]

        ca = ctypes.CDLL("/System/Library/Frameworks/CoreAudio.framework/CoreAudio")
        code = lambda s: struct.unpack(">I", s.encode())[0]
        ids = []
        for selector in ("dIn ", "dOut"):
            addr, dev, size = Addr(code(selector), code("glob"), 0), ctypes.c_uint32(0), ctypes.c_uint32(4)
            if ca.AudioObjectGetPropertyData(ctypes.c_uint32(1), ctypes.byref(addr), ctypes.c_uint32(0), None,
                                             ctypes.byref(size), ctypes.byref(dev)) != 0:
                return None
            ids.append(dev.value)
        return tuple(ids)
    except Exception:
        return None


def mic_chunks(speaker, busy=lambda: False):
    """The plain microphone (no echo cancelling). Closed while another program is recording, opened again after."""
    while True:
        while MIC_AWAY.is_set():
            time.sleep(0.2)
        yield from _mic_stream(speaker, busy)


def _mic_stream(speaker, busy):
    q = queue.Queue()

    def cb(indata, frames, t, status):
        q.put((bytes(indata), time.monotonic()))

    with sd.RawInputStream(samplerate=SR, blocksize=512, channels=1, dtype="int16", callback=cb) as stream:
        log(f"listening on: {sd.query_devices(stream.device, 'input')['name']}")
        zeros, checked, n, devices = 0, False, 0, default_audio_devices()
        while True:
            try:
                pcm, t_cap = q.get(timeout=6)
            except queue.Empty:
                # the audio stream stalled (sleep/wake, device unplugged): let launchd restart us
                log("no audio for 6s; exiting so the service restarts")
                os._exit(75)
            if MIC_AWAY.is_set():
                return              # leaving the `with` closes the microphone
            n += 1
            if n % 64 == 0 and devices and not busy() and not speaker.audible():
                now = default_audio_devices()
                if now and now != devices:
                    # headphones connected or removed: restart to follow the new default mic and speakers
                    log("default audio device changed; exiting so the service restarts on the new one")
                    os._exit(75)
            if not checked:
                # a real microphone always has a noise floor; pure zeros means macOS is withholding it
                if any(pcm):
                    checked = True
                    MIC_WARNED.unlink(missing_ok=True)
                else:
                    zeros += 1
                    if zeros == 100:
                        log("the microphone is delivering pure silence: microphone permission is probably not granted "
                            "(System Settings > Privacy & Security > Microphone)")
                        if not MIC_WARNED.exists():
                            MIC_WARNED.touch()
                            speaker.say("I can't hear the microphone yet. Please allow microphone access for Python in System Settings, under Privacy and Security.")
                    elif zeros >= 600:
                        while speaker.audible():
                            time.sleep(0.2)
                        os._exit(75)    # restart so a newly granted permission takes effect
            yield pcm, t_cap


def helper_chunks(helper):
    """Microphone audio from the echo-cancelling helper. If the helper stops (headphones in or out,
    sleep and wake) it is started again; if that fails the service exits and launchd restarts it.
    While another program is recording (MIC_AWAY) the helper is kept stopped, so the microphone is free."""
    let_go = not helper.alive()         # true when the helper is down on purpose, so starting it is not a fault
    while True:
        if MIC_AWAY.is_set():
            if helper.alive():
                helper.stop_process()
            let_go = True
            time.sleep(0.2)
            continue
        if not helper.alive():
            if not let_go:
                log("audio helper stopped; starting it again")
                time.sleep(1.0)
                if MIC_AWAY.is_set():
                    continue
            let_go = False
            with helper.pcm.mutex:
                helper.pcm.queue.clear()        # sound and end markers from before
            if not helper.start():
                if MIC_AWAY.is_set():
                    continue                    # it was stopped on purpose while starting
                log("audio helper would not start; exiting so the service restarts")
                os._exit(75)
            continue
        try:
            data, t_cap = helper.pcm.get(timeout=6)
        except queue.Empty:
            if not MIC_AWAY.is_set():
                log("no audio from the helper for 6s")
                helper.stop_process()
                try:
                    helper.proc.wait(3)
                except Exception:
                    pass
            continue
        if data is None:
            if t_cap is helper.proc:            # this helper ended (not one that was already replaced)
                try:
                    helper.proc.wait(3)
                except Exception:
                    pass
            continue
        if MIC_AWAY.is_set():
            continue                            # sound caught while letting go
        yield data, t_cap


def wav_chunks(path):
    import soundfile as sf
    audio, sr = sf.read(path, dtype="float32", always_2d=True)
    audio = audio.mean(axis=1)
    if sr != SR:
        n = int(len(audio) * SR / sr)
        audio = np.interp(np.linspace(0, len(audio), n, endpoint=False), np.arange(len(audio)), audio)
    audio = np.concatenate([audio, np.zeros(SR * 2, dtype=np.float32)])   # trailing quiet ends the utterance
    pcm = (np.clip(audio, -1, 1) * 32767).astype(np.int16)
    for i in range(0, len(pcm) - 511, 512):
        yield pcm[i:i + 512].tobytes(), time.monotonic()


def service_running():
    """Is a Jarvis answering on this JARVIS_HOME's control socket?"""
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(2)
        try:
            s.connect(str(CONTROL_SOCK))
            s.sendall(b'{"op": "idle"}\n')
            return bool(s.recv(1))
        except OSError:
            return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--wav", help="run a wav file through the listener instead of the microphone")
    ap.add_argument("--text", help="send a typed request to Jarvis")
    ap.add_argument("--dry", action="store_true", help="do not send anything to Claude")
    ap.add_argument("--silent", action="store_true", help="log replies instead of speaking them")
    a = ap.parse_args()

    if (a.text or a.wav) and service_running():
        sys.exit("Jarvis is running, and a second one would take over its connection. Use: jarvis ask --quiet \"...\"")
    j = Jarvis(speak=not a.silent, dry=a.dry)
    threading.Thread(target=j._control_server, daemon=True).start()
    threading.Thread(target=j._background, daemon=True).start()
    threading.Thread(target=j._resume_cut_off, daemon=True).start()
    if a.text or a.wav:
        try:
            if a.text:
                for line in a.text.split("||"):         # "first || second" sends two requests in turn
                    j.last_heard = line.strip()
                    log(f"you -> jarvis: {j.last_heard}")
                    j.route("jarvis", j.last_heard)
                    quiet = 0.0
                    while quiet < 2.5:                  # wait until everyone has finished
                        time.sleep(0.5)
                        quiet = 0.0 if j.any_working() or j.speaker.audible() or j.announcements else quiet + 0.5
            else:
                j.run(wav_chunks(a.wav))
                while j.any_working() or j.speaker.audible():
                    time.sleep(0.5)
        finally:
            j.shutdown()
        return

    PID_PATH.write_text(str(os.getpid()))
    signal.signal(signal.SIGUSR1, j.hush)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    log(f"jarvis starting; wake words {cfg['wake_words']}; jarvis on {cfg['jarvis_model']}; "
        f"workspaces {list(cfg['workspaces'])}; agent permissions {cfg['permission_mode']}")
    j.front.start()      # warm, so the first request does not wait on a cold start
    j.transcribe(np.zeros(SR, dtype=np.int16).tobytes())     # load the speech model before listening
    helper = AudioHelper() if cfg["echo_cancel"] and AudioHelper.BIN.exists() else None
    j.speaker.helper = helper
    if cfg["yield_mic"] and MicWatch.BIN.exists():
        j.micwatch = MicWatch(lambda: {os.getpid()} | ({helper.proc.pid} if helper is not None and helper.proc is not None else set()))
        if not j.micwatch.start():
            log("the microphone watcher gave no answer; carrying on without knowing whether a call is running")
        who = j.micwatch.others()
        if who:                 # a call is already going: do not touch the microphone
            j._step_away(who)
        threading.Thread(target=j._mic_loop, daemon=True).start()
    if helper is not None and (MIC_AWAY.is_set() or helper.start() or MIC_AWAY.is_set()):
        j.barge = True
        chunks = helper_chunks(helper)
        log("echo cancelling is on: say the name to interrupt")
    else:
        if helper is not None:
            log("audio helper did not start; running without echo cancelling")
            helper.stop_process()
            j.speaker.helper = None
        chunks = mic_chunks(j.speaker, j.any_working)
    j.speaker.chime(CHIME_HEARD)
    try:
        j.run(chunks)
    except KeyboardInterrupt:
        pass
    finally:
        j.shutdown()
        if j.speaker.helper is not None:
            j.speaker.helper.stop_process()
        PID_PATH.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
