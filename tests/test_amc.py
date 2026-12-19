"""Tests for amc.py. Run: python -m unittest discover tests"""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = ROOT / "examples" / "sample" / "output"
sys.path.insert(0, str(ROOT))
import amc  # noqa: E402


def run(*args):
    return subprocess.run([sys.executable, str(ROOT / "amc.py"), *args],
                          capture_output=True, text=True, encoding="utf-8")


def write_delta(folder, ops):
    path = folder / "_checkpoint_draft" / "delta.jsonl"
    path.parent.mkdir(exist_ok=True)
    path.write_text("".join(json.dumps(o) + "\n" for o in ops), encoding="utf-8")


def load_delta(folder):
    path = folder / "_checkpoint_draft" / "delta.jsonl"
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


class AmcTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.out = self.tmp / "output"
        shutil.copytree(SAMPLE, self.out)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def expect_error(self, text):
        ok, errors, _ = amc.verify(self.out)
        self.assertFalse(ok)
        self.assertTrue(any(text in e for e in errors), errors)

    # --- status and verify ---

    def test_status_cli(self):
        r = run("status", str(self.out), "--max-files", "3")
        self.assertEqual(r.returncode, 0)
        self.assertIn("New notes: 3", r.stdout)
        self.assertIn("topic evaluation: 2 active of 2 facts", r.stdout)
        self.assertIn("DUE", r.stdout)

    def test_sample_verifies_with_review_risk(self):
        ok, errors, report = amc.verify(self.out)
        self.assertTrue(ok, errors)
        self.assertIn("Risk: **review**", report)
        self.assertIn("was 'DeepSeek' [F0002], now 'Qwen 3.5' [F0004]", report)
        self.assertIn("0005-standup.md: Status update", report)
        r = run("verify", str(self.out))
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_only_adds_is_low_risk(self):
        ops = [o for o in load_delta(self.out) if o["op"] != "update"]
        ops.append({"op": "skip", "source": ["0003-models.md"], "reason": "test"})
        write_delta(self.out, ops)
        ok, errors, report = amc.verify(self.out)
        self.assertTrue(ok, errors)
        self.assertIn("Risk: **low**", report)

    def test_unused_note_fails(self):
        write_delta(self.out, [o for o in load_delta(self.out) if o["op"] != "skip"])
        self.expect_error("0005-standup.md is not the source of any op")

    def test_add_on_active_key_fails(self):
        ops = load_delta(self.out)
        ops[0]["op"] = "add"
        write_delta(self.out, ops)
        self.expect_error("already has an active fact F0002. Use update.")

    def test_update_needs_reason(self):
        ops = load_delta(self.out)
        ops[0]["reason"] = ""
        write_delta(self.out, ops)
        self.expect_error("update needs a reason")

    def test_unknown_topic_fails(self):
        write_delta(self.out, [o for o in load_delta(self.out) if o["op"] != "topic"])
        self.expect_error("unknown topic budget")

    def test_source_must_be_new_note(self):
        ops = load_delta(self.out)
        ops[2]["source"] = ["0001-plan.md"]
        write_delta(self.out, ops)
        self.expect_error("0001-plan.md is not a new note")

    def test_hand_edit_is_caught_by_hash(self):
        path = self.out / "ledger" / "evaluation.jsonl"
        path.write_text(path.read_text(encoding="utf-8").replace("DeepSeek", "GPT"),
                        encoding="utf-8")
        self.expect_error("hash does not match its content")

    def test_bad_json_in_delta_is_an_error_not_a_crash(self):
        (self.out / "_checkpoint_draft" / "delta.jsonl").write_text("{oops\n", encoding="utf-8")
        self.expect_error("not valid JSON")

    # --- promote ---

    def test_promote_is_incremental_and_keeps_every_fact(self):
        before_data = (self.out / "ledger" / "data.jsonl").read_bytes()
        ok, errors, msg = amc.promote(self.out, "auto (test)")
        self.assertTrue(ok, errors)
        m = json.loads((self.out / "ledger" / "_manifest.json").read_text(encoding="utf-8"))
        self.assertEqual((m["version"], m["covers_through"], m["approved_by"]), (2, 5, "auto (test)"))
        # untouched topic file is byte-for-byte the same
        self.assertEqual((self.out / "ledger" / "data.jsonl").read_bytes(), before_data)
        facts = amc.Ledger.load(self.out).all_facts()
        self.assertEqual(len(facts), 5)
        old = next(f for f in facts if f["id"] == "F0002")
        self.assertEqual((old["status"], old["superseded_by"]), ("superseded", "F0004"))
        arch = self.out / "_archive" / "v2"
        for name in ("0003-models.md", "0004-budget.md", "0005-standup.md", "delta.jsonl",
                     "changes.md", "previous-manifest.json", "previous-evaluation.jsonl",
                     "previous-checkpoint.md"):
            self.assertTrue((arch / name).exists(), name)
        self.assertFalse((self.out / "_checkpoint_draft").exists())
        md = (self.out / "checkpoint.md").read_text(encoding="utf-8")
        self.assertIn("**judge_model**: Qwen 3.5 [F0004]", md)
        self.assertNotIn("DeepSeek", md)
        self.assertEqual(amc.Ledger.load(self.out).integrity_errors(), [])

    def test_promote_fails_when_verify_fails(self):
        write_delta(self.out, [o for o in load_delta(self.out) if o["op"] != "skip"])
        ok, errors, _ = amc.promote(self.out, "Tester")
        self.assertFalse(ok)
        self.assertTrue((self.out / "0005-standup.md").exists())

    def test_promote_needs_name(self):
        r = run("promote", str(self.out), "--by", " ")
        self.assertEqual(r.returncode, 1)

    def test_drop(self):
        amc.promote(self.out, "Tester")
        (self.out / "0006-scope.md").write_text("Budget is no longer tracked here.", encoding="utf-8")
        write_delta(self.out, [{"op": "drop", "topic": "budget", "key": "monthly_compute_cap",
                                "source": ["0006-scope.md"], "reason": "Tracked in finance now."}])
        ok, errors, report = amc.verify(self.out)
        self.assertTrue(ok, errors)
        self.assertIn("## Dropped (1)", report)
        self.assertIn("Risk: **review**", report)

    # --- views ---

    def test_view_slices_topics_and_is_stable(self):
        amc.promote(self.out, "Tester")
        one = amc.view(self.out, ["budget"])
        self.assertIn("monthly_compute_cap", one)
        self.assertNotIn("judge_model", one)
        self.assertEqual(one, amc.view(self.out, ["budget"]))
        history = amc.view(self.out, ["evaluation"], include_all=True)
        self.assertIn("DeepSeek [F0002] (superseded", history)
        with self.assertRaises(ValueError):
            amc.view(self.out, ["nope"])

    def test_render_cli(self):
        (self.out / "checkpoint.md").unlink()
        r = run("render", str(self.out))
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertTrue((self.out / "checkpoint.md").exists())

    # --- init and migrate ---

    def test_init_then_first_checkpoint(self):
        folder = self.tmp / "fresh"
        folder.mkdir()
        self.assertEqual(run("init", str(folder)).returncode, 0)
        (folder / "0001-a.md").write_text("Region West includes CA and OR.", encoding="utf-8")
        write_delta(folder, [{"op": "topic", "topic": "regions", "description": "Region groups"},
                             {"op": "add", "topic": "regions", "key": "west",
                              "value": "West is CA and OR.", "source": ["0001-a.md"]}])
        ok, errors, _ = amc.promote(folder, "Tester")
        self.assertTrue(ok, errors)
        self.assertIn("[F0001]", (folder / "checkpoint.md").read_text(encoding="utf-8"))

    def test_migrate_from_v1_0(self):
        folder = self.tmp / "old"
        folder.mkdir()
        (folder / "checkpoint.json").write_text(json.dumps({
            "version": 3, "covers_through": 11, "token_budget": 6000,
            "approved_by": "Bruce", "approved_on": "2026-12-01",
            "facts": [
                {"id": "F1", "text": "Judge is Qwen.", "status": "active", "source": ["0003-m.md"]},
                {"id": "F2", "text": "Judge is DeepSeek.", "status": "superseded",
                 "source": ["0001-p.md"], "superseded_by": "F1", "reason": "Not offered."}]}),
            encoding="utf-8")
        r = run("migrate", str(folder))
        self.assertEqual(r.returncode, 0, r.stdout)
        led = amc.Ledger.load(folder)
        self.assertEqual(led.integrity_errors(), [])
        self.assertEqual(led.manifest["next_id"], 3)
        self.assertEqual(led.manifest["covers_through"], 11)
        self.assertTrue((folder / "_archive" / "v1.0" / "checkpoint.json").exists())


    # --- redact ---

    def promote_then_note(self, text="Erasure request from the data owner, ticket 42."):
        ok, errors, _ = amc.promote(self.out, "Tester")
        self.assertTrue(ok, errors)
        (self.out / "0006-erasure.md").write_text(text, encoding="utf-8")

    def test_redact_removes_value_everywhere_but_keeps_the_fact(self):
        self.promote_then_note()
        write_delta(self.out, [{"op": "redact", "id": "F0002", "source": ["0006-erasure.md"],
                                "reason": "Erasure request, ticket 42."}])
        ok, errors, report = amc.verify(self.out)
        self.assertTrue(ok, errors)
        self.assertIn("Risk: **review**", report)
        self.assertIn("## Redacted (1)", report)
        self.assertNotIn("DeepSeek", report)
        ok, errors, msg = amc.promote(self.out, "Tester")
        self.assertTrue(ok, errors)
        self.assertIn("Redacted text removed", msg)
        led = amc.Ledger.load(self.out)
        self.assertEqual(led.integrity_errors(), [])
        f = next(f for f in led.all_facts() if f["id"] == "F0002")
        self.assertEqual((f["value"], f["status"], f["redacted"]), ("[redacted]", "superseded", True))
        self.assertEqual(len(led.all_facts()), 5)  # the fact is still there
        for path in self.out.rglob("*"):
            if path.is_file():
                self.assertNotIn("DeepSeek", path.read_text(encoding="utf-8"), path)

    def test_redact_active_fact_drops_it_and_scrubs_extra_text(self):
        self.promote_then_note()
        fid = amc.Ledger.load(self.out).active("budget", "monthly_compute_cap")["id"]
        write_delta(self.out, [{"op": "redact", "id": fid, "source": ["0006-erasure.md"],
                                "reason": "Not ours to keep.", "also": ["100 USD"]}])
        ok, errors, _ = amc.promote(self.out, "Tester")
        self.assertTrue(ok, errors)
        f = next(f for f in amc.Ledger.load(self.out).all_facts() if f["id"] == fid)
        self.assertEqual(f["status"], "dropped")
        self.assertNotIn("monthly_compute_cap**: 100", (self.out / "checkpoint.md").read_text(encoding="utf-8"))
        for path in (self.out / "_archive").rglob("*"):
            if path.is_file():
                self.assertNotIn("100 USD", path.read_text(encoding="utf-8"), path)

    def test_redact_checks(self):
        self.promote_then_note()
        write_delta(self.out, [{"op": "redact", "id": "F0999", "source": ["0006-erasure.md"],
                                "reason": "x"}])
        self.expect_error("existing fact")
        write_delta(self.out, [{"op": "redact", "id": "F0002", "source": ["0006-erasure.md"]}])
        self.expect_error("redact needs a reason")
        write_delta(self.out, [{"op": "redact", "id": "F0002", "source": ["0006-erasure.md"],
                                "reason": "x", "also": ["a"]}])
        self.expect_error("at least 3 characters")

    # --- history view ---

    def test_history_shows_old_values_and_dates(self):
        self.assertTrue(amc.promote(self.out, "Tester")[0])
        note = self.out / "_archive" / "v2" / "0003-models.md"
        lines = note.read_text(encoding="utf-8").splitlines()
        note.write_text(lines[0] + " 2026-07-31\n" + "\n".join(lines[1:]) + "\n", encoding="utf-8")
        text = amc.view(self.out, ["evaluation"], history=True)
        self.assertIn("**judge_model** [F0002]: DeepSeek | Valid from note 0001 until note 0003 (2026-07-31), "
                      "replaced by F0004.", text)
        self.assertIn("**judge_model** [F0004]: Qwen 3.5 | Valid from note 0003 (2026-07-31) until now.", text)
        self.assertNotIn("## budget", text)
        r = run("view", str(self.out), "--history")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("## budget", r.stdout)
        self.assertEqual(run("view", str(self.out), "--history", "--all").returncode, 2)


if __name__ == "__main__":
    unittest.main()
