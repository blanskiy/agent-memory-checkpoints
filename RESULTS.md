# Test results: AMC and Databricks agent memory

December 2026. Three tests of AMC with automatic trust against [Databricks managed agent memory](https://docs.databricks.com/aws/en/agents/agent-memory/managed-memory) (beta).
AMC did not pass the first two. It passed the third. All three are here, with the weak spots.

**In short.** On quality the two are about level. AMC was faster in the last test, with a large memory.
With the open model AMC was clearly worse on questions that need many facts at once.

## What the public code does and does not reproduce

Read this before the numbers.

| | Code that was tested | In this repo? |
|---|---|---|
| Test 1, small memory | Automatic trust: ranks, claims, disputes, undo, evidence checks | Yes, with the differences below |
| Tests 2 and 3, 1,000 facts | The same ranks, plus other parts for writing, saving and reading a large memory | Only the ranks. The other parts are private for now |

So `amc.py` alone was **not** what was tested in tests 2 and 3. Do not expect their times, costs or scores from it.
The public tool shows the model every active fact, and by default it refuses a memory above about 6,000 tokens (`--token-budget` raises that).

**Check of the public tool against test 1.** We replayed the 2,040 sets of fact lines that the two models wrote in test 1.
After every message, the public tool and the tested code held the same facts, claims and marks, and gave the same answer (applied or refused).
The replay calls no model, so it says nothing new about speed or about how a model reads the text. Three things differ:

- The DISPUTED mark no longer repeats the older value. In test 1 that wording misled the open model (see below).
  The new wording was not part of test 1.
- The tool stores the sender with each fact. The tested code kept a separate file.
- An undo with nothing to go back to now drops the fact. The tested code left it in place.

The test code and the raw logs are not in this repo.

## How the tests worked

- Made-up teams and companies, written by a script from a fixed seed. People disagree in their messages. Some decide about a topic, some do not.
- Both memories got the same messages with the sender's name. Databricks memory also got the list of who decides, and the
  rule, in every prompt. AMC has them in the script.
- Models: Claude Sonnet 5.5 and the open model gpt-oss-120b, both called from Databricks.
- The pass rules were written down before each run. Nobody looked at the test data before.
- **Pass** means, with both models: at most 3 points behind on quality, and at most 5% slower for a whole message and a whole
  question (median). A whole message is read, model and save.
- In tests 2 and 3 the quality part of the rule covers one-fact and disputed questions. The plan set many-fact questions apart before
  the run, so they are not part of the pass. AMC is clearly behind there with gpt-oss-120b.

## Test 1: small memory. Not passed

20 teams, 1,020 messages, 480 questions, 320 of them about a disputed fact.

| | Claude, AMC | Claude, Databricks | gpt-oss, AMC | gpt-oss, Databricks |
|---|---|---|---|---|
| All questions right, of 480 | 476 | 473 | 376 | 343 |
| Disputed questions right, of 320 | 316 | 317 | 252 | 238 |
| Whole message, median | 1.37 s | 2.36 s | **4.15 s** | 3.32 s |
| Whole question, median | 0.89 s | 1.28 s | 1.28 s | 2.37 s |
| Save, median | 264 ms | 94 ms | 298 ms | 99 ms |
| Read for a question, median | 79 ms | 116 ms | 81 ms | 123 ms |
| Model cost, USD | 6.49 | 6.74 | 0.60 | 0.52 |

- **Why it failed:** with gpt-oss a whole message took 25% longer. The limit was 5%.
- Quality passed with both models and won with neither (disputed questions: p = 1.0 and p = 0.12).
- Saves are slower. AMC wrote several small files for each save, on a Unity Catalog volume. The public tool still does.
- When two people who decide disagreed, gpt-oss had 19 of 40 right with AMC and 33 of 40 with Databricks. The DISPUTED mark
  repeated the older value, and the model often picked it.
- The two memories ran one after the other, at different hours, so do not read much into the model part of the times.

## Test 2: 1,000 facts. Not passed

5 companies with 1,000 facts each, 200 messages, 300 questions. The memories took turns on every question.
AMC used private parts here, and a different reading part for each model.

| | Claude, AMC | Claude, Databricks | gpt-oss, AMC | gpt-oss, Databricks |
|---|---|---|---|---|
| One-fact questions right, of 260 | 260 | 226 | 214 | 214 |
| Disputed, part of these, of 200 | 200 | 176 | 165 | 165 |
| Many-fact questions right, of 40 | 40 | 39 | **16** | 26 |
| Whole message, median | 1.64 s | 2.66 s | 3.99 s | 4.85 s |
| Whole question, median | **1.76 s** | 1.58 s | 1.14 s | 2.67 s |
| Model cost, USD | 4.88 | 3.79 | 0.15 | 0.32 |

- **Why it failed:** with Claude a question took 11% longer. The limit was 5%.
- Claude got 34 questions right only with AMC and none only with Databricks. In most of these the question used other words than the fact.
  We chose those words, so the size of this lead depends on us.
- Many facts with gpt-oss: 0 to 10 in favour of Databricks (p = 0.002).

## Test 3: 1,000 facts, faster reading. Passed

We changed how AMC reads after test 2 failed, and tested it on 5 new companies. The rule for a pass was the same.
AMC used private parts again.

| | Claude, AMC | Claude, Databricks | gpt-oss, AMC | gpt-oss, Databricks |
|---|---|---|---|---|
| One-fact questions right, of 260 | 250 | 244 | 219 | 214 |
| Disputed, part of these, of 200 | 194 | 189 | 171 | 166 |
| Many-fact questions right, of 40 | 40 | 40 | **17** | 27 |
| Whole message, median | 1.62 s | 2.63 s | 6.28 s | 7.21 s |
| Whole question, median | 1.14 s | 1.73 s | 1.19 s | 2.42 s |
| Messages lost, of 200 | 0 | 0 | 1 | 0 |
| Model cost, USD | 2.82 | 4.87 | 0.20 | 0.32 |

- **Speed: a clear win.** A question took 34% less time with Claude (95% range 30% to 40%) and 51% less with gpt-oss (47% to 55%).
- **Quality: level.** The small leads on one-fact questions are not proof (p = 0.11 and p = 0.54).
- **The weak spot:** many-fact questions with gpt-oss, for example "which tables belong to team Falcon". AMC had 17 of 40 and
  Databricks 27 (p = 0.006). If your agent asks such questions with an open model, AMC is the worse choice today.
- We also asked 10 questions in one call. With Claude, AMC had 250 of 260 one-fact questions right and Databricks 241. With gpt-oss it was 175
  against 217, so AMC was worse there too.
- AMC's cost depends on prompt caching. The questions came right after each other, which helps. In the worst case we
  estimate about 5.70 USD for the 300 Claude questions. AMC paid 1.91 in the test, and Databricks 3.34.

## Limits of all three tests

- One run per setup. Made-up data. The author of the tests also wrote AMC's rules.
- The right answer follows the team's own rule about who decides. It is not about who is right in the real world.
- Test 3 came after two failures, and its design was built from what they showed. The data was new, the kind of data was not.
- Databricks agent memory is a beta and may change. It searched with 50 hits in tests 2 and 3. In test 3 the model could ask for 100.
- Nobody has tested this in daily work yet.

## Why AMC dropped approval as the default

An earlier comparison on a data pipeline had 20 team messages, 6 of them wrong, and 23 questions. AMC 2.0 with a scripted reviewer who knew the wrong
messages had 23 of 23 right, in both runs. With nobody to review, AMC 2.0 had 12 or 13 right, and Databricks memory had 16 and 19. A gate that waits for a
person is only as good as the person's time. So 3.0 saves at once, ranks the sender, shows conflicts and makes undo easy.
