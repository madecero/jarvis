# Jarvis

Talk to Claude Code out loud, from across the room.

> "Jarvis, find out why last night's backup failed and tell me when you know."

Jarvis listens for its name, answers small things in about a second, and hands real work to Claude Code sessions running in folders
you choose. When one finishes, it tells you. You can interrupt it, ask what is running, pick up yesterday's work, and set reminders.

**You need:** a Mac with Apple silicon, macOS 14.4 or later, about 4 GB of free space, [Claude Code](https://code.claude.com) signed in to your own account, the Xcode
command line tools, and [uv](https://docs.astral.sh/uv). Everything Jarvis does through Claude counts toward your own Claude usage.

## Set it up

Let Claude do it:

```bash
git clone https://github.com/madecero/jarvis ~/jarvis
cd ~/jarvis
claude "set this up for me"
```

It checks your Mac, asks a few questions, writes your settings, installs everything, and tests it before turning the microphone on.

By hand:

```bash
./install.sh                    # packages, microphone helpers, and about 2 GB of speech models
open -e ~/.jarvis/config.json   # your name and your folders; see docs/configuration.md
jarvis doctor                   # what is missing, and how to fix it
jarvis on                       # macOS asks for the microphone
jarvis enroll                   # teach it your voice
```

## What you can say

- "Jarvis, what's on my calendar tomorrow?" (in a workspace with connectors on, an agent uses the ones you have in Claude Code)
- "Jarvis, have someone go through the invoices folder and list what's unpaid."
- "How is that going?" "Tell it to leave out anything before June."
- "Jarvis, remind me at four to call the bank."
- "What did the invoice agent say yesterday?"
- "Jarvis, stop." "That's all, thanks."

After it answers you have a few seconds to reply without the name. It lets go of the microphone by itself when a call starts, and comes back
when the call ends.

## What leaves your Mac

| | |
|---|---|
| Sound | Never leaves, and is never saved. Speech recognition, voice matching, and Jarvis's own voice run on the Mac |
| What you say after its name | Sent to Claude as text, under your own account |
| Talk in the room just after Jarvis speaks | **Also sent.** For 8 seconds, or 20 after it asks a question, no name is needed, so what it hears goes to Claude, which decides whether it was meant for Jarvis. Once your voice is enrolled, speech of a second and a half or more in a clearly different voice is dropped first. The nightly review, if on, can lengthen these to 20 and 45 seconds |
| Talk over Jarvis while it is speaking | Sent only once your voice is enrolled, and only when it matches |
| The rest of a request | After the name alone, the next 8 seconds. After a sentence that trails off ("..., and"), the next 4 |
| All other talk in the room | Turned into text on the Mac to look for the name, then dropped. It is not sent or logged |
| What agents work on | Whatever they read goes to Claude, like any Claude Code session |
| Notes and the nightly review, if you turn them on | Your conversations and note pages, and the day's log, go to Claude again to be filed and judged |
| `notify_command`, if you set it | The text of a missed reminder, or the result of a missed timed task, goes to the service you name |

`~/.jarvis` holds your settings, a voiceprint (numbers, no recording), your conversations, and a log with **the words that were sent** and the replies. Only your
account can read it. It is never trimmed, so delete old files when you like. Claude Code also keeps its own transcripts of these sessions in
`~/.claude/projects`.

## Before you turn it on

This is an always-listening program that can act on your computer. Think about these first:

- **Speech gets misheard, and other people talk.** Anyone who says the name can give it work. Enrolling your voice filters out most nameless
  speech from others, but a short "yes" is too little to tell voices apart, so someone else could answer a question Jarvis asked. Do not
  rely on it for security.
- **Agents can change things.** By default they run in Claude Code's `auto` mode, which judges each step and blocks risky ones. It can
  misjudge. `bypassPermissions` removes those checks. Leave it off unless you accept that anything heard as an instruction can do anything.
- **Agents read things other people wrote.** An email or a web page can contain text aimed at them. Turn connectors off (`no_connectors`)
  in workspaces that do not need them.
- **A workspace is a starting point, with no wall around it.** An agent is told to stay in its folder. What it can open is up to the permission mode.
- **The people around you** should know that a microphone is on. Laws on this differ from place to place.

It is one person's project, shared as is, with no warranty. This packaged version is new. If something trips, run `jarvis doctor` and open an
issue without pasting your log.

## Optional parts, both off by default

- **[Notes](docs/notes.md)**: files lasting facts from your conversations into plain Markdown folders, and looks them up when you ask. Any
  editor works. Obsidian shows the links between pages.
- **[Nightly review](docs/configuration.md#nightly-review)**: measures how well Jarvis did each day, keeps a list of problems, and may adjust its own timers and
  phrasing within fixed limits. Bigger changes wait for your yes.

## More

[How it works](docs/how-it-works.md) · [Settings](docs/configuration.md) · [Notes](docs/notes.md) · [Credits](docs/credits.md) · [Contributing](CONTRIBUTING.md)

`jarvis help` lists the commands, `jarvis off` turns it off, and `./uninstall.sh` removes it. MIT licensed.

Jarvis is an independent project. It is not affiliated with or endorsed by Anthropic.
