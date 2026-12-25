"""Black-box MCP stdio tests using an empty temporary data directory."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENTRY = ROOT / "tools" / "digitalbuilder_mcp.py"
TOOLS = {
    "dbgr_review_month",
    "dbgr_list_invoices",
    "dbgr_invoice_detail",
    "dbgr_read_invoice_page",
}


def request(number, method, params=None):
    message = {"jsonrpc": "2.0", "id": number, "method": method}
    if params is not None:
        message["params"] = params
    return message


class McpProtocolTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix="dbgr-mcp-test-")
        self.addCleanup(self.directory.cleanup)
        self.data = Path(self.directory.name).resolve()

    def exchange(self, messages):
        lines = [m if isinstance(m, str) else json.dumps(m) for m in messages]
        result = subprocess.run(
            [sys.executable, "-I", "-B", "-X", "utf8", str(ENTRY),
             "--data-dir", str(self.data)],
            input="\n".join(lines) + "\n",
            text=True, encoding="utf-8", capture_output=True, timeout=20,
            cwd=ROOT,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        responses = [json.loads(line) for line in result.stdout.splitlines() if line.strip()]
        for response in responses:
            self.assertEqual(response.get("jsonrpc"), "2.0")
        return responses

    def initialize(self, version="2025-11-25"):
        return request(1, "initialize", {
            "protocolVersion": version,
            "capabilities": {},
            "clientInfo": {"name": "dbgr-test", "version": "1"},
        })

    def test_handshake_and_tool_metadata(self):
        for version in ("2025-11-25", "2025-06-18"):
            with self.subTest(version=version):
                responses = self.exchange([
                    self.initialize(version),
                    {"jsonrpc": "2.0", "method": "notifications/initialized"},
                    request(2, "tools/list"),
                    request(3, "ping"),
                ])
                self.assertEqual([r.get("id") for r in responses], [1, 2, 3])
                self.assertEqual(responses[0]["result"]["protocolVersion"], version)
                tools = responses[1]["result"]["tools"]
                self.assertEqual({t["name"] for t in tools}, TOOLS)
                for tool in tools:
                    self.assertTrue(tool["annotations"]["readOnlyHint"])
                    self.assertFalse(tool["inputSchema"]["additionalProperties"])
                self.assertIn("result", responses[2])
                self.assertEqual(list(self.data.iterdir()), [])

    def test_invalid_json_does_not_stop_server(self):
        responses = self.exchange(["{broken", request(7, "ping")])
        self.assertEqual(len(responses), 2)
        self.assertIn("error", responses[0])
        self.assertEqual(responses[1]["id"], 7)
        self.assertIn("result", responses[1])

    def test_reject_unsafe_or_invalid_calls(self):
        calls = [
            ("dbgr_write_invoice", {}),
            ("dbgr_review_month", {"month": "2025-13"}),
            ("dbgr_review_month", {"month": "2025-01", "sql": "DELETE FROM invoices"}),
            ("dbgr_review_month", {"month": "2025-01", "path": "../outside.db"}),
        ]
        responses = self.exchange([
            self.initialize(),
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            *[request(i + 2, "tools/call", {"name": name, "arguments": args})
              for i, (name, args) in enumerate(calls)],
        ])
        self.assertEqual(len(responses), len(calls) + 1)
        for response in responses[1:]:
            self.assertTrue("error" in response or response.get("result", {}).get("isError"),
                            response)
        self.assertEqual(list(self.data.iterdir()), [])

    def test_missing_database_is_reported_without_creating_or_leaking_path(self):
        responses = self.exchange([
            self.initialize(),
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            request(2, "tools/call", {
                "name": "dbgr_review_month", "arguments": {"month": "2025-01"},
            }),
        ])
        self.assertEqual(len(responses), 2)
        result = responses[1]["result"]
        self.assertTrue(result.get("isError"))
        self.assertNotIn(str(self.data).casefold(), json.dumps(result, ensure_ascii=False).casefold())
        self.assertEqual(list(self.data.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
