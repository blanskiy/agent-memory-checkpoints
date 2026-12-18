# AMC: Agent Memory Checkpoints

**Incremental, verified memory checkpoints for AI agents.**

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25389434.svg)](https://doi.org/10.5281/zenodo.25389434)

Agents that keep memory in files have a problem. The folder keeps growing.
Read it all and you pay in tokens and quality. Let the model summarize it and facts slowly go missing.

AMC is a small, open rule set for that. It works with plain files, any model and any storage:
a local folder, a Git repo, S3, ADLS or a Unity Catalog volume. A lakehouse table is optional.

- The agent writes small numbered notes: `0012-fix-joins.md`.
- Facts live in a ledger: one JSONL file per topic, each fact with a stable id, a key, a value and a hash.
- Now and then the model turns the new notes into a short delta: add, update, drop or skip. It never rewrites old facts.
- A script checks the delta and writes a change report with a risk level. A human approves it.
- `checkpoint.md` is generated from the ledger. The agent loads only the topics it needs.
- No fact is ever removed. Old values stay as superseded, with a reason. Old notes move to `_archive/`.
- Personal data or a leaked secret can be redacted. The fact and its history stay. The text is removed from the live folder and its archive.
  Copies in Git history, table history or backups are not touched, so redact is not erasure on its own (spec 6.1).

The full spec is in [SPEC.md](SPEC.md).

## Try it (2 minutes, Python 3.9+, no installs)

```
cp -r examples/sample/output /tmp/amc-demo
python amc.py status  /tmp/amc-demo
python amc.py verify  /tmp/amc-demo
python amc.py promote /tmp/amc-demo --by YourName
python amc.py view    /tmp/amc-demo --topic budget
```

From Python: `import amc`, then `amc.verify(folder)`, `amc.promote(folder, by)` and `amc.view(folder, topics)`.

On Windows, copy the folder with `xcopy examples\sample\output %TEMP%\amc-demo\ /E /I` and use `%TEMP%\amc-demo`.

## What is in this repo

| Path | What it is |
|---|---|
| `SPEC.md` | The AMC spec, v1.1 draft |
| `amc.py` | Reference tool: `status`, `verify`, `promote`, `view`, `render`, `init`, `migrate`. Standard library only. |
| `examples/sample/` | A tiny memory folder with a delta waiting |
| `examples/icm/` | Example integration: AMC in an ICM workspace |
| `tests/` | `python -m unittest discover tests` |

## Where it fits

AMC is a standalone protocol for agent memory. It is not an add-on to any one framework.
Any agent that writes memory to files can use it: Claude Code, LangGraph, Copilot agents, ICM or a custom loop.
It runs wherever the files live. Teams on a lakehouse can also keep the ledger as an open table.
AMC is compatible with Delta Lake (see section 12 of the spec), but that is an option, not a requirement.

AMC was first built and tested inside an ICM workspace. ICM is the Interpreted Context Methodology by
Jake Van Clief ([repo](https://github.com/RinDig/icm-architect), arXiv:2603.16021). Its per-stage `output/`
folders are a natural fit, and `examples/icm/` shows that integration.

"Checkpoint" here always means a memory checkpoint: an approved version of the agent's facts.
It is not an execution checkpoint like the saved run state in LangGraph.

AMC is not affiliated with Delta Lake. Delta Lake is a trademark of the Linux Foundation.

Prior art and what AMC adds are listed in section 12 of the spec.

## Status

v1.0 is released (DOI above). v1.1, with the topic ledger and deltas, is a draft on main. A benchmark (growing folder versus AMC: tokens, cost, accuracy, stale facts) is in progress. It runs on Azure Databricks, but AMC does not need it.

## Contributing

AMC is open to read, use and discuss. Issues and feedback are welcome. Code and spec changes are written by the author only, so pull requests from outside are not accepted for now.

## License

- Code (`amc.py`, `tests/`, `examples/`): [Apache 2.0](LICENSE). It includes a patent grant, which many companies ask for. See also [NOTICE](NOTICE).
- v1.0.0 was released under MIT. That release keeps its MIT license. Code from v1.1 on is Apache 2.0.
- Spec and docs (`SPEC.md`, `README.md`): [CC BY 4.0](LICENSE-SPEC.md). You may reuse them. You must credit the author.
- Copyright (c) 2026 Solar2 LLC. Author: Bruce Lanskiy.

## Cite

DOI: [10.5281/zenodo.25389434](https://doi.org/10.5281/zenodo.25389434). See also [CITATION.cff](CITATION.cff), or GitHub's "Cite this repository" button.
