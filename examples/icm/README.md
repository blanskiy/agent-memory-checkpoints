# AMC in an ICM workspace

ICM (Interpreted Context Methodology) is by Jake Van Clief: https://github.com/RinDig/icm-architect
It gives each stage its own folder and its own `output/`. Those `output/` folders grow.
AMC keeps them small. This folder shows how to add it. Nothing in ICM itself changes.
ICM is one integration. AMC itself works with any file-based agent.

## Steps

1. Copy `amc.py` to your workspace `_tools/`.
2. Copy `_checkpoint/` into each project (or into your project template).
3. In each stage `CONTEXT.md`, under Inputs, add the read rule:

   > Read `output/ledger/_manifest.json`. Load only the topics this stage needs
   > (`python _tools/amc.py view output --topic <name>`). Then read only the numbered
   > notes after `covers_through`. Never load `output/_archive/`.

4. In the project `AGENTS.md` routing table, add one row:

   | If | Go to | Then stop at |
   |---|---|---|
   | `amc.py status` says due | `_checkpoint/CONTEXT.md` | Check (human gate) |

5. Run `python _tools/amc.py init <stage>/output` once per stage.
6. Name new stage outputs `NNNN-short-name.md`.

The checkpoint is a helper stage. It has one job, writes a draft, and stops at a human gate.
That fits ICM's own rules: one stage, one job, plain text, and every output is an edit surface.
