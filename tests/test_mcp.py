import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest


@unittest.skipUnless(importlib.util.find_spec("mcp"), "optional mcp dependency")
class MCPTest(unittest.IsolatedAsyncioTestCase):
    async def test_stdio(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        with tempfile.TemporaryDirectory() as folder:
            args = ["-m", "boardagent", "--out", folder, "mcp", "--board", "test"]
            params = StdioServerParameters(command=sys.executable, args=args)
            async with stdio_client(params) as streams:
                async with ClientSession(*streams) as session:
                    await session.initialize()
                    tools = (await session.list_tools()).tools
                    self.assertEqual({t.name for t in tools}, {"demo_usb_cycle", "board_inventory", "usb_compare", "board_health"})
                    health = next(t for t in tools if t.name == "board_health")
                    self.assertEqual(set(health.inputSchema["properties"]), {"baseline"})
                    self.assertTrue((await session.call_tool("board_health", {"baseline": "../x"})).isError)
                    inventory = next(t for t in tools if t.name == "board_inventory")
                    self.assertFalse(inventory.inputSchema["properties"])
                    r = await session.call_tool("demo_usb_cycle", {})
                    self.assertFalse(r.isError)
                    self.assertEqual(r.structuredContent["verdict"], "PASS")
                    self.assertEqual(r.structuredContent["source"], "demo")
                    for ids in [r.structuredContent["inputs"], ["../x", "../y"]]:
                        bad = await session.call_tool("usb_compare", {"port": "1-2", "scan_ids": ids})
                        self.assertTrue(bad.isError)
                    self.assertEqual(len(list(Path(folder).glob("*/result.json"))), 4)
