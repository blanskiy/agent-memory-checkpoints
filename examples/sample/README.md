# Sample memory folder

A tiny memory folder with checkpoint v1 live and a v2 draft waiting.
v2 replaces one fact (the judge model), so its risk is `review`.

Copy it first, so the sample stays as it is:

```
cp -r examples/sample/output /tmp/amc-demo        # Windows: xcopy examples\sample\output %TEMP%\amc-demo\ /E /I
python amc.py status  /tmp/amc-demo
python amc.py verify  /tmp/amc-demo
python amc.py promote /tmp/amc-demo --by YourName
```

After promote, `0003` and `0004` move to `_archive/v2/` and the agent reads only `checkpoint.md`.
