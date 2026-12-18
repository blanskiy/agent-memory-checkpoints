# _checkpoint: roll up a stage's output (AMC)

This stage follows AMC, Agent Memory Checkpoints. See SPEC.md in the AMC repo.

One job: fold the new files in one stage's `output/` into a new checkpoint.
Run it on one stage at a time. It is a helper stage, not a step in the main flow.

## When to run
- `python _tools/amc.py status <stage>/output` says "due".
  Default: 10 new files, or about 8,000 tokens of new files.
- Or a stage was signed off and you want a clean start.

## Inputs
- Working (this run): `<stage>/output/checkpoint.md` and `checkpoint.json` (may not exist yet)
- Working (this run): the numbered files in `<stage>/output/` after `covers_through`
- Reference (every run): this file

Do NOT load: `output/_archive/`, other stages, other projects.

## Process
1. Read the last checkpoint. Then read only the newer numbered files, oldest first.
2. Write the new `checkpoint.json`. Start from the old facts list.
   - Keep every fact. Do not drop a fact to save space.
   - New fact: add it with the next id and the source file name.
   - Changed fact: keep its id, change its text, add the new source.
   - A fact that is no longer true: set `status` to `superseded`, point
     `superseded_by` to the new fact, and give a `reason`.
   - A fact that no longer matters: set `status` to `dropped` with a `reason`.
   - Never remove a fact from the list.
3. Write the new `checkpoint.md`: what is true now, and the decisions behind it.
   State, not a diary. Tag each active fact where you use it, like `[F007]`.
4. Set `version` to the old version + 1, and `covers_through` to the number of
   the newest file you read.
5. Save both files in `<stage>/output/_checkpoint_draft/`. Touch nothing else.

## Outputs
- `checkpoint.md` and `checkpoint.json`, written to `<stage>/output/_checkpoint_draft/`
- `changes.md`, in the same folder. The script writes it, not you.

## Verify
Run `python _tools/amc.py verify <stage>/output`. It checks:
- every new file is the source of at least one fact
- no old fact went missing
- every superseded or dropped fact has a reason
- every active fact is tagged in `checkpoint.md`, and every tag is a real fact
- `checkpoint.md` fits the token budget
Fix the draft until it passes.

## Check (human gate)
- Read `changes.md`, not the whole checkpoint.
- Risk `low` (only new facts): a quick look is enough.
- Risk `review` (facts changed, superseded or dropped): read each one.
- When happy: `python _tools/amc.py promote <stage>/output --by <your name>`.
  It moves the draft into place and moves the old files to `output/_archive/v<N>/`.
  Nothing is deleted.
