"""Optional local MCP facade. The model cannot choose hosts, commands or arbitrary paths."""
import re
from typing import Any

from mcp.server.fastmcp import FastMCP

from .core import check_usb, scan
from .demo import demo
from .reports import load_scan, save
from .health import health


def serve(args):
    server = FastMCP("boardagent")

    @server.tool()
    def board_health(baseline: str = "") -> dict[str, Any]:
        """Read board status. Compare with a health run ID or latest. No benchmark writes."""
        item = health(args.board, args.out, args.ssh, args.ssh_port, reference=baseline)
        save(item, args.out)
        return {k: v for k, v in item.items() if k != "inventory"}

    @server.tool()
    def board_inventory() -> dict[str, Any]:
        """Read inventory for the preconfigured Linux board. Enumeration does not verify function."""
        item = scan(args.board, args.ssh, args.ssh_port)
        save(item, args.out)
        return item

    @server.tool()
    def usb_compare(port: str, scan_ids: list[str]) -> dict[str, Any]:
        """Compare two real scan IDs, or three in connected, disconnected, reconnected order."""
        if len(scan_ids) not in (2, 3) or not all(re.fullmatch("[a-f0-9]{32}", s) for s in scan_ids):
            raise ValueError("invalid scan IDs")
        records = [load_scan(args.out / s) for s in scan_ids]
        for name, item in zip(scan_ids, records):
            if item["run_id"] != name or item["board"] != args.board or item["source"] == "demo":
                raise ValueError("expected real observations from this board")
        result = check_usb(records, port)
        save(result, args.out)
        return result

    @server.tool()
    def demo_usb_cycle() -> dict[str, Any]:
        """Run a synthetic USB unplug/replug scenario. Never report as hardware evidence."""
        result = demo(args.out)
        save(result, args.out)
        return result

    server.run(transport="stdio")
