# AMC: Agent Memory Checkpoints

**Delta-style checkpoints for agent memory.**

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25389434.svg)](https://doi.org/10.5281/zenodo.25389434)

Agents that keep memory in files have a problem. The folder keeps growing.
Read it all and you pay in tokens and quality. Let the model summarize it and facts slowly go missing.

AMC is a small, open rule set for that. It works with plain files and any model.

- The agent writes small numbered notes: `0012-fix-joins.md`.
- Now and then they are rolled up into a checkpoint: `checkpoint.md` for reading, `checkpoint.json` as a fact ledger.
- The agent reads the checkpoint plus the few newer notes. Its load stays flat.
- No fact is ever removed. It is only marked superseded or dropped, with a reason.
- A script checks each new checkpoint and writes a change report. A human approves it.
- Old notes move to `_archive/`. Nothing is deleted.

The full spec is in [SPEC.md](SPEC.md).

## Try it (2 minutes, Python 3.9+, no installs)

```
cp -r examples/sample/output /tmp/amc-demo
python amc.py status  /tmp/amc-demo
python amc.py verify  /tmp/amc-demo
python amc.py promote /tmp/amc-demo --by YourName
```

On Windows, copy the folder with `xcopy examples\sample\output %TEMP%\amc-demo\ /E /I` and use `%TEMP%\amc-demo`.

## What is in this repo

| Path | What it is |
|---|---|
| `SPEC.md` | The AMC spec, v1.0 |
| `amc.py` | Reference tool: `status`, `verify`, `promote`. Standard library only. |
| `examples/sample/` | A tiny memory folder with a draft waiting |
| `examples/icm/` | How to add AMC to an ICM workspace |
| `tests/` | `python -m unittest discover tests` |

## Where it came from

AMC grew out of work with ICM, the Interpreted Context Methodology by Jake Van Clief
([repo](https://github.com/RinDig/icm-architect), arXiv:2603.16021). In ICM each stage writes to its own `output/` folder.
AMC is how those folders stay small. It is not tied to ICM. Any agent that writes memory to files can use it.

The layout borrows from table formats like Delta Lake, which roll small commit files into checkpoints.
AMC is not affiliated with Delta Lake. Delta Lake is a trademark of the Linux Foundation.

Prior art and what AMC adds are listed in section 12 of the spec.

## Status

v1.0 draft. A benchmark on Azure Databricks (growing folder versus AMC: tokens, cost, accuracy, stale facts) is in progress.

## License

- Code (`amc.py`, `tests/`, `examples/`): [MIT](LICENSE)
- Spec and docs (`SPEC.md`, `README.md`): [CC BY 4.0](LICENSE-SPEC.md). You may reuse them. You must credit the author.

## Cite

DOI: [10.5281/zenodo.25389434](https://doi.org/10.5281/zenodo.25389434). See also [CITATION.cff](CITATION.cff), or GitHub's "Cite this repository" button.
