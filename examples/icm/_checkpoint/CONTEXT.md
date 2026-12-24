# _checkpoint: roll up a stage's output (AMC 3.0)

This stage follows AMC, Agent Memory Checkpoints. See SPEC.md in the AMC repo.

One job: turn the new notes in one stage's `output/` into a delta for its ledger.
Run it on one stage at a time. It is a helper stage, not a step in the main flow.

## When to run
- `python _tools/amc.py status <stage>/output` says "due".
  Default: 10 new notes, or about 8,000 tokens of new notes.
- Or a stage was signed off and you want a clean start.

## Inputs
- Working: `<stage>/output/ledger/_manifest.json`, for the topic list
- Working: the facts of the topics the new notes touch:
  `python _tools/amc.py view <stage>/output --topic <name>`
- Working: the numbered notes in `<stage>/output/` after `covers_through`, oldest first
- Reference: this file

Do NOT load: `output/_archive/`, other stages, other projects.
Do NOT edit `ledger/` or `checkpoint.md`. The tool writes them.

## Process
For each new note, write one or more lines in `delta.jsonl`:
- New topic: `{"op":"topic","topic":"finance","description":"Revenue rules"}`
- New fact: `{"op":"add","topic":"finance","key":"fiscal_year_start","value":"February 1","source":["0042-fy.md"]}`
- A fact changed: `{"op":"update","topic":"finance","key":"fiscal_year_start","value":"March 1","source":["0057-fy.md"],"reason":"Board moved the fiscal year."}`
- A fact no longer matters: `{"op":"drop","topic":"finance","key":"old_rule","source":["0060-x.md"],"reason":"..."}`
- Nothing worth keeping: `{"op":"skip","source":["0061-standup.md"],"reason":"Status only."}`

Rules:
- Every new note must be a source of at least one line.
- One key, one thing. Use `update` when a key gets a new value. Never `add` it twice.
- Keep values short and plain. One fact per line.
- Never invent ids. The tool gives them.

## Outputs
- `<stage>/output/_checkpoint_draft/delta.jsonl`. Nothing else.

## Verify
Run `python _tools/amc.py verify <stage>/output`. Fix each listed error and run it again.
It also writes `changes.md` in the draft folder.

## Check (human gate)
- Read `changes.md`, not the ledger.
- Risk `low` (only new topics, new facts, skips): a quick look is enough.
- Risk `review` (updates or drops): read each one.
- When happy: `python _tools/amc.py promote <stage>/output --by <your name>`.
  It applies the delta, regenerates `checkpoint.md` and archives the notes. Nothing is deleted.

## Write time instead of roll-up
A stage agent that writes a note can record its facts at once, without this helper stage:
- Add `"quote"` to each add, update and drop: words copied from the note that state the fact.
- Hand the lines in: `python _tools/amc.py write <stage>/output --by <agent name> --delta lines.jsonl`.
- `APPLIED`: done. `REFUSED`: fix the listed lines and send again. `HELD` (protected topic
  or approval mode): a person runs `approve` or `reject`. The agent goes on with its work and still reads its note.
Keep this helper stage for notes written by people or by tools that cannot write fact lines.
