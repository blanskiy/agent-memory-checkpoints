# Sample memory folder

A tiny memory folder. Checkpoint v1 is live with two topics. Three new notes wait,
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
