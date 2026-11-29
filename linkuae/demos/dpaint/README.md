<h1 align="center">🎨 Deluxe Paint MCP</h1>

<p align="center">
  <img alt="Platform: Windows" src="https://img.shields.io/badge/platform-Windows-0078D6?logo=windows&logoColor=white">
  <img alt="Python 3.9+" src="https://img.shields.io/badge/python-3.9%2B-3776AB?logo=python&logoColor=white">
  <img alt="MCP server" src="https://img.shields.io/badge/MCP-server-ff8a3d">
  <img alt="Kickstart ROM needed" src="https://img.shields.io/badge/Kickstart%20ROM-needed-ff8a3d">
</p>

<p align="center">
  <b>A <a href="../../../.github/README.md">LinkUAE</a> MCP server for Deluxe Paint IV.</b><br>
  An AI model redraws an image in DPaint the way a user does:<br>
  keys for the tools and colors, the mouse for the strokes.
</p>

<p align="center">
  <a href="#what-you-need">What you need</a> ·
  <a href="#run-it">Run it</a> ·
  <a href="#the-shared-folder">The shared folder</a> ·
  <a href="#tools">Tools</a> ·
  <a href="#screen-formats">Screen formats</a> ·
  <a href="#image_to_rowspy">image_to_rows.py</a> ·
  <a href="#files">Files</a>
</p>

---

## ✨ What it is

A *profile* (`dpaint.py`) on top of the generic [LinkUAE MCP](../../mcp/README.md) profiles, and two servers that serve it over stdio.

| | |
|---|---|
| 🧱 **`core`** | The link to WinUAE, CPU and memory, keys and mouse |
| 🖥️ **`amigaos`** | Exec and Intuition: screens, windows, gadgets, menus, pixels |
| 🎨 **`dpaint`** | Draw an image, read and set the palette, save the picture, convert a photo |

The image is drawn as a pixel artist would: the background cleared to the most common color, then strokes of each other color (freehand lines and dots, colors picked with the `[` `]` keys). Then DPaint's screen is read back and what came out wrong is redrawn.

<a id="what-you-need"></a>

## 📋 What you need

| | |
|---|---|
| **System** | Windows: LinkUAE uses Windows shared memory and events |
| **Emulator** | WinUAE built with LinkUAE ([Releases](https://github.com/fernando-cabrera-gonzalez/linkuae/releases/latest) or `linkuae\build\build.cmd`), running a configuration with `linkuae=true` |
| **Amiga** | Your own Kickstart ROM and Workbench, and Deluxe Paint IV |
| **Python** | 3.9+ with the MCP SDK 2.x: `pip install "mcp>=2"` |
| **Converter** | `pip install pillow numpy`, only for `convert_image` and `image_to_rows.py` |
| **MCP client** | Any (Claude Code, for example) |

<a id="run-it"></a>

## 🚀 Run it

> [!IMPORTANT]
> One emulator takes one client at a time: run a single LinkUAE MCP server, and no panel or bot on the same emulator.

1. Start WinUAE with your configuration: `linkuae=true` and `linkuae_timeout=<ms>` (see [Enable it](../../../.github/README.md#enable-it)), with the [shared folder](#the-shared-folder) mounted read-write.
2. Have Deluxe Paint IV on the Amiga and start it in one of its [screen formats](#screen-formats) before the first tool call (or, with `wb_dpaint_mcp.py`, boot to the Workbench 1.x desktop and let the model open it from its icon: the disk that holds it needs an icon, e.g. a `tools` drawer).
3. Register the server in your MCP client. For Claude Code, in `.mcp.json` at the repository root (replace the two placeholders):

```json
{
  "mcpServers": {
    "linkuae-dpaint": {
      "command": "python",
      "args": ["linkuae/demos/dpaint/dpaint_mcp.py"],
      "env": {
        "DPAINT_SHARE_DIR": "<HOST_FOLDER_MOUNTED_IN_THE_AMIGA>",
        "DPAINT_SHARE_VOLUME": "<AMIGA_VOLUME_NAME>:"
      }
    }
  }
}
```

Run it from the repository root (the client's working directory), as the paths are relative to it. The server attaches to the emulator on the first tool call.

| Server | Serves |
|---|---|
| `dpaint_mcp.py` | `core`, `amigaos`, `dpaint` |
| `wb_dpaint_mcp.py` | Those plus [`wb`](../wb/README.md): a session that starts on the Workbench 1.x desktop, opens `tools:` and DPaint from their icons and draws |

<a id="the-shared-folder"></a>

## 📁 The shared folder

Files travel between the model and DPaint through a **host folder that the emulator mounts as an Amiga volume**. Both names are set in the server's environment:

| Variable | Meaning | Example |
|---|---|---|
| `DPAINT_SHARE_DIR` | The folder on your PC (**required**: without it the tools that use files fail) | `C:\Amiga\Pictures` |
| `DPAINT_SHARE_VOLUME` | Its Amiga name, with the colon (default `Pictures:`) | `Pictures:` |

Mount it read-write in your configuration (WinUAE's *Hard drives* tab, *Add Directory*, with that volume name). The folder holds the reference image, what `convert_image` writes, the palette files and the saved pictures.

<a id="tools"></a>

## 🧰 Tools

| Tool | What it does |
|---|---|
| `convert_image` | Turns an image in the shared folder into what `draw_pixels` and `set_palette` take: resized, reduced to an Amiga palette, with a preview |
| `set_palette` | Sets DPaint's palette: writes a palette file to the shared folder and loads it with Color / Palette / Load |
| `get_palette` | Reads DPaint's current palette |
| `draw_pixels` | Draws the image (rows, or a JSON from the converter) and checks it against the screen |
| `save_picture` | Saves the picture as an IFF ILBM with Picture / Save, in the shared folder |

Plus the `core` and `amigaos` tools (screen, windows, gadgets, menus, keys, mouse, memory).

<a id="screen-formats"></a>

## 🖼️ Screen formats

DPaint's screen must be in one of these (Picture / Screen Format):

| Format | Screen | Colors |
|---|---|---|
| `lores32` | 320×256 | 32 |
| `medres16` | 640×256, pixels half as wide | 16 |
| `ehb64` | 320×256, Extra-Halfbrite | 32 + their 32 half-bright copies |

The tools follow whichever one DPaint is in. A converted image carries its mode, and `draw_pixels` refuses a mismatch.

<a id="image_to_rowspy"></a>

## 🔄 image_to_rows.py

The converter behind `convert_image`, also a command line:

```bat
python image_to_rows.py photo.jpg out.json --mode lores32 --colors 32 --dither --trim
```

| Option | What it does |
|---|---|
| `--mode` | Screen format (default `lores32`) |
| `--size WxH` | Final size; default the biggest that fits, proportions kept |
| `--trim` | Crops the plain background around the figure first |
| `--dither` | Floyd-Steinberg: for paintings and photos; leave it off for flat colors |
| `--palette`, `--keep-order` | Map onto given colors instead of making a palette |

<a id="files"></a>

## 📂 Files

| File | What it is |
|---|---|
| `dpaint.py` | The profile: planning the strokes, drawing, palette, saving, the tools |
| `image_to_rows.py` | Image to palette and rows, as a library and a command line |
| `dpaint_mcp.py` | MCP server: `core`, `amigaos`, `dpaint` |
| `wb_dpaint_mcp.py` | MCP server: those plus `wb` |
