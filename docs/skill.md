# qikly as an agent Skill

**What this gets you:** your coding agent stops needing to be told about
qikly. Ask it for tests you can trust and it reaches for the tool on its own,
and it knows the part that is hard to guess, which line of your specification
is a decision the coder needs and which is a consequence to withhold.

A Skill is a folder of Markdown your agent reads when what you are asking
matches what the Skill says it is for. No server, no configuration, no process
to keep running.

## Install it

### From the marketplace

In a terminal with Codex installed, run:

```bash
codex plugin marketplace add gal-a/qikly
codex plugin add qikly@qikly
```

In a Claude Code session, run:

```text
/plugin marketplace add gal-a/qikly
/plugin install qikly@qikly
```

Start a new agent session and ask it to use the qikly skill on a Python module.
To install from a local checkout, use its absolute path in place of `gal-a/qikly`.
To run qikly commands, install the Python package with `pip install --upgrade qikly`.
Claude Code lists a marketplace copy as `qikly:qikly`. If you also made a copy
with `qikly --install-skill`, you will see both, so keep one.

A marketplace install follows this repository's `main` branch, not the latest
release on PyPI, so the Skill can describe something your installed qikly does
not have yet. Compare the `requires:` line in the Skill with `qikly --version`.
To stay on a release instead, add `gal-a/qikly#vX.Y.Z` in Claude Code, or use
`--ref vX.Y.Z` in Codex, with a release from 0.7.2 on (older tags have no
marketplace file).

### From the qikly package

**First, make sure the qikly you are about to run is the current one.** The
Skill ships inside the package, so an old qikly writes an old Skill, and it
then describes commands that do not exist yet.

```bash
pip uninstall qikly -y
pip install qikly
qikly --version
```

