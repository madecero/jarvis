# Settings

Your settings are in `~/.jarvis/config.json`. Write only what differs from the defaults. [`config.example.json`](../config.example.json) shows the
shape. An unknown setting is refused by name, inside workspaces and vaults too. Run `jarvis restart` after a change, or
`jarvis on` if you turned notes or the nightly review on or off.

To keep everything somewhere other than `~/.jarvis`, set `JARVIS_HOME`.

## The ones you will want

| Setting | Default | What it does |
|---|---|---|
| `owner` | `"the owner"` | What Jarvis calls you |
| `about_owner` | empty | A line or two worth knowing in every conversation. Jarvis says "they" unless this says otherwise |
| `workspaces` | one, `general` | Where agents work (below) |
| `permission_mode` | `"auto"` | What agents may do without asking (below) |
| `voice`, `voice_lang`, `voice_speed` | `"bm_george"`, `"en-gb"`, `1.05` | A [Kokoro voice](https://huggingface.co/hexgrad/Kokoro-82M/blob/main/VOICES.md), its language, and its speed |
| `language` | `"en"` | The language you speak to it. Only English is tested: the wake phrases, sign-offs, and voice matching are made for it |
| `jarvis_model` | `"sonnet"` | The model that listens and answers |
| `agent_quick_model`, `agent_deep_model` | `"sonnet"`, `null` | The models agents use. `null` is Claude Code's own default |
| `notify_command` | `null` | A reminder nobody answered can reach your phone (below) |
| `wake_words` | `jarvis` and ways it is misheard | A different name works. List the ways it is misheard too; `jarvis log` shows them |

## Workspaces

```json
"workspaces": {
  "bakery": {
    "dir": "~/Documents/Bakery",
    "about": "the bakery: orders, suppliers, the website, the bakery's calendar and email.",
    "notes": "work"
  },
  "general": {
    "dir": "~/.jarvis/general",
    "about": "anything that is not the bakery.",
    "no_connectors": true
  }
}
```

- `dir`: the folder the agent runs in. It loads that folder's CLAUDE.md, memory, and settings, like Claude Code started there.
- `about`: Jarvis chooses the workspace by this sentence, so say what belongs there.
- `no_connectors`: load no MCP servers or claude.ai connectors. Good for general lookups. Without it, connectors on your account load in every workspace.
- `private`: keep what is said there out of `notify_command`.
- `notes`: which notes vault it files into ([notes.md](notes.md)).

What you list replaces the default, so include a `general` if you want one.

## Permission mode

Nobody can click a dialog when the request was spoken, so a step that would need one is not done, and the agent says so.

- `auto`: Claude Code judges each step and blocks the ones that look risky or unasked for.
- `acceptEdits`: file changes in the workspace are allowed. Most commands are not.
- `dontAsk`: only what your Claude Code settings already allow.
- `bypassPermissions`: no checks. Anything heard as an instruction can do anything your account can.

In every mode, a hook blocks the usual ways an agent might turn Jarvis off or edit a notes vault. It guards against honest mistakes. It is not a security boundary.

## Reminders on your phone

A reminder, or the result of a timed task, is said aloud, and said again ten minutes later. If nobody answers, `notify_command` runs with the text (up to 600
characters) on standard input. Results from a workspace marked `private` are left out.
With [ntfy](https://ntfy.sh), for example:

```json
"notify_command": "curl -s -d @- https://ntfy.sh/pick-a-long-random-name"
```

The text goes to whatever service you name. Without this setting, Jarvis tells you the next time you talk to it.

## Listening

| Setting | Default | What it does |
|---|---|---|
| `followup_seconds` | 8 | How long you can reply without the name |
| `question_seconds` | 20 | The same after Jarvis asked you something |
| `end_silence` | 0.9 | Seconds of quiet that end a sentence. Raise it if you are cut off |
| `echo_cancel` | true | Lets you talk over Jarvis without it hearing itself |
| `yield_mic` | true | Let go of the microphone during calls |
| `voice_check` | true | Once your voice is enrolled, ignore nameless speech in a clearly different voice. Anything under a second and a half is too short to judge |
| `talkover` | true | Your voice interrupts Jarvis mid-sentence, even without the name |
| `working_cue_seconds` | 6 | How often the soft tick plays while an agent works. 0 turns it off |

The rest are in `DEFAULTS` in [`jarvis_config.py`](../jarvis_config.py), each with a comment.

## Nightly review

```json
"review": { "enabled": true }
```

At 3:40 each night it reads the day's log and measures speed, repeats, and speech that was missed. It sends the day's text to Claude to judge how many
turns each request took against how many it needed. It writes a report to `~/.jarvis/review/reports` and keeps a list of problems.

It may then make up to eight small changes in `~/.jarvis/tuning.json`: a timer inside a fixed range, a sentence added to the instructions, or a name that is often
misheard. Jarvis restarts once, and everything is undone if it does not come back. Permissions, the microphone, the
guards, and sending things to people are off limits for it. When Jarvis reads the file it checks again that timers are in range, and it takes nothing else from the file except short sentences and names.

- Say "that was too slow" or "note that for improvement" and it goes to the front of the list.
- Ask "what improved overnight?" for the summary. Bigger changes are numbered: "approve number two" starts an agent on it.
- `jarvis review report`, `jarvis review findings`, and `jarvis review trend` show the same things in the terminal.
- `jarvis review dismiss ID "why"` says something is not a problem.
