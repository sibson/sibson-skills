---
name: writing-code-comments
description: Use when sweeping the comments and docstrings in a diff, branch or file as a reader who did not write them (the commit gate asks for this before any diff adding a prose line can land), when deciding whether a fact in a commit body earns a comment in the code, and when writing or auditing a CHANGELOG entry, commit body, PR description or a doc beside the code. Also when review feedback calls prose narrative, verbose, redundant, restating the code, oversized for the diff, or hard to follow.
---

# Writing Code Comments

## Who this is for

The author of a change writes no comments or docstrings in code. The edit
hook refuses them, and the fact goes in the commit body. Prose in code is
added, kept, reshaped or deleted by a reader who did not write the code, in
the sweep the commit gate requires before a diff that adds a prose line can
land. This skill is that reader's manual, followed by the short rules for the
prose the author still writes: CHANGELOG entries, commit bodies, PR
descriptions, docs beside the code.

**The repo's own policy wins.** Read the comments section of the repo's
conventions file (`CLAUDE.md`, `AGENTS.md`, `CONTRIBUTING`) before sweeping.
This skill is how to apply such a policy, not a replacement for one.

**Say so if this repo does not carry a copy of this skill.** Check for
`.claude/skills/writing-code-comments/`. If it is missing, a session on the
same repo elsewhere gets nothing, and has no way to know. Name it once and
carry on.

## The one test

A comment carries one fact the reader of the code cannot get anywhere else:
not from the language, the library's docs, `specs/`, the identifier names,
the code itself, the docstring above it, or the commit body. Everything else
is noise the reader must still read.

"True and non-obvious" is not the test. A sentence can be both and still be
a paraphrase of the docstring above it, of the code below it, or of the
commit body. Ask where the fact already lives. If it is written within the
reader's reach, the comment goes.

## The sweep

You are handed the staged diff, the commit message and this skill. If the
author's own verdicts came too, set them aside: re-reading a comment with
the reasoning that produced it makes it score as load-bearing, which is why
the sweep is yours and not theirs.

Run `~/.claude/hooks/comment-sweep-record.sh start` before editing anything
outside `tests/`. It opens the edit gate for you. On a machine without that
script there is no gate: skip its two commands and report the table instead.

1. **Enumerate** every comment and docstring the diff adds or changes. File
   headers and module docstrings are in scope; "orientation" is not an
   exemption. Drop vendored files, published API reference and strings the
   tooling prints (see exemptions below) from scope first.

2. **Classify** each one, per sentence rather than per block. One
   load-bearing sentence does not carry the ones around it.
   - **keep** — every sentence carries a fact that lives nowhere else, and
     the block passes the shape test.
   - **reshape** — every fact belongs and the prose does not: the same facts,
     reordered and re-cut, nothing dropped and nothing added.
   - **rewrite** — the same facts, expressed better: a cryptic line opened
     back up, or a claim cut back to what its source supports. A rewrite
     carries every fact the original did.
   - **delete** — anything else.

   Dropping sentences and keeping the survivors is not a rewrite. That block
   is a delete, followed by a fresh decision on whether any surviving fact
   earns a comment of its own. Usually the commit body already holds it.

3. **Check every keep against the code as it stands now**, not as it stood
   when the comment was written. Renames inside the branch are the commonest
   rot: grep the diff for every identifier and filename it renamed, and read
   the prose that names them. A wrong comment is worse than a verbose one.

4. **Then look the other way.** Does the commit body carry a fact from
   outside the file that the next reader of the code will hit and that is
   written nowhere? A server that ignores what it was asked, a runtime that
   cannot be restarted, a bound another process sets, an obvious approach
   that does not work here. Add a comment for it, at the line where the
   reader meets it, as one or two lines of plain prose. Why the design is
   this rather than something else stays in the commit body.

5. **Apply**, stage with `git add`, write the table, and run
   `~/.claude/hooks/comment-sweep-record.sh done TABLE`. Re-read each rewrite
   against the one test as if authoring it fresh, and each reshape with the
   original out of sight.

### The table

Report every verdict as one row per block:

