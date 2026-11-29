"""The generic LinkUAE MCP server: python -m linkuae_mcp [--profiles core,amigaos]

Runs over stdio (started by the MCP client, e.g. Claude Code). stdout carries the protocol: anything
else must go to stderr.
"""
import argparse

from . import amigaos, core, create_server

BUILT_IN = {"core": core, "amigaos": amigaos}


def main():
    parser = argparse.ArgumentParser(prog="linkuae_mcp", description=__doc__.splitlines()[0])
    parser.add_argument("--profiles", default=",".join(BUILT_IN),
                        help=f"comma-separated built-in profiles (default: all: {', '.join(BUILT_IN)})")
    args = parser.parse_args()
    names = [n.strip() for n in args.profiles.split(",") if n.strip()]
    unknown = [n for n in names if n not in BUILT_IN]
    if unknown:
        parser.error(f"unknown profile(s) {', '.join(unknown)}: choose from {', '.join(BUILT_IN)}")
    create_server("linkuae", [BUILT_IN[n] for n in names]).run()     # stdio transport


if __name__ == "__main__":
    main()
