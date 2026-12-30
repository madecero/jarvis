# How it works

```
microphone ─> echo cancelling ─> speech or not? ─> words ─> the name? your voice? ─> Jarvis (front model)
              (macOS)            (Silero)          (Whisper)                          │        │
                                                                                      │        └─> agent, agent, ...
speaker   <─ voice (Kokoro) <─────────────────────────────────────────────────────────┴──────────────┘
```

Everything to the left of the front model runs on the Mac.

**Two kinds of Claude session.** The front model is small and fast. It has no files, shell, or web access, only the tools in `jarvis_tools.py`: start an agent, message
one, recall, remind, stop. Agents are ordinary headless Claude Code sessions in a workspace folder. This keeps
answers quick, and it means the part that hears the room can do little by itself except ask an agent and copy text to the clipboard.

**Knowing who is being spoken to.** Speech counts when it starts with the name. After Jarvis speaks there is a short time when the name is not needed. In that time the
front model may answer `[ignore]` to speech that was meant for someone else. With a voiceprint, longer speech in a clearly different voice is dropped before that.

**Talking over it.** A small Swift helper uses macOS voice processing to remove Jarvis's own voice from the microphone. A second helper notices
when another program starts recording, and Jarvis lets go of the microphone so that your call sounds normal.

**Agents.** Each keeps its conversation. A session closes a while after its work was heard, and its record goes to the journal in `~/.jarvis/journal`. For two weeks a follow-up reopens
it with its memory. If a restart cuts an agent off, it is told to check what it had done and to go on. If that happens twice, Jarvis asks you.

**Staying on.** Jarvis is a macOS LaunchAgent, started at login and restarted if it stops. A sign-off ends the conversation and leaves it
listening. It cannot be turned off by voice, and a hook stops agents from doing it by mistake, because an assistant that switches itself off through a
misheard sentence cannot be called back. You can always run `jarvis off`.

**Code and data are apart.** The code runs from the folder you cloned. Your data is in `~/.jarvis`. `git pull`, `./install.sh`, and `jarvis restart` update the first without touching
the second.

**Background jobs.** `local.jarvis.voice` always, `local.jarvis.notes` at 3:15 AM with notes on, and `local.jarvis.review` at 3:40 AM with the review on.
