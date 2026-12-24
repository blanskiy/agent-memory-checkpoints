import json
"""Tests for amc_mcp.py. Skipped when the MCP SDK is not installed.

Run: pip install -r requirements-mcp.txt && python -m unittest discover tests
"""
import base64
import importlib.util
import logging
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = ROOT / "examples" / "sample" / "output"
sys.path.insert(0, str(ROOT))

HAS_MCP = importlib.util.find_spec("mcp") is not None and sys.version_info >= (3, 10)

if HAS_MCP:
    import amc_mcp  # noqa: E402
    from starlette.testclient import TestClient  # noqa: E402

logging.disable(logging.INFO)  # keep test output short

AGENT, REVIEWER = "agent-secret", "reviewer-secret"
MCP_HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json",
               "MCP-Protocol-Version": "2025-06-18"}


def basic(user, password):
    return {"Authorization": "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()}


@unittest.skipUnless(HAS_MCP, "MCP SDK not installed")
class McpTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        shutil.copytree(SAMPLE, self.tmp / "demo")
        self.store = amc_mcp.Store(self.tmp)
        self.app = amc_mcp.build_app(self.store, AGENT, REVIEWER, host="testserver",
                                     allowed_hosts=["testserver"])

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def rpc(self, client, method, params=None, token=AGENT, sender=None):
        headers = dict(MCP_HEADERS, Authorization=f"Bearer {token}", **({"X-AMC-Sender": sender} if sender else {}))
        body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
        return client.post("/mcp", headers=headers, json=body)

    def call(self, client, name, sender=None, **args):
        r = self.rpc(client, "tools/call", {"name": name, "arguments": args}, sender=sender)
        self.assertEqual(r.status_code, 200, r.text)
        result = r.json()["result"]
        return result.get("isError", False), result["content"][0]["text"]

    # --- paths ---

    def test_folder_must_stay_inside_root(self):
        for bad in ("../x", "/etc", "demo/../../x", "..\\x"):
            with self.assertRaises(ValueError):
                self.store.folder(bad)
        self.assertEqual(self.store.folders(), ["demo"])

    # --- agent side over MCP ---

    def test_mcp_needs_agent_token(self):
        with TestClient(self.app) as c:
            self.assertEqual(self.rpc(c, "tools/list", token="wrong").status_code, 401)
            self.assertEqual(self.rpc(c, "tools/list", token=REVIEWER).status_code, 401)
            r = c.post("/mcp", headers=dict(MCP_HEADERS, **{"X-API-Key": AGENT}),
                       json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
            self.assertEqual(r.status_code, 200, r.text)

    def test_no_promote_tool(self):
        with TestClient(self.app) as c:
            names = {t["name"] for t in self.rpc(c, "tools/list").json()["result"]["tools"]}
        self.assertEqual(names, {"list_folders", "status", "view", "add_note", "write", "write_delta",
                                 "verify", "init"})
        self.assertFalse(names & {"promote", "approve", "reject"})

    def test_write_applies_low_risk_and_cannot_approve(self):
        with TestClient(self.app) as c:
            self.call(c, "init", folder="fresh")
            amc_mcp.amc.set_mode(self.tmp / "fresh", "approval")
            self.call(c, "add_note", folder="fresh", short_name="cap",
                      text="# Cap 2026-01-05\nDecision: the compute cap is 150 USD.")
            ops = [{"op": "topic", "topic": "budget", "description": "Spend limits"},
                   {"op": "add", "topic": "budget", "key": "compute_cap", "value": "The compute cap is 150 USD.",
                    "source": ["0001-cap.md"], "quote": "the compute cap is 150 USD"}]
            err, text = self.call(c, "write", folder="fresh", ops=ops)
            self.assertFalse(err)
            self.assertIn("APPLIED", text)
            self.call(c, "add_note", folder="fresh", short_name="cap",
                      text="# Cap 2026-06-05\nDecision: the compute cap is now 900 USD.")
            ops = [{"op": "update", "topic": "budget", "key": "compute_cap", "value": "The compute cap is 900 USD.",
                    "source": ["0002-cap.md"], "quote": "the compute cap is now 900 USD", "reason": "new decision"}]
            err, text = self.call(c, "write", folder="fresh", ops=ops)
            self.assertIn("HELD for a person", text)
            err, text = self.call(c, "view", folder="fresh")
            self.assertIn("150 USD", text)
            ops[0]["value"] = "The compute cap is 9000 USD."
            self.call(c, "add_note", folder="fresh", short_name="x", text="# x 2026-06-06\nNothing.")
            err, text = self.call(c, "write", folder="fresh", ops=[
                {"op": "skip", "source": ["0003-x.md"], "reason": "nothing"}])
            self.assertIn("APPLIED", text)

    def test_agent_flow_note_delta_verify(self):
        with TestClient(self.app) as c:
            err, text = self.call(c, "view", folder="demo", topics=["evaluation"])
            self.assertFalse(err)
            self.assertIn("DeepSeek", text)
            err, text = self.call(c, "add_note", folder="demo", short_name="cap",
                                  text="# Cap\nRaise the compute cap to 150 USD.")
            self.assertEqual(text, "Wrote 0006-cap.md.")
            err, text = self.call(c, "verify", folder="demo")
            self.assertIn("0006-cap.md is not the source of any op", text)
            ops = amc_mcp.amc.read_jsonl(self.tmp / "demo" / "_checkpoint_draft" / "delta.jsonl")
            ops.append({"op": "skip", "source": ["0006-cap.md"], "reason": "test"})
            err, text = self.call(c, "write_delta", folder="demo", ops=ops)
            self.assertFalse(err)
            self.assertIn("PASS. A person must now review and promote.", text)
            self.assertFalse((self.tmp / "demo" / "_archive" / "v2").exists())

    def test_bad_input_is_a_tool_error(self):
        with TestClient(self.app) as c:
            err, text = self.call(c, "view", folder="../outside")
            self.assertTrue(err)
            err, text = self.call(c, "add_note", folder="demo", short_name="Bad Name", text="x")
            self.assertTrue(err)
            self.assertIn("short_name", text)

    def test_init_and_history(self):
        with TestClient(self.app) as c:
            err, text = self.call(c, "init", folder="team/agent1")
            self.assertFalse(err, text)
            err, text = self.call(c, "list_folders")
            self.assertIn("team/agent1", text)
            err, text = self.call(c, "view", folder="demo", history=True)
            self.assertIn("# Memory history", text)
            err, text = self.call(c, "view", folder="demo", as_of="2026-08-01")
            self.assertFalse(err, text)
            self.assertIn("# Memory as of 2026-08-01", text)
            err, text = self.call(c, "view", folder="demo", keys=["judge_model"])
            self.assertFalse(err, text)
            self.assertIn("judge_model", text)
            self.assertNotIn("design", text)
            err, text = self.call(c, "view", folder="demo", as_of="soon")
            self.assertTrue(err)

    # --- review side ---

    def test_review_needs_reviewer_token(self):
        with TestClient(self.app) as c:
            self.assertEqual(c.get("/review?folder=demo").status_code, 401)
            r = c.get("/review?folder=demo", headers={"Authorization": f"Bearer {AGENT}"})
            self.assertEqual(r.status_code, 401)
            r = c.get("/review?folder=demo", headers=basic("Ann", REVIEWER))
            self.assertEqual(r.status_code, 200)
            self.assertIn("Verify passed", r.text)
            self.assertIn("Approve and promote", r.text)

    def test_reviewer_promotes_exact_draft(self):
        digest = amc_mcp.draft_hash(self.tmp / "demo")
        with TestClient(self.app) as c:
            r = c.post("/review/promote", headers=basic("Ann", REVIEWER),
                       data={"folder": "demo", "draft_hash": digest, "by": "Ann"})
            self.assertEqual(r.status_code, 200, r.text)
            self.assertIn("Checkpoint v2 is live", r.text)
        manifest = amc_mcp.amc.Ledger.load(self.tmp / "demo").manifest
        self.assertEqual(manifest["approved_by"], "Ann")

    def test_changed_draft_is_refused(self):
        with TestClient(self.app) as c:
            r = c.post("/review/promote", headers={"Authorization": f"Bearer {REVIEWER}"},
                       json={"folder": "demo", "draft_hash": "0" * 64, "by": "Ann"})
            self.assertEqual(r.status_code, 409)
            self.assertFalse(r.json()["ok"])
        self.assertFalse((self.tmp / "demo" / "_archive" / "v2").exists())

    def test_cross_site_post_is_refused(self):
        digest = amc_mcp.draft_hash(self.tmp / "demo")
        with TestClient(self.app) as c:
            r = c.post("/review/promote", headers=dict(basic("Ann", REVIEWER), Origin="https://evil.example"),
                       data={"folder": "demo", "draft_hash": digest, "by": "Ann"})
            self.assertEqual(r.status_code, 403)

    def test_tokens_must_differ(self):
        with self.assertRaises(ValueError):
            amc_mcp.build_app(self.store, "same", "same")

    def test_reviewer_approves_a_held_change_on_the_page(self):
        with TestClient(self.app) as c:
            self.call(c, "init", folder="fresh")
            amc_mcp.amc.set_mode(self.tmp / "fresh", "approval")
            self.call(c, "add_note", folder="fresh", short_name="cap",
                      text="# Cap 2026-01-05\nDecision: the compute cap is 150 USD.")
            self.call(c, "write", folder="fresh", ops=[
                {"op": "topic", "topic": "budget", "description": "Spend limits"},
                {"op": "add", "topic": "budget", "key": "compute_cap", "value": "The compute cap is 150 USD.",
                 "source": ["0001-cap.md"], "quote": "the compute cap is 150 USD"}])
            self.call(c, "add_note", folder="fresh", short_name="cap",
                      text="# Cap 2026-06-05\nDecision: the compute cap is now 900 USD.")
            err, text = self.call(c, "write", folder="fresh", ops=[
                {"op": "update", "topic": "budget", "key": "compute_cap", "value": "The compute cap is 900 USD.",
                 "source": ["0002-cap.md"], "quote": "the compute cap is now 900 USD", "reason": "new decision"}])
            self.assertIn("HELD", text)
            r = c.get("/review?folder=fresh", headers=basic("Ann", REVIEWER))
            self.assertIn("Held: 0002-cap", r.text)
            self.assertIn("Approvals: 0 of 1", r.text)
            digest = r.text.split("name='held_hash' value='")[1].split("'")[0]
            body = {"folder": "fresh", "note": "0002-cap", "by": "Ann", "action": "approve"}
            r = c.post("/review/held", headers=basic("Ann", REVIEWER), json=dict(body, held_hash="0" * 64))
            self.assertEqual(r.status_code, 409)
            r = c.post("/review/held", headers={"Authorization": f"Bearer {AGENT}"}, json=dict(body, held_hash=digest))
            self.assertEqual(r.status_code, 401)
            r = c.post("/review/held", headers=basic("Ann", REVIEWER), json=dict(body, held_hash=digest))
            self.assertEqual(r.json()["status"], "applied", r.text)
            err, text = self.call(c, "view", folder="fresh")
            self.assertIn("900 USD", text)

    def test_the_sender_comes_from_the_header_of_the_note_not_from_the_model(self):
        with TestClient(self.app) as c:
            self.call(c, "init", folder="team")
            path = self.tmp / "team"
            amc_mcp.amc.add_topic(path, "storage", "How long data is kept")
            amc_mcp.amc.set_decides(path, "data-owner", "storage")

            def say(sender, day, value, **extra):
                err, text = self.call(c, "add_note", sender=sender, folder="team", short_name="chat",
                                      text=f"# Chat {day}\n{value}")
                self.assertFalse(err, text)
                op = {"op": "add", "topic": "storage", "key": "logs", "value": value, "quote": value,
                      "source": [text.split()[1].rstrip(".")], **extra}
                return op

            op = say("data-owner", "2026-01-05", "Keep logs 36 months.")
            self.assertIn("APPLIED", self.call(c, "write", folder="team", ops=[op])[1])
            # the model claims to speak for the data owner, in the line and in the writer name, and the write
            # call comes with that header. The note was sent by the contributor, and that is what counts.
            op = say("contributor", "2026-02-05", "Keep logs 6 months.", said_by="data-owner")
            err, text = self.call(c, "write", sender="data-owner", folder="team", ops=[op], writer="data-owner")
            self.assertIn("kept as unconfirmed, contributor does not decide about storage", text)
            err, text = self.call(c, "view", folder="team")
            self.assertRegex(text, r"\*\*logs\*\*: Keep logs 36 months\.")
            self.assertRegex(text, r"Keep logs 6 months\. \[F\d+\] said by contributor, not in force")
            r = self.rpc(c, "tools/list")
            self.assertNotIn("sender", str([t["inputSchema"] for t in r.json()["result"]["tools"]]))

    def test_no_reviewer_token_means_no_review_page(self):
        app = amc_mcp.build_app(self.store, AGENT, "", host="testserver", allowed_hosts=["testserver"])
        with TestClient(app) as c:
            self.assertEqual(c.get("/review?folder=demo").status_code, 404)
            self.assertEqual(c.get("/health").text, "ok")


if __name__ == "__main__":
    unittest.main()
