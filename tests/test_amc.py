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

    def test_only_skips_is_low_risk(self):
        notes = ["0003-models.md", "0004-budget.md", "0005-standup.md"]
        write_delta(self.out, [{"op": "skip", "source": notes, "reason": "test"}])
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
                     "changes.md", "previous-manifest.json"):
            self.assertTrue((arch / name).exists(), name)
        # compact archive (1.2): no full copies of topic files or checkpoint.md
        for name in ("previous-evaluation.jsonl", "previous-checkpoint.md"):
            self.assertFalse((arch / name).exists(), name)
        self.assertFalse((self.out / "_checkpoint_draft").exists())
        md = (self.out / "checkpoint.md").read_text(encoding="utf-8")
        self.assertIn("**judge_model**: Qwen 3.5 [F0004]", md)
        self.assertNotIn("DeepSeek", md)
        # the version line is last, so the top of the view is the same at every checkpoint
        self.assertTrue(md.startswith("# Memory checkpoint\n\nGenerated by amc.py from ledger/. Do not edit.\n"))
        self.assertTrue(md.rstrip().splitlines()[-1].startswith("Checkpoint v2. Covers notes through 0005."))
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

    def date_notes(self):
        """Put dates in the first lines of the sample notes (archived v1 notes and new ones)."""
        for rel, date in (("_archive/v1/0001-plan.md", "2026-07-01"),
                          ("_archive/v1/0002-data.md", "2026-07-02"),
                          ("0003-models.md", "2026-07-31"), ("0004-budget.md", "2026-08-05")):
            path = self.out / rel
            lines = path.read_text(encoding="utf-8").splitlines()
            path.write_text(lines[0] + " " + date + "\n" + "\n".join(lines[1:]) + "\n", encoding="utf-8")

    def test_history_shows_old_values_and_dates(self):
        self.date_notes()
        self.assertTrue(amc.promote(self.out, "Tester")[0])
        text = amc.view(self.out, ["evaluation"], history=True)
        self.assertIn("**judge_model** [F0002]: DeepSeek | Valid from note 0001 (2026-07-01) until note "
                      "0003 (2026-07-31), replaced by F0004.", text)
        self.assertIn("**judge_model** [F0004]: Qwen 3.5 | Valid from note 0003 (2026-07-31) until now.", text)
        self.assertNotIn("## budget", text)
        r = run("view", str(self.out), "--history")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("## budget", r.stdout)
        self.assertEqual(run("view", str(self.out), "--history", "--all").returncode, 2)

    def test_history_falls_back_to_archived_note_dates(self):
        self.assertTrue(amc.promote(self.out, "Tester")[0])
        for f in amc.Ledger.load(self.out).all_facts():  # a 1.1 ledger has no saved dates
            self.assertNotIn("valid_from", f) if f["version"] == 1 else None
        note = self.out / "_archive" / "v2" / "0003-models.md"
        lines = note.read_text(encoding="utf-8").splitlines()
        note.write_text(lines[0] + " 2026-07-31\n" + "\n".join(lines[1:]) + "\n", encoding="utf-8")
        ledger = amc.Ledger.load(self.out)
        for f in ledger.all_facts():
            f.pop("valid_from", None)
            f.pop("valid_to", None)
        text = amc.render_history(ledger, self.out, topics={"evaluation"})
        self.assertIn("until note 0003 (2026-07-31), replaced by F0004.", text)

    # --- 1.2: note numbers ---

    def test_note_10000_is_counted(self):
        (self.out / "10000-big.md").write_text("Big note\n", encoding="utf-8")
        (self.out / "12-odd.md").write_text("Odd\n", encoding="utf-8")
        text = amc.status(self.out)
        self.assertIn("New notes: 4", text)
        self.assertIn("look like notes but are not counted", text)
        self.assertIn("12-odd.md", text)
        self.expect_error("10000-big.md is not the source of any op")
        write_delta(self.out, load_delta(self.out) + [
            {"op": "skip", "source": ["10000-big.md"], "reason": "test"}])
        ok, errors, _ = amc.promote(self.out, "Tester")
        self.assertTrue(ok, errors)
        self.assertEqual(amc.Ledger.load(self.out).manifest["covers_through"], 10000)
        self.assertTrue((self.out / "_archive" / "v2" / "10000-big.md").exists())

    # --- 1.2: dates, as-of view, key lookup ---

    def test_promote_saves_dates_in_facts(self):
        self.date_notes()
        self.assertTrue(amc.promote(self.out, "Tester")[0])
        by_id = {f["id"]: f for f in amc.Ledger.load(self.out).all_facts()}
        self.assertEqual(by_id["F0004"]["valid_from"], "2026-07-31")
        self.assertEqual(by_id["F0002"]["valid_to"], "2026-07-31")
        self.assertEqual(by_id["F0002"]["closed_in"], 2)
        today = amc.datetime.date.today().isoformat()
        self.assertEqual((by_id["F0004"]["recorded_on"], by_id["F0002"]["closed_on"]), (today, today))
        self.assertIn("from 2026-07-31", (self.out / "_archive" / "v2" / "changes.md").read_text(encoding="utf-8"))
        self.assertEqual(amc.Ledger.load(self.out).integrity_errors(), [])

    def test_as_of_view(self):
        self.date_notes()
        self.assertTrue(amc.promote(self.out, "Tester")[0])
        july = amc.view(self.out, as_of="2026-07-15")
        self.assertIn("**judge_model**: DeepSeek [F0002] (since 2026-07-01, until 2026-07-31)", july)
        self.assertNotIn("Qwen", july)
        self.assertNotIn("## budget", july)
        aug = amc.view(self.out, as_of="2026-08-10")
        self.assertIn("**judge_model**: Qwen 3.5 [F0004] (since 2026-07-31)", aug)
        self.assertNotIn("DeepSeek", aug)
        self.assertIn("## budget", aug)
        self.assertIn("- none", amc.view(self.out, as_of="2026-06-01"))
        one = amc.view(self.out, as_of="2026-08-10", keys=["judge_model"])
        self.assertIn("Qwen 3.5", one)
        self.assertNotIn("design", one)
        with self.assertRaises(ValueError):
            amc.view(self.out, as_of="2026-13-01")
        with self.assertRaises(ValueError):
            amc.view(self.out, keys=["no_such_key"])
        r = run("view", str(self.out), "--as-of", "2026-07-15", "--key", "judge_model")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("DeepSeek", r.stdout)
        self.assertEqual(run("view", str(self.out), "--as-of", "July").returncode, 1)

    def test_as_of_lists_undated_facts_apart(self):
        self.assertTrue(amc.promote(self.out, "Tester")[0])  # sample notes carry no dates
        text = amc.view(self.out, as_of="2026-08-10")
        self.assertIn("## Facts with no known date", text)
        self.assertIn("evaluation/design", text)

    def test_stamp_backfills_old_facts(self):
        self.date_notes()
        self.assertTrue(amc.promote(self.out, "Tester")[0])
        before = amc.Ledger.load(self.out).manifest["ledger_hash"]
        self.assertIn("Run stamp", amc.status(self.out))
        count, msg = amc.stamp(self.out)
        self.assertGreater(count, 0)
        ledger = amc.Ledger.load(self.out)
        by_id = {f["id"]: f for f in ledger.all_facts()}
        self.assertEqual(by_id["F0001"]["valid_from"], "2026-07-01")
        self.assertEqual(ledger.manifest["ledger_hash"], before)
        self.assertEqual(ledger.integrity_errors(), [])
        self.assertTrue((self.out / "_archive" / "stamp-v2").is_dir())
        self.assertEqual(amc.stamp(self.out)[0], 0)
        self.assertNotIn("Run stamp", amc.status(self.out))
        self.assertEqual(run("stamp", str(self.out)).returncode, 0)

    # --- 1.2: compact archive and rebuild ---

    def test_snapshot_every_0_keeps_full_copies(self):
        mpath = self.out / "ledger" / "_manifest.json"
        m = json.loads(mpath.read_text(encoding="utf-8"))
        m["snapshot_every"] = 0
        mpath.write_text(json.dumps(m), encoding="utf-8")
        self.assertTrue(amc.promote(self.out, "Tester")[0])
        arch = self.out / "_archive" / "v2"
        self.assertTrue((arch / "previous-evaluation.jsonl").exists())
        self.assertTrue((arch / "previous-checkpoint.md").exists())


