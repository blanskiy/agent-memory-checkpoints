# Sample memory folder

A tiny memory folder from AMC 2.0, so it is in approval mode. For trust mode see `examples/trust/`. Checkpoint v1 is live with two topics. Three new notes wait,
and a delta for them sits in `_checkpoint_draft/delta.jsonl`.
The delta updates one fact (the judge model), adds a topic and a fact, and skips a standup note.
So its risk is `review`.

Copy it first, so the sample stays as it is:

```
cp -r examples/sample/output /tmp/amc-demo        # Windows: xcopy examples\sample\output %TEMP%\amc-demo\ /E /I
python amc.py status  /tmp/amc-demo
python amc.py verify  /tmp/amc-demo
python amc.py promote /tmp/amc-demo --by YourName
python amc.py view    /tmp/amc-demo --topic evaluation --all
```

After promote, the notes move to `_archive/v2/`, only the touched topic files are rewritten,
and `checkpoint.md` is generated again.

## Write one fact at write time (AMC 2.0)

The steps above are the roll-up path. An agent can also record a fact with its note, in one call:

```
echo "# Storage, 2026-12-21" > /tmp/amc-demo/0006-storage.md
echo "Decision: the storage cap is 40 USD a month." >> /tmp/amc-demo/0006-storage.md
echo '{"op":"add","topic":"budget","key":"storage_cap","value":"The storage cap is 40 USD a month.","source":["0006-storage.md"],"quote":"the storage cap is 40 USD a month"}' > /tmp/line.jsonl
python amc.py write /tmp/amc-demo --by agent-7 --delta /tmp/line.jsonl
```

The gate answers `APPLIED`: a new fact with a true quote is in the automatic layer.
A change to a fact that has stood 30 days is `HELD` for a person (`approve` or `reject`).
A line whose quote or numbers are not in the note is `REFUSED`.
