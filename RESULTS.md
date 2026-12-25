# Test results

December 2026. This page covers the public benchmark. Its code, notes and raw rows are open, so anyone can check or repeat it:
[icm-databricks-benchmark](https://github.com/blanskiy/icm-databricks-benchmark), report in
[addendum_amc.md](https://github.com/blanskiy/icm-databricks-benchmark/blob/main/results/addendum_amc.md).

**In short.** AMC gave the same right answers as reading every note, with about 28 times fewer prompt tokens at 600 notes.
A summary rewritten by the model was just as accurate and nearly as small. What AMC adds is a source, dates and a check for every fact.

## What was tested, and what was not

- **Version.** The benchmark ran on AMC 1.0 and 1.1. The numbers below are for 1.1. Version 3.0 keeps the same kind of ledger, but the way a fact is saved has changed since.
- **This page does not measure automatic trust.** The sender ranks, conflict marks and undo of 3.0 are covered by the unit tests in `tests/`.
  Those show that the script follows the rules. They do not show how well a model answers with it.
- An earlier version of this page also had tests that used code outside this repo. They have been removed. This repo alone could not reproduce them.

## Setup

- Made-up project notes for a data team, written from a fixed seed. Business rules change over time, and some notes only look like rules.
- **Base set:** 200 notes. 20 SQL questions after note 25, 50, 100 and 200, asked twice: 160 answers per memory.
- **Stress set:** 600 notes, 16 rules. 20 questions after note 300 and 600, asked twice: 80 answers per memory.
- **Past dates:** 20 questions per set about the rules on an earlier date, asked twice after the last note: 40 answers per memory.
- Claude Sonnet 5.5 wrote the answers and the roll-ups, one roll-up every 10 notes. An answer is right when its result matches the reference SQL.

## Questions about today's rules

| | Base, right of 160 | Stress, right of 80 | Prompt tokens per answer at 200 notes | At 600 notes |
|---|---|---|---|---|
| Every note | 160 | 80 | 76,718 | 220,858 |
| Summary rewritten by the model | 160 | 80 | 8,668 | 9,880 |
| AMC 1.1 | 160 | 80 | 7,175 | 7,800 |

- **Accuracy is a tie.** AMC did not beat the summary or the full notes.
- **Size.** At 600 notes AMC read about 28 times fewer tokens than the full notes, and 21% fewer than the summary.
- **Cost of an answer at 600 notes.** With prompt caching: 0.0412 USD for the full notes, 0.0062 for the summary and 0.0054 for AMC. Without caching: 0.4474, 0.0242 and 0.0196.
- **Cost of the memory.** The 60 roll-ups of the stress set cost 1.12 USD with AMC and 2.96 USD with the summary.
- All 80 AMC 1.1 checkpoints passed `verify` on the first try. Nothing checked the summary. It ended 8% over its size limit on the stress set.

## Questions about a past date

| | Base, right of 40 | Stress, right of 40 | Prompt tokens per answer, base | Stress |
|---|---|---|---|---|
| Every note | 40 | 39 | 76,791 | 220,931 |
| Summary rewritten by the model | 40 | 37 | 5,096 | 5,698 |
| Summary told to keep history | 39 | 40 | 8,430 | 7,849 |
| AMC 1.1, active facts only | 28 | 35 | 3,658 | 4,125 |
| AMC 1.1, history view | 36 | 40 | 5,165 | 7,615 |

- **The result is mixed.** On the stress set the AMC history view had all 40 right, with 29 times fewer tokens than the full notes. On the base set it had 36 of 40, the lowest of the memories that show history.
- The 4 misses on the base set come from two questions, each missed both times. In both, the model used an older fiscal-year rule. The view showed the right rule and its date. The cause is not known.
- Use the history view or `--as-of` for a past date. The view of active facts is not made for that.
- The history view is written by a script from facts AMC already has, so it needs no model call.

## Limits

- Made-up notes, one model, and one build of each memory. The author of AMC also wrote the benchmark.
- In the past-date test one question asked twice is 5 points, so gaps under about 10 points are noise.
- The gate ran without a person in this benchmark.
- Nobody has tested AMC in daily work yet.

## Why approval is no longer the default

AMC 2.0 held some changes until a person approved them. In a small trial on a data pipeline, 20 team messages came in, 6 of them wrong, and 23 questions followed.
With a scripted reviewer who knew the wrong messages, AMC 2.0 had 23 of 23 right in both runs. With nobody to review, it had 12 or 13 right.
A gate that waits for a person is only as good as the person's time. So 3.0 saves at once, ranks the sender, shows conflicts and makes undo easy.
The trial data is not in this repo. It is given here only as the reason for the change.
