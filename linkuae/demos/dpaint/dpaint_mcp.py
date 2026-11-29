"""MCP server for drawing in Deluxe Paint IV in WinUAE: LinkUAE's core and amigaos profiles plus dpaint.

Run over stdio by the MCP client (see .mcp.json). Needs linkuae/mcp on the import path.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "mcp"))               # linkuae_mcp
sys.path.insert(0, HERE)                                                # dpaint

from linkuae_mcp import create_server                                  # noqa: E402
import dpaint                                                           # noqa: E402

if __name__ == "__main__":
    create_server("linkuae-dpaint", [dpaint]).run()                     # stdio; core and amigaos come along