class RebuildTest(unittest.TestCase):
    """A folder with many versions: every version can be rebuilt from snapshots and deltas."""

    def setUp(self):
        self.out = Path(tempfile.mkdtemp())
        amc.Ledger.empty().save(self.out)
        mpath = self.out / "ledger" / "_manifest.json"
        m = json.loads(mpath.read_text(encoding="utf-8"))
        m["snapshot_every"] = 5
        mpath.write_text(json.dumps(m), encoding="utf-8")
        self.hashes = {0: amc.Ledger.load(self.out).manifest["ledger_hash"]}
        for v in range(1, 13):
            name = f"{v:04d}-n.md"
            (self.out / name).write_text(f"Note 2026-01-{v:02d}\nvalue {v}\n", encoding="utf-8")
            ops = [{"op": "topic", "topic": "t", "description": "test"}] if v == 1 else []
            if v == 1:
                ops.append({"op": "add", "topic": "t", "key": "k", "value": "v1", "source": [name]})
            else:
                ops.append({"op": "update", "topic": "t", "key": "k", "value": f"v{v}", "source": [name],
                            "reason": "new value"})
            write_delta(self.out, ops)
            ok, errors, _ = amc.promote(self.out, f"person{v}")
            self.assertTrue(ok, errors)
            self.hashes[v] = amc.Ledger.load(self.out).manifest["ledger_hash"]

    def tearDown(self):
        shutil.rmtree(self.out)

    def test_snapshots_every_5(self):
        snaps = sorted(p.parent.parent.name for p in (self.out / "_archive").glob("v*/snapshot/_manifest.json"))
        self.assertEqual(snaps, ["v10", "v5"])

    def test_every_version_rebuilds_to_its_hash(self):
        for v, h in self.hashes.items():
            ledger = amc.rebuild(self.out, v)
            self.assertEqual(ledger.manifest["ledger_hash"], h, v)
            self.assertEqual(ledger.manifest["version"], v)
        self.assertEqual(amc.rebuild(self.out, 7).manifest["approved_by"], "person7")
        self.assertIn("**k**: v7", amc.view(self.out, version=7))
        r = run("view", str(self.out), "--version", "3")
        self.assertIn("**k**: v3", r.stdout)
        with self.assertRaises(ValueError):
            amc.rebuild(self.out, 99)

    def test_rebuild_after_redact(self):
        ledger = amc.Ledger.load(self.out)
        f8 = next(f for f in ledger.all_facts() if f["value"] == "v8")
        (self.out / "0013-erase.md").write_text("Erase v8\n", encoding="utf-8")
        write_delta(self.out, [{"op": "redact", "id": f8["id"], "source": ["0013-erase.md"],
                                "reason": "test erasure"}])
        ok, errors, _ = amc.promote(self.out, "Tester")
        self.assertTrue(ok, errors)
        old = amc.rebuild(self.out, 8)  # older hashes no longer match: the text is gone
        self.assertIn("[redacted]", amc.render(old))
        self.assertNotIn("**k**: v8", amc.render(old))

    def test_changed_archive_is_caught(self):
        delta = self.out / "_archive" / "v8" / "delta.jsonl"
        delta.write_text(delta.read_text(encoding="utf-8").replace('"v8"', '"other"'), encoding="utf-8")
        self.assertEqual(amc.rebuild(self.out, 7).manifest["ledger_hash"], self.hashes[7])
        with self.assertRaises(ValueError) as e:
            amc.rebuild(self.out, 8)
        self.assertIn("does not match", str(e.exception))


if __name__ == "__main__":
    unittest.main()
