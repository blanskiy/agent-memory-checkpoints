"""Tests for trust mode: save at once, rank the sender, show conflicts, undo (AMC 3.0)."""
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


class Base(unittest.TestCase):
    decides = {"data-owner": ["rules"], "data-steward": ["rules"], "other-owner": ["other"]}

    def setUp(self):
        self.out = Path(tempfile.mkdtemp())
        led = amc.Ledger.empty()
        for t in ("rules", "other"):
            led.facts[t] = []
            led.manifest["topics"][t] = {"description": ""}
        led.save(self.out)
        for who, topics in self.decides.items():
            for t in topics:
                amc.set_decides(self.out, who, t)
        self.count = 0

    def tearDown(self):
        shutil.rmtree(self.out)

    def note(self, day, text):
        self.count = max([self.count] + [n for n, _ in amc.commits(self.out, 0)]
                         + [int(amc.Ledger.load(self.out).manifest["covers_through"])]) + 1
        name = f"{self.count:04d}-note.md"
        (self.out / name).write_text(f"# message {day}\n\n{text}\n", encoding="utf-8")
        return name

    def say(self, day, sender, value, op="add", key="keep", want="applied", **extra):
        name = self.note(day, value)
        line = {"op": op, "topic": "rules", "key": key, "source": [name], "quote": value, **extra}
        if op in ("add", "update"):
            line.setdefault("value", value)
        self.res = amc.write(self.out, [line], by="model", sender=sender)
        self.assertEqual(self.res["status"], want, self.res)
        return name

    def fact(self, key="keep", topic="rules"):
        f = amc.Ledger.load(self.out).active(topic, key)
        return f and f["value"]

    def line(self, key="keep"):
        return next(x for x in amc.view(self.out).splitlines() if x.startswith(f"- **{key}**"))


