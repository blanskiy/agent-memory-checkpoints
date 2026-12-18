# AMC: Agent Memory Checkpoints

**Delta-style checkpoints for agent memory.**

| | |
|---|---|
| Version | 1.0 draft |
| Author | Bruce Lanskiy (GitHub: blanskiy) |
| Date | 2026-12-18 |
| License | This document: CC BY 4.0. Code: MIT. |
| DOI | [10.5281/zenodo.25389434](https://doi.org/10.5281/zenodo.25389434) |
| Reference implementation | ICM, the Interpreted Context Methodology by Jake Van Clief |

The words MUST, SHOULD and MAY mean what they mean in RFC 2119.

---

## 1. The problem

Many agents keep their memory as plain files on disk. They write a note after each step.
The folder grows. After a few weeks the agent either reads everything, which costs tokens and
hurts quality, or reads a summary it wrote itself, which slowly loses or bends facts.

Both failures are known. Long context degrades answers. LLM-rewritten memory drifts and drops
facts (see section 12). What is missing is a simple, open, file-based rule set that keeps the
folder small for the agent, keeps every fact for the human, and lets a person approve each
roll-up.

AMC is that rule set. It borrows one idea from table formats like Delta Lake: write small
commit files, then roll them up into a checkpoint. AMC adds two things a data table does not
need. The checkpoint is written for an LLM and a human to read. And a human approves it.

## 2. Terms

| Term | Meaning |
|---|---|
| Memory folder | A folder an agent writes notes into, over time. In ICM, a stage's `output/`. |
| Commit file | One note, named `NNNN-short-name.md`. Four digits, counting up. Never edited after it is written. |
| Checkpoint | `checkpoint.md` plus `checkpoint.json`. The current state of the folder. |
| Fact | One line of state in `checkpoint.json`, with an id, a status and its source files. |
| Draft | The next checkpoint, waiting in `_checkpoint_draft/`. |
| Archive | `_archive/vN/`. Commit files already rolled into checkpoint N. Never deleted. |
| Gate | The human approval that turns a draft into the live checkpoint. |

## 3. Folder layout

```
memory-folder/
  checkpoint.md         current state. Read first.
  checkpoint.json       the same facts as a list, for scripts
  0012-fix-joins.md     commit files newer than the checkpoint
  0013-add-tests.md
  _checkpoint_draft/    the next checkpoint, waiting for approval
  _archive/v3/          files rolled into checkpoint v3, plus the old checkpoint
```

A memory folder with no checkpoint yet is valid. It is just a list of commit files.

## 4. The read rule

This is the heart of AMC. Every agent that reads a memory folder MUST follow it.

> Read `checkpoint.md` first, if it exists. Then read only the commit files numbered after
> its `covers_through`. Never load `_archive/` or `_checkpoint_draft/`.

So the agent reads one small file plus a short tail. The cost stays flat as the folder grows.
The archive is for humans, audits and repairs.

## 5. Checkpoint format

### 5.1 checkpoint.json

```json
{
  "amc": "1.0",
  "version": 3,
  "covers_through": 11,
  "token_budget": 6000,
  "approved_by": "Bruce",
  "approved_on": "2026-12-18",
  "facts": [
    {"id": "F001", "text": "Judge model is Qwen 3.5.", "status": "active",
     "source": ["0003-models.md"]},
    {"id": "F002", "text": "Judge model is DeepSeek.", "status": "superseded",
     "source": ["0001-plan.md"], "superseded_by": "F001",
     "reason": "DeepSeek is not offered in the workspace."}
  ]
}
```

| Field | Rule |
|---|---|
| `version` | Starts at 1. Each new checkpoint is the old one plus 1. |
| `covers_through` | Number of the newest commit file rolled into this checkpoint. |
| `token_budget` | Upper size for `checkpoint.md`. Tokens are estimated as characters / 4. |
| `approved_by`, `approved_on` | Set at the gate. Empty in a draft. |
| `facts[].id` | `F` plus digits. Never reused. |
| `facts[].status` | `active`, `superseded` or `dropped`. |
| `facts[].source` | One or more commit file names the fact comes from. |
| `superseded_by` | For a superseded fact: the id of the active fact that replaced it. |
| `reason` | Required when a fact is superseded or dropped. |

### 5.2 checkpoint.md

Plain prose for the agent and the human. It says what is true now and the decisions behind
it. It is a state, not a diary. Every active fact MUST be tagged where it is used, like `[F007]`.
It MUST NOT tag a superseded or dropped fact. It MUST fit the token budget.

## 6. Fact rules

1. **Keep every fact.** A fact is never removed from `checkpoint.json`. Only its status changes.
2. A new fact gets the next free id and its source file.
3. A fact that changed keeps its id. Its text changes and the new source is added.
4. A fact that is no longer true is `superseded`, with `superseded_by` and a `reason`.
5. A fact that no longer matters is `dropped`, with a `reason`.

Rule 1 is what stops slow memory loss. The prose in `checkpoint.md` can be short.
The ledger in `checkpoint.json` keeps the full record.

## 7. The checkpoint step

The roll-up is a separate step with one job. An LLM MAY do it. It MUST follow this contract.

**When.** A checkpoint is due when the commit files after `covers_through` reach a file count
or a token count. Defaults: 10 files or about 8,000 tokens. A person MAY also ask for one.

**Inputs.** The current checkpoint, if any. The commit files after `covers_through`, oldest
first. Nothing else. Not the archive, not other folders.

**Process.**
1. Start from the old facts list.
2. Apply the fact rules in section 6 for each new file.
3. Write the new `checkpoint.md` within the token budget, tagging each active fact.
4. Set `version` to old plus 1 and `covers_through` to the newest file read.

**Output.** `checkpoint.md` and `checkpoint.json` in `_checkpoint_draft/`. The step MUST NOT
touch anything else.

## 8. Verify

A script, not the LLM, checks the draft. A draft MUST pass all checks before the gate.

1. `version` is the old version plus 1.
2. `covers_through` is the newest pending commit file.
3. Every commit file rolled up is the source of at least one fact.
4. No fact from the old checkpoint is missing.
5. Every fact has a valid id, text, status and source.
6. Every superseded or dropped fact has a reason.
7. Every `superseded_by` points to an active fact.
8. Every active fact is tagged in `checkpoint.md`, and every tag is a real active fact.
9. `checkpoint.md` fits the token budget.

The script then writes `changes.md` by comparing the old and new JSON. It lists facts added,
changed, superseded and dropped. The LLM does not write this report, so it cannot hide a change.

## 9. Risk levels and the human gate

`changes.md` sets one risk level.

| Risk | When | What the person does |
|---|---|---|
| `low` | Only new facts were added | A quick look is enough |
| `review` | Any fact changed, was superseded or was dropped | Read each of those facts |

The person reads `changes.md`, not the whole checkpoint. When happy, they promote the draft
and their name is written into `approved_by`. An implementation MAY let `low` drafts pass
without a person, but it MUST record that in `approved_by` (for example `auto-low`).

## 10. Promote and archive

Promote runs verify again, then:
1. Moves the rolled-up commit files to `_archive/vN/`.
2. Moves the old checkpoint files to `_archive/vN/` as `previous-checkpoint.*`.
3. Puts the new checkpoint in place and stamps `approved_by` and `approved_on`.
4. Saves `changes.md` in `_archive/vN/`.

Promote moves files. It MUST NOT delete them. Any checkpoint can be rebuilt or checked
from the archive.

## 11. Conformance levels

| Level | Name | Requires |
|---|---|---|
| 1 | AMC Layout | Sections 3 and 4: numbered commit files, a checkpoint, the read rule |
| 2 | AMC Ledger | Level 1 plus sections 5, 6 and 8: fact ledger, keep every fact, scripted verify |
| 3 | AMC Gated | Level 2 plus sections 9 and 10: risk level, human gate, archive |

A tool can say "AMC Level 2" so users know what it does.

## 12. Prior art, and what is new

The core idea of rolling a log into a snapshot is old. AMC does not claim it.

- **Event sourcing with snapshots.** Classic software pattern. Replay a log, save snapshots.
- **Delta Lake transaction log.** JSON commit files plus periodic checkpoints. The direct
  inspiration for the folder layout. AMC is not affiliated with Delta Lake.
- **ICM, Van Clief and McDermott, arXiv:2603.16021.** Folder-based, staged context for agents.
  AMC was designed as an extension to ICM's per-stage `output/` folders.
- **Git Context Controller, arXiv:2508.00031.** Manages agent context with git-like commits
  and branches.
- **ESAA, arXiv:2602.23193.** Event sourcing for LLM software agents.
- **PROJECTMEM, arXiv:2606.12329.** A local, event-sourced memory layer for coding agents,
  with a projected summary.
- **Useful Memories Become Faulty When Continuously Updated by LLMs, arXiv:2605.12978.**
  Shows LLM-consolidated memory degrades. Supports keeping raw notes and gating consolidation.
- **Filesystem-Based Memory for LLM Agents, arXiv:2607.26637.** Finds agents drop facts when
  they reorganize memory files, and that a keep-every-fact rule helps.
- **Recent work on stale derived memory**, such as DUNE (arXiv:2612.03740) and Revision-Ready
  Memory (arXiv:2612.16362). These study how summaries go stale when facts change.
- **Product features.** Context compaction in agent products, and execution checkpointers in
  agent frameworks such as LangGraph. The latter save run state, not curated memory.

**What AMC adds** is the combination, written as a small open protocol for plain files:

1. A read rule that keeps the agent's load flat as memory grows.
2. A fact ledger where nothing is ever removed, only re-statused with a reason.
3. Verification by a script, not by the model that wrote the summary.
4. A change report built from data, with a risk level, so a human can review in a minute.
5. A human gate before the new state goes live, and an archive that is never deleted.
6. Conformance levels, so tools can adopt it step by step.

AMC is model-agnostic and needs no database, vector store or service.

## 13. Reference implementation

- `amc.py`: `status`, `verify` and `promote`. Python standard library only.
- `examples/icm/`: AMC as a helper stage (`_checkpoint/CONTEXT.md`) in an ICM workspace.
  ICM is created by Jake Van Clief. This repo only adds the checkpoint stage.
- `examples/sample/`: a small memory folder to try the commands on.

## 14. Limits and open questions

- The LLM can still write a weak `checkpoint.md`. Verify checks structure, not truth.
  The human gate and the ledger are the guard.
- Token counts are estimates.
- One writer per folder is assumed. Many agents writing at once is out of scope.
- To be measured: tokens read, cost, answer quality and stale-fact errors, growing folder
  versus AMC, on a Databricks benchmark. Results will be published as a separate report.

## 15. How to cite

> Bruce Lanskiy. *AMC: Agent Memory Checkpoints. Delta-style checkpoints for agent memory.*
> Specification v1.0, 2026. https://doi.org/10.5281/zenodo.25389434

Delta Lake is a trademark of the Linux Foundation. ICM is the work of Jake Van Clief.
