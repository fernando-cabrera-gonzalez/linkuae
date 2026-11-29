<h1 align="center">🧩 LinkUAE MCP</h1>

<p align="center">
  <img alt="Platform: Windows" src="https://img.shields.io/badge/platform-Windows-0078D6?logo=windows&logoColor=white">
  <img alt="Python 3.9+" src="https://img.shields.io/badge/python-3.9%2B-3776AB?logo=python&logoColor=white">
  <img alt="MCP server" src="https://img.shields.io/badge/MCP-server-ff8a3d">
</p>

<p align="center">
  <b>The generic <a href="../../.github/README.md">LinkUAE</a> MCP server.</b><br>
  Lets an AI model inspect and drive WinUAE: CPU, memory, keyboard, mouse<br>
  and, on AmigaOS, screens, windows, gadgets and menus. Built from profiles.
</p>

<p align="center">
  <a href="#what-you-need">What you need</a> ·
  <a href="#run-it">Run it</a> ·
  <a href="#profiles">Profiles</a> ·
  <a href="#tools">Tools</a> ·
  <a href="#build-your-own-server">Build your own server</a> ·
  <a href="#files">Files</a>
</p>

---

## ✨ What it is

A Python package, `linkuae_mcp`, that serves LinkUAE over MCP (stdio). It keeps one persistent link to the emulator and answers every frame, so a tool call acts on the machine at a frame boundary, like a bot does. Tools hold no logic of their own: they call the profile's Python API and shape the result for the model.

<a id="what-you-need"></a>

## 📋 What you need

| | |
|---|---|
| **System** | Windows: LinkUAE uses Windows shared memory and events |
| **Emulator** | WinUAE built with LinkUAE ([Releases](https://github.com/fernando-cabrera-gonzalez/linkuae/releases/latest) or `linkuae\build\build.cmd`), running a configuration with `linkuae=true` |
| **Python** | 3.9+ with the MCP SDK 2.x: `pip install "mcp>=2"` |
| **MCP client** | Any (Claude Code, for example) |

<a id="run-it"></a>

## 🚀 Run it

> [!IMPORTANT]
> One emulator takes one client at a time: run a single LinkUAE MCP server, and no panel or bot on the same emulator.

Start WinUAE with `linkuae=true` and register the server in your MCP client. For Claude Code, in `.mcp.json` at the repository root:

```json
{
  "mcpServers": {
    "linkuae": {
      "command": "python",
      "args": ["-m", "linkuae_mcp"],
      "env": { "PYTHONPATH": "linkuae/mcp" }
    }
  }
}
```

The paths are relative to the repository root, which must be the client's working directory. The server attaches to the emulator on the first tool call. `--profiles core` serves only the machine-level tools (default: all built-in profiles, `core,amigaos`).

<a id="profiles"></a>

## 🧱 Profiles

A profile is a module with `REQUIRES` (the profiles it builds on) and `register(mcp)` (adds its tools), plus the Python API that does the work. A server loads the profiles it asks for and everything they require.

| Profile | Builds on | What it covers |
|---|---|---|
| `core` | - | The link to WinUAE, multi-frame tasks, CPU, memory, keys, mouse |
| `amigaos` | `core` | Exec and Intuition: screens, windows, gadgets, menus, pixels, Shell commands. Offsets come from the official includes; everything is read live from memory, nothing is hardcoded but ExecBase's pointer at `$4` |

Domain servers add their own profile on top, next to their demo: [Workbench](../demos/wb/README.md) and [Deluxe Paint](../demos/dpaint/README.md).

<a id="tools"></a>

## 🧰 Tools

### `core`

| Tool | What it does |
|---|---|
| `get_cpu_state` | The 68000 registers (PC, D0-D7, A0-A7, SR) |
| `get_memory_map` | The memory regions LinkUAE publishes (chip, slow, ROM) |
| `read_memory` | Bytes at an address, as compact hex or as an address / hex / ASCII dump |
| `search_memory` | Addresses where a hex, text or pointer pattern appears |
| `press_key` | Presses a key, with qualifiers |
| `move_mouse` | Moves the pointer by a number of mouse counts, optionally with a button held |
| `click_mouse` | Clicks a mouse button, once or more |
| `wait_frames` | Lets the emulator run a number of frames |
| `hold` | Holds the emulator frame by frame, or releases it |

### `amigaos`

| Tool | What it does |
|---|---|
| `list_screens`, `list_windows` | Open screens and windows, as Intuition has them |
| `list_gadgets`, `click_gadget` | A window's gadgets (requesters too) and a click on one by its label |
| `list_menus`, `select_menu` | A window's menus and picking an item by its path |
| `click_at`, `drag` | Moves the pointer onto a screen position and clicks; or draws a path with a button held |
| `close_window` | Closes a window by its title |
| `type_text` | Types text with the keyboard (USA keymap) |
| `get_screen_pixels` | A screen area as palette indexes plus the palette: the model's eyes |
| `list_processes` | The running processes |
| `run_shell_command` | Runs a command in a Shell that is waiting at its prompt |

<a id="build-your-own-server"></a>

## 🛠️ Build your own server

A server for a domain (a program, a game) imports the profiles it needs, adds its own and runs:

```python
from linkuae_mcp import amigaos, create_server
import myprofile                                # REQUIRES = (amigaos,)

create_server("my-server", [myprofile]).run()   # core and amigaos come along
```

The two servers in the demos do exactly this. The domain profile lives next to its demo and needs `linkuae/mcp` on the import path.

<a id="files"></a>

## 📂 Files

| File | What it is |
|---|---|
| `linkuae_mcp/__init__.py` | `create_server` and profile registration |
| `linkuae_mcp/__main__.py` | The generic server: `python -m linkuae_mcp` |
| `linkuae_mcp/core.py` | The `core` profile and the pump that runs tasks frame by frame |
| `linkuae_mcp/amigaos.py` | The `amigaos` profile |
