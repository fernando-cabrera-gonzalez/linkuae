"""Profile dpaint: drawing in Deluxe Paint IV the way a user does: keyboard shortcuts for the tools and
the color, the mouse for the strokes. Screen formats (Picture/Screen Format), each measured live: see
MODES (lo-res 320x256 32 colors, med-res 640x256 16 colors); the tools work in whichever DPaint's
screen is in (find_dpaint sets M).

API, reading (frame functions): find_dpaint, dpaint_window, fg_color, canvas, current_palette.
API, planning (plain Python): parse_rows, load_image, plan_strokes, fix_strokes, parse_colors,
palette_iff.
API, acting (task generators, with `yield from` inside run_task): goto, select_color, draw_strokes,
draw_image, pick_file, load_palette, save_picture.
Tools: draw_pixels, get_palette, set_palette, save_picture.

Files reach DPaint through a host folder the emulator mounts as an Amiga volume: DPAINT_SHARE_DIR (the
host path) and DPAINT_SHARE_VOLUME (its Amiga name, e.g. "Pictures:"), set in the MCP server's environment.

What DPaint IV shows was worked out live (WB 3.0, 320x256, 32 colors, toolbox on the right):
  - the title bar takes rows 0-10 (sc_BarHeight 10; row 10 is blank but pressing there drags the
    screen), the toolbox columns 296-319, and the frame around the selected swatch of
    the first column takes column 295 too;
  - the toolbox's foreground indicator is the box at (301-312, 142-147): its pixels are the FG color;
  - the swatches: color k at x = 296 + 6 * (k // 8), y = 152 + 13 * (k % 8), 6 x 13 pixels;
  - "d" continuous freehand: with the button held, each frame's move draws the segment from the last
    position with Bresenham's algorithm, from the old position to the new one (50 segments checked
    pixel by pixel); lifting, moving and pressing again leaves no joining segment;
  - "s" dotted freehand: with the button held, a dot at every position the pointer takes (one per
    frame's move), so a press and one move per frame draws scattered pixels;
  - "]" / "[" step the foreground color up / down, wrapping 31 <-> 0; "v" straight line, "R" filled
    rectangle, "." the 1-pixel brush; both line and rectangle are inclusive of their end points;
  - its file requester: Disks lists the volumes as "<VOL> name:" buttons; the string gadgets are, top
    to bottom, the drawer, (another), the file name; a drawer typed by hand may show "Invalid";
  - saving over a file asks "<file> exists -- Want to overwrite it?" with YES / NO buttons;
  - Color/Palette/Save.. writes an ILBM with an empty BMHD, a 32-color CMAP (nibble << 4) and CAMG;
  - med-res 640x256 16 colors (2026-11-28, A1200): the toolbox's white edge is column 590, the selected
    swatch's frame column 591; swatches in 2 columns of 24 pixels from x 592, the same rows; the
    foreground indicator at (603-626, 142-147);
  - the crosshair is drawn in XOR into the screen bitmap while the pointer is on the canvas, so the
    canvas is read back with the pointer parked on the toolbox.
"""
import asyncio
import json
import os
import struct
from collections import Counter
from typing import NamedTuple

from linkuae_mcp import amigaos, core
from linkuae_mcp.amigaos import (PIXEL_CHARS, SC_BARHEIGHT, SC_MOUSEX, SC_MOUSEY, Reader, click_at, click_gadget,
                                 find_window, gadgets, palette, read_now, screen_pixels, screens, select_menu,
                                 type_text, wait_until, windows)
from linkuae_mcp.core import MAX_COUNTS, QUALIFIERS, ToolError, current_frame, hex32, pass_frames, run_on_frame, run_task

REQUIRES = (amigaos,)

class Mode(NamedTuple):
    """One of DPaint's screen formats (Picture/Screen Format): what the screen is and where its toolbox
    is, measured live for each. Swatches from y 152 in columns of swatch_rows: color k at column
    k // swatch_rows, row k % swatch_rows."""
    name: str
    width: int
    height: int
    depth: int
    flags: frozenset            # the screen's view modes that tell it apart (HIRES, EXTRA_HALFBRITE...)
    colors: int                 # color indexes a pixel can have
    base_colors: int            # colors set by the palette (EHB: 32; 32-63 are their halves)
    toolbox_x: int              # first column hidden by the toolbox (or a swatch's frame): drawable 0..-1
    swatch_x: int               # first column of the first swatch column
    swatch_w: int               # width of a swatch column
    swatch_rows: int            # swatches per column
    swatch_h: int               # height of a swatch
    fg_pixel: tuple             # inside the foreground indicator
    park: tuple                 # over the toolbox: no crosshair on the canvas, nothing clicked
    counts_x: int               # mouse counts per pixel (measured, default speed: 1 per hi-res pixel)
    counts_y: int               # ...and per non-lace line
    camg: int                   # CAMG of a palette file in this mode (PAL)


SCREEN_FLAGS = {"HIRES", "LACE", "HAM", "EXTRA_HALFBRITE"}
MODES = {m.name: m for m in (
    Mode("lores32", 320, 256, 5, frozenset(), 32, 32, 295, 296, 6, 8, 13, (306, 144), (308, 60), 2, 2,
         0x00021000),
    Mode("medres16", 640, 256, 4, frozenset({"HIRES"}), 16, 16, 590, 592, 24, 8, 13, (614, 144), (616, 60),
         1, 2, 0x00029000),
    Mode("ehb64", 320, 256, 6, frozenset({"EXTRA_HALFBRITE"}), 64, 32, 295, 296, 6, 16, 6, (306, 144),
         (308, 60), 2, 2, 0x00021080),
)}
MAX_COLORS = max(m.base_colors for m in MODES.values())
M = MODES["lores32"]            # the mode of DPaint's screen, as find_dpaint last saw it
TITLE_H = 11                    # rows of the title bar (BarHeight 10, inclusive): pressing there drags
                                # the screen, so strokes start below it (checked live in draw_image)
KEY_NEXT, KEY_PREV = 0x1B, 0x1A # "]" and "[" (raw keycodes, any keymap)
TOOL_LINE, TOOL_RECT, TOOL_DOTS, TOOL_CHAIN = "v", "R", "s", "d"   # line, filled rect, dotted/continuous freehand
CHAIN_STEP = 28                 # px (Chebyshev) of a chain segment: one frame's move (max_step() counts)
CHAIN_KEEP = 2                  # a chain is kept if it paints at least segments + 1 + this many pixels
CHAIN_GRID = 8                  # px: grid cell of the chain planner's neighbour search
DOT_MAX = 3                     # lines this long or shorter are drawn as dots (cheaper: 1 frame a dot)

def max_step():
    """Counts per frame and axis that move the pointer by whole pixels on both axes."""
    return MAX_COUNTS - MAX_COUNTS % (2 * max(M.counts_x, M.counts_y))


GOTO_STEPS = 40                 # corrections before goto gives up
GOTO_SETTLE = 2                 # frames for a move to show in Intuition's MouseX/Y (measured)
MOVE_LAG = GOTO_SETTLE + 1      # open-loop goto: a move must show in MouseX/Y within this many frames
PRESS_FRAMES = 1                # frames the button is down before moving to the end point
RELEASE_FRAMES = 1              # frames after the release, before the next stroke
COLOR_SETTLE = 2                # frames for the indicator to show a new color
COLOR_OK = 2                    # frames the indicator must show the wanted color to accept it
COLOR_STABLE = 8                # frames it must hold another color before correcting (68000: ~5 lag)
COLOR_WAIT = 100                # at most this many frames of that wait
COLOR_TRIES = 4                 # rounds of keys + wait before giving up
VERIFY_PASSES = 3               # read back and fix, at most this many times