| Block | Verdict | Fact it carries | Where else that fact lives | Shape |
|---|---|---|---|---|

For a delete, "where else" names the artifact the fact already lives in:
the file and line, the commit subject, the doc heading, "the code below".
For a keep it reads `nowhere`, and writing that word is a claim that you
looked in the artifact the fact would otherwise live in and it is not
there. Name that artifact. A comment you added is a row too, verdict `add`,
with the commit body as its source and the line it went to.

Fill the shape column for every keep and reshape with the check that decided
it. A keep with a blank shape column was never tested for shape.

The point of writing the columns is that someone else can check them. A
judgement made and not written down passes every time.

### Name the source, or write nothing

A kept or added comment has to be true, and you have to know it is. Name
the source to yourself before it stays:

- **The spec or docs** — cite which, by title, so the reader can check.
- **Observed behaviour** — say what was observed and where ("as observed on
  VMware ESXi"), not what the vendor supposedly does.
- **The code elsewhere** — then it is probably redundant. Re-run the one test.

No source means you are inferring a story from a shape in the code. Write
nothing. A confident sentence about what some server "always" does, read off
a byte pattern, cannot be checked, never gets removed, and readers trust it
more than the code. Hedging it with "may" is the same guess wearing a hat.

Cite by name, not identifier: `R3` and `N2` are lookups. An issue or PR
number is not a citation but a delete; that fact belongs in the commit.

### The shape test

Every check above asks where a fact lives. None asks whether the prose is
readable, so a block whose facts all belong passes in whatever order they
were discovered, which is the order that produced them and not the order a
reader needs. Run these four on every block you were about to keep. Failing
any one is a reshape.

1. **Decision first, not the derivation.** Lead with what the code does or
   what was chosen. The background goes after, or nowhere.
2. **State the case that holds.** "requests the Cursor pseudo-encoding" over
   "paints the cursor unless the client asks for the Cursor pseudo-encoding".
3. **One fact per clause.** Facts chained through `therefore`, `which`, a
   colon and `and for the same reason` arrive as one breath. Give each its
   own sentence; let a `because` carry a causal link that is real.
4. **Name the thing, don't point back at it.** "the same way", "for that",
   "for the same reason" make the reader hold an earlier clause. Name the
   referent.

A passage where all four failed and every fact was load-bearing:

> **before** — x11vnc paints the X cursor into the framebuffer unless the
> client asks for the Cursor pseudo-encoding, and at the scene geometry the
> pointer rests on the scene rather than beside it. Its capture therefore
> runs `--nocursor`, which puts a cursor rectangle in the fixture that a
> replaying client has to discard the same way: `conditions.json` records
> `nocursor` for that, alongside the pixel format and the JPEG quality, and
> for the same reason.
>
> **the reshape** — x11vnc's capture runs `--nocursor`, which requests the
> Cursor pseudo-encoding so the pointer arrives as its own rectangle rather
> than painted into the framebuffer. `conditions.json` records it beside the
> pixel format, because a replaying client has to discard that rectangle too.

A reshape carries every fact that survived the one test. If facts are
leaving, that is a delete or a rewrite and it gets judged as one. A reshape
that came out longer and clearer is a good reshape.

### What a rewrite is

Rewrite is not a softer delete. Before writing a replacement, put the
block's fact through the one test as if authoring it at that line today,
with the original gone. If the fact is already in the design document the
block cites, the code below it, the docstring above it or the commit body,
there is nothing to rewrite and the verdict is delete.

**"It is useful guidance" is not a keep.** A block that tells the reader what
the layout is, what an invariant is, or how to think about a design is still
deleted when the code, the directory or the type already shows it. The test is
where the fact lives, never how helpful the sentence sounds.

Stripping a label, removing the "now" from a sentence about the change, or
dropping the offending clause deletes part of a block. It does not rewrite it.
If the defect is what the block says rather than how it says it, no rewrite
exists.

A rewrite is finished when it is a complete sentence, states the fact rather
than gesturing at it, and still reads correctly with the code hidden. If
your rewrite is shorter than the original but no clearer, the verdict was
delete. Shortening is not a fix; a shortened unnecessary comment is still
unnecessary, and now also cryptic.

> **before** — `# A rectangle's dimensions are u16, so this bounds nothing on
> its own; the guard is against a server that sends a rectangle larger than
> the framebuffer it announced, which the u16 range permits.`
>
> **the trim** — `# set greater than max value`. Nobody can now tell what it
> guards or why the constant has that value.
>
> **the rewrite** — `# Greater than any u16 dimension, so it refuses nothing
> until a subclass narrows it.`

## Three things the sweep does not reach

**Published API reference.** If a module is pulled into generated docs
(Sphinx `automodule`, godoc, rustdoc, javadoc), its public docstrings are
what a caller reads instead of the code. "Restates the name" does not apply.
Judge those for accuracy: a docstring naming a parameter that no longer
exists is the defect. Grep the docs directory for the module name first.

**Strings the tooling prints.** A test method's docstring is its label in
verbose runners and CI logs; the same goes for argparse help, `__doc__` used
as CLI usage, and deprecation messages. Deleting one blanks a line in
someone's report. Run the tool and look before sweeping these.

**Vendored code.** Imported third-party files carry their original author's
conventions. Check provenance: a copyright line naming someone outside the
project, or a first commit that adds the file whole. Leave them, and exclude
them when sampling the repo for what good looks like.

## CHANGELOG entries

Read by someone scanning a release to decide whether it affects them. One
line, one user-visible fact: what is different for them now. The mechanism,
the old behaviour and the reassurance that something else is unchanged are
commit-message material.

> ``vncdo`` failures print to stderr as plain messages (@sibson, #395)

**The cut test.** Delete everything after the first clause. Does a reader
still know whether this release affects them? If yes, the rest was never
load-bearing.

| In an entry | Verdict |
|---|---|
| The mechanism: how the bug worked, which call was wrong | delete |
| What did not change | delete unless a reader would assume otherwise |
| A detail only visible under a debug flag | delete |
| The user-visible symptom, or what a user must now do differently | keep |
| A break, migration, or flag whose meaning changed | keep, plus the sentence saying what to do |

## Commit and PR bodies

Read by someone deciding where to spend their attention. Size tracks the
diff, not the session that produced it: roughly one line per ten lines of
diff, six lines at most unless asked for more. The first line says what
changed, in the user's terms where the change is visible to a user. Then
why, if the diff does not make it obvious. Then stop.

Count the lines. Over the budget, cut whole sentences, starting with any
that restate the diff. Do not reflow a long body into fewer, denser lines.

**Say nothing about checks CI runs.** A "Tested:" line naming the suite and
the linter tells the reviewer what a red check would have. Name only what
you ran that CI does not: a manual repro, a run against a server the fleet
does not carry.

| In a body | Verdict |
|---|---|
| What changed, sized to the diff | keep |
| Why it changed, when not obvious from the diff | keep |
| A checklist naming checks CI already gates on | delete |
| How the change was landed: wrong branch, late push, a retry | delete |
| "Follow-up to #N" | keep only if it changes how the reviewer reads the diff |
| Summary / Test plan headers on a change too small for sections | delete the headers, keep the two facts as lines |
| What was deliberately left alone | keep only if a reviewer would otherwise flag it |

## Docs beside the code

A README or spec grows the same way comments do, by accumulating the
investigation that produced the current design. Evidence, error strings, the
tools that refused, what upstream shipped in 2022: that is what the commits
that found it are for. The doc carries the conclusion and the constraints a
reader will hit.

The test: would this line still be worth reading by someone who never saw
the branch that changed it? A sentence that only answers "why isn't it the
other way" is journey, not documentation.

**Judge the section before its sentences.** For each heading, command block
and table, ask:

1. **Would a reader find this without the doc?** A `make` target, a workflow
   file, a config file or a directory listing counts as found. So does
   anything one source file shows: a function list, a signature, the order of
   calls inside a helper. Delete the section; don't condense it. Keep a
   warning about something destructive, even when the command beside it goes,
   and keep the first steps for a newcomer when no other file gives them.
   A tool's normal behaviour counts as found too. If the sentence would be
   just as true in any other project that uses the tool, the tool's own docs
   hold it: delete it, don't shorten it.
2. **Is it documentation, or work still to do?** A list of missing tests,
   duplicated facts or planned refactoring is a backlog. Move it to the
   tracker.
3. **Is the thing it describes right?** Three commands that always run
   together should be one, a tool nothing uses should go, and a misleading
   name should change. Report these as changes to the code, not the prose.
4. **Is this its home?** Each fact has one. When another doc owns it, link
   there instead of restating it. An agent file (`CLAUDE.md`, `AGENTS.md`)
   holds rules; a procedure goes in the developer doc, with a link. A link
   from an agent file to a long doc names the questions that need the doc, so
   a contained fix does not load it.

What survives in an architecture doc is what no single source file shows:
invariants a change must keep, rules that cross modules, and constraints
imposed from outside.

**An invariant needs a reader who can break it from somewhere else.** Ask
where someone would be editing when they break it. If the code, docstring or
error there already tells them, delete the line, however silent the failure.
If it survives, it says what goes wrong and for whom. A true detail about one
function, set down among rules it has no connection to, is a delete.

**Name the problem before the mechanism.** A section that opens with how
something works, such as a class, a hook or a pattern, leaves the reader
guessing why it exists. Open with the need it meets, then how it meets it.

**Draw an order or a structure, write a fact.** When several parties act in
sequence and the order matters, or when boxes and arrows show what depends on
what, use a diagram the docs already render, such as Mermaid. Redraw one made
of ASCII characters. Independent facts with no order between them stay prose.

Being true is not a reason to keep a section. Check the facts only in what
survives, and run or parse every example a reader will copy.

Run the repo's prose linter first if it has one (`.vale.ini`, a `make`
target). It clears sentence mechanics out of the sweep's way; it does not
know which facts are load-bearing. Then sweep with the same verdicts as a
comment: a paragraph narrating the code is a delete in `specs/` as it is in
the file it describes, and a table cell so generic it could describe any row
is not documentation.

## Quick reference

| Candidate | Verdict |
|---|---|
| Restates the identifier name, the next line, or the docstring above it | delete |
| Paraphrases the code, class, or module it describes, even accurately | delete |
| Docstring opening that renames the function in prose | delete that sentence |
| Anything in the language reference, library docs, or spec | delete |
| Names who calls this, or where it is used from | delete; a search finds it and it goes stale |
| Describes the change: "now watches", "no longer needs", "was previously" | delete; commit-message material |
| Names the task, issue, PR, or an alternative that was rejected | delete; commit-message material |
| Answers a review comment, or points at the thread that prompted it | delete; the next reader is not in that thread |
| Explains why the design is this rather than something else | delete; that is the commit body |
| File header saying what the file is for, or which env vars it reads | delete; the name says the first, the code the second |
| True when written, false now: a deleted file, a caller that stopped calling | delete, and check its neighbours |
| Banner or section-divider comment | delete |
| Commented-out code | delete; that is what version control is for |
| Cites a requirement by bare identifier: `R3`, `N2`, even in the document that defines it | rewrite: name the constraint, or the document by title |
| A heading naming no subject the reader can recognise | rewrite to name the thing it is about, or delete the section under it |
| A table cell so generic it could describe any row | rewrite to name the specific thing, or drop the column |
| Asserts what an external system does, with no cited spec or stated observation | delete, or rewrite down to what was observed |
| Compressed until the reasoning is gone | rewrite at full length |
| Opens with the background and reaches the decision a sentence later | reshape: lead with the decision |
| States the case that does not apply: "X unless Y" | reshape: state the case that holds |
| Facts chained through `therefore`, `which`, a colon | reshape: one fact per clause |
| "the same way", "for that", "for the same reason" | reshape: name the referent |
| A behaviour nothing in the code enforces, or a constraint from outside the file, written nowhere | keep, once it passes the shape test |
| A fact in the commit body that the next reader of the code will hit, written nowhere else | add, at the line where they hit it |