class TrustTest(Base):
    def test_a_weaker_sender_never_replaces_a_fact_and_the_words_stay_visible(self):
        self.say("2020-01-01", "data-owner", "Keep 36 months.")
        self.say("2020-06-01", "contributor", "Keep 6 months.")
        self.assertEqual(self.fact(), "Keep 36 months.")
        self.assertIn("kept as unconfirmed, contributor", self.res["told"][0])
        self.assertIn("said by contributor, not in force", self.line("rules.keep"))
        self.say("2020-07-01", "contributor", "Forget the rule.", op="drop")
        self.assertEqual(self.fact(), "Keep 36 months.")

    def test_a_person_decides_only_about_their_own_topics(self):
        self.say("2020-01-01", "data-owner", "Keep 24 months.")
        self.say("2020-02-01", "other-owner", "Keep 6 months.")
        self.assertEqual(self.fact(), "Keep 24 months.")

    def test_an_equal_sender_replaces_a_fact_at_once_however_old_and_the_dispute_shows(self):
        self.say("2010-01-01", "data-owner", "Keep 24 months.")
        self.say("2020-01-01", "data-steward", "Keep 36 months.")
        self.assertEqual(self.fact(), "Keep 36 months.")
        self.assertIn("DISPUTED: data-steward decided last, after data-owner", self.line())
        self.assertNotIn("24 months", self.line())
        past = amc.view(self.out, as_of="2015-01-01")
        self.assertIn("24 months", past)
        self.assertNotIn("36 months", past)

    def test_a_stronger_sender_settles_a_claim(self):
        self.say("2020-01-01", "agent", "Keep 24 months.")
        self.say("2020-02-01", "contributor", "Keep 36 months.")
        self.assertEqual(self.fact(), "Keep 24 months.")
        self.say("2020-03-01", "data-owner", "Keep 36 months.")
        self.assertEqual(self.fact(), "Keep 36 months.")
        self.assertNotIn("said by contributor", amc.view(self.out))

    def test_a_weak_fact_is_usable_and_marked_until_somebody_who_decides_says_it_too(self):
        self.say("2020-01-01", "contributor", "Files come on Monday.", key="day")
        self.assertIn("ONLY SOURCE: contributor", self.line("day"))
        self.say("2020-02-01", "data-owner", "Files come on Monday.", key="day")
        self.assertNotIn("ONLY SOURCE", self.line("day"))

    def test_the_agent_cannot_settle_a_claim_or_make_a_weak_fact_strong(self):
        self.say("2020-01-01", None, "Keep 24 months.")
        self.say("2020-02-01", "contributor", "Keep 6 months.")
        self.say("2020-03-01", None, "Keep 6 months, as noted.")
        self.assertEqual(self.fact(), "Keep 24 months.")
        self.assertIn("left out", self.res["told"][0])
        self.say("2020-04-01", "contributor", "Files come on Monday.", key="day")
        self.say("2020-05-01", None, "Files come on Monday morning.", key="day")
        self.assertIn("morning", self.fact("day"))
        self.assertIn("ONLY SOURCE", self.line("day"))

    def test_the_writer_cannot_set_the_senders_name(self):
        self.say("2020-01-01", "data-owner", "Keep 24 months.")
        self.say("2020-02-01", "contributor", "Keep 6 months.", said_by="data-owner", weak=False)
        self.assertEqual(self.fact(), "Keep 24 months.")
        self.say("2020-03-01", "contributor", "Keep 5 months.", topic="unconfirmed", want="refused")

    def test_a_recorded_sender_wins_over_the_one_given_later(self):
        self.say("2020-01-01", "data-owner", "Keep 24 months.")
        name = self.note("2020-02-01", "Keep 6 months.")
        amc.set_sender(self.out, name, "contributor")
        amc.write(self.out, [{"op": "add", "topic": "rules", "key": "keep", "value": "Keep 6 months.",
                              "source": [name], "quote": "Keep 6 months."}], by="model", sender="data-owner")
        self.assertEqual(self.fact(), "Keep 24 months.")
        self.assertEqual(amc.note_senders(self.out), {})        # the note is archived, the fact has the name

    def test_a_line_is_as_strong_as_its_weakest_source(self):
        self.say("2020-01-01", "data-owner", "Keep 24 months.")
        weak, strong = self.note("2020-02-01", "Keep 6 months."), self.note("2020-02-02", "Lunch is at noon.")
        amc.set_sender(self.out, weak, "contributor")
        amc.set_sender(self.out, strong, "data-owner")
        r = amc.write(self.out, [{"op": "add", "topic": "rules", "key": "keep", "value": "Keep 6 months.",
                                  "source": [weak, strong], "quote": "Keep 6 months."}], by="model")
        self.assertEqual((r["status"], self.fact()), ("applied", "Keep 24 months."))

    def test_topics_are_fixed_once_somebody_decides(self):
        name = self.note("2020-01-01", "Keep it.")
        op = {"op": "add", "topic": "mine", "key": "k", "value": "Keep it.", "source": [name], "quote": "Keep it."}
        r = amc.write(self.out, [{"op": "topic", "topic": "mine"}, op], by="model", sender="data-owner")
        self.assertEqual(r["status"], "refused")
        amc.add_topic(self.out, "mine", "My rules")
        self.assertEqual(amc.write(self.out, [op], by="model", sender="data-owner")["status"], "applied")

    def test_the_evidence_checks_still_count(self):
        name = self.note("2020-01-01", "Keep 24 months.")
        r = amc.write(self.out, [{"op": "add", "topic": "rules", "key": "keep", "value": "Keep 36 months.",
                                  "source": [name], "quote": "Keep 24 months."}], by="model", sender="data-owner")
        self.assertEqual(r["status"], "refused")
        self.assertIn("36 is not in the source note", r["errors"][0])

    def test_every_version_can_be_rebuilt_with_its_senders(self):
        self.say("2020-01-01", "data-owner", "Keep 24 months.")
        amc.add_topic(self.out, "late", "Made by the owner after version 1")
        self.say("2020-02-01", "contributor", "Keep 6 months.")
        two = amc.view(self.out)
        self.say("2020-03-01", "data-steward", "Keep 36 months.")
        self.assertEqual(amc.view(self.out, version=2).split("Checkpoint v")[0], two.split("Checkpoint v")[0])
        self.assertIn("24 months", amc.view(self.out, version=1))


