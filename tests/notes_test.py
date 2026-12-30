"""The notes program with the filing clerk replaced by fixed answers (no model calls): what may be filed where, pages that
keep what a person wrote on them, word-for-word conversation notes, what is stripped, and search."""
import pathlib, time
import common
from common import ok

common.setup()
import notes as N

V = {n: pathlib.Path(v["path"]) for n, v in N.cfg["vaults"].items()}
for n in V: N.init(n)
own = pathlib.Path(N.cfg["vaults"]["work"]["path"]).parent / "Own Notes"
own.mkdir(); (own / "index.md").write_text("my own index")
N.cfg["vaults"]["own"] = {**N.cfg["vaults"]["work"], "path": str(own)}
try:
    N.init("own"); refused = ""
except RuntimeError as e:
    refused = str(e)
ok("a folder that already holds someone's notes is refused, and nothing in it is touched", "folder of its own" in refused and [p.name for p in own.iterdir()] == ["index.md"] and (own / "index.md").read_text() == "my own index")
try:
    N.tidy("own"); refused = ""
except RuntimeError as e:
    refused = str(e)
ok("nor does the nightly tidy touch it", "nothing in it was touched" in refused and (own / "index.md").read_text() == "my own index")
N.cfg["vaults"]["own"]["path"] = str(own / "Jarvis"); (own / "Old.md").write_text("# Old\n\nThe lighthouse keeper.")
N.cfg["vaults"]["own"]["libraries"] = {"mine": str(own)}
N.init("own"); (own / "Jarvis/Topics/Harbor.md").write_text("---\ntype: topic\n---\n# Harbor\n\n## Summary\nThe lighthouse is by the harbor.\n")
found = {(h["title"], h["lib"]) for h in N.search("own", "lighthouse", quick=False)}
ok("a vault inside a library is searched once, as the vault", found == {("Old", "mine"), ("Harbor", "vault")})
(own / "Jarvis/RULES.md").write_text("my own rules")
ok("editing the rules does not make a vault a stranger", N.is_ours(own / "Jarvis"))
del N.cfg["vaults"]["own"]
calls, seen, verdict = [], [], {}


def model(system, user, model=None, timeout=0):
    calls.append(system[:40])
    return {"summary": "A written summary.", "description": "One line."}


N.ask_model = model
N.decide = lambda route, event: (seen.append(route) or verdict)
files = lambda n: sorted(str(p.relative_to(V[n])) for p in V[n].rglob("*.md") if p.name not in ("RULES.md", "index.md", "log.md"))
DAY = "2030-01-02"


def ev(ws, texts, kind="session", **k):
    return {"id": f"t:{time.time_ns()}", "workspace": ws, "kind": kind, "ref": f"test {ws}", "title": "Test", "date": DAY, "time": "21:00", "exchanges": texts, "upto": time.time(), **k}


page = lambda vault, title, kind, *facts: {"vault": vault, "title": title, "type": kind, "facts": list(facts)}

verdict = {"keep": True, "pages": [page("work", "Flour contract", "project", "The flour contract was signed on 2030-01-02."),
                                   page("personal", "Robin", "family", "Robin has a recital on 2030-02-12 at 9 AM.")]}
N.file_event(ev("bakery", [("Sam asked", "sign the contract and note Robin's recital"), ("The agent answered", "Done.")]))
ok("a session can file in each vault its workspace names", "Projects/Flour contract.md" in files("work") and "Family/Robin.md" in files("personal") and seen[-1] == ["work", "personal"])
ok("pages get a summary and a dated timeline with the source", "## Summary\nA written summary." in (V["work"] / "Projects/Flour contract.md").read_text() and "(source: test bakery)" in (V["work"] / "Projects/Flour contract.md").read_text())
shared = (V["personal"] / f"Daily/{DAY}.md").read_text()
ok("a day note in a shared vault says what was filed, not what was said", "Filed:" in shared and "contract" not in shared)

before = {n: files(n) for n in V}
verdict = {"keep": True, "pages": [page("personal", "Leak", "topic", "The side job raised its prices."), page("work", "Leak two", "topic", "The side job has a new logo."),
                                   {"title": "Price list", "type": "system", "facts": ["Sam decided on 2030-01-02 to raise prices in spring."]}]}
