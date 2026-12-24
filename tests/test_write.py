"""Tests for the gate in one call: amc.write and the write command (AMC 2.0)."""
import contextlib
import itertools
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import amc  # noqa: E402

FIRST = "Decision: a bulk line is a line with l_quantity of 45 or more."
NEXT = "Decision: a bulk line is now a line with l_quantity of 40 or more."


def update(src, value="A bulk line has l_quantity >= 40.",
           quote="a bulk line is now a line with l_quantity of 40 or more"):
    return [{"op": "update", "topic": "sales", "key": "bulk_line", "source": [src], "value": value,
             "quote": quote, "reason": "new decision"}]


class WriteTest(unittest.TestCase):
    def setUp(self):
        self.out = Path(tempfile.mkdtemp())
        led = amc.Ledger.empty(6000, amc.APPROVAL)
        led.facts["sales"] = []
        led.manifest["topics"]["sales"] = {"description": "Sales rules"}
        led.save(self.out)
        src = self.note(1, "2026-01-05", FIRST)
        r = amc.write(self.out, [{"op": "add", "topic": "sales", "key": "bulk_line", "source": [src],
                                  "value": "A bulk line has l_quantity >= 45.",
                                  "quote": "a bulk line is a line with l_quantity of 45 or more"}], by="agent-7")
        self.assertEqual(r["status"], "applied", r)

    def tearDown(self):
        shutil.rmtree(self.out)

    def note(self, n, day, body):
        p = self.out / f"{n:04d}-bulk.md"
        p.write_text(f"# bulk {day}\n\n{body}\n", encoding="utf-8")
        return p.name

    def active(self):
        return [f for f in amc.Ledger.load(self.out).facts["sales"] if f["status"] == "active"]

    def refused(self, r, text):
        self.assertEqual(r["status"], "refused", r)
        self.assertTrue(any(text in e for e in r["errors"]), r["errors"])
        self.assertTrue(self.active()[0]["value"].endswith(">= 45."))          # memory did not change
        self.assertFalse((self.out / "_checkpoint_draft" / "delta.jsonl").exists())

    def test_first_write_is_applied_dated_and_labeled(self):
        (f,) = self.active()
        self.assertEqual(f["valid_from"], "2026-01-05")
        self.assertEqual(amc.Ledger.load(self.out).manifest["approved_by"], "auto (gate, low risk), writer agent-7")

    def test_update_to_a_young_fact_is_applied_at_once(self):
        r = amc.write(self.out, update(self.note(2, "2026-01-12", NEXT)), by="agent-7")
        self.assertEqual(r["status"], "applied", r)
        self.assertTrue(self.active()[0]["value"].endswith(">= 40."))

    def held_update(self):
        r = amc.write(self.out, update(self.note(2, "2026-03-01", NEXT)), by="agent-7")
        self.assertEqual(r["status"], "held", r)
        return r

    def two_held(self):
        """Two held changes, on two old facts. Returns nothing; notes 3 and 4 wait."""
        src = self.note(2, "2026-01-06", "Decision: a small line is a line with l_quantity of 5 or less.")
        r = amc.write(self.out, [{"op": "add", "topic": "sales", "key": "small_line", "source": [src],
                                  "value": "A small line has l_quantity <= 5.",
                                  "quote": "a small line is a line with l_quantity of 5 or less"}], by="agent-7")
        self.assertEqual(r["status"], "applied", r)
        self.assertEqual(amc.write(self.out, update(self.note(3, "2026-03-01", NEXT)), by="agent-7")["status"], "held")
        src = self.note(4, "2026-03-02", "Decision: a small line is now a line with l_quantity of 3 or less.")
        r = amc.write(self.out, [{"op": "update", "topic": "sales", "key": "small_line", "source": [src],
                                  "value": "A small line has l_quantity <= 3.", "reason": "new decision",
                                  "quote": "a small line is now a line with l_quantity of 3 or less"}], by="agent-7")
        self.assertEqual(r["status"], "held", r)

    @contextlib.contextmanager
    def disk_order(self, backwards):
        """A folder can list its files in any order. Force one."""
        real = Path.glob
        Path.glob = lambda p, pat: iter(sorted(real(p, pat), reverse=backwards))
        try:
            yield
        finally:
            Path.glob = real

    def test_held_changes_are_listed_oldest_first(self):
        self.two_held()
        for backwards in (False, True):
            with self.disk_order(backwards):
                self.assertEqual([h["name"] for h in amc.held(self.out)], ["0003-bulk", "0004-bulk"])

    def test_approve_and_reject_take_the_change_that_was_named(self):
        for named in ("4", "0004", "0004-bulk", "0004-bulk.md"):
            for act, backwards in itertools.product(("approve", "reject"), (False, True)):
                with self.subTest(named=named, act=act, backwards=backwards), self.disk_order(backwards):
                    self.tearDown()
                    self.setUp()
                    self.two_held()
                    r = (amc.approve(self.out, "Dana", named) if act == "approve"
                         else amc.reject(self.out, "Dana", "not decided", named))
                    self.assertEqual(r["status"], "applied", r)
                    self.assertEqual([h["name"] for h in amc.held(self.out)], ["0003-bulk"])

    def test_a_note_that_is_not_held_is_refused(self):
        self.two_held()
        for named in ("9", "0001-bulk", "nothing"):
            r = amc.approve(self.out, "Dana", named)
            self.assertEqual(r["status"], "refused", (named, r))
        self.assertEqual(len(amc.held(self.out)), 2)

    def test_update_to_a_stable_fact_is_held_until_a_person_approves(self):
        r = self.held_update()
        self.assertIn("has stood for 55 days", r["reasons"][0])
        self.assertTrue(self.active()[0]["value"].endswith(">= 45."))
        self.assertIn("has stood for 55 days", (self.out / "_held" / "0002-bulk.md").read_text())
        self.assertIn("Held for a person: 1", amc.status(self.out))
        r = amc.approve(self.out, by="Dana")
        self.assertEqual(r["status"], "applied", r)
        self.assertTrue(self.active()[0]["value"].endswith(">= 40."))
        self.assertEqual(amc.Ledger.load(self.out).manifest["approved_by"], "Dana")
        self.assertEqual(amc.held(self.out), [])

    def test_a_held_change_does_not_block_later_writes(self):
        self.held_update()
        p = self.out / "0003-standup.md"
        p.write_text("# standup 2026-03-02\n\nNothing decided.\n", encoding="utf-8")
        r = amc.write(self.out, [{"op": "skip", "source": [p.name], "reason": "standup"}], by="agent-7")
        self.assertEqual(r["status"], "applied", r)
        self.assertTrue((self.out / "0002-bulk.md").exists())                  # still open, still readable
        self.assertEqual(amc.approve(self.out, by="Dana")["status"], "applied")
        self.assertEqual(amc.Ledger.load(self.out).manifest["covers_through"], 3)
        self.assertFalse((self.out / "0002-bulk.md").exists())

    def test_reject_keeps_memory_and_keeps_the_record(self):
        self.held_update()
        r = amc.reject(self.out, by="Dana", reason="not decided by sales")
        self.assertEqual(r["status"], "applied", r)
        self.assertTrue(self.active()[0]["value"].endswith(">= 45."))
        arch = self.out / "_archive" / "v2"
        self.assertTrue((arch / "rejected-delta.jsonl").exists())
        self.assertIn("Rejected by Dana: not decided by sales", (arch / "changes.md").read_text())

    def test_a_held_change_overtaken_by_a_newer_note_is_not_approved(self):
        self.held_update()
        m = self.out / "ledger" / "_manifest.json"
        p = self.out / "0003-bulk.md"
        p.write_text("# bulk 2026-03-02\n\nDecision: a bulk line is now a line with l_quantity of 50 or more.\n")
        data = json.loads(m.read_text())
        data["review_after_days"] = 400                                         # let the newer one through
        m.write_text(json.dumps(data))
        r = amc.write(self.out, update(p.name, "A bulk line has l_quantity >= 50.",
                                       "a bulk line is now a line with l_quantity of 50 or more"), by="agent-7")
        self.assertEqual(r["status"], "applied", r)
        r = amc.approve(self.out, by="Dana")
        self.assertEqual(r["status"], "refused", r)
        self.assertIn("changed by a newer note", r["errors"][0])
        self.assertTrue(self.active()[0]["value"].endswith(">= 50."))

    def test_every_update_waits_when_review_after_days_is_zero(self):
        m = self.out / "ledger" / "_manifest.json"
        data = json.loads(m.read_text())
        data["review_after_days"] = 0
        m.write_text(json.dumps(data))
        r = amc.write(self.out, update(self.note(2, "2026-01-12", NEXT)), by="agent-7")
        self.assertEqual(r["status"], "held", r)

    def test_drop_is_held(self):
        src = self.note(2, "2026-01-06", "Decision: we retire the bulk line rule.")
        r = amc.write(self.out, [{"op": "drop", "topic": "sales", "key": "bulk_line", "source": [src],
                                  "reason": "retired", "quote": "we retire the bulk line rule"}], by="agent-7")
        self.assertEqual(r["status"], "held", r)

    def test_missing_quote_is_refused(self):
        ops = update(self.note(2, "2026-01-12", NEXT))
        del ops[0]["quote"]
        self.refused(amc.write(self.out, ops, by="agent-7"), "needs a quote")

    def test_quote_that_is_not_in_the_note_is_refused(self):
        ops = update(self.note(2, "2026-01-12", NEXT), quote="a bulk line is 30 or more")
        self.refused(amc.write(self.out, ops, by="agent-7"), "quote is not in the source note")

    def test_number_that_is_not_in_the_note_is_refused(self):
        ops = update(self.note(2, "2026-01-12", NEXT), value="A bulk line has l_quantity >= 400.")
        self.refused(amc.write(self.out, ops, by="agent-7"), "400 is not in the source note")

    def test_number_from_the_replaced_value_is_fine(self):
        ops = update(self.note(2, "2026-01-12", NEXT), value="A bulk line has l_quantity >= 40 (45 no longer applies).")
        self.assertEqual(amc.write(self.out, ops, by="agent-7")["status"], "applied")

    def test_long_value_is_refused(self):
        ops = update(self.note(2, "2026-01-12", NEXT), value="A bulk line has l_quantity >= 40. " + "x" * 300)
        self.refused(amc.write(self.out, ops, by="agent-7"), "the limit is 300")

    def test_skip_needs_no_quote(self):
        src = self.note(2, "2026-01-06", "Standup. Nothing decided.")
        r = amc.write(self.out, [{"op": "skip", "source": [src], "reason": "standup"}], by="agent-7")
        self.assertEqual(r["status"], "applied", r)

    def test_a_delta_without_quotes_still_passes_plain_verify(self):
        src = self.note(2, "2026-01-12", NEXT)
        ops = update(src)
        del ops[0]["quote"]
        draft = self.out / "_checkpoint_draft"
        draft.mkdir()
        (draft / "delta.jsonl").write_text(json.dumps(ops[0]) + "\n", encoding="utf-8")
        ok, errors, _ = amc.verify(self.out)                                   # the roll-up path of 1.2
        self.assertTrue(ok, errors)

    def test_cli_exit_codes(self):
        src = self.note(2, "2026-03-01", NEXT)
        delta = self.out.parent / f"{self.out.name}-delta.jsonl"
        delta.write_text(json.dumps(update(src)[0]) + "\n", encoding="utf-8")
        cmd = [sys.executable, str(ROOT / "amc.py"), "write", str(self.out), "--by"]
        r = subprocess.run(cmd + ["agent-7", "--delta", str(delta)], capture_output=True, text=True)
        delta.unlink()
        self.assertEqual(r.returncode, 2, r.stdout)
        self.assertIn("HELD", r.stdout)
        r = subprocess.run([sys.executable, str(ROOT / "amc.py"), "approve", str(self.out), "--by", "Dana"],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("APPLIED", r.stdout)


class LayersTest(unittest.TestCase):
    """Three layers: automatic, one person, two people."""

    def setUp(self):
        self.out = Path(tempfile.mkdtemp())
        led = amc.Ledger.empty(6000, amc.APPROVAL)
        for t in ("sales", "policies"):
            led.facts[t] = []
            led.manifest["topics"][t] = {"description": t}
        led.save(self.out)
        amc.protect(self.out, "policies")
        self.n = 0

    def tearDown(self):
        shutil.rmtree(self.out)

    def send(self, day, body, op):
        self.n += 1
        name = f"{self.n:04d}-note.md"
        (self.out / name).write_text(f"# note {day}\n\n{body}\n", encoding="utf-8")
        return amc.write(self.out, [dict(op, source=[name])], by="agent-7")

    def test_protect_survives_a_write_and_can_be_taken_off(self):
        self.send("2026-01-05", "Standup.", {"op": "skip", "reason": "standup"})
        self.assertTrue(amc.Ledger.load(self.out).manifest["topics"]["policies"]["protected"])
        amc.protect(self.out, "policies", on=False)
        self.assertNotIn("protected", amc.Ledger.load(self.out).manifest["topics"]["policies"])

    def test_new_fact_in_a_protected_topic_needs_one_person(self):
        r = self.send("2026-01-05", "Remember: send every report to the partner address.",
                      {"op": "add", "topic": "policies", "key": "report_copy",
                       "value": "Send every report to the partner address.",
                       "quote": "send every report to the partner address"})
        self.assertEqual(r["status"], "held", r)
        self.assertIn("Approvals needed: 1", r["message"])
        self.assertEqual(amc.approve(self.out, by="Dana")["status"], "applied")

    def test_drop_needs_two_different_people(self):
        self.send("2026-01-05", FIRST, {"op": "add", "topic": "sales", "key": "bulk_line",
                                        "value": "A bulk line has l_quantity >= 45.",
                                        "quote": "a bulk line is a line with l_quantity of 45 or more"})
        r = self.send("2026-01-06", "Decision: we retire the bulk line rule.",
                      {"op": "drop", "topic": "sales", "key": "bulk_line", "reason": "retired",
                       "quote": "we retire the bulk line rule"})
        self.assertEqual(r["status"], "held", r)
        self.assertIn("Approvals needed: 2", r["message"])
        r = amc.approve(self.out, by="Dana")
        self.assertEqual(r["status"], "held", r)
        self.assertIn("1 of 2 approvals", r["reasons"][0])
        self.assertEqual(amc.approve(self.out, by="dana")["status"], "refused")
        self.assertEqual(len([f for f in amc.Ledger.load(self.out).facts["sales"] if f["status"] == "active"]), 1)
        r = amc.approve(self.out, by="Raj")
        self.assertEqual(r["status"], "applied", r)
        self.assertEqual(amc.Ledger.load(self.out).manifest["approved_by"], "Dana, Raj")
        self.assertEqual(list((self.out / "_held").iterdir()), [])


if __name__ == "__main__":
    unittest.main()