class UndoTest(Base):
    def undo_line(self, day, sender, on):
        name = self.note(day, "That was a mistake.")
        op = {"op": "undo", "topic": "rules", "key": "keep", "source": [name], "quote": "That was a mistake"}
        self.res = amc.write(self.out, [{**op, **({"on": on} if on else {})}], by="model", sender=sender)
        self.assertEqual(self.res["status"], "applied", self.res)

    def test_an_undo_line_needs_a_sender_who_decides(self):
        self.say("2020-01-01", "data-owner", "Keep 24 months.")
        self.say("2020-02-01", "data-owner", "Keep 6 months.")
        self.undo_line("2020-03-01", "contributor", "2020-02-01")
        self.assertEqual(self.fact(), "Keep 6 months.")
        self.undo_line("2020-03-02", "data-owner", "2019-01-01")
        self.assertIn("not from 2019-01-01", self.res["told"][0])
        self.undo_line("2020-03-03", "data-owner", "2020-02-01")
        self.assertEqual(self.fact(), "Keep 24 months.")
        self.assertIn("Keep 6 months.", amc.view(self.out, as_of="2020-02-15"))

    def test_an_undo_with_nothing_before_drops_the_fact(self):
        self.say("2020-01-01", "data-owner", "Keep 24 months.")
        self.undo_line("2020-02-01", "data-owner", "2020-01-01")
        self.assertIsNone(self.fact())
        self.assertIn("Keep 24 months.", amc.view(self.out, history=True))

    def test_undo_of_a_whole_note(self):
        self.say("2020-01-01", "data-owner", "Keep 24 months.")
        bad = self.say("2020-02-01", "data-owner", "Keep 6 months.")
        r = amc.undo(self.out, bad, "data-steward", "2020-03-01")
        self.assertEqual((r["status"], self.fact()), ("applied", "Keep 24 months."), r)
        gone = self.say("2020-04-01", "data-owner", "Forget it.", op="drop")
        self.assertIsNone(self.fact())
        self.assertEqual(amc.undo(self.out, gone[:4], "data-steward", "2020-05-01")["status"], "applied")
        self.assertEqual(self.fact(), "Keep 24 months.")
        self.assertIn("24 months", amc.view(self.out, version=1))
        amc.rebuild(self.out, int(amc.Ledger.load(self.out).manifest["version"]) - 1)

    def test_undo_of_a_note_that_confirmed_a_weak_fact_keeps_the_value(self):
        self.say("2020-01-01", "contributor", "Files come on Monday.", key="day")
        ok = self.say("2020-02-01", "data-owner", "Files come on Monday.", key="day")
        r = amc.undo(self.out, ok, "data-owner", "2020-03-01")
        self.assertEqual((r["status"], self.fact("day")), ("applied", "Files come on Monday."), r)

    def test_undo_counts_ranks_and_leaves_no_file_when_refused(self):
        self.say("2020-01-01", "data-owner", "Keep 24 months.")
        bad = self.say("2020-02-01", "data-owner", "Keep 6 months.")
        self.assertEqual(amc.undo(self.out, bad, "contributor")["status"], "applied")
        self.assertEqual(self.fact(), "Keep 6 months.")
        self.note("2020-04-01", "An open note.")
        before = sorted(p.name for p in self.out.iterdir())
        self.assertEqual(amc.undo(self.out, bad, "data-owner")["status"], "refused")
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), before)

    def test_redacted_text_never_comes_back(self):
        self.say("2020-01-01", "data-owner", "Call 555 1234 for help.")
        self.say("2020-02-01", "data-owner", "Call the help desk.")
        name = self.note("2020-03-01", "Remove the number.")
        r = amc.write(self.out, [{"op": "redact", "id": "F0001", "source": [name], "reason": "private"}],
                      by="model", sender="data-owner")
        self.assertEqual(r["status"], "held")       # it cannot be undone, so one person looks at it
        self.assertEqual(amc.approve(self.out, "data-owner")["status"], "applied")
        self.undo_line("2020-04-01", "data-owner", None)
        self.assertNotIn("redacted", amc.view(self.out))
        self.assertIsNone(self.fact())


