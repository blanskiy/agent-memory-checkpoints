# AMC: Agent Memory Checkpoints

**Incremental, verified memory checkpoints for AI agents.**

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25389434.svg)](https://doi.org/10.5281/zenodo.25389434)
[![Paper DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25437239.svg)](https://doi.org/10.5281/zenodo.25437239)

Agents that keep memory in files have a problem. The folder keeps growing.
Read it all and you pay in tokens and quality. Let the model summarize it and facts slowly go missing.

AMC is a small, open rule set for that. It works with plain files, any model and any storage:
a local folder, a Git repo, S3, ADLS or a Unity Catalog volume. A lakehouse table is optional.

- The agent writes small numbered notes: `0012-fix-joins.md`.
- Facts live in a ledger: one JSONL file per topic, each fact with a stable id, a key, a value and a hash.
- With each note the agent hands in a few fact lines: add, update, drop or skip. Each change carries a quote from the note. It never rewrites old facts.
- One gate checks every line by script: the quote is in the note, the numbers are in the note, the value is short. It answers at once.
- Nobody has to approve. A line that passes is saved at once. You say who decides about which topic, and a weaker sender cannot replace a stronger one's fact.
- Conflicts are shown, not hidden. A weaker claim stays next to the fact, marked "not in force".
- Any note can be undone with one command.
- Approval is an option, for a topic that matters most or for a whole folder.
- Notes from people or other tools can be rolled up by a model, now and then. A person promotes that draft.
- `checkpoint.md` is generated from the ledger. The agent reads it, plus any note that still waits.
- No fact is ever removed. Old values stay as superseded, with a reason. Old notes move to `_archive/`.
- Personal data or a leaked secret can be redacted. The fact and its history stay. The text is removed from the live folder and its archive.
  Copies in Git history, table history or backups are not touched, so redact is not erasure on its own (spec 6.1).

The full spec is in [SPEC.md](SPEC.md).

## How good is it?

We tested AMC against Databricks managed agent memory (beta) three times. **It did not pass the first two tests, both times on speed. It passed the third.**

- **Quality is level.** With 1,000 facts and Claude Sonnet 5.5, AMC had 250 of 260 one-fact questions right and Databricks 244. That gap is too small to count as a win.
- **Speed was better in the last test.** The median question took 1.14 s against 1.73 s with Claude, and 1.19 s against 2.42 s with the open model gpt-oss-120b.
- **One clear weak spot.** On questions that need many facts, with gpt-oss-120b, AMC had 17 of 40 right and Databricks 27.

**The code in this repo is not the whole setup of tests 2 and 3.** It has the trust rules, but the parts for writing, saving and reading a
large memory are private for now. So this repo alone does not reproduce those numbers. It holds the same memory as the code of test 1, the small one,
which passed on quality and failed on speed. All numbers and limits: [RESULTS.md](RESULTS.md).

## Try it (2 minutes, Python 3.9+, no installs)

```
python examples/trust/demo.py
```

In this example, the data owner has authority over the storage topic and the contributor does not.
The script shows how each message changes the memory, then reverses one change.
In practice, use the login names of your own people or systems in place of these roles.

The same setup from the command line:

```
mkdir /tmp/amc-team
python amc.py init    /tmp/amc-team
python amc.py topic   /tmp/amc-team --topic storage --description "How long data is kept"
python amc.py decides /tmp/amc-team --who data-owner --topic storage

echo "# Chat 2026-01-05" > /tmp/amc-team/0001-chat.md
echo "Keep the logs for 36 months." >> /tmp/amc-team/0001-chat.md
echo '{"op":"add","topic":"storage","key":"logs","value":"Keep the logs for 36 months.","source":["0001-chat.md"],"quote":"Keep the logs for 36 months"}' > /tmp/line.jsonl
python amc.py write   /tmp/amc-team --by my-agent --sender data-owner --delta /tmp/line.jsonl
python amc.py view    /tmp/amc-team
```

The gate answers APPLIED. Put 900 in the value and it is REFUSED: 900 is not in the note. Send a different value as `--sender contributor` and it is kept as
unconfirmed: the data owner's fact stays in force. `python amc.py undo /tmp/amc-team --note 1 --by data-owner` takes the first note back.

**Take the sender from your login or channel, never from the model.** The ranks are only as good as that name.
Without `decides`, all senders are equal and the newest line wins.

From Python: `import amc`, then `amc.write(folder, ops, by, sender)`, `amc.undo(folder, note, by)`, `amc.view(folder)`.
A prompt for the model that proposes the lines is in [examples/trust/PROMPT.md](examples/trust/PROMPT.md).

### With approval

```
cp -r examples/sample/output /tmp/amc-demo
python amc.py status  /tmp/amc-demo
python amc.py verify  /tmp/amc-demo
python amc.py promote /tmp/amc-demo --by YourName
```

This sample is a folder from AMC 2.0, so it is in approval mode. A roll-up delta was waiting, you checked it and approved it.
In this mode a change to a fact that has stood 30 days waits for one person, and a drop waits for two (`approve`, `reject`).
Turn it on with `python amc.py mode FOLDER approval`. Or stay in trust mode and protect only the topics that matter most:
`python amc.py protect FOLDER --topic budget`.

For a question about a past date, ask for that date: `python amc.py view /tmp/amc-demo --as-of 2026-08-01`
shows only the facts in force then. The script does the date logic, so the model does not have to.
A note's date is the YYYY-MM-DD date in its first line, and promote saves it in each fact.
For one fact, add `--key judge_model`. For an audit, `--history` lists every fact, old ones too, with
when it was valid. `--version 3` shows the memory as it was after checkpoint 3.

**Upgrading from 2.0?** Your folders keep their approvals until you run `python amc.py mode FOLDER trust`. New folders start in trust mode. Code that calls `Ledger.empty()` and relies on held changes must now pass `mode="approval"`.

Upgrading a 1.1 folder? Run `python amc.py stamp /path/to/folder` once to save dates into the older facts.

On Windows, copy the sample folder with `xcopy examples\sample\output %TEMP%\amc-demo\ /E /I` and use `%TEMP%\amc-demo`.

## MCP server (any agent, over HTTP)

`amc_mcp.py` gives any MCP client the AMC tools. It speaks Streamable HTTP, so it works with
clients that do not run local servers, such as Copilot Studio, Azure AI Foundry, Amazon Bedrock AgentCore
and Databricks. It also speaks stdio for local clients like Claude Code.

It is free and runs in your own environment, on your own storage. There is no hosted service.
The root folder can be a local disk, a mounted file share or data lake, or a Unity Catalog volume path where it is mounted.

```
pip install -r requirements-mcp.txt        # Python 3.10+
export AMC_AGENT_TOKEN=change-me-agent     # the agent sends this
export AMC_REVIEWER_TOKEN=change-me-human  # only people get this
python amc_mcp.py --root /path/to/memory --host 0.0.0.0 --port 8765
```

- The agent connects to `http://HOST:8765/mcp` and sends `Authorization: Bearer <agent token>` or `X-API-Key: <agent token>`.
- Tools: `list_folders`, `status`, `view` (with `topics`, `as_of`, `keys`, `version`, `include_all`, `history`), `add_note`, `write`, `write_delta`, `verify`, `init`. `write` is the gate in one call: applied, held or refused. The agent cannot approve.
- **Who sent it:** your app sets the header `X-AMC-Sender: data-owner` from its own login (over stdio, the variable `AMC_SENDER`). The model has no argument for it. Without it, a note counts as the agent's own. Whoever holds the agent token can set this header, so keep the token in your app and never give it to users.
- Set the topics and who decides with `amc.py topic` and `amc.py decides`. The agent cannot do that.
- Each memory folder is a subfolder of the root. Paths cannot leave the root.
- Local only? Leave out `--host`. It listens on 127.0.0.1. Behind a proxy, add `--allowed-host your.host.name`.
- Local client over stdio: `python amc_mcp.py --root /path/to/memory --transport stdio`.

**The agent cannot approve.** In trust mode there is rarely anything to approve. For protected topics, approval mode and roll-up drafts, a person does it in one of two ways:

1. The review page at `http://HOST:8765/review?folder=NAME`. Log in with any user name and the reviewer token. It lists each held change with its report and the approvals it has, with Approve and Reject buttons.
   For a roll-up draft it shows the change report and an "Approve and promote" button.
2. The command line: `python amc.py promote /path/to/memory/NAME --by YourName`.

The review page approves the exact draft the reviewer saw. If the agent changes the draft after that, the
approval is refused. The two tokens must be different, or the server will not start. Without
`AMC_REVIEWER_TOKEN` the review page is off. A script can also promote with
`POST /review/promote` (JSON: `folder`, `draft_hash`, `by`) and the reviewer token as a Bearer token.

Put the server behind HTTPS (a reverse proxy or your platform's ingress) before you expose it.
Keep the reviewer token out of agent prompts, tools and logs.

## Lessons from real notes

These are from AMC 2.0, in approval mode. We replayed 136 real commits from three software projects through the gate, one note per
commit, with Claude Sonnet 5.5 proposing the fact lines. The memory was then checked against
each project's own documents. Three lessons for anyone who wires a model to `amc.py write`:

1. **Give the model room to answer.** With an output limit of 2,000 tokens, 7 of 136 notes were
   lost: the answer was cut off in the middle of a line and the gate refused it twice. With 6,000
   to 8,000 tokens no note was lost. The largest answer needed about 3,300 tokens.
2. **Never send a cut-off answer to the gate.** If the model stops because it hit its output
   limit (`stop_reason` is `max_tokens` in the Anthropic API), ask again with more room. A note
   whose lines are refused stays in the folder, so the agent still reads it. Do not skip it
   silently.
3. **Tell the model what a fact is.** These prompt rules capped the changes from one note at 6
   (before: up to 9) and doubled the share of updates over new facts:
   - Record a fact only if it would change a later answer or a later decision.
   - At most 6 change lines for one note.
   - Prefer `update` over `add`. Look for an existing key first.
   - A note that removes, renames, replaces or rolls back something must update or drop every
     fact about the old state, also when the note does not name those facts.

What the replay showed: 3 of 136 notes needed a person on the first run. The gate took 30 to 55 ms
per note. On the project with the fullest documents, 86 of the 87 facts that the documents cover
were supported. In six places the memory was right and a hand-kept project document was out of
date. Limits: one run per setting, one model, and a model as the judge. The prompt rules did
not lower the total number of facts (113 against 114 on one project), so size is still held by
the token budget, not by the prompt. A note that does not say what it changed, such as a bare
"rollback", can leave a stale fact.

## What is in this repo

| Path | What it is |
|---|---|
| `SPEC.md` | The AMC spec, v3.0 |
| `RESULTS.md` | The three tests against Databricks agent memory, with the weak spots |
| `amc.py` | Reference tool: `write`, `undo`, `topic`, `decides`, `mode`, `approve`, `reject`, `protect`, `status`, `verify`, `promote`, `view`, `render`, `init`, `migrate`, `stamp`. Standard library only. |
| `amc_mcp.py` | MCP server (Streamable HTTP and stdio) with a review page for people. Needs `requirements-mcp.txt`. |
| `examples/trust/` | Trust mode in one minute, and a prompt for the writer |
| `examples/sample/` | A tiny memory folder with a delta waiting |
| `examples/icm/` | Example integration: AMC in an ICM workspace |
| `tests/` | `python -m unittest discover tests` (MCP tests run when the MCP SDK is installed) |

## Where it fits

AMC is a standalone protocol for agent memory. It is not an add-on to any one framework.
Any agent that writes memory to files can use it: Claude Code, LangGraph, Copilot agents, ICM or a custom loop.
It runs wherever the files live. Teams on a lakehouse can also keep the ledger as an open table.
AMC is compatible with Delta Lake (see section 12 of the spec), but that is an option, not a requirement.

AMC was first built and tested inside an ICM workspace. ICM is the Interpreted Context Methodology by
Jake Van Clief ([repo](https://github.com/RinDig/icm-architect), arXiv:2603.16021). Its per-stage `output/`
folders are a natural fit, and `examples/icm/` shows that integration.

"Checkpoint" here always means a memory checkpoint: a checked version of the agent's facts.
It is not an execution checkpoint like the saved run state in LangGraph.

AMC is not affiliated with Delta Lake. Delta Lake is a trademark of the Linux Foundation.

Prior art and what AMC adds are listed in section 13 of the spec.

## Status

v3.0 replaces approval as the default with automatic trust: save at once, rank the sender, show conflicts, undo. It was tested against Databricks agent memory ([RESULTS.md](RESULTS.md)). v2.0 added one gate for every change (`write`), a quote with each change that a script checks against the note, and three layers of approval: automatic, one person, two people. On the benchmark's 600-note timeline it kept every rule right (61 of 61) with the gate answering in about 50 ms, and 97% of the notes needed no person. v1.2 added dates in facts, the as-of view,
key lookup, a compact archive with a snapshot every 25 versions, rebuild of any version, and roll-up modes (spec section 7.1). The benchmark (growing folder versus AMC: tokens, cost, accuracy, past-date answers) is done. It is at [icm-databricks-benchmark](https://github.com/blanskiy/icm-databricks-benchmark). It runs on Azure Databricks, but AMC does not need it.

Roll-up cost: on the benchmark's 600-note timeline, 60 roll-ups cost $1.51 with Sonnet 5.5 one at a time. Sent through the Message Batches API they cost half and finished about 5x faster. With Haiku 5.5 in one batch they cost $0.06, about 25x less, and 58 of 60 passed verify on the single try (the other two go back for a retry). Batch is for many independent roll-ups, such as many folders overnight or a backfill. One folder's roll-ups still run in order.

The white paper is a preprint on Zenodo. Version 3.0.0 describes AMC 3.0 and the three tests against Databricks agent memory: [Agent Memory Checkpoints: Verified, Source-Ranked Memory for File-Based AI Agents](https://doi.org/10.5281/zenodo.25437239).

## Contributing

AMC is open to read, use and discuss. Issues and feedback are welcome. Code and spec changes are written by the author only, so pull requests from outside are not accepted for now.

## License

- Code (`amc.py`, `amc_mcp.py`, `tests/`, `examples/`): [Apache 2.0](LICENSE). It includes a patent grant, which many companies ask for. See also [NOTICE](NOTICE).
- v1.0.0 was released under MIT. That release keeps its MIT license. Code from v1.1 on is Apache 2.0.
- Spec and docs (`SPEC.md`, `README.md`): [CC BY 4.0](LICENSE-SPEC.md). You may reuse them. You must credit the author.
- Copyright (c) 2026 Solar 2 LLC. Author: Bruce Lanskiy.

## Cite

Code and spec, v3.0.0: [10.5281/zenodo.25610744](https://doi.org/10.5281/zenodo.25610744). v2.0.1: [10.5281/zenodo.25496191](https://doi.org/10.5281/zenodo.25496191). v2.0.0: [10.5281/zenodo.25493913](https://doi.org/10.5281/zenodo.25493913). v1.2.0: [10.5281/zenodo.25458993](https://doi.org/10.5281/zenodo.25458993). v1.0.0: [10.5281/zenodo.25389434](https://doi.org/10.5281/zenodo.25389434). All versions: [10.5281/zenodo.25389433](https://doi.org/10.5281/zenodo.25389433).

White paper: Lanskiy, B. (2026). *Agent Memory Checkpoints: Verified, Source-Ranked Memory for File-Based AI Agents.* Zenodo. v3.0.0: [10.5281/zenodo.25612249](https://doi.org/10.5281/zenodo.25612249). All versions: [10.5281/zenodo.25437239](https://doi.org/10.5281/zenodo.25437239)

See also [CITATION.cff](CITATION.cff), or GitHub's "Cite this repository" button.
