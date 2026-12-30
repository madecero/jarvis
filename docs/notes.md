# Notes

Off by default. When on, Jarvis keeps what is worth keeping from your conversations in ordinary Markdown files, and looks there when you ask
about something from before.

You need no particular app. The files open in any editor. Pages link to each other as `[[Page name]]`, which
[Obsidian](https://obsidian.md) shows as links and as a graph: choose "Open folder as vault" and pick the folder.

## Turn it on

```json
"workspaces": {
  "bakery":  { "dir": "~/Documents/Bakery", "about": "the bakery.", "notes": "work" },
  "general": { "dir": "~/.jarvis/general", "about": "everything else.", "no_connectors": true, "notes": "personal" }
},
"notes": {
  "enabled": true,
  "vaults": {
    "work":     { "path": "~/Documents/Bakery Notes", "preset": "work", "about": "the bakery: its customers, suppliers, and decisions" },
    "personal": { "path": "~/Documents/Life Notes", "preset": "personal" }
  },
  "talks": ["personal"]
}
```

Then run `jarvis notes init work`, `jarvis notes init personal`, and `jarvis on`.

Already have an Obsidian vault or a folder of notes? Give Jarvis a folder of its own inside it (`"path": "~/My Vault/Jarvis"`), and name the rest under
`libraries` to have it searched and never changed. Jarvis refuses a folder that already holds notes it did not make.

## What happens

1. When an agent's session closes, or a talk with Jarvis ends, one call to Claude decides whether anything lasting was said. Most talk earns nothing.
2. The program checks the answer and writes it. Agents are kept from editing a vault themselves. Email addresses and common kinds of keys are removed from what is filed. That catches many secrets and will miss some, so do not read passwords to it.
3. Each page has a summary that is rewritten as things change, and a dated timeline that is only added to, with the source of each line.
4. At 3:15 each night it tidies up: stale summaries, the index, and broken links.

Asking about something later is a plain text search on your Mac. What it finds goes to Claude as part of the answer.

## Where things may go

A workspace files only into the vaults its `notes` setting names, and talks with Jarvis only into the ones in `talks`. The program enforces this
whatever the model decides.

Your own talks with Jarvis cross that line. What you ask for is part of the talk, whichever workspace does the work, and when you ask about
something Jarvis searches every vault and every past session. The talk can then be filed in the `talks` vaults. Set `talks` to `[]` to keep talks out of
the notes altogether. For work that must never mix with anything else, such as work under an NDA, do not use Jarvis on the same setup.

## Presets

| Preset | For | How pages work |
|---|---|---|
| `work` | People, companies, projects, systems, decisions | Summary and timeline |
| `personal` | Family, home, plans, preferences | Summary and timeline |
| `ideas` | Reading, words, ideas you talk through | Your page is never rewritten. Dated lines are added under "Thread", and the conversation is kept word for word |

A vault can set its own `about`, `types` (page kinds and their folders), `keep`, `never`, and `write` rules, which replace the preset's. Once the vault exists, edit its
`RULES.md` to change what is recorded.

`libraries` names other folders to search and never change: `"libraries": { "old-notes": "~/Documents/Old Notes" }`.

## Commands

`jarvis notes status`, `jarvis notes search VAULT words`, `jarvis notes show VAULT "Page"`, and `jarvis notes backfill VAULT` to file sessions from before you turned
notes on. `jarvis notes help` lists the rest.
