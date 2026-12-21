# AMC: Agent Memory Checkpoints

**Incremental, verified memory checkpoints for AI agents.**

| | |
|---|---|
| Version | 1.2 |
| Author | Bruce Lanskiy (GitHub: blanskiy) |
| Date | 2026-12-20 |
| License | This document: CC BY 4.0. Code: Apache 2.0. |
| DOI | All versions: [10.5281/zenodo.25389433](https://doi.org/10.5281/zenodo.25389433) |
| Reference implementation | `amc.py` in this repo |
| Example integration | ICM, the Interpreted Context Methodology by Jake Van Clief |

The words MUST, SHOULD and MAY mean what they mean in RFC 2119.

**New in 1.2.** Facts carry the dates they were valid, so a script answers "what was true on
this date" (section 4.1) without reading old notes. The archive keeps a full ledger snapshot
every N versions instead of a copy of each changed topic file at every version, and any version
can be rebuilt (section 10). Note numbers may have more than four digits. Roll-ups can run
live or in bulk through a batch interface, with a small model if wanted (section 7.1).
Section 15 covers moving from 1.1.

**New in 1.1.** The JSON ledger is now the source of truth, and `checkpoint.md` is generated
from it. The ledger is split by topic, so an agent loads only what it needs. Every fact has a
stable id and a hash. Each checkpoint is incremental: the model writes only a short list of
changes (a delta), never the whole state. A `redact` op removes personal or secret text while
keeping the fact and its history (section 6.1). Section 15 covers moving from 1.0.

**What AMC is.** AMC is a standalone protocol for agent memory. It defines a ledger,
checkpoints, verification and a human gate. It works for any agent that keeps memory in files,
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
agent's load small, keeps every fact for the human, and lets a person approve each change.

AMC is that rule set. It uses an old, proven pattern: small change records, kept in order,
rolled up now and then into an approved checkpoint. It adds what agent memory needs. The
changes are written by a model, so a script checks them and a human approves them.

## 2. Terms

| Term | Meaning |
|---|---|
| Memory folder | A folder an agent writes notes into, over time. For example a project's `memory/` folder, or an ICM stage's `output/`. |
| Note | One commit file, named `NNNN-short-name.md`. Four or more digits, counting up. Never edited. A first line with a `YYYY-MM-DD` date gives the note its date. |
| Ledger | `ledger/`: one JSONL file per topic plus `_manifest.json`. The source of truth. |
| Topic | A named slice of the ledger, like `finance` or `regions`. One file. |
| Fact | One line in a topic file: a key, a value, a status, its sources and a hash. |
| Delta | `delta.jsonl`: the changes the new notes make to the ledger. |
| View | Markdown generated from the ledger. `checkpoint.md` is the full view. |
| Archive | `_archive/vN/`. Notes and deltas already applied in checkpoint N. Never deleted. |
| Gate | The approval that applies a delta and makes a new checkpoint live. |
| Memory checkpoint | An approved version of the ledger. In this spec "checkpoint" always means this. It is not an execution checkpoint, the saved run state that frameworks such as LangGraph also call a checkpoint. |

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
  _checkpoint_draft/
    delta.jsonl          the next change set, waiting for the gate
  _archive/v3/           notes, delta, change report and old manifest of checkpoint v3
  _archive/v25/snapshot/ full copy of ledger/ after checkpoint v25 (every snapshot_every versions)
```

## 4. The read rule

Every agent that reads a memory folder MUST follow it.

> Read `ledger/_manifest.json`. Pick the topics the task needs. Load only those topics'
> active facts, from `ledger/<topic>.jsonl` or as a view (`amc.py view --topic`). Then read the
> notes numbered after `covers_through`. Never load `_archive/` or `_checkpoint_draft/`.

An agent that cannot choose topics MAY read `checkpoint.md` instead. Either way its load stays
flat as the folder grows, and with topics it shrinks to the slice the task needs. This works
like partition pruning in a data lake.

The view ends with its version line: checkpoint number, notes covered and approver. Its first
lines are the same at every checkpoint, so a prompt cache can reuse the part that did not change.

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
| `valid_from` | Date the fact became true: the date of its newest source note, or `null` if the note has no date. Set by the tool (1.2). |
| `valid_to` | For a superseded or dropped fact: the date it stopped being true (the date of the note that replaced or dropped it). |
| `closed_in` | The checkpoint that superseded or dropped it. |
| `recorded_on`, `closed_on` | The dates the gate approved the fact and its closing. |

`valid_from` and `valid_to` are the time a fact held in the world. `recorded_on` and `closed_on`
are the time the memory learned it. Keeping both is a bitemporal record. The dates are not part
of the fact hash, so 1.1 ledgers stay valid. They are derived from archived notes and can be
checked against them.

A topic MUST have at most one active fact per key. So "what is true now" is never ambiguous.

### 5.2 The manifest

```json
{"amc": "1.2", "version": 2, "covers_through": 5, "next_id": 6, "token_budget": 6000,
 "snapshot_every": 25, "approved_by": "Bruce", "approved_on": "2026-12-18", "ledger_hash": "…",
 "topics": {"budget": {"description": "Spend limits", "facts": 1, "active": 1, "hash": "…"}}}
```

The topic hash covers the hashes of all its facts. The ledger hash covers all topic hashes.
One hash compare tells a reader, or a cache, whether anything changed.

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

## 7. The checkpoint step: write a delta

The checkpoint is incremental. The model, or a person, reads the topics it needs and the new
notes, then writes `_checkpoint_draft/delta.jsonl`. One operation per line:

| Op | Fields | Effect |
|---|---|---|
| `topic` | topic, description | Creates a topic |
| `add` | topic, key, value, source | New fact. Fails if the key already has an active fact. |
| `update` | topic, key, value, source, reason | New fact. The old active fact is superseded. |
| `drop` | topic, key, source, reason | The active fact is dropped |
| `skip` | source, reason | A note with no lasting facts, like a standup |
| `redact` | id, source, reason, also (optional list) | Removes a fact's text everywhere. See 6.1. |

Every new note MUST appear in the `source` of at least one op. `skip` makes "nothing to keep"
an explicit, reviewable choice. The model never rewrites old facts, so it cannot lose them.

**When.** A checkpoint is due when the new notes reach a file count or a token count.
Defaults: 10 notes or about 8,000 tokens.

### 7.1 Roll-up modes: live and bulk

A roll-up is one checkpoint step: the model reads the topics and new notes and writes a delta.
Verify and the gate do not care which model wrote the delta or how it was sent, so a roll-up
can run in two modes.

- **Live.** One folder, one roll-up at a time. Each roll-up starts from the checkpoint the last
  one promoted, so the steps of one folder MUST run in order. Use a normal model call.
- **Bulk.** Many roll-ups that do not depend on each other: many folders rolled up overnight,
  a backfill of old notes, or a replay of history to check it. Send them together through a
  batch interface, such as the Anthropic Message Batches API (half price) or Databricks
  `ai_query` over a table of prompts. Each answer still goes through verify. A delta that fails
  goes back to the live mode with its errors.

A small, cheap model MAY write the deltas, because verify catches structure errors and the gate
catches risky changes. Keep a retry: a small model fails verify more often.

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

## 8. Verify

A script, not the model, checks the delta. It applies the delta to a copy of the ledger and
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

The script writes `changes.md` from the data: new topics, added, updated (old and new value),
dropped and skipped notes. The model does not write this report, so it cannot hide a change.
Errors come back as a list, so an agent can fix its delta and try again.

## 9. Risk levels and the gate

| Risk | When | What the reviewer does |
|---|---|---|
| `low` | Only `topic`, `add` and `skip` ops | A quick look is enough |
| `review` | Any `update`, `drop` or `redact` | Read each of those lines |

The reviewer reads `changes.md`, which is usually a few lines. When happy, they promote with
their name. An automated run MAY promote, but it MUST say so in `approved_by`, for example
`auto (benchmark run, no human review)`.

## 10. Promote

Promote runs verify again, then:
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

## 11. Conformance levels

| Level | Name | Requires |
|---|---|---|
| 1 | AMC Layout | Numbered notes, a checkpoint, the read rule (sections 3 and 4) |
| 2 | AMC Ledger | Level 1 plus the topic ledger, hashes, fact rules, deltas and scripted verify (5 to 8) |
| 3 | AMC Gated | Level 2 plus risk levels, the gate and the archive (9 and 10) |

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
- **Recent work on stale derived memory**, such as DUNE (arXiv:2612.03740) and Revision-Ready
  Memory (arXiv:2612.16362).
- **Product features.** Context compaction in agent products, and execution checkpointers in
  frameworks such as LangGraph. Those save run state, not curated, reviewed memory.

**What AMC adds.** Each item exists somewhere in parts. AMC is the first open protocol we
know of that puts them together for plain-file agent memory, with a reference tool:

1. **The model writes deltas, never state.** It proposes a few `add`, `update`, `drop` or `skip`
   lines. Old facts are out of its reach, so rewrite loss cannot happen by design.
2. **A keyed ledger with one active value per key.** Stale facts cannot sit next to new ones.
   History stays as superseded rows with a reason.
3. **Content hashes at three levels**: fact, topic and ledger. Hand edits and drift are caught,
   and caches know when to refresh.
4. **Topic partitions with a read rule.** The agent loads only the slices a task needs.
5. **Every note is accounted for.** Each note feeds a fact or an explicit, reasoned skip.
6. **Script-built change report with a risk level**, so a human gate takes a minute, and an
   automated gate is labeled as such.
7. **Replayable change log.** Archived deltas rebuild any past version, like a table log.
8. **Conformance levels, plain files first, and an optional table mapping**, so any tool,
   any storage and any data platform can adopt it step by step.

AMC is model-agnostic and storage-agnostic. It needs no database, vector store or service.

## 14. Reference implementation

`amc.py` (Python standard library only):

| Command | Python function | Does |
|---|---|---|
| `status` | | Says whether a checkpoint is due, with tokens per topic |
| `verify` | `verify(folder)` returns `(ok, errors, changes_md)` | Checks the delta |
| `promote --by NAME` | `promote(folder, by)` returns `(ok, errors, message)` | Applies it. Never prompts. |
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

`examples/icm/` shows one integration: AMC as a helper stage in an ICM workspace. `examples/sample/` is a small
folder with a delta waiting.

## 15. Moving between versions

### From 1.0 to 1.1

In 1.0 the model rewrote `checkpoint.json` and `checkpoint.md` each time, and the script
checked that nothing was lost. In 1.1 the model writes only a delta, and the markdown is
generated. `amc.py migrate` turns a 1.0 `checkpoint.json` into a ledger with one topic, using
the old fact ids as keys. The old files move to `_archive/v1.0/`.

### From 1.1 to 1.2

A 1.1 folder works as is. New and closed facts get dates from the next promote on. Run
`amc.py stamp` once to save dates into the older facts. It reads the archived notes, keeps the
old topic files in `_archive/stamp-vN/`, and leaves every hash unchanged. Promote switches to
the compact archive unless the manifest sets `snapshot_every` to `0`. Versions before the first
archived delta (for example a 1.0 folder after `migrate`) cannot be rebuilt.

## 16. Limits and open questions

- Verify checks structure, not truth. A wrong value can still pass. The gate is the guard.
- Picking topics is a judgment call. A wrong pick hides a fact. Keep topics few and clear.
- Token counts are estimates. One writer per folder is assumed.
- Dates come from the first line of each note. A note without a date gives its facts no date,
  and the as-of view lists them apart. Dates are not covered by the fact hash.
- Redaction matches exact text. Rewordings in old notes need the reviewer's help (6.1).
  Copies outside the folder, such as Git history, table history or backups, are out of AMC's
  reach. Redact is not erasure on its own.
- To be measured on a benchmark (run on Azure Databricks, but the method does not depend on it): tokens, cost, accuracy and stale-fact errors for a
  growing folder, a plain summary, AMC 1.0, the full AMC 1.1 view and AMC 1.1 topic slices.

## 17. How to cite

> Bruce Lanskiy. *AMC: Agent Memory Checkpoints. Incremental, verified memory checkpoints for AI agents.*
> Specification, 2026. https://doi.org/10.5281/zenodo.25389433

Delta Lake is a trademark of the Linux Foundation. ICM is the work of Jake Van Clief.
