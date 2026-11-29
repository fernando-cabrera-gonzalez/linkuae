"""MCP server for driving Workbench 1.x in WinUAE: LinkUAE's core and amigaos profiles plus wb.

Run over stdio by the MCP client (see .mcp.json). Needs linkuae/mcp on the import path.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "mcp"))               # linkuae_mcp
sys.path.insert(0, HERE)                                                # wb

from linkuae_mcp import create_server                                  # noqa: E402
import wb                                                               # noqa: E402

if __name__ == "__main__":
    create_server("linkuae-wb", [wb]).run()                             # stdio; core and amigaos come along
