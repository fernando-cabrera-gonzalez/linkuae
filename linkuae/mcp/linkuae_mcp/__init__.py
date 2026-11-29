"""LinkUAE MCP: lets an AI model inspect and drive WinUAE, built from profiles.

A profile is a module with:
  REQUIRES   the profile modules it builds on (core is the root of all of them)
  register(mcp)  adds its tools to an MCPServer
plus its Python API: the functions that do the work, which other profiles import and call directly.
Tools hold no logic of their own: they call that API and shape the result for the model.

Built-in profiles: core (link, CPU, memory) and amigaos (Exec, Intuition). An MCP server for a domain
(Workbench, a game...) lives next to its demo, imports the profiles it needs and adds its own:

    from linkuae_mcp import amigaos, create_server
    import wb                                               # its own profile, REQUIRES = (amigaos,)
    create_server("wb", [wb]).run()                         # core and amigaos come along

One emulator takes one client at a time: run a single LinkUAE MCP server, with every profile it needs.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "python"))  # linkuae


def register_profiles(mcp, profiles, _done=None):
    """Registers each profile once, after the profiles it REQUIRES."""
    done = set() if _done is None else _done
    for profile in profiles:
        if profile in done:
            continue
        register_profiles(mcp, profile.REQUIRES, done)
        profile.register(mcp)
        done.add(profile)


def create_server(name, profiles):
    """An MCPServer named `name` with the given profiles and everything they require."""
    from mcp.server.mcpserver import MCPServer                          # MCP SDK 2.x (pip install mcp)
    mcp = MCPServer(name)
    register_profiles(mcp, profiles)
    return mcp
