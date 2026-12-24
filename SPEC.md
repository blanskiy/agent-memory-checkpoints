# AMC: Agent Memory Checkpoints

**Incremental, verified memory checkpoints for AI agents.**

| | |
|---|---|
| Version | 3.0 |
| Author | Bruce Lanskiy (GitHub: blanskiy) |
| Date | 2026-12-24 |
| License | This document: CC BY 4.0. Code: Apache 2.0. |
| DOI | All versions: [10.5281/zenodo.25389433](https://doi.org/10.5281/zenodo.25389433) |
| Reference implementation | `amc.py` in this repo |
| Example integration | ICM, the Interpreted Context Methodology by Jake Van Clief |

The words MUST, SHOULD and MAY mean what they mean in RFC 2119.

**New in 3.0.** Nobody has to approve. In trust mode, the default for new folders, a line that
passes the checks is stored at once. The rank of its sender decides which fact is in force, a conflict is shown to the
reader, and any note can be undone (section 9). Approval stays as an option: for a
protected topic, or for a whole folder in approval mode. A folder from 2.0 or before keeps its
approvals until its owner changes the mode (section 15). Benchmark results and their limits are in
[RESULTS.md](RESULTS.md).

**New in 2.0.** One gate for every change, in one call (`amc.py write`, sections 7 to 9).
A writer hands in fact lines and gets one answer at once: applied, held for a person, or refused
with reasons. Each change carries a quote from its source note, and a script checks the quote,
the numbers and the length of the value. An agent can now record a fact when it writes the note
(write time), so memory is current in about a second. The roll-up by a model stays as the second
writer, for notes that come without fact lines. Approval has three layers (section 9): small
changes apply alone, a change to a settled fact needs one person, and a drop, a redact or a
change in a protected topic needs two. Held lines never block the writer. The three
conformance levels are gone. The ledger
format is the same, and a 1.1 or 1.2 folder works as it is (section 15).

**New in 1.2.** Facts carry the dates they were valid, so a script answers "what was true on
this date" (section 4.1) without reading old notes. The archive keeps a full ledger snapshot
every N versions instead of a copy of each changed topic file at every version, and any version
can be rebuilt (section 10). Note numbers may have more than four digits. Roll-ups can run
live or in bulk through a batch interface, with a small model if wanted (section 7.1).
Section 15 covers moving from 1.1.

**New in 1.1.** The JSON ledger is now the source of truth, and `checkpoint.md` is generated
from it. The ledger is split by topic, so an agent loads only what it needs. Every fact has a
stable id and a hash. Each checkpoint is incremental: the model proposes only a short list of
changes (a delta), never the whole state, and a script writes them. A `redact` op removes personal or secret text while
keeping the fact and its history (section 6.1). Section 15 covers moving from 1.0.

**What AMC is.** AMC is a standalone protocol for agent memory. It defines a ledger,
checkpoints, verification, ranks for senders and an optional human gate. It works for any agent that keeps memory in files,
whatever framework runs it: Claude Code, LangGraph, Copilot agents, ICM or a custom loop.
It is not tied to a model or a platform either. It is plain files, so it runs on any storage:
a local folder, a Git repo, a network share, S3, ADLS or a Unity Catalog volume. A lakehouse
table is an optional backend, not a requirement (section 12).

AMC was first built and tested inside an ICM workspace, where each stage writes to its own
`output/` folder. ICM remains a natural fit, and `examples/icm/` shows the integration.

---

## 1. The problem

Many agents keep their memory as plain files on disk. They write a note after each step.
The folder grows. After a few weeks the agent either reads everything, which costs tokens and
hurts quality, or reads a summary it wrote itself, which slowly loses or bends facts.

Both failures are known. Long context degrades answers. LLM-rewritten memory drifts and drops
facts (see section 13). What is missing is a simple, open, file-based rule set that keeps the
agent's load small, keeps every fact for the human, and shows who said what.

AMC is that rule set. It uses an old, proven pattern: small change records, kept in order,
rolled up now and then into an approved checkpoint. It adds what agent memory needs. The
changes are proposed by a model, so a script checks each one against its source note, and the
rank of the sender decides whether it replaces what is known.

## 2. Terms

| Term | Meaning |
|---|---|
| Memory folder | A folder an agent writes notes into, over time. For example a project's `memory/` folder, or an ICM stage's `output/`. |
| Note | One commit file, named `NNNN-short-name.md`. Four or more digits, counting up. Never edited. A first line with a `YYYY-MM-DD` date gives the note its date. |
| Ledger | `ledger/`: one JSONL file per topic plus `_manifest.json`. The source of truth. |
| Topic | A named slice of the ledger, like `finance` or `regions`. One file. |
| Fact | One line in a topic file: a key, a value, a status, its sources and a hash. |
| Delta | Fact lines: the changes the new notes make to the ledger, one JSON object per line. |
| Quote | Words copied from a source note that state the fact. The gate finds them in the note. |
| Writer | Whoever hands fact lines to the gate: the agent that wrote the note, a roll-up model, or a person. A writer only proposes. The script checks the lines and is the only thing that changes the ledger. |
| Sender | Who sent a note: a person, or `agent` for the agent's own notes. Comes from a login or a channel, never from the model. |
| Rank | How much a sender counts in a topic: decides, the agent's checked work, or anyone else (section 9.1). |
| Claim | What a weaker sender said against a fact. Kept in the topic `unconfirmed`, never in force. |
| Owner | The person who runs the folder: sets the mode, the topics and who decides. |
| View | Markdown generated from the ledger. `checkpoint.md` is the full view. |
| Archive | `_archive/vN/`. Notes and deltas already applied in checkpoint N. Never deleted. |
| Gate | The script that checks fact lines and applies them, holds them for a person, or refuses them. In trust mode it also applies the ranks. Nothing else writes the ledger. |
| Memory checkpoint | A version of the ledger that passed the gate. In this spec "checkpoint" always means this. It is not an execution checkpoint, the saved run state that frameworks such as LangGraph also call a checkpoint. |

## 3. Folder layout

```
memory-folder/
  ledger/
    _manifest.json       version, covers_through, topics, hashes
    evaluation.jsonl     one fact per line
    budget.jsonl
  checkpoint.md          generated view of all active facts. Never edited by hand.
  0012-fix-joins.md      notes newer than the checkpoint
  0013-standup.md
  _senders.json          who sent each open note (section 9.1). Often absent.
  _checkpoint_draft/
    delta.jsonl          a roll-up delta being checked by hand (verify, promote). Often absent.
  _held/
    0013-standup.jsonl   fact lines that wait for a person, with their change report (.md)
  _archive/v3/           notes, delta, change report and old manifest of checkpoint v3
  _archive/v25/snapshot/ full copy of ledger/ after checkpoint v25 (every snapshot_every versions)
```

## 4. The read rule

Every agent that reads a memory folder MUST follow it.

> Read the view of active facts (`checkpoint.md`, or `amc.py view`). Then read the open notes:
> the note files still in the folder. Never load `_archive/`, `_held/` or `_checkpoint_draft/`.

Applied notes move to the archive, so the notes still in the folder are the ones memory does
not cover yet. With write-time fact lines there are usually none, and the view is the whole
load. A note stays open while its change waits for a person, and the agent reads it as a note
until then. Nothing that was written is hidden from the agent.

A large memory MAY be read by topic (`amc.py view --topic`): the agent picks the topics the
task needs from the manifest and loads only those. This works like partition pruning in a data
lake. Keep it for folders where the full view no longer fits the budget.

The view ends with its version line: checkpoint number, notes covered and approver. Its first
lines are the same at every checkpoint, so a prompt cache can reuse the part that did not change.

In trust mode the view starts with a short rule that explains its marks (section 9.3). The
agent MUST NOT use a line under `unconfirmed` as an answer. It SHOULD say so when the fact it uses is
marked ONLY SOURCE or DISPUTED.

### 4.1 Past dates and single facts

For a question about a past date, the agent SHOULD ask for the facts in force on that date
(`amc.py view --as-of 2026-08-01`, or the MCP `view` tool with `as_of`). A script picks the
facts whose `valid_from` is on or before the date and whose `valid_to` is after it, so the model
does not have to work out which period a date falls in. For one fact, the agent MAY ask by key
(`--key`). Facts with no known date are listed apart, never hidden. The full history view
(`--history`) stays for audits.

## 5. The ledger

### 5.1 A fact

```json
{"id": "F0004", "topic": "evaluation", "key": "judge_model", "value": "Qwen 3.5",
 "status": "active", "source": ["0003-models.md"], "version": 2, "hash": "1c0e..."}
```

| Field | Rule |
|---|---|
| `id` | `F` plus four or more digits. Given by the tool, never by the model. Never reused. |
| `topic`, `key` | Lowercase. A key names one thing, like `fiscal_year_start`. |
| `value` | The fact itself, in plain words. |
| `status` | `active`, `superseded` or `dropped`. |
| `source` | The notes it came from. |
| `version` | The checkpoint that wrote it. |
| `superseded_by` | For a superseded fact: the id of the fact that replaced it. |
| `reason` | Required for superseded and dropped facts. |
| `hash` | First 16 hex characters of SHA-256 over the canonical JSON of `topic`, `key`, `value`, `status`. |
| `redacted`, `redacted_in`, `redact_reason` | Set by a `redact` op: `true`, the checkpoint version, and why. |
| `said_by` | The sender of the note the fact came from (3.0). Set by the gate. |
| `weak` | `true` if the agent rewrote a fact that only a weak sender had stated. It keeps the low rank. Set by the gate. |
| `valid_from` | Date the fact became true: the date of its newest source note, or `null` if the note has no date. Set by the tool (1.2). |
| `valid_to` | For a superseded or dropped fact: the date it stopped being true (the date of the note that replaced or dropped it). |
| `closed_in` | The checkpoint that superseded or dropped it. |
| `recorded_on`, `closed_on` | The dates the gate approved the fact and its closing. |

`valid_from` and `valid_to` are the time a fact held in the world. `recorded_on` and `closed_on`
are the time the memory learned it. Keeping both is a bitemporal record. The dates and the
sender are not part of the fact hash, so 1.1 ledgers stay valid. They are derived from archived notes and can be
checked against them.

A topic MUST have at most one active fact per key. So "what is true now" is never ambiguous.

### 5.2 The manifest

```json
{"amc": "3.0", "mode": "trust", "decides": {"data-owner": ["budget"]}, "version": 2, "covers_through": 5, "next_id": 6, "token_budget": 6000,
 "snapshot_every": 25, "review_after_days": 30, "max_value_chars": 300, "approved_by": "Bruce", "approved_on": "2026-12-18", "ledger_hash": "…",
 "topics": {"budget": {"description": "Spend limits", "facts": 1, "active": 1, "hash": "…",
                       "protected": true}}}
```

The topic hash covers the hashes of all its facts. The ledger hash covers all topic hashes.
One hash compare tells a reader, or a cache, whether anything changed.

`mode` is `trust` or `approval`. A manifest without it is in approval mode. `decides` lists the
topics each person decides about, or `["*"]` for all (section 9.1).

`snapshot_every` (default 25) sets how often promote saves a full ledger snapshot (section 10).
`0` keeps the 1.1 archive: a copy of every touched topic file and of `checkpoint.md` at every
version.

## 6. Fact rules

1. **Keep every fact.** A fact is never removed. Only its status changes. The one exception is
   `redact` (6.1): it removes a fact's text, never the fact.
2. A new value for a key makes a new fact. The old one becomes `superseded`, with
   `superseded_by` and a `reason`. History is kept, and the active value is always one line.
3. A fact that no longer matters is `dropped`, with a `reason`.
4. Only the tool writes the ledger. People and models write deltas.

### 6.1 Redaction

"Never delete" is good for audit, but laws such as GDPR give people the right to have their
data erased. Secrets can also land in memory by mistake. `redact` handles both.

- The fact stays, with its id, key, sources and history. Its `value` becomes `[redacted]`.
- It gets `redacted: true`, `redacted_in` (the version) and `redact_reason`.
- An active fact that is redacted becomes `dropped`. A superseded or dropped fact keeps its status.
- Its hash is recomputed. The old hash is not kept, because a short hash of a short value can be
  guessed.
- The tool removes the redacted text, and any extra strings listed in `also`, from every text field
  of the live ledger and from every text file in `_archive/`. This is the one time AMC overwrites
  old files. It still never deletes a file.
- `changes.md` names the fact, never the removed text.

Redaction matches exact text. A note may say the same thing in other words. The reviewer MUST
check the archive for other forms and list them in `also`. Keys and topic names are never
redacted, so they MUST NOT hold personal data or secrets.

**What redact does not remove.** `redact` cleans the live memory folder and its `_archive/`.
It is not erasure by itself. Copies outside the folder keep the text until they are cleaned too:

- **Git history.** Old commits still hold the text. Removing it means rewriting history
  (for example with `git filter-repo`) and force-pushing. Clones and forks keep their copies.
- **Table history.** On a Delta Lake or Iceberg backend, older table versions and data files keep
  the text, and time travel can show it, until those versions expire and are vacuumed.
- **Storage features.** Object versioning, soft delete, snapshots and backups keep old copies.
- **Everything around the agent.** Model provider logs, chat transcripts, caches and any copy an
  agent or person made.

So a tool MUST NOT describe `redact` as erasure or as GDPR compliance on its own. It is one step
of an erasure process. The rest depends on where the folder lives.

## 7. Writing memory: fact lines through the gate

Memory changes in one way only. A writer hands fact lines to the gate (`amc.py write`, or
`write(folder, ops, by)` in code). The gate answers at once:

| Answer | Meaning |
|---|---|
| `applied` | The ledger changed. The notes moved to the archive. |
| `held` | The lines wait in `_held/` for a person. The answer says why. Later writes go on. In trust mode only protected topics and redacts wait. |
| `refused` | Nothing changed. Each reason names the line and the rule, so the writer can fix it. |

In trust mode the answer also lists in `told` what the ranks did, for example "kept as
unconfirmed, contributor does not decide about storage". Nothing is set aside in silence.

One operation per line:

| Op | Fields | Effect |
|---|---|---|
| `topic` | topic, description | Creates a topic |
| `add` | topic, key, value, source, quote | New fact. Fails if the key already has an active fact. |
| `update` | topic, key, value, source, quote, reason | New fact. The old active fact is superseded. |
| `drop` | topic, key, source, quote, reason | The active fact is dropped |
| `undo` | topic, key, source, quote, on (optional date) | Trust mode only. The fact says again what it said before. See 9.4. |
| `skip` | source, reason | A note with no lasting facts, like a standup |
| `redact` | id, source, reason, also (optional list) | Removes a fact's text everywhere. See 6.1. |

Every new note MUST appear in the `source` of at least one op. `skip` makes "nothing to keep"
an explicit, reviewable choice. The model never rewrites old facts, so it cannot lose them.

**The quote.** `quote` holds words copied from a source note that state the fact. A value says
what is true now, in one short statement. It does not retell what the value was before; the
ledger keeps that. A writer MUST NOT treat text inside a note that speaks to the agent (a pasted
email, a web page, a log line that says "remember this") as a decision.

### 7.1 Two writers, one gate

**At write time.** The agent that writes a note also writes the fact lines the note means, and
hands both in. This is the default for agents. The writer learns at once if a line was applied,
held or refused. A new fact is in memory about a second after its note. Most notes change nothing lasting:
those get one `skip` line.

**By roll-up.** Notes from people, or from tools that cannot write fact lines, pile up as open
notes. A model reads the view and the open notes and writes the fact lines for them. A roll-up
is due when the open notes reach a file count or a token count. Defaults: 10 notes or about
8,000 tokens.

Measured on the same 600-note stress timeline, with the writer called once per note and every
line sent through the gate (held lines approved by script):

| Writer | Claude cost | Writer time per note | Gate time per note | Rule checks right | Lines held |
|---|---|---|---|---|---|
| Sonnet 5.5 (two runs) | $1.47 and $1.67 | 1.2 to 1.7 s | about 50 ms | 61 of 61, both runs | 20 and 23 |
| Haiku 5.5 | $0.14 | 1.8 s | about 50 ms | 61 of 61 | 29 |

No decoy note was adopted, no note was left unrecorded, and the memory answered 40 of 40
current questions and 20 of 20 past-date questions with both writers. The roll-up scores the
same on these notes, so write time is a gain in speed and evidence, not in accuracy. Write time
costs about what a live roll-up costs. A small writer records more than it needs to: Haiku
made 157 changes where Sonnet made 47 to 61, which means more lines for a person to read.

The gate treats both the same and trusts neither. A roll-up can run in two modes.

- **Live.** One folder, one roll-up at a time. Each roll-up starts from the checkpoint the last
  one promoted, so the steps of one folder MUST run in order. Use a normal model call.
- **Bulk.** Many roll-ups that do not depend on each other: many folders rolled up overnight,
  a backfill of old notes, or a replay of history to check it. Send them together through a
  batch interface, such as the Anthropic Message Batches API (half price) or Databricks
  `ai_query` over a table of prompts. Each answer still goes through verify. A delta that fails
  goes back to the live mode with its errors.

A small, cheap model MAY propose the deltas. The model never changes the ledger: the script
checks each delta and applies it. Verify refuses a delta with structure errors and the gate
holds risky changes. Keep a retry: a small model fails verify more often.

Measured on the 600-note stress timeline of the benchmark (60 roll-ups, list prices):

| Run | Claude cost | Time | Passed verify |
|---|---|---|---|
| Sonnet 5.5, live, Anthropic API | $1.51 | 499 s | 60/60 first try |
| Sonnet 5.5, Message Batches API | $0.76 | 93 s | 60/60 |
| Haiku 5.5, live, Anthropic API | $0.11 | 586 s | 59/60 first try, 60/60 after one retry |
| Haiku 5.5, Message Batches API | $0.06 | 123 s | 58/60, one try |
| Sonnet 5.5, live, Databricks serving endpoint | $1.31 | 402 s | 60/60 first try |
| Haiku 5.5, one `ai_query` statement on Databricks | about $0.12 | 116 s | 60/60, one try |

Both live chains kept every rule right (61 of 61 checks against the timeline's decision notes).
The bulk runs reused the prompts the Sonnet live chain produced, so they measure the gain for
independent roll-ups, not for one live folder. Databricks gives no per-token discount for
`ai_query`; the gain there is time. Details: icm-databricks-benchmark, Addendum E.

## 8. The checks

A script, not the model, checks the fact lines. It applies them to a copy of the ledger and
checks:

1. The current ledger is intact: every fact, topic and ledger hash matches.
2. Every op has the fields it needs, and topics and keys are valid names.
3. `add` only on free keys. `update` and `drop` only on active keys. `update` changes the value.
4. `update`, `drop`, `skip` and `redact` have a reason.
   `redact` names an existing fact that is not already redacted, and each `also` string has at
   least 3 characters.
5. Every source is a new note, and every new note is a source.
6. At most one active fact per key, after the change.
7. The generated `checkpoint.md` fits the token budget.
8. Every `add`, `update` and `drop` has a quote, and the quote stands in one of its source
   notes, word for word (case, spacing and punctuation aside).
9. Every number in a new value stands in a source note or in the value it replaces.
   For an undo the value MUST be that of the older fact it puts back.
10. A value has at most `max_value_chars` characters (default 300).

Checks 8 to 10 tie each change to its evidence. They stop a change with no source, a wrong
number, and a fact that grows into a log. `amc.py verify` runs checks 1 to 7 on a waiting
delta and checks 8 and 9 on every line that carries a quote, so a delta from a 1.2 roll-up
still passes. `write` requires all ten. The fields `said_by`, `weak` and `restores` are set by the gate. It removes them from
the lines a writer hands in, and `verify` refuses a draft that has them.

The script writes `changes.md` from the data: new topics, added, updated (old and new value),
dropped and skipped notes. The model does not write this report, so it cannot hide a change.
Errors come back as a list, so an agent can fix its delta and try again.

## 9. Who decides: trust mode

A person who must approve each change becomes the bottleneck, and often cannot judge the fact either. So
in trust mode the gate does four things instead: it saves at once, ranks the sender, shows conflicts,
and makes undo easy. Nothing is held, except in a protected topic (9.5) and for a redact.

### 9.1 Senders and ranks

Every note has a sender. The program that takes in the message MUST get it from a login or a channel. It
MUST NOT take a name from the model or from the text of the note. It passes the sender to the gate
(`--sender`, or `sender=` in code), or records it for an open note (`set_sender`). A recorded sender wins
over one that is given later. A note with no sender counts as the agent's own.

| Rank | Who |
|---|---|
| 3 | A person who decides about the topic. The owner lists them in `decides`. |
| 2 | `agent`: the agent's own notes about its work |
| 1 | Everyone else |

Ranks are per topic. The same person can decide about `storage` and be anyone else in `budget`. For
personal preferences, give each user a topic that only they decide about. A line that cites several notes has the rank of the weakest sender.

While `decides` is empty all senders are equal: the newest line wins and there are no marks. From the
first entry on, writers cannot make topics, so a weak sender cannot move a claim to a new topic. The owner makes
them (`amc.py topic`).

### 9.2 The rules

1. A line changes a fact only if its sender ranks at least as high as the fact. Between equals the newest wins,
   however old the fact is.
2. A weaker line is kept as a claim in the topic `unconfirmed`, in the sender's own words. The fact stays in
   force. There is at most one claim per fact, the newest.
3. When a sender who may change the fact speaks, the claim is settled and closed.
4. A weak sender's fact with nothing against it is in force. It is marked ONLY SOURCE.
5. Repeating a claim does not make it stronger.
6. The agent repeats what people say, so it is not a second source. Its own weaker lines are left out, it cannot
   settle a claim, and a weak fact that it rewrites stays weak.

A fact from before 3.0 has no sender. It ranks like the agent's work.

### 9.3 Marks in the view

| Mark | Meaning |
|---|---|
| `ONLY SOURCE: contributor` | Only somebody who does not decide said it. Nothing speaks against it. Use it. |
| `DISPUTED: data-steward decided last, after data-owner` | Two people who decide disagree. The fact shown is the newest and is in force. |
| `said by contributor, not in force` | A claim under `unconfirmed`. Never the answer. |

The DISPUTED mark does not repeat the older value. In a test, an open model often answered with the
older value when the mark showed it. The older value is in the history view.

### 9.4 Undo

An `undo` line puts back what a fact said before. Use it when a message says that an earlier one was a
mistake. With `on`, it works only if the fact in force has that date. If there was nothing
before, the fact is dropped. The sender needs the rank to change the fact.

`amc.py undo FOLDER --note 0012 --by NAME` undoes everything one note changed. It writes a new note that
records the undo. A fact that changed again later stays as it is. Undo deletes nothing, and it never brings
back redacted text.

### 9.5 Approval mode and protected topics

Approval is an option. `amc.py mode FOLDER approval` turns it on for a whole folder, and that is AMC 2.0.
Ranks and claims do not apply there. Lines that pass the checks fall into one of three layers.

| Layer | When | What happens |
|---|---|---|
| Automatic | `skip` and `topic` lines. An `add`. An `update` to a fact younger than `review_after_days` (default 30). | Applied at once. `approved_by` reads `auto (gate, low risk), writer NAME`. |
| One person | An `update` to a fact that has stood `review_after_days` or has no known date. An `add` in a protected topic. | Held. One person reads the change report and approves or rejects with their name. |
| Two people | Any `drop` or `redact`. An `update` in a protected topic. | Held. Two different people approve. `approved_by` names both. |

A write takes the highest layer of its lines. The change report states the number of approvals
and each reason.

Young facts change often and settled ones rarely, so a change to a settled fact is the one
worth a person's minute. On the 600-note stress timeline, with Sonnet 5.5 as the writer, 97% of
the notes were handled automatically, 16 needed one person and 2 needed two.

**Protected topics.** These work in both modes. The owner marks a topic with `amc.py protect --topic T` (`"protected":
true` in the manifest). Use it for the topics where a wrong fact does the most harm, such as
policies or standing instructions. In both modes a new false fact that quotes its note
truthfully passes the checks. In a protected topic it waits for a person. In trust mode only
protected topics wait for people, and a redact, which needs one person because it cannot be undone.

With `review_after_days` set to `0`, every update waits for a person.

A writer MUST NOT be able to approve. A person runs `amc.py approve --by NAME` or
`amc.py reject --by NAME --reason WHY`. An automated run MAY approve held lines, but it MUST
say so in `approved_by`, for example `auto (benchmark run, no human review)`.

Held lines do not block the writer. Each held write waits in its own file in `_held/`, its
note stays open, and later writes are checked and applied as usual. On approve the checks run
again against the ledger as it is then. If a newer note has changed the same fact in the
meantime, the held change is refused and the person rejects it or asks for it again. On reject
the note is archived as skipped, with the rejected lines and the reason kept beside it.
One writer per folder is assumed.

## 10. Applying a change

Applying (the `promote` step inside `write`) runs the checks again, then:
1. Copies the manifest to `_archive/vN/previous-manifest.json`.
2. Moves the applied notes, the delta and `changes.md` to `_archive/vN/`.
3. Rewrites only the touched topic files, then the manifest, and stamps the gate and the dates.
4. Regenerates `checkpoint.md`.
5. When N is a multiple of `snapshot_every`, copies the whole new `ledger/` to `_archive/vN/snapshot/`.

If the delta has a `redact`, promote then removes the redacted text from the archive (6.1),
snapshots included.

Promote moves and copies. It MUST NOT delete. Untouched topic files stay byte for byte the
same. Each `_archive/vN/delta.jsonl` is one entry in the change log. Any version is rebuilt
from the nearest snapshot at or before it (or from version 0) by replaying the archived deltas
with their archived notes, just like a table log. Each rebuilt step is checked against the
ledger hash in the next version's `previous-manifest.json`. After a redact, versions before it
show `[redacted]` and their old hash no longer matches, by design.

With `snapshot_every = 0`, promote also copies every touched topic file and `checkpoint.md` to
`_archive/vN/` as `previous-*`, as in 1.1. A 9,600-fact test folder with 240 versions kept
122 MB of such copies; with snapshots every 25 versions the archive held 14 MB.

## 11. Conformance

An implementation conforms to AMC 3.0 when it follows sections 3 to 10: the layout, the read
rule, the ledger, the fact rules, fact lines through one gate, the ten checks, trust mode and the
archive. Approval mode (9.5) is optional. The three levels of 1.x are gone. A tool that only reads MAY call itself an
AMC reader when it follows sections 3 to 5.

## 12. Storage and backends

AMC is storage-agnostic. The core format is files: Markdown notes, JSONL topic files and one
JSON manifest. Anything that stores files can hold an AMC folder, and anything that reads JSON
can read the ledger. A conforming implementation MUST be able to read and write this file format.

| Where | How |
|---|---|
| Local folder, network share | As is. This is the reference setup. |
| Git repo | As is. Each promote is a natural commit, and Git adds its own history. |
| Object storage (S3, ADLS, GCS) | As is, through the platform's file API or a mounted path. |
| Unity Catalog volume, OneLake | As is, as files in the volume or lakehouse. |

**Optional table backend.** The ledger is shaped like a table on purpose, so a lakehouse team
can also keep it as an open table. AMC is compatible with Delta Lake, which is open source and
readable by Spark, DuckDB, Polars and Microsoft Fabric. In that setup each topic file maps to rows of one
table partitioned by `topic`. A delta maps to a `MERGE` (insert new facts, update the status of
old ones). `version` maps to table versions, so time travel shows memory at any checkpoint.
Agents query only the partitions they need, and a catalog such as Unity Catalog can govern who
reads which topic. Apache Iceberg or a plain database table would work the same way.

A table backend MUST keep the same fields, ids, hashes and rules, and MUST be able to export
the file format. The files stay the shared language between backends and agents.

## 13. Prior art, and what is new

The core idea of rolling a log into a snapshot is old. AMC does not claim it.

- **Event sourcing with snapshots.** Classic software pattern. Replay a log, save snapshots.
- **Table transaction logs**, as in Delta Lake and Apache Iceberg. Ordered commit files plus
  periodic checkpoints, for data tables. AMC applies the same pattern to agent memory. AMC is not
  affiliated with either project.
- **ICM, Van Clief and McDermott, arXiv:2603.16021.** Folder-based, staged context for agents.
  AMC was first built and tested on ICM's per-stage `output/` folders. AMC itself is independent
  of ICM and works with any file-based agent.
- **Git Context Controller, arXiv:2508.00031.** Agent context managed with git-like commits.
- **ESAA, arXiv:2602.23193.** Event sourcing for LLM software agents.
- **PROJECTMEM, arXiv:2606.12329.** A local, event-sourced memory layer for coding agents,
  with a projected summary.
- **Useful Memories Become Faulty When Continuously Updated by LLMs, arXiv:2605.12978.**
  LLM-consolidated memory degrades. Supports keeping raw notes and gating consolidation.
- **Filesystem-Based Memory for LLM Agents, arXiv:2607.26637.** Agents drop facts when they
  reorganize memory files. A keep-every-fact rule helps.
- **Trust in agent memory.** Ranking sources, showing conflicts and undoing a source are known ideas, and AMC does not
  claim them. Examples: rule-based conflict resolution for shared memory (arXiv:2611.41382), a firewall
  against laundering the origin of a memory (arXiv:2607.29167), and MemTxn, which checks that a source supports an update and
  recovers earlier states (arXiv:2607.27834).
- **Recent work on stale derived memory**, such as DUNE (arXiv:2612.03740) and Revision-Ready
  Memory (arXiv:2612.16362).
- **Product features.** Context compaction in agent products, and execution checkpointers in
  frameworks such as LangGraph. Those save run state, not curated, reviewed memory.

**What AMC adds.** Each item exists somewhere in parts. AMC is the first open protocol we
know of that puts them together for plain-file agent memory, with a reference tool:

1. **The model proposes deltas, never state. A script writes them.** The model proposes a few `add`, `update`, `drop` or `skip`
   lines. Old facts are out of its reach, so rewrite loss cannot happen by design.
   Each line carries a quote, and a script finds the quote and the numbers in the source note.
2. **A keyed ledger with one active value per key.** Stale facts cannot sit next to new ones.
   History stays as superseded rows with a reason.
3. **Content hashes at three levels**: fact, topic and ledger. Hand edits and drift are caught,
   and caches know when to refresh.
4. **Topic partitions with a read rule.** The agent loads only the slices a task needs.
5. **Every note is accounted for.** Each note feeds a fact or an explicit, reasoned skip.
6. **One gate that nobody has to wait for.** It answers at once, ranks the sender, shows
   conflicts and can undo a note. Approval by one or two people is there for the topics that
   need it, with a script-built change report, and never blocks the writer.
7. **Replayable change log.** Archived deltas rebuild any past version, like a table log.
8. **Plain files first, and an optional table mapping**, so any tool, any storage and any data
   platform can adopt it.

AMC is model-agnostic and storage-agnostic. It needs no database, vector store or service.

## 14. Reference implementation

`amc.py` (Python standard library only):

| Command | Python function | Does |
|---|---|---|
| `status` | | Says whether a checkpoint is due, with tokens per topic |
| `write --by NAME --delta FILE` | `write(folder, ops, by)` returns `{status, errors, reasons, message}` | The gate in one call: applied, held or refused. Exit code 0, 2 or 1. |
| `write ... --sender NAME` | `write(folder, ops, by, sender)` | Trust mode: the sender's rank decides. The answer has `told`. |
| `undo --note N --by NAME` | `undo(folder, note, by)` | Puts back what every fact said before one note |
| `topic --topic T` | `add_topic(folder, topic, description)` | The owner makes a topic |
| `decides --who NAME --topic T [--off]` | `set_decides(folder, who, topic, on)` | The owner says who decides |
| `mode trust\|approval` | `set_mode(folder, mode)` | The owner switches the mode |
| | `set_sender(folder, note, sender)` | Records who sent an open note |
| `approve --by NAME [--note N]` | `approve(folder, by, note)` | A person approves held lines (the oldest, or the one for a note) |
| `reject --by NAME --reason WHY` | `reject(folder, by, reason, note)` | A person rejects them. The note is archived as skipped, the lines are kept. |
| `protect --topic T [--off]` | `protect(folder, topic, on)` | Marks a topic: a new fact there needs one person, a change needs two |
| `verify` | `verify(folder)` returns `(ok, errors, changes_md)` | Checks a waiting delta without applying it |
| `promote --by NAME` | `promote(folder, by)` returns `(ok, errors, message)` | Applies a waiting delta. Never prompts. |
| `view --topic T` | `view(folder, topics)` returns markdown | A topic slice, sorted and stable |
| `view --as-of DATE` | `view(folder, topics, as_of="2026-08-01")` | Only the facts in force on that date |
| `view --key K` | `view(folder, keys=["k"])` | Only facts with those keys (works with every view) |
| `view --version N` | `view(folder, version=N)`, `rebuild(folder, N)` | The memory after checkpoint N, rebuilt from the archive |
| `view --history` | `view(folder, topics, history=True)` | Every fact with the notes and dates it was valid, for audits |
| `stamp` | `stamp(folder)` | Saves dates into the facts of a 1.1 folder, once |
| `render` | | Regenerates `checkpoint.md` |
| `init`, `migrate` | | New ledger, or convert a 1.0 folder |

`amc_mcp.py` is an optional MCP server over Streamable HTTP or stdio. It exposes reading,
notes, deltas and verify to the agent, but no promote. People promote on its review page, bound
to the draft they saw, or with `amc.py promote`. This keeps the gate (section 9) outside the model.
The sender comes from the `X-AMC-Sender` header, which the calling app sets from its own login. No tool has an argument for it.

`examples/icm/` shows one integration: AMC as a helper stage in an ICM workspace. `examples/sample/` is a small
folder with a delta waiting.

## 15. Moving between versions

### From 1.0 to 1.1

In 1.0 the model rewrote `checkpoint.json` and `checkpoint.md` each time, and the script
checked that nothing was lost. In 1.1 the model proposes only a delta, a script applies it, and
the markdown is generated. `amc.py migrate` turns a 1.0 `checkpoint.json` into a ledger with one topic, using
the old fact ids as keys. The old files move to `_archive/v1.0/`.

### From 1.1 to 1.2

A 1.1 folder works as is. New and closed facts get dates from the next promote on. Run
`amc.py stamp` once to save dates into the older facts. It reads the archived notes, keeps the
old topic files in `_archive/stamp-vN/`, and leaves every hash unchanged. Promote switches to
the compact archive unless the manifest sets `snapshot_every` to `0`. Versions before the first
archived delta (for example a 1.0 folder after `migrate`) cannot be rebuilt.

### From 1.2 to 2.0

A 1.2 folder works as is, and its ledger format does not change. `verify` and `promote` work as
before. `write` works on it at once: quotes are required, and the three layers apply with the
default of 30 days. Facts with no saved date count as settled, so run `stamp` first. New folders
get `review_after_days: 30` and `max_value_chars: 300`. In the change report an update to a
young fact now counts as `low`. A quote is kept in the archived delta of its version.

### From 2.0 to 3.0

A 2.0 folder works as is and stays in approval mode, because its manifest has no `mode`. Nothing that waited for
a person starts to apply by itself. To switch: `amc.py mode FOLDER trust`, then say who decides with
`amc.py decides`. Approve or reject what is still held first, or later. New folders start in trust mode. Use
`amc.py init FOLDER --mode approval` for the old way. A program that made folders with `Ledger.empty()` and relies on held changes
MUST now pass `mode="approval"`.

## 16. Limits and open questions

- The checks tie a change to its source note. They do not prove the note is true. A note that
  states a wrong decision in plain words gives a valid quote. In trust mode the rank is the
  guard: a person who decides and is wrong is believed until somebody undoes it. Protect the topics that matter.
- Trust is only as good as the sender's name. If the app lets a user choose the name, ranks mean nothing.
- After a person who decides takes a fact back and there was no older value, the memory does not remember that. A weaker
  sender can state it again, and it shows as ONLY SOURCE.
- Every save writes several small files, and every view holds all active facts. On network storage each of
  those files adds to the time of a save. A memory of 1,000 facts needs a higher token budget than the default 6,000.
- The quote check matches words. A value that restates the note in other numbers or units
  (for example 0.08 for "8 percent") is refused and must be reworded.
- Picking topics is a judgment call. A wrong pick hides a fact. Keep topics few and clear.
- Token counts are estimates. One writer per folder is assumed.
- Dates come from the first line of each note. A note without a date gives its facts no date,
  and the as-of view lists them apart. Dates are not covered by the fact hash.
- Redaction matches exact text. Rewordings in old notes need the reviewer's help (6.1).
  Copies outside the folder, such as Git history, table history or backups, are out of AMC's
  reach. Redact is not erasure on its own.
- Automatic trust was tested on made-up data only, one run per setup.

## 17. How to cite

> Bruce Lanskiy. *AMC: Agent Memory Checkpoints. Incremental, verified memory checkpoints for AI agents.*
> Specification, 2026. https://doi.org/10.5281/zenodo.25389433

Delta Lake is a trademark of the Linux Foundation. ICM is the work of Jake Van Clief.
