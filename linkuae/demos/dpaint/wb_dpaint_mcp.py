"""MCP server for Workbench 1.x and Deluxe Paint IV in one session (e.g. a demo that starts on the
desktop, opens tools: and DPaint from their icons and draws): LinkUAE's core and amigaos profiles plus
wb and dpaint.

Run over stdio by the MCP client (see .mcp.json). Needs linkuae/mcp on the import path.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "mcp"))               # linkuae_mcp
sys.path.insert(0, os.path.join(HERE, "..", "wb"))                      # wb
sys.path.insert(0, HERE)                                                # dpaint

from linkuae_mcp import create_server                                  # noqa: E402
import dpaint                                                           # noqa: E402
import wb                                                               # noqa: E402

if __name__ == "__main__":
    create_server("linkuae-wb-dpaint", [wb, dpaint]).run()              # stdio; core and amigaos come along