SHARE_DIR = os.environ.get("DPAINT_SHARE_DIR")                  # host folder...
SHARE_VOLUME = os.environ.get("DPAINT_SHARE_VOLUME", "Pictures:")  # ...and its Amiga volume
KEY_X = 0x32                    # Right Amiga + X clears a string gadget
KEY_K = 0x27                    # Shift + K: DPaint clears the picture to the background color
KEY_F10 = 0x59                  # F10: DPaint hides / shows its toolbox and title bar together
TOGGLE_FRAMES = 100             # frames for the toolbox to show or hide
CLEAR_FRAMES = 150              # frames for the clear to show
REQ_FRAMES = 250                # frames for the requester (or a list in it) to show up
LIST_SETTLE = 50                # frames for the requester to finish listing a drawer
PALETTE_FRAMES = 300            # frames for a loaded palette to show in the screen's ColorMap
SAVE_FRAMES = 1500              # frames for DPaint to write a picture and close its requester
SAVE_STABLE = 25                # then frames the file's size must stay the same (0.5 s)


def swatch(k, m=None):
    m = m or M
    return (m.swatch_x + m.swatch_w * (k // m.swatch_rows) + m.swatch_w // 2,
            152 + m.swatch_h * (k % m.swatch_rows) + m.swatch_h // 2)


# --- Reading ---

def screen_mode(s):
    """The Mode of a screen, or None if it isn't one of MODES."""
    return next((m for m in MODES.values() if (m.width, m.height, m.depth, m.flags)
                 == (s.width, s.height, s.depth, SCREEN_FLAGS & set(s.modes))), None)


def find_dpaint(r):
    """The front screen if it is DPaint's screen in one of MODES with its toolbox shown (its swatches
    read 0..colors-1), else ToolError saying what is wrong. Sets M to its mode."""
    global M
    s = screens(r)[0]
    m = screen_mode(s)
    if m is None:
        known = ", ".join(f"{m.name} ({m.width}x{m.height}, {m.colors} colors)" for m in MODES.values())
        raise ToolError(f"the front screen is {s.width}x{s.height}x{s.depth} {s.modes}: DPaint's screen in "
                        f"one of these formats is needed: {known}")
    for k in range(m.colors):
        x, y = swatch(k, m)
        if screen_pixels(r, s, x, y, 1, 1)[0][0][0] != k:
            raise ToolError(f"DPaint's toolbox with its {m.colors} swatches is not shown (F10 toggles it)")
    M = m
    return s


def fg_color(r, s):
    return screen_pixels(r, s, *M.fg_pixel, 1, 1)[0][0][0]


def dpaint_window(r, s):
    """DPaint's window on its screen (untitled: tools name it "$address")."""
    found = windows(r, s)
    if not found:
        raise ToolError("DPaint's screen has no window")
    return found[0]


def current_palette(r, s):
    """The screen's palette (its base colors: in EHB the 32 that the other 32 halve) as 4-bit (r, g, b)
    nibbles."""
    return [tuple(v >> 4 for v in c) for c in palette(r, s, M.base_colors)]


def mouse(r, s):
    return r.s16(s.address + SC_MOUSEX), r.s16(s.address + SC_MOUSEY)


def canvas(r, s, x, y, w, h):
    return screen_pixels(r, s, x, y, w, h)[0]


# --- Planning ---

def parse_rows(rows):
    """Rows as strings (0-9, a-v per pixel, as get_screen_pixels gives them) or lists of indexes ->
    list of lists of ints, checked rectangular and in range."""
    if not rows:
        raise ToolError("rows: empty")
    img = []
    for i, row in enumerate(rows):
        if isinstance(row, str):
            bad = sorted({c for c in row.lower() if c not in PIXEL_CHARS})
            if bad:
                raise ToolError(f"row {i}: not color characters: {''.join(bad)!r}")
            img.append([PIXEL_CHARS.index(c) for c in row.lower()])
        else:
            if any(not isinstance(v, int) or not 0 <= v < M.colors for v in row):
                raise ToolError(f"row {i}: indexes must be 0-{M.colors - 1}")
            img.append(list(row))
    if len({len(row) for row in img}) != 1 or not img[0]:
        raise ToolError("rows: all of the same, non-zero length")
    return img


def load_image(path, mode=None):
    """An image file -> rows: a JSON {"rows": [...]} (as image_to_rows.py writes it) or an indexed PNG.
    A JSON made for another mode (its "mode") is refused: its pixels have another shape."""
    if not os.path.isfile(path):
        raise ToolError(f"no file {path!r}")
    if path.lower().endswith(".json"):
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        made = data.get("mode", "lores32")
        if mode is not None and made != mode.name:
            raise ToolError(f"{path} was converted for {made}, but DPaint's screen is {mode.name}: convert it "
                            f"again with mode={mode.name!r} (or change Picture/Screen Format)")
        return parse_rows(data["rows"])
    from PIL import Image
    im = Image.open(path)
    if im.mode != "P":
        raise ToolError(f"{path}: an indexed (palette) PNG is needed, not mode {im.mode}")
    w, h = im.size
    data = list(im.tobytes())
    return parse_rows([data[y * w:(y + 1) * w] for y in range(h)])


def _runs(img, color, paintable):
    """Horizontal strokes (color, x0, y, x1, y) covering every `color` pixel, stretched over pixels for
    which paintable(v) is true (painted over later, or already `color`), ends trimmed to `color`."""
    out = []
    for y, row in enumerate(img):
        x, w = 0, len(row)
        while x < w:
            if row[x] != color:
                x += 1
                continue
            end = j = x
            while j + 1 < w and paintable(row[j + 1]):
                j += 1
                if row[j] == color:
                    end = j
            out.append((color, x, y, end, y))
            x = end + 1
    return out


def _best_runs(img, color, paintable):
    """Rows or columns, whichever takes fewer strokes."""
    across = _runs(img, color, paintable)
    cols = [list(c) for c in zip(*img)]
    down = [(c, y0, x0, y1, x1) for c, x0, y0, x1, y1 in _runs(cols, color, paintable)]
    return across if len(across) <= len(down) else down


ORDER_CELL = 8                  # px: grid cell of order_strokes' nearest-end search


def _nearest_order(todo, pos):
    """todo's strokes in nearest-next order from pos, each from its nearer end. A grid of cells holds
    the strokes by their ends; the search grows ring by ring around pos and stops once no farther ring
    can hold anything nearer: about linear, where comparing with every stroke left was quadratic."""
    grid = {}
    for k, (_, _, x0, y0, x1, y1) in enumerate(todo):
        for ex, ey in ((x0, y0), (x1, y1)):
            grid.setdefault((ex // ORDER_CELL, ey // ORDER_CELL), set()).add(k)
    reach = max((max(abs(cx), abs(cy)) for cx, cy in grid), default=0) + abs(pos[0]) // ORDER_CELL \
        + abs(pos[1]) // ORDER_CELL + 2
    left, out = len(todo), []
    while left:
        pcx, pcy = pos[0] // ORDER_CELL, pos[1] // ORDER_CELL
        best = flip = dist = None
        for r in range(reach):
            for cx in range(pcx - r, pcx + r + 1):
                for cy in ((pcy - r, pcy + r) if abs(cx - pcx) < r else range(pcy - r, pcy + r + 1)):
                    for k in grid.get((cx, cy), ()):
                        _, _, x0, y0, x1, y1 = todo[k]
                        for f, (ex, ey) in ((False, (x0, y0)), (True, (x1, y1))):
                            d = max(abs(ex - pos[0]) * M.counts_x, abs(ey - pos[1]) * M.counts_y)
                            if dist is None or d < dist or (d == dist and k < best):
                                best, flip, dist = k, f, d
            if dist is not None and dist <= r * ORDER_CELL * min(M.counts_x, M.counts_y):
                break                                               # farther rings are farther away
        kind, c, x0, y0, x1, y1 = todo[best]
        for ex, ey in ((x0, y0), (x1, y1)):
            grid[(ex // ORDER_CELL, ey // ORDER_CELL)].discard(best)
        if flip:
            x0, y0, x1, y1 = x1, y1, x0, y0
        out.append((kind, c, x0, y0, x1, y1))
        pos, left = (x1, y1), left - 1
    return out, pos


def order_strokes(strokes, start=(0, 0)):
    """The same strokes, each color's in nearest-next order: from where the pointer is, the stroke with
    the closest end comes next, drawn from that end (a line or rectangle is the same either way round)."""
    out, pos = [], start
    i = 0
    while i < len(strokes):
        j = i
        while j < len(strokes) and strokes[j][:2] == strokes[i][:2]:
            j += 1                                                  # strokes[i:j]: same kind and color
        ordered, pos = _nearest_order(strokes[i:j], pos)
        out += ordered
        i = j
    return out


def _split_dots(img, color, runs):
    """Lines of up to DOT_MAX pixels -> one dot per pixel of `color` in them (the pixels a short line
    would only paint over for a later color are left out); longer lines stay lines."""
    lines, dots = [], []
    for c, x0, y0, x1, y1 in runs:
        if max(abs(x1 - x0), abs(y1 - y0)) + 1 > DOT_MAX:
            lines.append(("line", c, x0, y0, x1, y1))
            continue
        for y in range(min(y0, y1), max(y0, y1) + 1):
            for x in range(min(x0, x1), max(x0, x1) + 1):
                if img[y][x] == color:
                    dots.append(("dot", c, x, y, x, y))
    return lines, dots


def bresenham(a, b):
    """The pixels of the segment a -> b as DPaint's continuous freehand draws it (from a to b)."""
    (x0, y0), (x1, y1) = a, b
    dx, dy = abs(x1 - x0), -abs(y1 - y0)
    sx, sy = (1 if x1 > x0 else -1), (1 if y1 > y0 else -1)
    err, out = dx + dy, []
    while True:
        out.append((x0, y0))
        if (x0, y0) == (x1, y1):
            return out
        e2 = 2 * err
        if e2 >= dy:
            err += dy
            x0 += sx
        if e2 <= dx:
            err += dx
            y0 += sy


def _plan_chains(img, color, free, start):
    """Continuous-freehand chains for one color: from the nearest pixel still to paint, a polyline grown
    greedily, each segment (at most CHAIN_STEP px: one frame) the one that paints most pixels still to
    paint, crossing only pixels for which free(v) (this color, or one painted later). Returns the chains
    (lists of points) and where the last one ends."""
    h, w = len(img), len(img[0])
    todo = {(x, y) for y in range(h) for x in range(w) if img[y][x] == color}
    grid = {}
    for q in todo:
        grid.setdefault((q[0] // CHAIN_GRID, q[1] // CHAIN_GRID), set()).add(q)

    def remove(q):
        todo.discard(q)
        grid[(q[0] // CHAIN_GRID, q[1] // CHAIN_GRID)].discard(q)

    def near(q, r):
        gx, gy, k = q[0] // CHAIN_GRID, q[1] // CHAIN_GRID, r // CHAIN_GRID + 1
        for cx in range(gx - k, gx + k + 1):
            for cy in range(gy - k, gy + k + 1):
                for o in grid.get((cx, cy), ()):
                    if max(abs(o[0] - q[0]), abs(o[1] - q[1])) <= r:
                        yield o

    def nearest(q):
        r = CHAIN_GRID
        while True:
            best = min(near(q, r), key=lambda o: (max(abs(o[0] - q[0]), abs(o[1] - q[1])), o), default=None)
            if best is not None:
                return best
            r *= 2

    chains, pos = [], start
    while todo:
        cur = nearest(pos)
        chain = [cur]
        remove(cur)
        while True:
            best = None
            for q in list(near(cur, CHAIN_STEP)):
                seg = bresenham(cur, q)
                if any(not free(img[y][x]) for x, y in seg):
                    continue
                key = (sum(1 for o in seg if o in todo), -max(abs(q[0] - cur[0]), abs(q[1] - cur[1])))
                if best is None or key > best[0]:
                    best = (key, q, seg)
            if best is None or best[0][0] < 1:
                break
            for o in best[2]:
                if o in todo:
                    remove(o)
            cur = best[1]
            chain.append(cur)
        chains.append(chain)
        pos = cur
    return chains, pos


def plan_strokes(img, clear=False):
    """Strokes for the whole image: the whole picture cleared to its most common color (clear) or a
    filled rectangle of it, then each other color,
    most common first, as continuous-freehand chains (one segment a frame; they may cross pixels of
    colors painted later) where a chain paints enough pixels, and dots for the rest. Chains and dots
    alternate their order from one color to the next, so the tool changes once per color."""
    counts = Counter(v for row in img for v in row)
    order = [c for c, _ in counts.most_common()]
    rank = {c: i for i, c in enumerate(order)}
    h, w = len(img), len(img[0])
    strokes = [("clear" if clear else "rect", order[0], 0, 0, w - 1, h - 1)]
    tool, pos = "rect", (w - 1, h - 1)
    for c in order[1:]:
        chains, _ = _plan_chains(img, c, lambda v, c=c: v == c or rank[v] > rank[c], pos)
        keep, dots = [], []
        for ch in chains:
            painted = {ch[0]}.union(*(bresenham(a, b) for a, b in zip(ch, ch[1:])))
            mine = [q for q in painted if img[q[1]][q[0]] == c]
            if len(ch) > 1 and len(mine) >= len(ch) + CHAIN_KEEP:
                keep.append(("chain", c, tuple(ch)))
            else:
                dots += [("dot", c, x, y, x, y) for x, y in mine]
        phases = [keep, "dots"] if tool != "dot" else ["dots", keep]
        for ph in phases:
            if ph == "dots":
                if dots:
                    ordered, pos = _nearest_order(dots, pos)
                    strokes += ordered
                    tool = "dot"
            elif ph:
                strokes += ph
                pos = ph[-1][2][-1]
                tool = "chain"
    return strokes


def plan_strokes_lines(img, clear=False):
    """The previous planner (straight lines and dots), kept to compare: a filled rectangle of the most
    common color, then each other color, most common first: lines (they may run over pixels of colors
    painted after it) and dots for the short ones."""
    counts = Counter(v for row in img for v in row)
    order = [c for c, _ in counts.most_common()]
    rank = {c: i for i, c in enumerate(order)}
    h, w = len(img), len(img[0])
    strokes = [("clear" if clear else "rect", order[0], 0, 0, w - 1, h - 1)]
    tool = "line"
    for c in order[1:]:
        lines, dots = _split_dots(img, c, _best_runs(img, c, lambda v, c=c: v == c or rank[v] > rank[c]))
        groups = (lines, dots) if tool == "line" else (dots, lines)
        for g in groups:
            strokes += g
        tool = next((g[-1][0] for g in reversed(groups) if g), tool)
    return order_strokes(strokes)


def fix_strokes(img, got):
    """Lines that repaint the pixels where `got` differs from `img`, each over its target color only."""
    wrong = [[a != b for a, b in zip(ra, rb)] for ra, rb in zip(img, got)]
    strokes = []
    for c in sorted({img[y][x] for y, row in enumerate(wrong) for x, bad in enumerate(row) if bad}):
        masked = [[c if (v == c and wrong[y][x]) else (-1 if v == c else -2) for x, v in enumerate(row)]
                  for y, row in enumerate(img)]                         # -1: already c, may be painted over
        strokes += [("line", *s) for s in _best_runs(masked, c, lambda v, c=c: v in (c, -1))]
    return order_strokes(strokes)


def parse_colors(colors):
    """["#RRGGBB" or "#RGB", ...] (index order) -> 4-bit (r, g, b) nibbles, rounded. How many the
    screen takes is checked against its mode where it is loaded."""
    if not 1 <= len(colors) <= MAX_COLORS:
        raise ToolError(f"colors: 1-{MAX_COLORS} of them")
    out = []
    for i, c in enumerate(colors):
        h = c.strip().lstrip("#")
        if len(h) == 3:
            h = "".join(ch * 2 for ch in h)
        try:
            rgb = [int(h[k:k + 2], 16) for k in (0, 2, 4)] if len(h) == 6 else None
        except ValueError:
            rgb = None
        if rgb is None:
            raise ToolError(f"color {i}: {c!r} is not #RRGGBB")
        out.append(tuple(round(v / 17) for v in rgb))
    return out


def palette_iff(nibbles):
    """A palette file as DPaint writes it: FORM ILBM with an empty BMHD, a CMAP of the mode's colors
    and its CAMG. Missing colors are black."""
    cmap = bytes(v * 17 for c in nibbles + [(0, 0, 0)] * (M.base_colors - len(nibbles)) for v in c)
    chunks = (b"BMHD" + struct.pack(">I", 20) + bytes(20) + b"CMAP" + struct.pack(">I", len(cmap)) + cmap
              + b"CAMG" + struct.pack(">II", 4, M.camg))
    return b"FORM" + struct.pack(">I", 4 + len(chunks)) + b"ILBM" + chunks


def hex_color(n):
    return "#%02X%02X%02X" % tuple(v * 17 for v in n)


# --- Acting ---

stats = Counter()                # what the strokes cost, for tuning: reset by draw_image


track = {"pos": None, "hist": []}   # open-loop goto: where the pointer goes, and (frame, position) since


def reset_track():
    """Forget where the pointer should be: the next goto finds it closed loop (after anything else moved
    it: menus, gadgets, the user)."""
    track["pos"], track["hist"] = None, []


def _track_ok(n, actual):
    """Does Intuition's pointer at frame n fit the moves sent? It must show every move sent MOVE_LAG
    frames ago or more (the last of those: base), and may show any position sent since."""
    base, recent = None, set()
    for f, p in track["hist"]:
        if f <= n - MOVE_LAG:
            base = p
        else:
            recent.add(p)
    return base is None or actual == base or actual in recent


def goto(link, s, x, y):
    """Pointer to (x, y) on DPaint's screen, open loop: sends the counts from where it should be and
    goes on without waiting (moves_per_goto was 1.0: counts land exactly). Every call still reads
    Intuition's MouseX/Y and checks it against the moves sent (_track_ok); if it doesn't fit, it finds
    the pointer again closed loop (goto_exact). A stroke drawn meanwhile may be off: verify repairs it."""
    n = current_frame().number
    if track["pos"] is not None and not _track_ok(n, mouse(Reader(current_frame()), s)):
        stats["resyncs"] += 1
        reset_track()
    if track["pos"] is None:
        yield from goto_exact(link, s, x, y)
        track["pos"], track["hist"] = (x, y), [(current_frame().number, (x, y))]
        return
    px, py = track["pos"]
    if (px, py) == (x, y):
        return
    stats["goto_moves"] += 1
    start = current_frame().number
    dx, dy = (x - px) * M.counts_x, (y - py) * M.counts_y
    clamp = lambda v: max(-max_step(), min(max_step(), v))
    while dx or dy:
        cx, cy = clamp(dx), clamp(dy)
        link.mouse(0, cx, cy)
        dx, dy = dx - cx, dy - cy
        px, py = px + cx // M.counts_x, py + cy // M.counts_y
        yield
        track["hist"].append((current_frame().number, (px, py)))
    track["pos"] = (x, y)
    now = current_frame().number                                    # keep the base and what came after
    old = [e for e in track["hist"] if e[0] <= now - MOVE_LAG]
    track["hist"] = old[-1:] + [e for e in track["hist"] if e[0] > now - MOVE_LAG]
    stats["goto_frames"] += current_frame().number - start


def goto_exact(link, s, x, y):
    """Pointer to (x, y) on DPaint's screen, closed loop on Intuition's MouseX/Y: sends the counts for
    what is left (M.counts_x / counts_y per pixel), waits for Intuition to show it, repeats until exact."""
    start = current_frame().number
    for _ in range(GOTO_STEPS):
        mx, my = mouse(Reader(current_frame()), s)
        if (mx, my) == (x, y):
            stats["goto_frames"] += current_frame().number - start
            return
        stats["goto_moves"] += 1
        yield from core.move_mouse(link, (x - mx) * M.counts_x, (y - my) * M.counts_y)
        yield from pass_frames(GOTO_SETTLE)
    raise ToolError(f"the pointer doesn't reach ({x}, {y}); it is at ({mx}, {my})")


def select_color(link, s, k):
    """Makes k the foreground color with "]" / "[" (the shorter way round), checked on the indicator."""
    cur = yield from read_now(lambda r: fg_color(r, s))
    for _ in range(COLOR_TRIES):
        if cur == k:
            return
        d = (k - cur) % M.colors
        key, times = (KEY_NEXT, d) if d <= M.colors // 2 else (KEY_PREV, M.colors - d)
        for _ in range(times):
            yield from core.tap(link, key)
        yield from pass_frames(COLOR_SETTLE)
        # On a 68000 the indicator shows each key ~5 frames late (measured: one step per key, none lost)
        # and, while it is redrawn, reads a wrong color for a single frame. So: done when it shows k
        # for COLOR_OK frames in a row; else correct only after it held one color COLOR_STABLE frames
        # (longer than that lag, or the old color would pass for "the keys did nothing").
        last, same = None, 0
        for _ in range(COLOR_WAIT):
            now = yield from read_now(lambda r: fg_color(r, s))
            same = same + 1 if now == last else 1
            last = now
            if (now == k and same >= COLOR_OK) or same >= COLOR_STABLE:
                break
            yield
        cur = last
    if cur != k:
        raise ToolError(f"the foreground color doesn't become {k}; it is {cur}")


def step_color(link, cur, k):
    """Makes k the foreground color with "]" / "[" (the shorter way round) from cur, unchecked: the
    keys are trusted (measured on the 68000: one step per key, none lost) and the read-back passes
    after the drawing redraw anything a wrong color painted."""
    d = (k - cur) % M.colors
    key, times = (KEY_NEXT, d) if d <= M.colors // 2 else (KEY_PREV, M.colors - d)
    for _ in range(times):
        yield from core.tap(link, key)


def toolbox_shown(r, s):
    """Are DPaint's toolbox swatches on the screen (all of them read their own color)?"""
    return all(screen_pixels(r, s, *swatch(k), 1, 1)[0][0][0] == k for k in range(M.colors))


def show_toolbox(link, s, shown):
    """Shows (shown) or hides DPaint's toolbox and title bar with F10, as a user does, and waits for it.
    Hidden, the whole screen is canvas."""
    if (yield from read_now(lambda r: toolbox_shown(r, s))) == shown:
        return
    stats["toggles"] += 1
    yield from core.tap(link, KEY_F10)
    yield from wait_until(lambda r: toolbox_shown(r, s) == shown or None, TOGGLE_FRAMES,
                          f"DPaint's toolbox {'shown' if shown else 'hidden'} (F10)")


def clear_to(link, s, c, x, y):
    """The whole picture to color c as a user would: c as foreground ("]" / "["), Color/BG <-> FG makes
    it the background, Shift+K clears to the background. Waits until (x, y) shows c."""
    yield from select_color(link, s, c)
    win = hex32((yield from read_now(lambda r: dpaint_window(r, s))).address)
    yield from select_menu(link, win, "Color/BG <-> FG")
    reset_track()                                                   # the menu moved the pointer
    yield from goto(link, s, *M.park)
    yield from core.tap(link, KEY_K, (QUALIFIERS["LSHIFT"],))
    # The whole picture becomes c: check a pixel the toolbox and title bar (shown now) don't cover.
    x, y = min(x, M.toolbox_x - 1), max(y, TITLE_H)
    yield from wait_until(lambda r: screen_pixels(r, s, x, y, 1, 1)[0][0][0] == c or None, CLEAR_FRAMES,
                          f"DPaint clearing the picture to color {c}")


def draw_strokes(link, s, strokes, ox, oy, hide=False, fg=None):
    """Draws strokes (kind, color, x0, y0, x1, y1), image coordinates offset by (ox, oy): color and tool
    by keyboard, then press at one end, move to the other, release. hide: the toolbox stays hidden
    (F10) while drawing. fg: the foreground color DPaint has now, if known: color changes are then
    "]" / "[" from it, unchecked; while unknown (start, after a clear) the toolbox is shown once to
    pick the color checked on its indicator. Returns the foreground color it leaves."""
    tool = color = None
    i = 0
    while i < len(strokes):
        kind, c = strokes[i][:2]
        i += 1
        want = {"rect": TOOL_RECT, "dot": TOOL_DOTS, "chain": TOOL_CHAIN, "clear": tool}.get(kind, TOOL_LINE)
        if want != tool:
            yield from type_text(link, want)                        # wherever the pointer is: keys aren't strokes
            tool = want
        if c != color and kind != "clear":
            if fg is not None:
                yield from step_color(link, fg, c)
            else:
                if hide:
                    yield from show_toolbox(link, s, True)
                yield from select_color(link, s, c)
                if hide:
                    yield from show_toolbox(link, s, False)
            color = fg = c
        if kind == "chain":
            yield from draw_chain(link, s, strokes[i - 1][2], ox, oy)
            continue
        x0, y0, x1, y1 = strokes[i - 1][2:]
        if kind == "clear":
            if hide:
                yield from show_toolbox(link, s, True)
            yield from clear_to(link, s, c, ox + x1, oy + y1)
            if hide:
                yield from show_toolbox(link, s, False)
            color = fg = None                                       # the swap left the old BG as FG
            continue
        if kind == "dot":
            j = i
            while j < len(strokes) and strokes[j][:2] == ("dot", c):
                j += 1
            yield from draw_dots(link, s, [(x0, y0)] + [st[2:4] for st in strokes[i:j]], ox, oy)
            i = j
            continue
        stats["strokes"] += 1
        stats["gotos"] += 2 if (x1, y1) != (x0, y0) else 1
        yield from goto(link, s, ox + x0, oy + y0)
        try:
            link.joy(0, fire=True)
            yield from pass_frames(PRESS_FRAMES)
            if (x1, y1) != (x0, y0):
                yield from goto(link, s, ox + x1, oy + y1)
                yield from _arrive(s, ox + x1, oy + y1)
        finally:
            link.joy(0)                                             # never leave the button down
        yield from pass_frames(RELEASE_FRAMES)
    return fg


def _arrive(s, x, y):
    """Before releasing a line or rectangle: open-loop goto returns as soon as the moves are sent, but
    Intuition shows them up to MOVE_LAG frames later and DPaint ends the shape where the pointer is at
    the release (a 590-pixel rectangle came out 541 wide). Waits until Intuition's pointer is at (x, y),
    then one more frame for DPaint to follow it."""
    for _ in range(MOVE_LAG + 3):
        if mouse(Reader(current_frame()), s) == (x, y):
            break
        yield
    else:
        stats["late_ends"] += 1
    yield from pass_frames(1)


def _held_move(link, s, x, y):
    """With the button held (DPaint draws as the pointer moves), moves to (x, y) in one frame. If the
    pointer isn't where the track says, lifts the button first, finds it closed loop, goes back to the
    last point and presses there again: a correction with the button down would draw its own path."""
    want = track["pos"]
    if want is None or not _track_ok(current_frame().number, mouse(Reader(current_frame()), s)):
        stats["resyncs"] += 1
        link.joy(0)
        yield from pass_frames(RELEASE_FRAMES)
        reset_track()
        if want is not None:
            yield from goto(link, s, *want)
        link.joy(0, fire=True)
        yield from pass_frames(PRESS_FRAMES)
    yield from goto(link, s, x, y)


def draw_chain(link, s, points, ox, oy):
    """A continuous-freehand chain: press at the first point, one move per frame to each next one
    (DPaint draws each segment), release."""
    stats["chains"] += 1
    stats["segments"] += len(points) - 1
    yield from goto(link, s, ox + points[0][0], oy + points[0][1])
    try:
        link.joy(0, fire=True)
        yield from pass_frames(PRESS_FRAMES)
        for x, y in points[1:]:
            yield from _held_move(link, s, ox + x, oy + y)
        yield from _arrive(s, *track["pos"])
    finally:
        link.joy(0)
    yield from pass_frames(RELEASE_FRAMES)


def draw_dots(link, s, points, ox, oy):
    """Dots with the dotted freehand tool: press at the first, then one move per frame to each next one
    (a dot at each), release at the end. A jump longer than one frame's move would leave dots on the
    way: there the button is released, the pointer moved, and pressed again."""
    def press():
        link.joy(0, fire=True)
        yield from pass_frames(PRESS_FRAMES)

    try:
        stats["dots"] += len(points)
        yield from goto(link, s, ox + points[0][0], oy + points[0][1])
        yield from press()
        for x, y in points[1:]:
            px, py = track["pos"]
            dx, dy = (ox + x - px) * M.counts_x, (oy + y - py) * M.counts_y
            if abs(dx) <= max_step() and abs(dy) <= max_step():
                yield from _held_move(link, s, ox + x, oy + y)      # one frame: one dot there
            else:
                yield from _arrive(s, *track["pos"])                # the last dot before lifting
                link.joy(0)
                stats["dot_lifts"] += 1
                yield from pass_frames(RELEASE_FRAMES)
                yield from goto(link, s, ox + x, oy + y)
                yield from press()
        yield from _arrive(s, *track["pos"])
    finally:
        link.joy(0)
    yield from pass_frames(RELEASE_FRAMES)


def restore_top(link, s):
    """If DPaint's screen was dragged down (a press on its title bar), drags it back to the top: press on
    the title bar, mouse up until the screen's TopEdge is 0, release. Returns the screen re-read."""
    for _ in range(3):
        s = yield from read_now(lambda r: screens(r)[0])
        if s.top == 0:
            return s
        yield from goto(link, s, M.park[0] - 200, 0)                  # the title bar, away from its gadgets
        try:
            link.joy(0, fire=True)
            yield from pass_frames(PRESS_FRAMES)
            for _ in range(GOTO_STEPS):
                top = (yield from read_now(lambda r: screens(r)[0])).top
                if top <= 0:
                    break
                yield from core.move_mouse(link, 0, -top)
                yield from pass_frames(GOTO_SETTLE)
        finally:
            link.joy(0)
        yield from pass_frames(RELEASE_FRAMES)
    raise ToolError(f"DPaint's screen stays dragged down (TopEdge {s.top})")


def read_canvas(link, s, ox, oy, w, h):
    """The canvas box as color indexes, with the toolbox hidden: DPaint's crosshair changes the one
    pixel under the pointer (measured), so if the pointer is inside the box that pixel is read again
    with the pointer moved away."""
    yield from pass_frames(2)
    r = Reader(current_frame())
    got = canvas(r, s, ox, oy, w, h)
    px, py = mouse(r, s)
    if ox <= px < ox + w and oy <= py < oy + h:
        yield from goto(link, s, px + 40 if px + 40 < M.width else px - 40, py)
        yield from _arrive(s, *track["pos"])
        yield from pass_frames(1)
        got[py - oy][px - ox] = canvas(Reader(current_frame()), s, px, py, 1, 1)[0][0]
    return got


def draw_image(link, img, ox, oy, verify=True, strokes=None):
    """Draws img (rows of color indexes) with its top-left corner at (ox, oy) of DPaint's screen, the
    whole screen being canvas (toolbox and title bar hidden with F10, shown again at the end), then
    reads it back and redraws what came out wrong, up to VERIFY_PASSES times."""
    start = current_frame().number
    stats.clear()
    reset_track()
    s = yield from read_now(find_dpaint)
    if s.top != 0:
        yield from restore_top(link, s)
        reset_track()
        s = yield from read_now(find_dpaint)
    bar = yield from read_now(lambda r: r.u8(s.address + SC_BARHEIGHT) + 1)
    if bar > TITLE_H:
        raise ToolError(f"DPaint's title bar is {bar} rows high, {TITLE_H} expected")
    h, w = len(img), len(img[0])
    if ox < 0 or oy < 0 or ox + w > M.width or oy + h > M.height:
        raise ToolError(f"a {w}x{h} image at ({ox}, {oy}) leaves DPaint's {M.width}x{M.height} screen")
    yield from goto(link, s, *M.park)
    yield from type_text(link, ".")                                  # the 1-pixel brush
    if strokes is None:
        strokes = plan_strokes(img)                                 # better planned before: it takes time
    fg = yield from draw_strokes(link, s, strokes, ox, oy, hide=True)
    drawn, passes, wrong = len(strokes), 0, []
    while verify:
        yield from show_toolbox(link, s, False)
        got = yield from read_canvas(link, s, ox, oy, w, h)
        wrong = [(x, y) for y in range(h) for x in range(w) if got[y][x] != img[y][x]]
        if not wrong or passes == VERIFY_PASSES:
            break
        fixes = fix_strokes(img, got)
        fg = yield from draw_strokes(link, s, fixes, ox, oy, hide=True, fg=fg)
        drawn += len(fixes)
        passes += 1
    yield from show_toolbox(link, s, True)
    yield from goto(link, s, *M.park)
    out = {"frame": current_frame().number, "frames": current_frame().number - start, "size": [w, h],
           "at": [ox, oy], "colors": len({v for row in img for v in row}), "strokes": len(strokes),
           "fix_passes": passes, "fix_strokes": drawn - len(strokes),
           "frames_per_pixel": round((current_frame().number - start) / (w * h), 3),
           "moves_per_goto": round(stats["goto_moves"] / max(1, stats["gotos"]), 2),
           "goto_frames_share": round(stats["goto_frames"] / max(1, current_frame().number - start), 2),
           "resyncs": stats["resyncs"], "dots": stats["dots"], "dot_lifts": stats["dot_lifts"],
           "chains": stats["chains"], "segments": stats["segments"], "toolbox_toggles": stats["toggles"],
           "late_ends": stats["late_ends"]}
    if verify:
        out["wrong_pixels"] = len(wrong)
        if wrong:
            out["wrong_sample"] = wrong[:20]
    return out


def _gadget(r, window, label):
    w = find_window(r, window)
    return next((g for g in gadgets(r, w) if g.label and g.label.strip().lower() == label.lower()), None)


def pick_file(link, window, name):
    """In DPaint's open file requester: the share volume from the Disks list, then `name` typed in the
    file field (cleared first). The caller clicks the requester's action button."""
    yield from wait_until(lambda r: _gadget(r, window, "Disks"), REQ_FRAMES, "DPaint's file requester")
    yield from click_gadget(link, window, "Disks")
    vol = f"<VOL> {SHARE_VOLUME}"
    yield from wait_until(lambda r: _gadget(r, window, vol), REQ_FRAMES, f"{vol!r} in the requester's list")
    yield from click_gadget(link, window, vol)

    def fields(r):
        found = sorted((g for g in gadgets(r, find_window(r, window)) if g.kind == "string" and g.requester),
                       key=lambda g: g.top)
        return found if found and found[0].text == SHARE_VOLUME else None

    found = yield from wait_until(fields, REQ_FRAMES, f"the requester's drawer to become {SHARE_VOLUME}")
    yield from pass_frames(LIST_SETTLE)
    f = found[-1]                                                   # the file name, at the bottom
    w = yield from read_now(lambda r: find_window(r, window))
    yield from click_at(link, w.screen, f.left + f.width - 4, f.top + f.height // 2)
    yield from core.tap(link, KEY_X, (QUALIFIERS["RAMIGA"],))
    yield from type_text(link, name)
    yield from wait_until(lambda r: next((g for g in gadgets(r, find_window(r, window))
                                          if g.address == f.address and g.text == name), None),
                          REQ_FRAMES, f"the file name {name!r} in the requester")


def load_palette(link, nibbles, name):
    """Writes the palette file to the share folder and loads it with DPaint's Color/Palette/Load..,
    then waits until the screen shows it. Returns the screen's palette."""
    reset_track()
    if not SHARE_DIR or not os.path.isdir(SHARE_DIR):
        raise ToolError("DPAINT_SHARE_DIR (the host folder of DPAINT_SHARE_VOLUME) is not set or missing")
    s = yield from read_now(find_dpaint)
    if len(nibbles) > M.base_colors:
        raise ToolError(f"{len(nibbles)} colors, but DPaint's screen ({M.name}) takes {M.base_colors}")
    now = yield from read_now(lambda r: current_palette(r, s))
    nibbles = nibbles + now[len(nibbles):]                          # colors not given stay as they are
    with open(os.path.join(SHARE_DIR, name), "wb") as f:
        f.write(palette_iff(nibbles))
    w = yield from read_now(lambda r: dpaint_window(r, s))
    win = hex32(w.address)
    yield from goto(link, s, *M.park)
    yield from select_menu(link, win, "Color/Palette/Load..")
    yield from pick_file(link, win, name)
    yield from click_gadget(link, win, "Load")

    def shown(r):
        p = current_palette(r, s)
        return p if p[:len(nibbles)] == nibbles else None

    return (yield from wait_until(shown, PALETTE_FRAMES, "DPaint showing the loaded palette"))


def ehb_full_cmap(data):
    """An ILBM's bytes with its CMAP made 64 colors: 0-31 as they are, 32-63 their Extra-Halfbrite
    halves (each 4-bit component shifted right, as the hardware does), CAMG left as it is. DPaint IV
    saves an EHB picture with only the 32 colors it sets, so viewers that don't apply the EHB bit
    (XnView, Personal Paint) show pixels 32-63 with colors that aren't in the file."""
    if data[:4] != b"FORM" or data[8:12] != b"ILBM":
        raise ValueError("not an IFF ILBM")
    out, p = [], 12
    while p + 8 <= len(data):
        cid, n = data[p:p + 4], struct.unpack(">I", data[p + 4:p + 8])[0]
        body = data[p + 8:p + 8 + n]
        p += 8 + n + (n & 1)
        if cid == b"CMAP":
            base = bytes(body[:96]).ljust(96, b"\0")
            body = base + bytes(((c >> 4) >> 1) << 4 for c in base)
        out.append(cid + struct.pack(">I", len(body)) + body + (b"\0" if len(body) & 1 else b""))
    chunks = b"".join(out)
    return b"FORM" + struct.pack(">I", 4 + len(chunks)) + b"ILBM" + chunks


def save_picture(link, name, overwrite=False):
    """Saves the picture with Picture/Save.. as `name` on the share volume, as a user does; if the file
    is there, answers DPaint's question with YES only if `overwrite`. Waits until the requester is gone
    and the file on the host is new. Returns its host path and size."""
    reset_track()
    if not SHARE_DIR or not os.path.isdir(SHARE_DIR):
        raise ToolError("DPAINT_SHARE_DIR (the host folder of DPAINT_SHARE_VOLUME) is not set or missing")
    host = os.path.join(SHARE_DIR, name)
    before = os.path.getmtime(host) if os.path.exists(host) else None
    s = yield from read_now(find_dpaint)
    win = hex32((yield from read_now(lambda r: dpaint_window(r, s))).address)
    yield from goto(link, s, *M.park)
    yield from select_menu(link, win, "Picture/Save..")
    yield from pick_file(link, win, name)
    yield from click_gadget(link, win, "Save")

    def outcome(r):
        if _gadget(r, win, "YES"):
            return "ask"
        if not _gadget(r, win, "Disks") and os.path.exists(host) and os.path.getmtime(host) != before:
            return "saved"
        return None

    got = yield from wait_until(outcome, SAVE_FRAMES, f"DPaint saving {SHARE_VOLUME}{name}")
    if got == "ask":
        yield from click_gadget(link, win, "YES" if overwrite else "NO")
        if not overwrite:
            yield from wait_until(lambda r: _gadget(r, win, "Cancel"), REQ_FRAMES, "the save requester back")
            yield from click_gadget(link, win, "Cancel")
            raise ToolError(f"{SHARE_VOLUME}{name} exists; not overwritten (overwrite=true to replace it)")
        yield from wait_until(lambda r: outcome(r) == "saved", SAVE_FRAMES, f"DPaint saving {SHARE_VOLUME}{name}")
    yield from pass_frames(LIST_SETTLE)                                  # let it finish writing (.info too)
    # A slow machine (68000) is still writing when the file appears: wait for its size to settle.
    size, same = -1, 0
    for _ in range(SAVE_FRAMES):
        now = os.path.getsize(host)
        same = same + 1 if now == size and now > 0 else 0
        size = now
        if same >= SAVE_STABLE:
            break
        yield
    if M.base_colors < M.colors:                                        # EHB: write the 32 halves too
        with open(host, "rb") as f:
            data = ehb_full_cmap(f.read())
        with open(host, "wb") as f:
            f.write(data)
        size = len(data)
    return host, size


def register(mcp):
    @mcp.tool()
    async def convert_image(image: str, dither: bool = False, trim: bool = False, size: str | None = None,
                            colors: int | None = None, palette: list[str] | None = None,
                            keep_order: bool = False, out: str | None = None, mode: str | None = None) -> dict:
        """Converts an image in the folder shared with the Amiga (DPAINT_SHARE_VOLUME) into what
        draw_pixels and set_palette take, with image_to_rows.py's own code (same result as its command
        line). Writes <name>_<mode>.json and <name>_<mode>_preview.png (x3) next to the image (e.g.
        Julia_ehb64.json); out: another base name (the mode is added if it doesn't end with it).

        image: the file name in that folder (a JPG/PNG/GIF...). dither: Floyd-Steinberg; use it for
        paintings and photos with gradients (skin, sky) and for images that are already dithered (e.g.
        a 32-color GIF being scaled); leave it off for flat colors (comics, pixel art, logos).
        mode: DPaint's screen format to draw it in (the whole screen is the canvas): lores32 (320x256,
        32 colors), medres16 (640x256, 16 colors, pixels half as wide: the image gets twice the
        pixels across) or ehb64 (320x256 Extra-Halfbrite: 32 colors chosen with their 32 half-bright
        copies in mind, 64 in the image; good for photos with shading). Default: the format DPaint's
        screen is in now (lores32 if it can't be read).
        trim: crop the plain background around the figure first. size: "WxH" in pixels (proportions
        kept as shown, within the drawable area); default the biggest that fits. colors: default and
        most, the mode's. palette: "#RRGGBB" list to map onto instead of making one; keep_order: keep
        that list's index order (else reordered by pixel count, the order draw_pixels draws in). An
        image already indexed with <= colors colors keeps its own palette (identical at 1:1). Returns
        the files written, mode, size and colors."""
        import image_to_rows as itr                                     # Pillow/NumPy only when used
        if mode is None:
            try:
                mode = (await run_on_frame(lambda link, frame: find_dpaint(Reader(frame)) and M.name, 5))
            except ToolError:
                mode = "lores32"
        if not SHARE_DIR or not os.path.isdir(SHARE_DIR):
            raise ToolError("DPAINT_SHARE_DIR (the host folder of DPAINT_SHARE_VOLUME) is not set or missing")
        if any(c in image for c in ':/\\"') or (out and any(c in out for c in ':/\\"')):
            raise ToolError("image/out: plain file names in the shared folder, without a drawer or volume")
        src = os.path.join(SHARE_DIR, image)
        if not os.path.isfile(src):
            raise ToolError(f"no {image} in {SHARE_VOLUME} ({SHARE_DIR})")
        base = out or os.path.splitext(image)[0]
        if not base.endswith("_" + mode):
            base += "_" + mode
        json_path = os.path.join(SHARE_DIR, base + ".json")
        preview = os.path.join(SHARE_DIR, base + "_preview.png")
        try:
            wh = tuple(int(v) for v in size.lower().split("x")) if size else None
            pal = itr.parse_palette(",".join(palette)) if palette else None
            res = await asyncio.to_thread(itr.convert_to_file, src, json_path, wh, colors, pal, dither, trim,
                                          keep_order, preview, mode)
        except ValueError as e:
            raise ToolError(str(e))
        return {"json": json_path, "preview": preview, **res,
                "options": {"mode": mode, "dither": dither, "trim": trim, "colors": colors, "size": size,
                            "palette": bool(palette), "keep_order": keep_order}}

    @mcp.tool(name="save_picture")
    async def save_picture_tool(name: str, overwrite: bool = False) -> dict:
        """Saves DPaint's picture as an IFF ILBM with Picture/Save.., as a user would, in the folder shared
        with the Amiga (DPAINT_SHARE_VOLUME). name: the file name; the screen's mode is added to it
        unless it ends with it already (Julia -> Julia_ehb64.iff), ".iff" if it has no extension.
        overwrite: if the file exists, replace it (DPaint asks; the answer is YES); else the save is
        cancelled and an error says so. In ehb64 the file's CMAP is then completed to 64 colors (32-63
        the halves of 0-31) so viewers that ignore the EHB mode show it right too. Returns where it
        went (Amiga and host paths) and its size."""
        if not name or any(c in name for c in ':/"'):
            raise ToolError("name: a plain file name, without a drawer or volume")
        mode = (await run_on_frame(lambda link, frame: find_dpaint(Reader(frame)) and M.name, 5))
        stem, ext = os.path.splitext(name)
        if not stem.endswith("_" + mode):
            stem += "_" + mode
        name = stem + (ext or ".iff")

        def task(link, frame):
            host, size = yield from save_picture(link, name, overwrite)
            return {"frame": current_frame().number, "file": SHARE_VOLUME + name, "host": host, "bytes": size}

        return await run_task(task, 4000)


    @mcp.tool()
    async def get_palette() -> dict:
        """DPaint's current palette: the colors its screen's palette sets (32 in lores32, 16 in medres16,
        32 in ehb64, whose 32-63 are their halves) as "#RRGGBB" in index order (Amiga 12-bit colors, each
        component a multiple of $11), read from its screen's ColorMap."""
        def run(link, frame):
            r = Reader(frame)
            s = find_dpaint(r)
            return {"frame": frame.number, "mode": M.name, "colors": [hex_color(c) for c in current_palette(r, s)]}

        return await run_on_frame(run, 5)

    @mcp.tool()
    async def set_palette(colors: list[str] | None = None, file: str | None = None,
                          name: str | None = None) -> dict:
        """Sets DPaint's palette as a user would: writes a palette file (like DPaint's own) to the folder
        shared with the Amiga and loads it with Color/Palette/Load.., then checks the screen shows it.

        colors: "#RRGGBB" (or "#RGB") in index order, up to the colors the screen's palette sets (ehb64:
        the 32 base ones); rounded to the Amiga's 12 bits; the colors after them keep their current
        values. file: instead, a JSON with a "palette" list (as image_to_rows.py writes it).
        name: the palette file's name in the shared folder; default the JSON's name with .pal (it
        carries the mode), else palette_<mode>.pal.
        """
        if (colors is None) == (file is None):
            raise ToolError("give colors or file, not both")
        if file is not None:
            if not os.path.isfile(file):
                raise ToolError(f"no file {file!r}")
            with open(file, encoding="utf-8") as f:
                colors = json.load(f).get("palette") or []
        nibbles = parse_colors(colors)
        if name is None:
            if file is not None:
                name = os.path.splitext(os.path.basename(file))[0] + ".pal"
            else:
                mode = (await run_on_frame(lambda link, frame: find_dpaint(Reader(frame)) and M.name, 5))
                name = f"palette_{mode}.pal"

        def task(link, frame):
            got = yield from load_palette(link, nibbles, name)
            return {"frame": current_frame().number, "file": SHARE_VOLUME + name, "mode": M.name,
                    "colors": [hex_color(c) for c in got]}

        return await run_task(task, 3000)


    @mcp.tool()
    async def draw_pixels(rows: list[str] | list[list[int]] | None = None, file: str | None = None,
                          x: int | None = None, y: int | None = None, verify: bool = True,
                          clear: bool = True) -> dict:
        """Draws an image in Deluxe Paint IV as a user would: colors picked with the "[" "]" keys, the
        most common color first, then strokes of each other color. DPaint's screen
        must be in one of its formats here (toolbox shown): lores32 (320x256, 32 colors), medres16
        (640x256, 16 colors) or ehb64 (320x256 Extra-Halfbrite, 64: 32-63 the halves of 0-31). The
        image is in DPaint's current palette: indexes 0 to colors-1.

        rows: the image, one entry per row: a string with one character per pixel (0-9 then a-v =
        indexes 0-31, as get_screen_pixels gives them; ehb64 needs lists) or a list of indexes. file: instead of rows, a
        path to a JSON {"rows": [...]} (as image_to_rows.py writes it; its "mode" must be the screen's)
        or an indexed PNG, for big images.
        x, y: where the top-left pixel goes on the screen; default: centred. The whole screen is the
        canvas (320x256 in lores32 and ehb64, 640x256 in medres16): the toolbox and title bar are
        hidden with F10 while drawing (color keys are trusted, not checked on the toolbox: the
        read-back passes catch what a wrong color painted) and shown again at the end.
        clear: the most common color goes on by clearing the WHOLE picture to it (made the background
        color, then Shift+K), wiping whatever was drawn; false: a filled rectangle of it over the
        image's area only, to draw beside or over what is there.
        verify: read the canvas back afterwards and redraw what came out wrong (up to 3 passes);
        wrong_pixels is what is still wrong. frames: how long it took (50 frames = 1 s).
        """
        if (rows is None) == (file is None):
            raise ToolError("give rows or file, not both")
        mode = (await run_on_frame(lambda link, frame: find_dpaint(Reader(frame)) and M, 5))
        img = parse_rows(rows) if rows is not None else load_image(file, mode)
        h, w = len(img), len(img[0])
        x = (mode.width - w) // 2 if x is None else x
        y = (mode.height - h) // 2 if y is None else y
        planned = await asyncio.to_thread(plan_strokes, img, clear)  # seconds for big images: not on the pump
        budget = 2000 + 60 * len(planned) * (1 + VERIFY_PASSES)

        def task(link, frame):
            return (yield from draw_image(link, img, x, y, verify, planned))

        return await run_task(task, budget)
