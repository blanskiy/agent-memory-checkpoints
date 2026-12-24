#!/usr/bin/env python3
"""Trust mode in one minute. No model: the fact lines are written by hand.

    python examples/trust/demo.py
"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import amc  # noqa: E402

folder = Path(tempfile.mkdtemp(prefix="amc-trust-"))
amc.Ledger.empty().save(folder)
amc.add_topic(folder, "storage", "How long data is kept")
amc.set_decides(folder, "data-owner", "storage")     # only the data owner decides about storage

MESSAGES = [("data-owner", "2026-01-05", "Keep the logs for 36 months."),
            ("contributor", "2026-02-10", "Keep the logs for 6 months."),
            ("data-owner", "2026-03-01", "Keep the logs for 3 months.")]
for n, (sender, day, text) in enumerate(MESSAGES, 1):
    name = f"{n:04d}-chat.md"
    amc.write_text(folder / name, f"# Chat {day}\n{text}\n")
    line = {"op": "add", "topic": "storage", "key": "logs", "value": text, "source": [name], "quote": text}
    answer = amc.write(folder, [line], by="demo", sender=sender)     # the sender comes from your login
    print(f"{sender}: {text}  ->  {answer['status']}", *answer["told"], sep="\n    ")
    print("    in force:", amc.Ledger.load(folder).active("storage", "logs")["value"], "\n")

print("The last message was a mistake. Undo note 3.")
print("   ", amc.undo(folder, 3, by="data-owner")["status"])
print("    in force:", amc.Ledger.load(folder).active("storage", "logs")["value"], "\n")
print(amc.view(folder, history=True))
print("The folder is", folder)