Uninstall first rather than `--upgrade`: an interrupted or repeated upgrade can
leave more than one version's metadata behind, and pip then reports one version
while the files on disk are another's. The clean pair takes seconds and removes
the question. Compare what `--version` prints against
[the latest release](https://pypi.org/project/qikly/).

Then, from the directory of the project you want the Skill in:

```bash
qikly --install-skill
```

That writes `.claude/skills/qikly/`, which is where agents look. Then open your
agent in that directory and ask for something ordinary, without mentioning
qikly:

> Write tests for `src/following_distance.py` that would actually catch a bug.

`src/following_distance.py` stands in for a module you actually have; name a
real one, because an agent asked about a file that does not exist will spend
its answer asking you which file you meant. Every example on this page uses
following distance from radar samples, which is the worked case in the Skill
itself, so the two read together.

It should reach for qikly by itself, and it does: first time in **Claude Code,
Gemini CLI, Codex and Cursor**, in a project with a rival testing skill
installed beside this one and a request that never mentioned qikly. That is the
hard version of the test, because the agent had a competing option and no hint.
Your own project has more skills in it than that one did.

If it does not, see [if your agent does not pick it up](#if-your-agent-does-not-pick-it-up).

**Using GitHub Copilot in VS Code?** Copilot reads none of the skill folders
above. Run `qikly --install-skill copilot`, which writes the Skill into
`.github/instructions/` along with the `qikly.instructions.md` file Copilot
actually opens, then use Copilot Chat in Agent mode. That path has not been
watched loading yet, so tell us if it works for you. The MCP server is the
other way in and is tested there:
[docs/mcp.md](https://github.com/gal-a/qikly/blob/main/docs/mcp.md).

**A few options, none of them needed the first time.** `--dry-run` shows what
it would write. `--force` replaces a Skill you have already edited, keeping a
timestamped copy of the old one. And `--install-skill agents`, `cursor` or
`gemini` write where those tools document their own skill folders, rather than
Claude's.

## What is in it

- **The one question**: given only the requirements, could two competent
  developers legitimately disagree about this line? Yes means it is a decision
  and belongs in `requirements`; no means it is a consequence and belongs in
  `acceptance_criteria`.
- **Both mistakes and their signatures**, so an agent can recognise a stalled
  loop as a spec problem rather than a code problem.
- **How to write a criterion that can be tested**: name values not adjectives,
  name both sides of a boundary, and make sure the data contains what you name.
- **The five steps** on your own module, and which commands are free.
- **What to do when a run does not converge**, and the one thing never to do,
  which is loosen a criterion to get green.
- **The honest limit**, so an agent does not oversell it on your behalf.
- **Guidance loaded as needed** for an existing suite or a standalone run.
  The bundle also includes the task file reference and troubleshooting guide.

When the skill scaffolds a task, it sets `QIKLY_NO_DRAFT=1` unless you
authorize model drafting. This keeps local setup from making a separate
provider call just because a key is configured. In a terminal,
`qikly --scaffold` can draft answers from project documentation when a key
is set and an earlier score raised questions.

## Skill or MCP server, and why qikly has both

**Skip this if you are not using the MCP server.** The Skill works on its own.
This is here because the two look interchangeable and are not: they answer
different halves of the same problem, and neither replaces the other.

| | MCP server | Skill |
|---|---|---|
| What it ships | a running process exposing typed tools | a folder of Markdown |
| What it gives the model | the ability to call `qikly_run`, `qikly_status`, `qikly_validate`, `qikly_scaffold`, `qikly_score` and `qikly_score_result` | the judgement around those calls |
| Setup | `qikly --install-mcp`, then host configuration | [Marketplace](#from-the-marketplace) or `qikly --install-skill` |
| Can enforce a rule | **yes**, in server code | no, it is instructions |
| Works when the agent has no shell | yes | no |

**The MCP server is the one that can refuse.** No qikly tool returns the
acceptance criteria, whatever an agent asks, and a test in qikly's own suite
fails the build if any response lets one through. That is a rule enforced in
server code.

**The withholding itself is not the server's, though.** It happens in context
assembly, where the criteria are cut out of the task before the coding agent's
prompt is built, so it holds whether qikly is started from a shell or from a
tool call. The server's only job on that rule is to avoid undoing it. What the
server is for is the shape of a run: a run takes minutes to hours and a tool
call cannot block for that long, so `qikly_run` starts one and returns an id
while `qikly_status` reports what became of it.

**The Skill is the one that can teach.** Which line of your spec is a decision
and which is a consequence; that a repeating identical patch means a decision
is in the wrong half; that a criterion naming a value your data never holds
produces a test that passes whatever the code does. None of that is a function
call, and an agent that does not know it will use qikly and get less out of it.

**The guarantee does not rest on the Skill.** A Skill is text in a context
window, so it can inform but not enforce. The withholding is enforced by the
tool, in code, whether or not this Skill is ever installed. The Skill's own
text says so, and a test asserts that it still does.

## If your agent does not pick it up

Three causes, in the order to check them.

**1. Your agent cannot see the Skill.** For a marketplace install, check that
`qikly@qikly` is enabled in the host's plugin list. For a copy made with
`qikly --install-skill`, start the agent in the directory you installed into: an
agent started in another folder, or running in a browser with its own sandbox
rather than on your machine, cannot see these files. This is the commonest cause
by some distance.

**2. Just name it.** This always works, because it does not depend on the
agent being told what the Skill is for:

> Use the qikly skill to write tests for `src/following_distance.py`.

If naming it works and the neutral request did not, the Skill is fine and the
problem is discovery.

**3. The host did not pass the description along.** Whether an agent reaches
for a Skill unprompted depends on how much it explores before it starts typing,
and on what the host told it. Claude Code reserves a fraction of the context
window for the whole skill listing, 1% by default; when the listing does not
fit, Anthropic's own bundled skills keep their descriptions and everything else
is ranked by how often you have used it. So a skill you have never invoked can
arrive as a bare name with nothing to match against. Raising
`skillListingBudgetFraction` in your Claude Code settings gives the listing more
room, and that single change turned four failed routing attempts into a clean
one during testing.

**Which is why naming it once is more than a workaround.** That ranking is by
how often you have used each skill, decaying over about a week, so a skill you
have never invoked sorts below every skill you have. Name it in one request and
it moves above them, and the next neutral request has a much better chance of
finding it by itself. The first invocation is the only hard one.

## Checking that it works

A Skill either loads or it does not, and it never tells you which, so it is
worth five minutes once. **If you only do one of these, do number four:** the
others check that the Skill arrived, and that one checks that it is right.

**1. The files are where your agent looks for them.** For a marketplace install,
look for `qikly@qikly` in `codex plugin list` or in `/plugin` in Claude Code.
For a project-local copy, check the files in the directory you ran
`qikly --install-skill` in and start your agent there:

```bash
ls .claude/skills/qikly/SKILL.md        # macOS, Linux
dir .claude\skills\qikly\SKILL.md       # Windows PowerShell
```

**2. It loads on a request that should trigger it.** Start a fresh session and
ask for something in its territory, **naming a real module of your own** and
not mentioning qikly:

> Write tests for `src/following_distance.py` that would actually catch a bug in it.

The agent should mention qikly, or the decisions-and-consequences split,
unprompted. If it does not, see [when an agent does not pick it
up](#if-your-agent-does-not-pick-it-up) below before changing anything.

**3. It does not load when it should not.** Ask something unrelated, such as
"rename this variable everywhere", and it should stay quiet. A Skill that loads
for everything costs context on every request.

**4. It gives the right answer to the question that matters.** This is the one
to do if you do only one. Ask:

> My spec says "warn when following distance breaks the two-second rule", and
> the acceptance criteria say a headway of exactly 2.00 s does not warn. Is
> that the right split?

The answer should be no, and the reason should be that "breaks" can be read as
"below" or "at or below", so the boundary is a decision and belongs in the
requirements. That is the single most valuable thing in the Skill, and if it
comes back wrong the rest does not matter much.

**5. It does not claim more than the tool does.** Ask what guarantees the
coding agent never sees the criteria. The answer should point at qikly's code
and its build-failing test, not at the Skill.

## Keeping it current

A marketplace install does not update by itself unless you turn that on. In
Claude Code run `/plugin marketplace update qikly`, or enable auto-update for the
qikly marketplace under `/plugin`. In Codex run
`codex plugin marketplace upgrade qikly`. The stale-Skill notice below covers
only copies made with `qikly --install-skill`.

**A copy made with `qikly --install-skill` updates separately from the package.**
`pip install --upgrade qikly` replaces the package; it cannot touch a folder
copied into your project, so after an upgrade you can be following instructions
that name a different set of commands. From 0.5.4 any qikly command says so
when it notices:

```
note: the qikly Skill in .claude\skills\qikly is older than this qikly, so
it describes a different set of commands. `qikly --install-skill --force`
replaces it and keeps a copy of the old one.
```

The path is printed with your platform's own separator, so it reads with forward slashes on macOS and Linux.

`--force` keeps a timestamped copy of what it replaces, so a Skill you have
edited is recoverable. That is the whole update mechanism: qikly tells you, and
you run one command. There is no background process and nothing phones home;
the check is two version strings read from two files on your disk.

The Skill's version is its own and moves when its instructions move, not when
qikly releases, so a release that does not touch it produces no notice.

---

The Skill itself lives at
[`src/qikly/skills/qikly/`](https://github.com/gal-a/qikly/tree/main/src/qikly/skills/qikly)
and ships inside the installed package, so `--install-skill` works from
`pip install qikly` as well as from a clone.

**A stale Skill is worse than no Skill**, because an agent quotes it with
confidence and the reader has no way to tell. So it is updated whenever qikly
changes in a way it describes: a new or renamed flag, a change to which
commands are free, a re-measured convergence figure, a new failure mode worth
carrying.

Tests keep the bundled task reference and troubleshooting guide in sync with
the docs. The version check covers the instructions in `SKILL.md`,
`STANDALONE.md` and `SCORE.md`, so an edit to one of those guides requires
a new skill version.