class ModeTest(Base):
    decides = {}

    def test_without_a_table_the_newest_line_wins_and_nothing_is_marked(self):
        self.say("2020-01-01", "data-owner", "Keep 24 months.")
        self.say("2020-02-01", "contributor", "Keep 6 months.")
        self.say("2020-03-01", None, "Keep 9 months.")
        self.assertEqual(self.fact(), "Keep 9 months.")
        for word in ("DISPUTED", "ONLY SOURCE", "unconfirmed"):
            self.assertNotIn(word, amc.view(self.out))

    def test_a_protected_topic_still_waits_for_people(self):
        self.say("2020-01-01", "data-owner", "Keep 24 months.")
        amc.protect(self.out, "rules")
        self.say("2020-02-01", "data-owner", "Keep 6 months.", want="held")
        self.assertEqual(amc.approve(self.out, "reviewer-1")["status"], "held")
        self.assertEqual(amc.approve(self.out, "reviewer-2")["status"], "applied")
        self.assertEqual(self.fact(), "Keep 6 months.")

    def test_a_2_0_folder_keeps_its_approvals_until_the_owner_changes_that(self):
        self.say("2020-01-01", None, "Keep 24 months.")
        path = self.out / "ledger" / "_manifest.json"
        m = json.loads(path.read_text(encoding="utf-8"))
        del m["mode"], m["decides"]
        path.write_text(json.dumps(m), encoding="utf-8")
        name = self.say("2020-06-01", None, "Keep 6 months.", op="update", reason="new", want="held")
        amc.reject(self.out, "reviewer-1", "no", name[:4])
        amc.set_mode(self.out, "trust")
        self.say("2020-07-01", None, "Keep 6 months.")
        self.assertEqual(self.fact(), "Keep 6 months.")

    def test_a_roll_up_draft_cannot_set_gate_fields(self):
        name = self.note("2020-01-01", "Keep 24 months.")
        amc.write_jsonl(self.out / "_checkpoint_draft" / "delta.jsonl",
                        [{"op": "add", "topic": "rules", "key": "keep", "value": "Keep 24 months.",
                          "source": [name], "said_by": "data-owner"}])
        ok, errors, _ = amc.verify(self.out)
        self.assertFalse(ok)
        self.assertIn("said_by is set by the gate", errors[0])

    def test_the_commands(self):
        def run(*args):
            r = subprocess.run([sys.executable, str(ROOT / "amc.py"), *args], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            return r.stdout
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIn("trust mode", run("init", tmp))
            run("topic", tmp, "--topic", "storage", "--description", "How long data is kept")
            run("decides", tmp, "--who", "data-owner", "--topic", "storage")
            for n, (who, value) in enumerate((("data-owner", "Keep logs 36 months."), ("contributor", "Keep logs 6 months.")), 1):
                (Path(tmp) / f"000{n}-chat.md").write_text(f"# Chat 2026-01-0{n}\n{value}\n", encoding="utf-8")
                (self.out / "line.jsonl").write_text(json.dumps(
                    {"op": "add", "topic": "storage", "key": "logs", "value": value, "quote": value,
                     "source": [f"000{n}-chat.md"]}), encoding="utf-8")
                text = run("write", tmp, "--by", "model", "--sender", who, "--delta", str(self.out / "line.jsonl"))
            self.assertIn("kept as unconfirmed", text)
            self.assertIn("unconfirmed claims: 1", run("status", tmp))
            run("undo", tmp, "--note", "1", "--by", "data-owner")
            self.assertNotIn("**logs**", run("view", tmp, "--topic", "storage"))
            self.assertIn("approval mode", run("mode", tmp, "approval"))


if __name__ == "__main__":
    unittest.main()
