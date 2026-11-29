<h1 align="center">🪟 Workbench MCP</h1>

<p align="center">
  <img alt="Platform: Windows" src="https://img.shields.io/badge/platform-Windows-0078D6?logo=windows&logoColor=white">
  <img alt="Python 3.9+" src="https://img.shields.io/badge/python-3.9%2B-3776AB?logo=python&logoColor=white">
  <img alt="MCP server" src="https://img.shields.io/badge/MCP-server-ff8a3d">
  <img alt="Kickstart ROM needed" src="https://img.shields.io/badge/Kickstart%20ROM-needed-ff8a3d">
</p>

<p align="center">
  <b>A <a href="../../../.github/README.md">LinkUAE</a> MCP server for Workbench 1.x.</b><br>
  An AI model sees the desktop and opens icons the way a user does:<br>
  it finds them in the objects Workbench keeps in RAM and double-clicks them.
</p>

<p align="center">
  <a href="#what-you-need">What you need</a> ·
  <a href="#run-it">Run it</a> ·
  <a href="#tools">Tools</a> ·
  <a href="#how-it-finds-the-icons">How it finds the icons</a> ·
  <a href="#files">Files</a>
</p>

---

## ✨ What it is

A *profile* (`wb.py`) on top of the generic [LinkUAE MCP](../../mcp/README.md) profiles, and a server (`wb_mcp.py`) that serves them over stdio.

| | |
|---|---|
| 🧱 **`core`** | The link to WinUAE, CPU and memory, keys and mouse |
| 🖥️ **`amigaos`** | Exec and Intuition: screens, windows, gadgets, menus, pixels, Shell commands |
| 🪟 **`wb`** | Workbench 1.x icons: list them and open them |

> [!NOTE]
> `wb` is for **Workbench 1.x** (tested on 1.3). Later versions keep their desktop differently, so `list_icons` and `open_icon` do not work there; the other tools do.

<a id="what-you-need"></a>

## 📋 What you need

| | |
|---|---|
| **System** | Windows: LinkUAE uses Windows shared memory and events |
| **Emulator** | WinUAE built with LinkUAE ([Releases](https://github.com/fernando-cabrera-gonzalez/linkuae/releases/latest) or `linkuae\build\build.cmd`), running a configuration with `linkuae=true` |
| **Amiga** | Your own Kickstart 1.x ROM and Workbench 1.x disk or hard-disk folder |
| **Python** | 3.9+ with the MCP SDK 2.x: `pip install "mcp>=2"` |
| **MCP client** | Any (Claude Code, for example) |

<a id="run-it"></a>

## 🚀 Run it

> [!IMPORTANT]
> One emulator takes one client at a time: run a single LinkUAE MCP server, and no panel or bot on the same emulator.

1. Start WinUAE with your Workbench 1.x configuration: `linkuae=true` and `linkuae_timeout=<ms>` (see [Enable it](../../../.github/README.md#enable-it)). Boot it to the Workbench desktop, with the disk icons visible, before the first tool call.
2. Register the server in your MCP client. For Claude Code, in `.mcp.json` at the repository root:

```json
{
  "mcpServers": {
    "linkuae-wb": {
      "command": "python",
      "args": ["linkuae/demos/wb/wb_mcp.py"]
    }
  }
}
```

Run it from the repository root (the client's working directory), as the paths are relative to it. The server attaches to the emulator on the first tool call; it installs nothing in the Amiga, and drives the desktop with the pointer like a user.

To use Workbench and Deluxe Paint in one session, run [`wb_dpaint_mcp.py`](../dpaint/README.md) instead.

<a id="tools"></a>

## 🧰 Tools

| Tool | What it does |
|---|---|
| `list_icons` | The icons shown right now: name, type, window, position, center and whether something covers them |
| `open_icon` | Double-clicks an icon and waits for the window it opens |

Plus the `core` and `amigaos` tools: `get_cpu_state`, `read_memory`, `search_memory`, `get_memory_map`, `press_key`, `move_mouse`, `click_mouse`, `wait_frames`, `hold`, `list_screens`, `list_windows`, `list_gadgets`, `click_gadget`, `list_menus`, `select_menu`, `click_at`, `drag`, `close_window`, `type_text`, `get_screen_pixels`, `list_processes`, `run_shell_command`.

<a id="how-it-finds-the-icons"></a>

## 🔍 How it finds the icons

Workbench 1.x keeps one object per icon (disk, drawer, tool, project, trashcan) in a master Exec list. The structure is private, so its layout was worked out from live RAM on Workbench 1.3. Nothing is at a fixed address: the root object is found from Intuition and checked again on every use. What a tool reports is the real state, whether or not a label is visible or covered.

<a id="files"></a>

## 📂 Files

| File | What it is |
|---|---|
| `wb.py` | The profile: reading the icons, opening them, the two tools |
| `wb_mcp.py` | The MCP server: `core`, `amigaos` and `wb` over stdio |
