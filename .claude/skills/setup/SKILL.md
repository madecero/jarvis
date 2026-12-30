---
name: setup
description: Set up Jarvis on this Mac, or change its settings later. Use when someone says "set this up", "install Jarvis", "build this for me", "add a workspace", "turn on notes", "turn on the nightly review", or when Jarvis is not working after an install.
---

# Set up Jarvis

Do the work yourself and ask only what you cannot find out. Use plain words: the person may not write code.

## 1. Check the Mac

```bash
uname -m; sw_vers -productVersion; xcode-select -p; command -v uv; command -v claude; claude auth status; ls -la ~/.jarvis 2>/dev/null
```

- Not `arm64`, or macOS older than 14.4: stop and say Jarvis will not run here.
- No command line tools: ask the person to run `xcode-select --install` and click through the dialog.
- No `uv`: offer to install it (`brew install uv`, or the installer at https://docs.astral.sh/uv).
- `~/.jarvis/config.json` already exists: this is a change, not a first install. Read it, change only what was asked, and keep the rest.
- If this folder is in Documents, Desktop, or iCloud Drive, macOS will ask for permission when the background job reads it. Suggest a
  plain place such as `~/jarvis` before installing.

## 2. Ask

Ask these together, with the defaults filled in:

1. **What should Jarvis call you?**
2. **Which folders should it be able to work in?** Each becomes a workspace: a short name, a folder, and a sentence about what belongs there.
   Suggest two or three from what they say, plus `general` for everything else. An agent in a workspace loads that folder's own
   CLAUDE.md and memory, so keep things that should not mix in separate workspaces. Connectors on their account load in every workspace unless
   `no_connectors` is true, so ask which ones need email, calendar, and the like.
3. **How much may its agents do without asking?**
   - `auto` (the default): Claude Code judges each step and blocks risky ones. A blocked step is not done, and Jarvis says so.
   - `bypassPermissions`: full access to this Mac, with nobody checking. Speech is misheard, and other people can speak in the room.
     Never suggest it. Set it only if they ask for it after hearing that.
4. **Should it keep notes?** Off by default. If on, it files lasting facts from conversations into a folder of Markdown files. Obsidian shows
   the links between them well and is not needed. See `docs/notes.md`.
5. **Should it review itself at night?** Off by default. If on, it measures each day at 3:40 AM, sends the day's words to Claude to be judged,
   and may make small changes to its own timers and phrasing. See `docs/configuration.md`.

## 3. Write the settings

Write `~/.jarvis/config.json` (mode 600, in a folder with mode 700) with only what differs from the defaults. `config.example.json` shows the
shape, and `docs/configuration.md` lists every setting. Show it to them. Make workspace folders that do not exist only after saying so.

## 4. Install

```bash
./install.sh
```

It takes several minutes the first time, mostly to download about 2 GB of speech models. Run it in the background and say what is
happening. It is safe to run again. With notes on, run `jarvis notes init VAULT` for each vault afterwards. A folder
that already holds notes is refused: use a new folder inside it, and put the old one under `libraries`.

If it says `~/.local/bin` is not on the PATH, offer to add it. Until then use `./jarvis` from this folder.

## 5. Check before starting

```bash
jarvis doctor
```

Fix everything marked `MISSING`. Lines marked `note` (not running yet, no voiceprint yet) are expected here. Then try it without sound
or the microphone (skip this if Jarvis is already running; use `jarvis ask --quiet` then):

```bash
.venv/bin/python jarvis.py --silent --text "what can you do?"
```

## 6. Start it, with the person there

Tell them first what will happen: the microphone will be on all the time, speech becomes text on this Mac, and the text of what is said to
Jarvis goes to Claude. So does anything said in the room in the 8 seconds after it speaks (20 after a question), because no name is needed then. The README
section "What leaves your Mac" has the rest. Then, only once they agree:

1. `jarvis on`. macOS asks whether Python may use the microphone. They must click Allow. If no dialog appears and the doctor says the
   microphone gives only silence, it is in System Settings > Privacy & Security > Microphone.
2. They say "Jarvis, what time is it in Tokyo?"
3. `jarvis enroll` in their own terminal, somewhere quiet. They read a passage aloud. After that, most nameless speech from
   other people is ignored. A short "yes" is too little to judge, so it is no security.
4. `jarvis doctor` again.

Finish by telling them: `jarvis off` turns it off until `jarvis on`, `jarvis hush` stops it talking, `jarvis log` shows what it hears, and
`./uninstall.sh` removes it.

## If something is wrong

`jarvis doctor` first, then `jarvis status`, then the last lines of `~/.jarvis/logs/jarvis.log`. The log holds what was said, so do not
paste it anywhere public.
