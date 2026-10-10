"""Stack Chan(XiaoZhi) MCP 요청에 Marvis가 올바르게 답하는지 확인합니다."""

import os
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

_TMP_DIR = tempfile.TemporaryDirectory()
os.environ["MARVIS_DB_FILE"] = str(Path(_TMP_DIR.name) / "stackchan.db")
os.environ["MARVIS_SECRETARY_DIR"] = str(Path(_TMP_DIR.name) / "no-secretary")

from marvis.stackchan import handle_rpc  # noqa: E402
from marvis.time_utils import freeze_clock  # noqa: E402


class HandleRpcTest(unittest.TestCase):
    def tearDown(self):
        freeze_clock(None)

    def test_initialize_echoes_protocol_and_offers_tools(self):
        response = handle_rpc({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                               "params": {"protocolVersion": "2024-11-05"}})
        self.assertEqual(response["id"], 1)
        self.assertEqual(response["result"]["protocolVersion"], "2024-11-05")
        self.assertIn("tools", response["result"]["capabilities"])

    def test_notification_gets_no_reply(self):
        self.assertIsNone(handle_rpc({"jsonrpc": "2.0", "method": "notifications/initialized"}))

    def test_tools_list_has_hello_only(self):
        response = handle_rpc({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        names = [tool["name"] for tool in response["result"]["tools"]]
        self.assertEqual(names, ["marvis_hello"])

    def test_hello_returns_live_kst_time(self):
        freeze_clock(datetime(2026, 10, 3, 10, 5))
        response = handle_rpc({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                               "params": {"name": "marvis_hello", "arguments": {}}})
        result = response["result"]
        self.assertFalse(result["isError"])
        self.assertIn("10월 3일 토요일 10시 5분", result["content"][0]["text"])

    def test_unknown_tool_and_method_are_errors(self):
        unknown_tool = handle_rpc({"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                                   "params": {"name": "rm_rf"}})
        self.assertEqual(unknown_tool["error"]["code"], -32602)
        unknown_method = handle_rpc({"jsonrpc": "2.0", "id": 5, "method": "resources/list"})
        self.assertEqual(unknown_method["error"]["code"], -32601)


if __name__ == "__main__":
    unittest.main()
