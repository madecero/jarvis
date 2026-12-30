# Jarvis

A voice assistant for a Mac with Apple silicon. It listens for its name, turns speech into text on the Mac, answers small
things itself, and hands real work to Claude Code sessions ("agents") that run in folders the owner chose.

**If you are asked to set this up, install it, or change what it can reach, use the `setup` skill** (`.claude/skills/setup/SKILL.md`).

## Rules

- `permission_mode` stays `auto` unless the person asks for something else in their own words. `bypassPermissions` lets anything
  heard as an instruction do anything on the Mac. Say that before you set it.
- Personal data lives in `~/.jarvis` (`JARVIS_HOME`): settings, voiceprint, conversations, schedule, logs. None of it belongs in this
  folder, in a commit, or in an issue. The log holds the words that were said.
- Never load the background jobs, start the microphone, or play sound as part of a test. `tests/run.sh` does none of those.
- Use `jarvis restart` after a code change. It waits for a quiet moment. Do not kill the process.
- Jarvis must not be able to turn itself off, and its agents must not either (`guard_self.py`). Keep it that way.

## Map

| File | What it does |
|---|---|
| `jarvis.py` | The service: listening, speaking, routing, agent sessions, the journal, recall. The prompts are at the top |
| `jarvis_tools.py` | The tools the front model has. It has no others: no files, no shell, no web |
| `jarvis_config.py` | Every setting, its default, and the checks on `config.json` |
| `jarvis_schedule.py` | Reminders and timed tasks |
| `guard_self.py` | Hook on every agent: no turning Jarvis off, no writing in a notes vault |
| `audio/*.swift` | Echo-cancelled microphone, and noticing that a call has started |
| `setup_tools.py` | Model downloads, background jobs, `jarvis doctor` |
| `notes/notes.py` | Optional: files what is worth keeping into Markdown folders |
| `review/jarvis_review.py` | Optional: nightly measurements and small, limited changes to `tuning.json` |
| `jarvis` | The command |

`docs/how-it-works.md` explains the design, and `docs/configuration.md` lists the settings.

## Changing the code

- Run `tests/run.sh` (about 20 seconds). `tests/run.sh --live` adds one test with a real Claude session.
- Tests use invented people and a throwaway `JARVIS_HOME`. Importing `jarvis.py` never touches real data. Keep both true.
- To hear nothing and still use the real models: `.venv/bin/python jarvis.py --silent --text "what time is it in Tokyo"`,
  with `JARVIS_HOME` pointing at a throwaway folder. It refuses while a Jarvis is running there.