N.file_event(ev("side-job", [("Sam asked", "raise the prices"), ("The agent answered", "Done.")]))
ok("nothing can be written to a vault the workspace does not name, whatever the clerk says", all(files(n) == before[n] for n in ("work", "personal", "ideas")) and seen[-1] == ["side"])
ok("its own fact is filed at home", "Systems/Price list.md" in files("side"))

# a page a person wrote, in a vault whose pages are never rewritten
word = V["ideas"] / "Words" / "Serendipity.md"
original = "---\ntype: word\ncoined: 1754\n---\n# Serendipity\n\n> Finding what you were not looking for.\n\n## My view\n\nBetter than *luck*. See [[Chance]].\n"
word.write_text(original)
calls.clear()
talk = [("Sam said", "What's the word on the invoice agent?"), ("Jarvis answered", "It is running."), ("Sam said", "Tell me about serendipity."),
        ("Jarvis answered", "Walpole coined it."), ("Sam said", "Where was Serendip?"), ("Jarvis answered", "Sri Lanka."), ("Sam said", "Remind me to call the bank.")]
verdict = {"keep": True, "pages": [page("ideas", "serendipity!", "word", "Sam asked where Serendip was.", "The assistant suggested Sri Lanka (unchecked)."), page("work", "Invoice agent", "system", "It is running.")],
           "conversation": {"vault": "ideas", "title": "Serendipity", "from": 3, "to": 6}}
N.file_event(ev("jarvis", talk, kind="talk"))
text = word.read_text()
ok("a talk with Jarvis reaches only the vaults named for talks", seen[-1] == ["personal", "ideas"] and "Systems/Invoice agent.md" not in files("work"))
ok("a page is found by its name whatever the punctuation, not made twice", [f for f in files("ideas") if f.startswith("Words/")] == ["Words/Serendipity.md"])
ok("everything a person wrote on it is still there", all(x in text for x in ("coined: 1754", "> Finding what you were not looking for.", "## My view\n\nBetter than *luck*. See [[Chance]].")))
ok("new lines go under Thread at the bottom, and no summary is written over the page", text.index("## My view") < text.index("## Thread") and text.count(f"\n- {DAY}:") == 2 and not calls and "## Summary" not in text)
conv = [f for f in files("ideas") if f.startswith("Conversations/")]
ctext = (V["ideas"] / conv[0]).read_text() if conv else ""
ok("the conversation note holds exactly the marked part, word for word", "**Sam:** Where was Serendip?" in ctext and "**The assistant:** Walpole coined it." in ctext and "invoice" not in ctext and "call the bank" not in ctext)

verdict = {"keep": False, "reason": "only routed work", "pages": []}
n_ideas, day_before = len(files("ideas")), (V["personal"] / f"Daily/{DAY}.md").read_text()
ok("a talk that earns nothing leaves no trace", "nothing kept" in N.file_event(ev("jarvis", talk[:2], kind="talk")) and len(files("ideas")) == n_ideas and (V["personal"] / f"Daily/{DAY}.md").read_text() == day_before)
ok("an event from nowhere known is filed nowhere", "no vault takes" in N.file_event(ev("somewhere-else", talk[:2])))

verdict = {"keep": True, "pages": [page("side", "Payroll", "decision", "The key is sk-live_ABCDEFGHIJKLMNOP1234567890, the login is sam@example.com. The other value is " + "c9" * 24 + ".", "The SHA-256 of the installer is " + "a1" * 32 + ".")]}
N.file_event(ev("side-job", [("Sam asked", "note the payroll login sam@example.com"), ("The agent answered", "Done.")]))
everything = "".join(p.read_text() for p in V["side"].rglob("*.md"))
ok("keys and email addresses are stripped before anything is written", "sk-live" not in everything and "sam@example.com" not in everything and "c9" * 24 not in everything)
ok("a labeled file fingerprint is kept", "a1" * 32 in everything)

hit = N.search("ideas", "serendipity Walpole", k=3)
ok("search finds the page with its own text", any(h["title"] == "Serendipity" and "Finding what you were not looking for" in h["text"] for h in hit))
ok("each vault's search sees only its own notes", not N.search("side", "Robin recital") and N.search("personal", "Robin recital"))
ok("the nightly tidy finds no problems", all("0 problem(s)" in N.tidy(n)[0] for n in V))
