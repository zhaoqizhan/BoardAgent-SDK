"""Two local MCP processes over stdio. Exposes simulations only, no HTTP port."""
import asyncio
from importlib.metadata import version
import json
from pathlib import Path
import sys
from typing import Any, Literal

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.server.fastmcp import FastMCP

from replay import expect, loop_check, sample_check

server = FastMCP("offline-board-study", log_level="ERROR")


@server.tool()
def replay_inventory() -> dict[str, Any]:
    """Replay public board metadata in temporary directories, without contacting a board."""
    return sample_check()


@server.tool()
def replay_uart(scenario: Literal["clean", "flip", "drop", "missing_fixture", "console_reserved"]) -> dict[str, Any]:
    """Run a fixed software simulation, with no access to physical serial devices."""
    return loop_check(scenario)


async def trial():
    local = json.loads(Path(__file__).with_name("results.json").read_text(encoding="utf-8"))
    params = StdioServerParameters(command=sys.executable, args=["-B", str(Path(__file__).resolve()), "--serve"])
    async with stdio_client(params) as streams:
        async with ClientSession(*streams) as session:
            hello = await session.initialize()
            names = sorted(t.name for t in (await session.list_tools()).tools)
            expect(names == ["replay_inventory", "replay_uart"], "tool discovery")
            board = await session.call_tool("replay_inventory", {})
            expect(not board.isError and board.structuredContent == local["inventory"], "inventory mismatch")
            comparisons = {}
            for reference in local["uart"]:
                mode = reference["scenario"]
                r = await session.call_tool("replay_uart", {"scenario": mode})
                expect(not r.isError and r.structuredContent == reference, f"result mismatch: {mode}")
                comparisons[mode] = dict(mcp_error=r.isError, verdict=r.structuredContent["verdict"],
                                         matches_local=True)
            bad = await session.call_tool("replay_uart", {"scenario": "not_a_scenario"})
            expect(bad.isError, "invalid input accepted")
            print(json.dumps(dict(scope="offline stdio, no LLM, no hardware",
                                  mcp_version=version("mcp"), protocol=hello.protocolVersion,
                                  tools=names, inventory_matches_local=True,
                                  scenario_results=comparisons, invalid_argument_rejected=bad.isError), indent=2))


if __name__ == "__main__":
    if sys.argv[1:] == ["--serve"]:
        server.run(transport="stdio")
    else:
        asyncio.run(asyncio.wait_for(trial(), 60))
