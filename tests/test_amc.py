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


def run(*args):
    return subprocess.run([sys.executable, str(ROOT / "amc.py"), *args],
                          capture_output=True, text=True, encoding="utf-8")


class AmcTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.out = self.tmp / "output"
        shutil.copytree(SAMPLE, self.out)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def draft(self):
        p = self.out / "_checkpoint_draft" / "checkpoint.json"
        return p, json.loads(p.read_text(encoding="utf-8"))

    def test_status(self):
        r = run("status", str(self.out), "--max-files", "2")
        self.assertEqual(r.returncode, 0)
        self.assertIn("New files: 2", r.stdout)
        self.assertIn("DUE", r.stdout)

    def test_verify_passes_with_review_risk(self):
        r = run("verify", str(self.out))
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("Risk: **review**", r.stdout)

    def test_missing_fact_fails(self):
        p, d = self.draft()
        d["facts"] = [f for f in d["facts"] if f["id"] != "F003"]
        p.write_text(json.dumps(d), encoding="utf-8")
        r = run("verify", str(self.out))
        self.assertEqual(r.returncode, 1)
        self.assertIn("F003 was in the last checkpoint", r.stdout)

    def test_unused_file_fails(self):
        p, d = self.draft()
        d["facts"] = [f for f in d["facts"] if f["id"] != "F005"]
        p.write_text(json.dumps(d), encoding="utf-8")
        r = run("verify", str(self.out))
        self.assertEqual(r.returncode, 1)
        self.assertIn("0004-budget.md is not the source of any fact", r.stdout)

    def test_superseded_needs_reason(self):
        p, d = self.draft()
        d["facts"][1]["reason"] = ""
        p.write_text(json.dumps(d), encoding="utf-8")
        r = run("verify", str(self.out))
        self.assertEqual(r.returncode, 1)
        self.assertIn("superseded without a reason", r.stdout)

    def test_promote_moves_and_keeps_files(self):
        r = run("promote", str(self.out), "--by", "Tester")
        self.assertEqual(r.returncode, 0, r.stdout)
        live = json.loads((self.out / "checkpoint.json").read_text(encoding="utf-8"))
        self.assertEqual(live["version"], 2)
        self.assertEqual(live["approved_by"], "Tester")
        arch = self.out / "_archive" / "v2"
        for name in ("0003-models.md", "0004-budget.md", "previous-checkpoint.json",
                     "previous-checkpoint.md", "changes.md"):
            self.assertTrue((arch / name).exists(), name)
        self.assertFalse((self.out / "_checkpoint_draft").exists())
        r = run("status", str(self.out))
        self.assertIn("New files: 0", r.stdout)

    def test_promote_needs_name(self):
        r = run("promote", str(self.out), "--by", " ")
        self.assertEqual(r.returncode, 1)


if __name__ == "__main__":
    unittest.main()
